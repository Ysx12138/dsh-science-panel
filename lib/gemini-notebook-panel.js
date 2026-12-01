import { execFile } from 'node:child_process';
import { constants } from 'node:fs';
import { lstat, mkdtemp, open, readFile, rm, writeFile } from 'node:fs/promises';
import { homedir, tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const BRIDGE_SCRIPT = fileURLToPath(new URL('./gemini-notebook/bridge.py', import.meta.url));
const LAUNCH_AGENT_LABEL = 'com.dsh-science-panel.gemini-notebook';
const PROJECT_ID_RE = /^[a-z][a-z0-9-]{4,61}[a-z0-9]$/;

function defaultPaths() {
  const home = homedir();
  return {
    dataDir: join(home, '.dsh-science-backend', 'sandbox', 'home', '.claude-science'),
    adcPaths: [
      join(home, '.config', 'dsh-science-panel', 'gemini-notebook-adc.json'),
      join(home, '.config', 'gcloud', 'application_default_credentials.json'),
    ],
    installDir: join(home, 'Library', 'Application Support', 'dsh-science-panel', 'gemini-notebook'),
    plistPath: join(home, 'Library', 'LaunchAgents', `${LAUNCH_AGENT_LABEL}.plist`),
    adcOut: join(home, '.config', 'dsh-science-panel', 'gemini-notebook-adc.json'),
  };
}

async function readSafeAdcMeta(paths) {
  for (const file of paths) {
    let handle;
    try {
      const st = await lstat(file);
      if (!st.isFile() || st.isSymbolicLink() || (st.mode & 0o077) !== 0) continue;
      handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW);
      const data = JSON.parse(await handle.readFile('utf8'));
      if (
        data?.type === 'authorized_user' &&
        typeof data.client_id === 'string' && data.client_id.trim() &&
        typeof data.client_secret === 'string' && data.client_secret.trim() &&
        typeof data.refresh_token === 'string' && data.refresh_token.trim()
      ) {
        return {
          credentialsReady: true,
          projectId: typeof data.quota_project_id === 'string' ? data.quota_project_id.trim() : '',
        };
      }
    } catch {
      // Ignore missing or unreadable credential files.
    } finally {
      await handle?.close();
    }
  }
  return { credentialsReady: false, projectId: '' };
}

async function isMcpConfigured(dataDir) {
  try {
    const raw = await readFile(join(dataDir, 'mcp', 'local-mcp.json'), 'utf8');
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed?.servers) && parsed.servers.some(s => s && s.name === 'gemini-notebook');
  } catch {
    return false;
  }
}

async function isDaemonRunning() {
  try {
    const { stdout } = await exec('launchctl', ['list', LAUNCH_AGENT_LABEL], { timeout: 2500, maxBuffer: 8192 });
    return /"PID"\s*=/.test(stdout) || /^\s*\d+\s+/m.test(stdout);
  } catch {
    return false;
  }
}

export async function readGeminiNotebookStatus({
  platform = process.platform,
  paths = defaultPaths(),
  checkDaemon = isDaemonRunning,
} = {}) {
  if (platform !== 'darwin') {
    return { supported: false, connected: false, credentialsReady: false, daemonRunning: false, projectId: '' };
  }
  const [adc, connected, daemonRunning] = await Promise.all([
    readSafeAdcMeta(paths.adcPaths),
    isMcpConfigured(paths.dataDir),
    checkDaemon(),
  ]);
  return {
    supported: true,
    connected,
    credentialsReady: adc.credentialsReady,
    daemonRunning,
    projectId: adc.projectId,
  };
}

function parseClientConfig(rawConfig) {
  let obj;
  try {
    obj = typeof rawConfig === 'string' ? JSON.parse(rawConfig) : rawConfig;
  } catch {
    throw new Error('OAuth 客户端文件不是合法 JSON');
  }
  const installed = obj?.installed || obj?.web;
  if (!installed || typeof installed.client_id !== 'string' || !installed.client_id.trim() ||
      typeof installed.client_secret !== 'string' || !installed.client_secret.trim()) {
    throw new Error('无效的 OAuth 客户端 JSON，请在 Google Cloud 下载“桌面应用”客户端文件');
  }
  return JSON.stringify(obj);
}

function validateProjectId(projectId) {
  if (projectId === undefined || projectId === null || String(projectId).trim() === '') return '';
  const trimmed = String(projectId).trim();
  if (!PROJECT_ID_RE.test(trimmed)) {
    throw new Error('GCP 项目 ID 格式无效');
  }
  return trimmed;
}

