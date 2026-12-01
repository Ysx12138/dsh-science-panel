import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { mkdtemp, mkdir, readFile, rm, symlink, writeFile, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const exec = promisify(execFile);

test('gemini-notebook bridge handles ADC refresh, upstream MCP forwarding, upload_file validation, and setup/uninstall', { skip: process.platform === 'win32' }, async () => {
  const root = await mkdtemp(join(tmpdir(), 'science-gemini-nb-'));
  let tokenHits = 0;
  let mcpHits = 0;
  let uploadPayload = null;
  let force401Once = true;

  const mock = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = Buffer.concat(chunks);

    if (req.url === '/token' && req.method === 'POST') {
      tokenHits += 1;
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ access_token: `fixture-token-${tokenHits}`, expires_in: 3600 }));
      return;
    }

    if (req.url === '/mcp' && req.method === 'POST') {
      mcpHits += 1;
      if (force401Once) {
        force401Once = false;
        res.writeHead(401, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: { code: 401, message: 'expired' } }));
        return;
      }
      assert.equal(req.headers['x-goog-user-project'], 'fixture-project');
      assert.equal(req.headers['authorization'], `Bearer fixture-token-${tokenHits}`);
      const rpc = JSON.parse(body.toString('utf8'));
      if (rpc.method === 'tools/list') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          jsonrpc: '2.0',
          id: rpc.id,
          result: { tools: [{ name: 'list_notebooks', inputSchema: { type: 'object' } }] },
        }));
        return;
      }
      if (rpc.method === 'tools/call') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          jsonrpc: '2.0',
          id: rpc.id,
          result: { content: [{ type: 'text', text: JSON.stringify({ echoed: rpc.params }) }] },
        }));
        return;
      }
    }

    if (req.url === '/upload/notebooks/nb-123/sources:upload' && req.method === 'POST') {
      assert.equal(req.headers['x-goog-user-project'], 'fixture-project');
      assert.equal(req.headers['content-type'], 'application/pdf');
      assert.equal(req.headers['x-goog-upload-file-name'], 'paper.pdf');
      uploadPayload = body.toString('utf8');
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ source: { name: 'notebooks/nb-123/sources/src-1', state: 'PROCESSING' } }));
      return;
    }

    res.writeHead(404);
    res.end();
  });

  mock.listen(0, '127.0.0.1');
  await once(mock, 'listening');
  const port = mock.address().port;

  try {
    const adcPath = join(root, 'adc.json');
    await writeFile(adcPath, JSON.stringify({
      type: 'authorized_user',
      client_id: 'fixture-client',
      client_secret: 'fixture-secret',
      refresh_token: 'fixture-refresh',
      quota_project_id: 'fixture-project',
    }), { mode: 0o600 });

    const exchangeDir = join(root, 'exchange');
    await mkdir(exchangeDir, { mode: 0o700 });

    const workDir = join(root, 'work');
    await mkdir(workDir, { mode: 0o700 });
    const samplePdf = join(workDir, 'paper.pdf');
    await writeFile(samplePdf, '%PDF-1.4\nfixture content\n');
    const linkPdf = join(workDir, 'link.pdf');
    await symlink(samplePdf, linkPdf);
    const badTxt = join(workDir, 'secret-token.txt');
    await writeFile(badTxt, 'nope');
    const badExt = join(workDir, 'script.py');
    await writeFile(badExt, 'print(1)');

    const dataDir = join(root, 'science-data');
    const orgId = '4a73a530-f299-49e7-ae7e-9f1af9adba2f';
    await mkdir(join(dataDir, 'orgs', orgId), { recursive: true });
    await mkdir(join(dataDir, 'mcp'), { recursive: true });
    await writeFile(join(dataDir, 'active-org.json'), JSON.stringify({ org_uuid: orgId }));
    const mcpFile = join(dataDir, 'mcp', 'local-mcp.json');
    await writeFile(mcpFile, JSON.stringify({ servers: [{ name: 'existing-tool', command: '/bin/echo', args: [] }] }), { mode: 0o600 });

    const installDir = join(root, 'installed');
    const bridgePath = resolve('lib/gemini-notebook/bridge.py');

    await exec('python3', ['-c', String.raw`
import importlib.util, json, os, pathlib, threading, time
spec = importlib.util.spec_from_file_location('bridge', os.environ['BRIDGE'])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

# Verify macOS proxy parsing
assert m.parse_scutil_proxy('HTTPSEnable : 1\nHTTPSProxy : 127.0.0.1\nHTTPSPort : 7897\n') == 'http://127.0.0.1:7897'
assert m.parse_scutil_proxy('HTTPSEnable : 0\nHTTPSProxy : 127.0.0.1\nHTTPSPort : 7897\n') is None

box = pathlib.Path(os.environ['BOX'])
gw = m.NotebookGateway(allow_upload_dirs=[os.environ['WORK']])

stop = threading.Event()
def host_loop():
    while not stop.is_set():
        for req in sorted(box.glob('*.request')):
            m.process_one_request(box, req, gw)
        time.sleep(0.02)

t = threading.Thread(target=host_loop, daemon=True)
t.start()
try:
    init = m.mcp_handle(box, {'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
    assert init['serverInfo']['name'] == 'gemini-notebook'

    listed = m.mcp_handle(box, {'method': 'tools/list', 'params': {}})
    names = [tool['name'] for tool in listed['tools']]
    assert 'list_notebooks' in names and 'upload_file' in names

    called = m.mcp_handle(box, {'method': 'tools/call', 'params': {'name': 'list_notebooks', 'arguments': {'pageSize': 2}}})
    assert not called.get('isError')
    assert json.loads(called['content'][0]['text'])['echoed']['arguments']['pageSize'] == 2

    uploaded = m.mcp_handle(box, {'method': 'tools/call', 'params': {
        'name': 'upload_file',
        'arguments': {'notebook': 'notebooks/nb-123', 'file_path': os.environ['PDF']},
    }})
    assert not uploaded.get('isError')
    assert uploaded['structuredContent']['source']['name'] == 'notebooks/nb-123/sources/src-1'

    for bad_path in (os.environ['LINK_PDF'], os.environ['BAD_TXT'], os.environ['BAD_EXT']):
        rejected = m.mcp_handle(box, {'method': 'tools/call', 'params': {
            'name': 'upload_file',
            'arguments': {'notebook': 'notebooks/nb-123', 'file_path': bad_path},
        }})
        assert rejected.get('isError') is True
finally:
    stop.set()
    t.join(timeout=2)

assert list(box.iterdir()) == []
`], {
      env: {
        ...process.env,
        BRIDGE: bridgePath,
        BOX: exchangeDir,
        WORK: workDir,
        PDF: samplePdf,
        LINK_PDF: linkPdf,
        BAD_TXT: badTxt,
        BAD_EXT: badExt,
        GEMINI_NOTEBOOK_ADC: adcPath,
        GEMINI_NOTEBOOK_TOKEN_URL: `http://127.0.0.1:${port}/token`,
        GEMINI_NOTEBOOK_MCP_URL: `http://127.0.0.1:${port}/mcp`,
        GEMINI_NOTEBOOK_UPLOAD_URL: `http://127.0.0.1:${port}/upload`,
      },
    });

    assert.equal(tokenHits, 2);
    assert.equal(mcpHits, 3);
    assert.equal(uploadPayload, '%PDF-1.4\nfixture content\n');

    await exec('python3', [
      bridgePath, 'setup',
      '--data-dir', dataDir,
      '--install-dir', installDir,
      '--no-launchd',
    ], {
      env: { ...process.env, GEMINI_NOTEBOOK_ADC: adcPath },
    });
    // Running setup twice must stay idempotent without duplicating the server entry.
    await exec('python3', [
      bridgePath, 'setup',
      '--data-dir', dataDir,
      '--install-dir', installDir,
      '--no-launchd',
    ], {
      env: { ...process.env, GEMINI_NOTEBOOK_ADC: adcPath },
    });

    const configured = JSON.parse(await readFile(mcpFile, 'utf8'));
    assert.equal(configured.servers.length, 2);
    assert.equal(configured.servers[0].name, 'existing-tool');
    assert.equal(configured.servers[1].name, 'gemini-notebook');
    assert.equal(configured.servers[1].args[0], join(installDir, 'bridge.py'));
    assert.equal((await stat(mcpFile)).mode & 0o777, 0o600);
    const backup = JSON.parse(await readFile(join(dataDir, 'mcp', 'local-mcp.before-gemini-notebook.json'), 'utf8'));
    assert.equal(backup.servers.length, 2);

    await exec('python3', [
      bridgePath, 'uninstall',
      '--data-dir', dataDir,
      '--install-dir', installDir,
      '--no-launchd',
    ]);
    const afterUninstall = JSON.parse(await readFile(mcpFile, 'utf8'));
    assert.deepEqual(afterUninstall.servers.map(s => s.name), ['existing-tool']);
  } finally {
    await new Promise(resolve => mock.close(resolve));
    await rm(root, { recursive: true, force: true });
  }
});