export async function connectGeminiNotebook(input, {
  platform = process.platform,
  paths = defaultPaths(),
  runBridge = (args, timeoutMs) => exec('/usr/bin/python3', [BRIDGE_SCRIPT, ...args], { timeout: timeoutMs, maxBuffer: 65536 }),
  checkDaemon = isDaemonRunning,
} = {}) {
  if (platform !== 'darwin') throw new Error('当前仅支持 macOS 一键接入 Gemini Notebook MCP');
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('请求参数无效');

  const projectId = validateProjectId(input.projectId);
  const hasClientConfig = input.clientConfig !== undefined && input.clientConfig !== null && String(input.clientConfig).trim() !== '';
  const statusBefore = await readGeminiNotebookStatus({ platform, paths, checkDaemon });

  if (!hasClientConfig && (!statusBefore.credentialsReady || input.forceReauth)) {
    throw new Error('请先选择从 Google Cloud 下载的 client_secret.json 文件');
  }

  let tempDir;
  try {
    const commonArgs = ['--data-dir', paths.dataDir, '--install-dir', paths.installDir, '--plist-path', paths.plistPath, '--adc-out', paths.adcOut];
    if (projectId) commonArgs.push('--project', projectId);

    if (hasClientConfig) {
      const normalized = parseClientConfig(input.clientConfig);
      tempDir = await mkdtemp(join(tmpdir(), 'dsh-nb-oauth-'));
      const clientFile = join(tempDir, 'client_secret.json');
      await writeFile(clientFile, normalized, { mode: 0o600 });

      if (input.forceReauth || !statusBefore.credentialsReady) {
        const loginArgs = ['login', '--client-id-file', clientFile, '--adc-out', paths.adcOut];
        if (projectId) loginArgs.push('--project', projectId);
        await runBridge(loginArgs, 190000);
      }
      await runBridge(['setup', '--client-id-file', clientFile, ...commonArgs], 30000);
    } else {
      await runBridge(['setup', ...commonArgs], 30000);
    }
  } catch (error) {
    const detail = String(error?.stderr || error?.message || '');
    if (detail.includes('OAuth login timed out')) throw new Error('浏览器授权超时，请重新点击连接并完成授权');
    if (detail.includes('OAuth authorization failed')) throw new Error('Google 账号授权未完成或被拒绝，请确认已在测试用户列表中添加该邮箱');
    if (detail.includes('Missing GCP project ID')) throw new Error('未找到 GCP 项目 ID，请填入后重试');
    if (error instanceof Error && !error.stderr) throw error;
    throw new Error(detail.split('\n').filter(Boolean).pop() || 'Gemini Notebook 配置失败');
  } finally {
    if (tempDir) await rm(tempDir, { recursive: true, force: true }).catch(() => {});
  }

  return readGeminiNotebookStatus({ platform, paths, checkDaemon });
}

export async function disconnectGeminiNotebook({
  platform = process.platform,
  paths = defaultPaths(),
  runBridge = (args, timeoutMs) => exec('/usr/bin/python3', [BRIDGE_SCRIPT, ...args], { timeout: timeoutMs, maxBuffer: 65536 }),
  checkDaemon = isDaemonRunning,
} = {}) {
  if (platform !== 'darwin') throw new Error('当前仅支持 macOS 一键接入 Gemini Notebook MCP');
  await runBridge(['uninstall', '--data-dir', paths.dataDir, '--install-dir', paths.installDir, '--plist-path', paths.plistPath], 15000);
  return readGeminiNotebookStatus({ platform, paths, checkDaemon });
}

export function geminiNotebookHandler(connection, options) {
  return async (req, res) => {
    const rejected = connection.requestRejection(req);
    if (rejected !== undefined) { res.statusCode = rejected; res.end(); return; }
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Type', 'application/json');
    try {
      if (req.method === 'GET') {
        res.end(JSON.stringify(await readGeminiNotebookStatus(options)));
        return;
      }
      if (req.method !== 'POST') { res.statusCode = 405; res.end(); return; }
      let body = '';
      for await (const chunk of req) {
        body += chunk;
        if (body.length > 65536) throw new Error('请求过大');
      }
      let input;
      try { input = JSON.parse(body); } catch { throw new Error('请求格式无效'); }
      if (input?.action === 'connect') {
        res.end(JSON.stringify(await connectGeminiNotebook(input, options)));
        return;
      }
      if (input?.action === 'disconnect') {
        res.end(JSON.stringify(await disconnectGeminiNotebook(options)));
        return;
      }
      throw new Error('未知操作');
    } catch (error) {
      res.statusCode = 400;
      res.end(JSON.stringify({ error: error.message || '操作失败' }));
    }
  };
}
