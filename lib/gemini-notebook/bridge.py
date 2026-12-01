#!/usr/bin/env python3
"""Gemini Notebook MCP bridge and zero-gcloud setup CLI for DSH Claude Science."""

import argparse
import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser

DEFAULT_MCP_URL = 'https://notebook.googleapis.com/mcp'
DEFAULT_UPLOAD_BASE = 'https://notebook.googleapis.com/upload/v1'
DEFAULT_TOKEN_URL = 'https://oauth2.googleapis.com/token'
DEFAULT_AUTH_URL = 'https://accounts.google.com/o/oauth2/auth'
DEFAULT_SCOPES = (
    'https://www.googleapis.com/auth/cloud-platform',
    'https://www.googleapis.com/auth/notebook',
)

DEFAULT_SANDBOX_DATA_DIR = Path.home() / '.dsh-science-backend' / 'sandbox' / 'home' / '.claude-science'
DEFAULT_ADC_PATH = Path.home() / '.config' / 'dsh-science-panel' / 'gemini-notebook-adc.json'
GCLOUD_ADC_PATH = Path.home() / '.config' / 'gcloud' / 'application_default_credentials.json'
DEFAULT_INSTALL_DIR = Path.home() / 'Library' / 'Application Support' / 'dsh-science-panel' / 'gemini-notebook'
LAUNCH_AGENT_LABEL = 'com.dsh-science-panel.gemini-notebook'
DEFAULT_PLIST_PATH = Path.home() / 'Library' / 'LaunchAgents' / f'{LAUNCH_AGENT_LABEL}.plist'

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_UPLOAD_MIME = {
    '.pdf': 'application/pdf',
    '.txt': 'text/plain',
    '.md': 'text/markdown',
    '.markdown': 'text/markdown',
    '.csv': 'text/csv',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.m4a': 'audio/mp4',
}
FORBIDDEN_PATH_PARTS = {'.ssh', '.gnupg', '.aws', '.kube', '.docker', '.npm', '.pypirc'}
UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)
NOTEBOOK_RE = re.compile(r'^notebooks/[A-Za-z0-9_-]+$')

UPLOAD_TOOL_DEF = {
    'name': 'upload_file',
    'description': (
        'Upload a local file (PDF, Markdown, plain text, CSV, image, or audio; up to 200 MiB) '
        'from the workspace into a Gemini Notebook as a source.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'notebook': {
                'type': 'string',
                'description': 'Target notebook resource name, format: notebooks/{notebook_id}',
            },
            'file_path': {
                'type': 'string',
                'description': 'Absolute path to the local file to upload.',
            },
            'display_name': {
                'type': 'string',
                'description': 'Optional display filename for the uploaded source.',
            },
        },
        'required': ['notebook', 'file_path'],
    },
}


def parse_scutil_proxy(text):
    """Extract an HTTP/HTTPS proxy URL from macOS `scutil --proxy` output."""
    for enable_key, host_key, port_key in (
        ('HTTPSEnable', 'HTTPSProxy', 'HTTPSPort'),
        ('HTTPEnable', 'HTTPProxy', 'HTTPPort'),
    ):
        if not re.search(rf'^\s*{enable_key}\s*:\s*1\s*$', text, re.M):
            continue
        host_match = re.search(rf'^\s*{host_key}\s*:\s*([^\s]+)\s*$', text, re.M)
        port_match = re.search(rf'^\s*{port_key}\s*:\s*(\d+)\s*$', text, re.M)
        if not host_match or not port_match:
            continue
        host = host_match.group(1)
        port = int(port_match.group(1))
        if not re.fullmatch(r'[a-zA-Z0-9.:-]+', host) or not (1 <= port <= 65535):
            continue
        if ':' in host and not host.startswith('['):
            host = f'[{host}]'
        return f'http://{host}:{port}'
    return None


def resolve_proxy_url():
    """Return an explicit HTTP(S) proxy from env or macOS system proxy settings."""
    for key in ('GEMINI_NOTEBOOK_PROXY', 'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy'):
        value = os.environ.get(key, '').strip()
        if value:
            return value
    if sys.platform == 'darwin':
        try:
            proc = subprocess.run(
                ['/usr/sbin/scutil', '--proxy'],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                return parse_scutil_proxy(proc.stdout)
        except Exception:
            pass
    return None


def validate_endpoint(url):
    """Allow HTTPS endpoints or loopback HTTP endpoints for local tests."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme == 'https' and parsed.netloc:
        return url
    if parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost', '::1'):
        return url
    raise ValueError(f'Unsupported endpoint URL: {url}')


def build_opener(target_url):
    """Use the system proxy for external HTTPS URLs and bypass it for localhost."""
    parsed = urllib.parse.urlsplit(target_url)
    if parsed.hostname in ('127.0.0.1', 'localhost', '::1'):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    proxy = resolve_proxy_url()
    if proxy:
        return urllib.request.build_opener(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
    return urllib.request.build_opener()


def http_request(url, method='POST', headers=None, data=None, timeout=30):
    """Send an HTTP request without inheriting unsafe redirects or leaking secrets."""
    validate_endpoint(url)
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    opener = build_opener(url)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        body = err.read()
        return err.code, body


def sanitize_error_text(text):
    """Strip anything resembling bearer tokens or secrets from error strings."""
    cleaned = re.sub(r'ya29\.[A-Za-z0-9._-]+', '[redacted-token]', str(text))
    cleaned = re.sub(r'GOCSPX-[A-Za-z0-9_-]+', '[redacted-secret]', cleaned)
    cleaned = re.sub(r'1//[A-Za-z0-9_-]+', '[redacted-token]', cleaned)
    return cleaned[:500]


def candidate_adc_paths():
    env_path = os.environ.get('GEMINI_NOTEBOOK_ADC', '').strip()
    if env_path:
        return [Path(env_path).expanduser()]
    return [DEFAULT_ADC_PATH, GCLOUD_ADC_PATH]


def load_adc_credentials(required_project=None):
    """Load OAuth user credentials from ADC JSON files."""
    last_error = None
    for path in candidate_adc_paths():
        try:
            if path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
                last_error = RuntimeError(f'Credential file permissions are too open: {path}')
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('type') != 'authorized_user':
                continue
            for field in ('client_id', 'client_secret', 'refresh_token'):
                if not isinstance(data.get(field), str) or not data[field].strip():
                    raise ValueError(f'Missing {field} in credential file')
            project = (
                required_project
                or os.environ.get('GEMINI_NOTEBOOK_PROJECT', '').strip()
                or str(data.get('quota_project_id') or '').strip()
            )
            if not project:
                raise RuntimeError('Missing GCP project ID (set GEMINI_NOTEBOOK_PROJECT or quota_project_id)')
            return {
                'path': path,
                'client_id': data['client_id'].strip(),
                'client_secret': data['client_secret'].strip(),
                'refresh_token': data['refresh_token'].strip(),
                'project': project,
            }
        except Exception as err:
            last_error = err
    if last_error:
        raise RuntimeError(sanitize_error_text(last_error))
    raise RuntimeError(
        'No Gemini Notebook credentials found. Run `python3 bridge.py login --client-id-file <client_secret.json>` first.'
    )


class TokenManager:
    """In-memory OAuth access token cache backed by local ADC refresh credentials."""

    def __init__(self, creds_loader=load_adc_credentials, token_url=None):
        self._creds_loader = creds_loader
        self._token_url = token_url or os.environ.get('GEMINI_NOTEBOOK_TOKEN_URL', DEFAULT_TOKEN_URL)
        self._lock = threading.Lock()
        self._access_token = None
        self._expires_at = 0.0
        self._project = None

    def get(self, force_refresh=False):
        with self._lock:
            now = time.monotonic()
            if not force_refresh and self._access_token and now < self._expires_at - 300:
                return self._access_token, self._project
            creds = self._creds_loader()
            form = urllib.parse.urlencode({
                'client_id': creds['client_id'],
                'client_secret': creds['client_secret'],
                'refresh_token': creds['refresh_token'],
                'grant_type': 'refresh_token',
            }).encode('utf-8')
            status, raw = http_request(
                self._token_url,
                method='POST',
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                data=form,
                timeout=20,
            )
            if status != 200:
                raise RuntimeError(f'OAuth token refresh failed (HTTP {status})')
            payload = json.loads(raw.decode('utf-8'))
            token = payload.get('access_token')
            if not isinstance(token, str) or not token:
                raise RuntimeError('OAuth response missing access_token')
            expires_in = int(payload.get('expires_in', 3600))
            self._access_token = token
            self._expires_at = now + max(60, expires_in)
            self._project = creds['project']
            return self._access_token, self._project


def validate_upload_path(raw_path, allow_dirs=None):
    """Validate that a local file path is safe to read and upload."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError('file_path must be a non-empty string')
    p = Path(raw_path)
    if not p.is_absolute():
        raise ValueError('file_path must be an absolute path')

    # Check every path component before resolving to catch symlink escapes and hidden secrets.
    for part in p.parts:
        if part in FORBIDDEN_PATH_PARTS:
            raise ValueError('Access to sensitive credential directories is forbidden')

    cur = Path(p.anchor)
    for idx, part in enumerate(p.parts[1:]):
        cur = cur / part
        if sys.platform == 'darwin' and idx == 0 and part in ('tmp', 'var', 'etc'):
            continue
        if cur.is_symlink():
            raise ValueError('Symbolic links are not allowed for file_path')

    if p.name.startswith('.'):
        raise ValueError('Hidden files cannot be uploaded')

    lower_name = p.name.lower()
    if any(tok in lower_name for tok in ('credentials', 'secret', 'token', 'id_rsa', 'id_ed25519')):
        raise ValueError('Credential-like filenames cannot be uploaded')

    # Protect ~/.config and ~/.dsh-science-backend top-level secrets while allowing Science workspaces.
    resolved = p.resolve()
    home = Path.home().resolve()
    config_dir = (home / '.config').resolve()
    if resolved == config_dir or config_dir in resolved.parents:
        raise ValueError('Files inside ~/.config cannot be uploaded')

    dsh_backend = (home / '.dsh-science-backend').resolve()
    allowed_sandbox_data = (dsh_backend / 'sandbox' / 'home' / '.claude-science').resolve()
    if dsh_backend in resolved.parents and allowed_sandbox_data not in resolved.parents:
        raise ValueError('Only workspace/data files inside the Science sandbox may be uploaded')

    if allow_dirs is not None:
        resolved_allowed = [Path(d).resolve() for d in allow_dirs]
        if not any(d == resolved or d in resolved.parents for d in resolved_allowed):
            raise ValueError('file_path is outside permitted directories')

    ext = resolved.suffix.lower()
    if ext not in ALLOWED_UPLOAD_MIME:
        raise ValueError(f'Unsupported file extension: {ext or "(none)"}')
    if not resolved.is_file():
        raise ValueError('file_path does not exist or is not a regular file')
    size = resolved.stat().st_size
    if size == 0:
        raise ValueError('Cannot upload an empty file')
    if size > MAX_UPLOAD_BYTES:
        raise ValueError('File exceeds the 200 MiB upload limit')
    return resolved, ALLOWED_UPLOAD_MIME[ext]


class NotebookGateway:
    """Forwards MCP JSON-RPC requests and REST uploads to Gemini Notebook API."""

    def __init__(self, token_manager=None, mcp_url=None, upload_base=None, allow_upload_dirs=None):
        self.tokens = token_manager or TokenManager()
        self.mcp_url = mcp_url or os.environ.get('GEMINI_NOTEBOOK_MCP_URL', DEFAULT_MCP_URL)
        self.upload_base = (upload_base or os.environ.get('GEMINI_NOTEBOOK_UPLOAD_URL', DEFAULT_UPLOAD_BASE)).rstrip('/')
        self.allow_upload_dirs = allow_upload_dirs
        self._cached_tools = None

    def _post_mcp(self, method, params):
        payload = json.dumps({
            'jsonrpc': '2.0',
            'id': 1,
            'method': method,
            'params': params or {},
        }, ensure_ascii=False).encode('utf-8')

        for attempt in range(2):
            token, project = self.tokens.get(force_refresh=(attempt == 1))
            status, raw = http_request(
                self.mcp_url,
                method='POST',
                headers={
                    'Authorization': f'Bearer {token}',
                    'x-goog-user-project': project,
                    'Content-Type': 'application/json',
                    'Accept': 'application/json',
                },
                data=payload,
                timeout=30,
            )
            if status == 401 and attempt == 0:
                continue
            try:
                data = json.loads(raw.decode('utf-8')) if raw else {}
            except Exception:
                data = {}
            if status >= 400 and 'error' not in data and 'result' not in data:
                raise RuntimeError(f'Upstream MCP HTTP {status}')
            if 'error' in data:
                err = data['error']
                msg = err.get('message') if isinstance(err, dict) else str(err)
                raise RuntimeError(sanitize_error_text(msg or f'Upstream MCP error (HTTP {status})'))
            if 'result' not in data:
                raise RuntimeError(f'Invalid upstream MCP response (HTTP {status})')
            return data['result']
        raise RuntimeError('Authentication failed after token refresh')

    def _upload_file(self, args):
        notebook = (args or {}).get('notebook', '')
        if not isinstance(notebook, str) or not NOTEBOOK_RE.fullmatch(notebook):
            raise ValueError('notebook must match notebooks/{notebook_id}')
        path, mime_type = validate_upload_path((args or {}).get('file_path'), allow_dirs=self.allow_upload_dirs)
        display_name = (args or {}).get('display_name') or path.name
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 500:
            raise ValueError('Invalid display_name')
        body = path.read_bytes()
        url = f'{self.upload_base}/{notebook}/sources:upload'

        for attempt in range(2):
            token, project = self.tokens.get(force_refresh=(attempt == 1))
            headers = {
                'Authorization': f'Bearer {token}',
                'x-goog-user-project': project,
                'Content-Type': mime_type,
                'X-Goog-Upload-File-Name': display_name.strip(),
            }
            status, raw = http_request(url, method='POST', headers=headers, data=body, timeout=60)
            if status == 401 and attempt == 0:
                continue
            if status >= 400:
                msg = raw.decode('utf-8', errors='replace') if raw else f'HTTP {status}'
                raise RuntimeError(f'Upload failed (HTTP {status}): {sanitize_error_text(msg)}')
            result = json.loads(raw.decode('utf-8'))
            return {
                'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False, indent=2)}],
                'structuredContent': result,
            }
        raise RuntimeError('Upload authentication failed after token refresh')

    def handle_rpc(self, msg):
        method = msg.get('method')
        params = msg.get('params') or {}
        if method == 'initialize':
            return {
                'protocolVersion': params.get('protocolVersion', '2024-11-05'),
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': 'gemini-notebook-bridge', 'version': '1.0.0'},
            }
        if method == 'ping':
            return {}
        if method == 'tools/list':
            if self._cached_tools is None:
                upstream = self._post_mcp('tools/list', {})
                tools = list(upstream.get('tools') or [])
                if not any(t.get('name') == UPLOAD_TOOL_DEF['name'] for t in tools):
                    tools.append(UPLOAD_TOOL_DEF)
                self._cached_tools = tools
            return {'tools': self._cached_tools}
        if method == 'tools/call':
            name = params.get('name')
            args = params.get('arguments') or {}
            if name == UPLOAD_TOOL_DEF['name']:
                try:
                    return self._upload_file(args)
                except Exception as err:
                    return {'content': [{'type': 'text', 'text': sanitize_error_text(err)}], 'isError': True}
            return self._post_mcp('tools/call', {'name': name, 'arguments': args})
        raise ValueError(f'Unknown method: {method}')


def ensure_private_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    st = path.stat()
    if path.is_symlink() or not path.is_dir() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise SystemExit(f'Exchange directory must be private (0700) and owned by current user: {path}')
    return path


def verify_private_dir(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise SystemExit(f'Exchange directory missing or invalid: {path}')
    st = path.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise SystemExit(f'Exchange directory must be private (0700) and owned by current user: {path}')
    return path


def write_json_atomic(path, value, mode=0o600):
    path = Path(path)
    tmp = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n')
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def process_one_request(box, req_path, gateway):
    if not re.fullmatch(r'[0-9a-f]{32}\.request', req_path.name):
        return
    resp_path = req_path.with_suffix('.response')
    try:
        fd = os.open(req_path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as f:
            st = os.fstat(f.fileno())
            if st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_size > 1_048_576:
                raise ValueError('Invalid request file metadata')
            message = json.loads(f.read().decode('utf-8'))
        result = {'result': gateway.handle_rpc(message)}
    except Exception as err:
        result = {'error': sanitize_error_text(err)}
    try:
        write_json_atomic(resp_path, result)
    finally:
        try:
            req_path.unlink()
        except FileNotFoundError:
            pass


def run_host(box, gateway=None):
    box = ensure_private_dir(box)
    gateway = gateway or NotebookGateway()
    kq = None
    dir_fd = None
    if hasattr(select, 'kqueue'):
        try:
            dir_fd = os.open(box, os.O_RDONLY)
            kq = select.kqueue()
            ev = select.kevent(
                dir_fd,
                filter=select.KQ_FILTER_VNODE,
                flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                fflags=select.KQ_NOTE_WRITE,
            )
            kq.control([ev], 0, 0)
        except Exception:
            if kq is not None:
                kq.close()
            if dir_fd is not None:
                os.close(dir_fd)
            kq = None
            dir_fd = None

    try:
        while True:
            for req_path in sorted(box.glob('*.request')):
                process_one_request(box, req_path, gateway)
            if kq is not None:
                # Event-driven wait on macOS (0% idle CPU) with a 2s safety wake-up.
                kq.control(None, 1, 2.0)
            else:
                time.sleep(0.2)
    finally:
        if kq is not None:
            kq.close()
        if dir_fd is not None:
            os.close(dir_fd)


def exchange_call(box, message, timeout=65):
    req_id = uuid.uuid4().hex
    submit_path = box / f'{req_id}.submit'
    req_path = box / f'{req_id}.request'
    resp_path = box / f'{req_id}.response'
    try:
        write_json_atomic(submit_path, message)
        os.replace(submit_path, req_path)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                fd = os.open(resp_path, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except FileNotFoundError:
                time.sleep(0.05)
        return {'error': 'Gemini Notebook bridge timed out (is the host daemon running?)'}
    finally:
        for p in (submit_path, req_path, resp_path):
            try:
                p.unlink()
            except FileNotFoundError:
                pass


def mcp_handle(box, message):
    method = message.get('method')
    params = message.get('params') or {}
    if method == 'initialize':
        return {
            'protocolVersion': params.get('protocolVersion', '2024-11-05'),
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': {'name': 'gemini-notebook', 'version': '1.0.0'},
        }
    if method == 'ping':
        return {}
    if method in ('tools/list', 'tools/call'):
        reply = exchange_call(box, {'method': method, 'params': params})
        if 'error' in reply:
            if method == 'tools/call':
                return {'content': [{'type': 'text', 'text': reply['error']}], 'isError': True}
            raise RuntimeError(reply['error'])
        return reply['result']
    raise ValueError(f'Unknown method: {method}')


def run_mcp_stdio(box):
    box = verify_private_dir(box)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if 'id' not in message:
            continue
        try:
            result = mcp_handle(box, message)
            out = {'jsonrpc': '2.0', 'id': message['id'], 'result': result}
        except Exception as err:
            out = {
                'jsonrpc': '2.0',
                'id': message['id'],
                'error': {'code': -32603, 'message': sanitize_error_text(err)},
            }
        print(json.dumps(out, ensure_ascii=False), flush=True)


def run_oauth_login(client_id_file, project=None, adc_out=DEFAULT_ADC_PATH):
    """Browser-based OAuth2 PKCE flow that stores ADC credentials without requiring gcloud."""
    client_path = Path(client_id_file).expanduser()
    raw = json.loads(client_path.read_text(encoding='utf-8'))
    installed = raw.get('installed') or raw.get('web')
    if not isinstance(installed, dict):
        raise SystemExit('Invalid OAuth client JSON: expected "installed" desktop client object')
    client_id = installed.get('client_id', '').strip()
    client_secret = installed.get('client_secret', '').strip()
    project_id = (project or installed.get('project_id') or '').strip()
    if not client_id or not client_secret:
        raise SystemExit('Invalid OAuth client JSON: missing client_id or client_secret')
    if not project_id:
        raise SystemExit('Missing GCP project ID (pass --project YOUR_PROJECT_ID)')

    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b'=').decode('ascii')
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    state = secrets.token_urlsafe(24)
    result = {}
    done = threading.Event()

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if qs.get('state', [None])[0] != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'Invalid OAuth state.')
                return
            result['code'] = qs.get('code', [None])[0]
            result['error'] = qs.get('error', [None])[0]
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(
                '<html><body><h3>授权完成，可关闭此页面并返回终端。</h3></body></html>'.encode('utf-8')
            )
            done.set()

        def log_message(self, format, *args):
            return

    server = http.server.HTTPServer(('127.0.0.1', 0), CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f'http://127.0.0.1:{port}/'
    auth_url = DEFAULT_AUTH_URL + '?' + urllib.parse.urlencode({
        'response_type': 'code',
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'scope': ' '.join(DEFAULT_SCOPES),
        'state': state,
        'access_type': 'offline',
        'prompt': 'consent',
        'code_challenge': challenge,
        'code_challenge_method': 'S256',
    })

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        print(f'请在浏览器中用个人 Google 账号完成授权：\n{auth_url}\n', flush=True)
        webbrowser.open(auth_url)
        if not done.wait(timeout=180):
            raise SystemExit('OAuth login timed out after 180s')
    finally:
        server.shutdown()
        server.server_close()

    if result.get('error') or not result.get('code'):
        raise SystemExit(f'OAuth authorization failed: {result.get("error") or "missing code"}')

    token_url = os.environ.get('GEMINI_NOTEBOOK_TOKEN_URL', DEFAULT_TOKEN_URL)
    form = urllib.parse.urlencode({
        'code': result['code'],
        'client_id': client_id,
        'client_secret': client_secret,
        'redirect_uri': redirect_uri,
        'code_verifier': verifier,
        'grant_type': 'authorization_code',
    }).encode('utf-8')
    status, body = http_request(
        token_url,
        method='POST',
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        data=form,
        timeout=20,
    )
    if status != 200:
        raise SystemExit(f'OAuth code exchange failed (HTTP {status})')
    token_data = json.loads(body.decode('utf-8'))
    refresh_token = token_data.get('refresh_token')
    if not refresh_token:
        raise SystemExit('Google OAuth did not return a refresh_token; please retry with prompt=consent')

    out_path = Path(adc_out).expanduser()
    ensure_private_dir(out_path.parent)
    write_json_atomic(
        out_path,
        {
            'type': 'authorized_user',
            'client_id': client_id,
            'client_secret': client_secret,
            'refresh_token': refresh_token,
            'quota_project_id': project_id,
        },
        mode=0o600,
    )
    os.chmod(out_path, 0o600)
    print(f'OAuth 凭证已保存（0600）：{out_path}')
    return out_path


def detect_org_id(data_dir, explicit_org=None):
    if explicit_org:
        if not UUID_RE.fullmatch(explicit_org):
            raise SystemExit(f'Invalid org UUID: {explicit_org}')
        return explicit_org
    active_file = data_dir / 'active-org.json'
    if active_file.is_file():
        try:
            org = json.loads(active_file.read_text(encoding='utf-8')).get('org_uuid', '')
            if UUID_RE.fullmatch(str(org)):
                return org
        except Exception:
            pass
    orgs_dir = data_dir / 'orgs'
    if orgs_dir.is_dir():
        candidates = [p.name for p in orgs_dir.iterdir() if p.is_dir() and UUID_RE.fullmatch(p.name)]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise SystemExit(f'Multiple org directories found ({", ".join(candidates)}); pass --org <uuid>')
    raise SystemExit(
        f'未在 {data_dir} 找到活跃 org 目录；请先在 DSH 中打开并启动一次 Claude Science 完成初始化。'
    )


def update_local_mcp_json(mcp_file, server_entry, remove=False):
    mcp_file = Path(mcp_file)
    mcp_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if mcp_file.exists():
        backup = mcp_file.with_name(f'{mcp_file.stem}.before-gemini-notebook.json')
        shutil.copy2(mcp_file, backup)
        os.chmod(backup, 0o600)
        data = json.loads(mcp_file.read_text(encoding='utf-8'))
    else:
        data = {'servers': []}

    servers = data.get('servers')
    if not isinstance(servers, list):
        raise SystemExit(f'Invalid local-mcp.json format (expected "servers" list): {mcp_file}')

    filtered = [s for s in servers if not (isinstance(s, dict) and s.get('name') == 'gemini-notebook')]
    if not remove:
        filtered.append(server_entry)
    data['servers'] = filtered
    write_json_atomic(mcp_file, data, mode=0o600)
    os.chmod(mcp_file, 0o600)


def write_launchd_plist(plist_path, script_path, exchange_dir, project_id, adc_path, log_path):
    import plistlib

    plist_path = Path(plist_path)
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    env = {
        'SCIENCE_GEMINI_NOTEBOOK_EXCHANGE': str(exchange_dir),
        'GEMINI_NOTEBOOK_PROJECT': project_id,
        'GEMINI_NOTEBOOK_ADC': str(adc_path),
    }
    payload = {
        'Label': LAUNCH_AGENT_LABEL,
        'ProgramArguments': ['/usr/bin/python3', str(script_path), 'host'],
        'EnvironmentVariables': env,
        'RunAtLoad': True,
        'KeepAlive': True,
        'StandardOutPath': str(log_path),
        'StandardErrorPath': str(log_path),
    }
    tmp = plist_path.with_suffix('.plist.tmp')
    with open(tmp, 'wb') as f:
        plistlib.dump(payload, f)
    os.replace(tmp, plist_path)
    os.chmod(plist_path, 0o600)


def reload_launchd(plist_path):
    domain = f'gui/{os.getuid()}'
    subprocess.run(['launchctl', 'bootout', f'{domain}/{LAUNCH_AGENT_LABEL}'], capture_output=True, check=False)
    last_err = ''
    for attempt in range(10):
        proc = subprocess.run(['launchctl', 'bootstrap', domain, str(plist_path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return
        last_err = proc.stderr.strip() or proc.stdout.strip()
        time.sleep(0.15)
    raise SystemExit(f'launchctl bootstrap failed: {last_err}')


def run_setup(args):
    try:
        creds = load_adc_credentials(required_project=args.project)
    except RuntimeError as err:
        if args.client_id_file:
            adc_path = run_oauth_login(args.client_id_file, project=args.project, adc_out=args.adc_out)
            os.environ['GEMINI_NOTEBOOK_ADC'] = str(adc_path)
            creds = load_adc_credentials(required_project=args.project)
        else:
            raise SystemExit(
                f'{err}\n\n请先按以下两步准备：\n'
                '1. 在 Google Cloud Console 创建桌面端 OAuth 客户端并下载 JSON。\n'
                '2. 运行：python3 lib/gemini-notebook/bridge.py setup --client-id-file <client_secret.json> --project <PROJECT_ID>'
            )

    data_dir = Path(args.data_dir).expanduser()
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.exchange_dir:
        exchange_dir = Path(args.exchange_dir).expanduser()
    elif args.org:
        org_id = detect_org_id(data_dir, explicit_org=args.org)
        exchange_dir = data_dir / 'orgs' / org_id / 'workspaces' / '_mcp-gemini-notebook' / 'notebook-exchange'
    else:
        exchange_dir = data_dir / 'mcp' / 'gemini-notebook-exchange'
    ensure_private_dir(exchange_dir.parent)
    ensure_private_dir(exchange_dir)

    install_dir = Path(args.install_dir).expanduser()
    ensure_private_dir(install_dir)
    installed_script = install_dir / 'bridge.py'
    src_script = Path(__file__).resolve()
    if src_script != installed_script.resolve():
        tmp_script = installed_script.with_name(f'.bridge.{uuid.uuid4().hex}.tmp')
        shutil.copy2(src_script, tmp_script)
        os.chmod(tmp_script, 0o755)
        os.replace(tmp_script, installed_script)

    mcp_file = data_dir / 'mcp' / 'local-mcp.json'
    update_local_mcp_json(
        mcp_file,
        {
            'name': 'gemini-notebook',
            'command': '/usr/bin/python3',
            'args': [str(installed_script), 'mcp'],
            'env': {'SCIENCE_GEMINI_NOTEBOOK_EXCHANGE': str(exchange_dir)},
            'description': 'Manage Gemini Notebooks (NotebookLM) and add web URLs, text, or local PDF/Markdown files as sources.',
        },
        remove=False,
    )

    if not args.no_launchd:
        log_path = install_dir / 'host.log'
        write_launchd_plist(
            args.plist_path,
            installed_script,
            exchange_dir,
            creds['project'],
            creds['path'],
            log_path,
        )
        reload_launchd(args.plist_path)

    print(f'已写入 MCP 配置：{mcp_file}')
    print(f'已创建交换目录：{exchange_dir}')
    print(f'已部署桥接脚本：{installed_script}')
    if not args.no_launchd:
        print(f'已启动 LaunchAgent：{LAUNCH_AGENT_LABEL}')
    print('如果 Claude Science 正在运行，请在 DSH 中点「停止 Science → 启动 Science」以加载新工具。')


def run_uninstall(args):
    data_dir = Path(args.data_dir).expanduser()
    mcp_file = data_dir / 'mcp' / 'local-mcp.json'
    if mcp_file.exists():
        update_local_mcp_json(mcp_file, None, remove=True)
        print(f'已从 {mcp_file} 移除 gemini-notebook')

    if not args.no_launchd:
        domain = f'gui/{os.getuid()}'
        subprocess.run(['launchctl', 'bootout', f'{domain}/{LAUNCH_AGENT_LABEL}'], capture_output=True, check=False)
        plist = Path(args.plist_path).expanduser()
        if plist.exists():
            plist.unlink()
            print(f'已删除 LaunchAgent 配置：{plist}')

    install_dir = Path(args.install_dir).expanduser()
    installed_script = install_dir / 'bridge.py'
    if installed_script.exists():
        installed_script.unlink()


def build_parser():
    parser = argparse.ArgumentParser(description='Gemini Notebook MCP bridge for DSH Claude Science')
    sub = parser.add_subparsers(dest='cmd', required=True)

    sub.add_parser('host', help='Run host-side exchange daemon')
    sub.add_parser('mcp', help='Run sandbox-side stdio MCP server')

    p_login = sub.add_parser('login', help='Authenticate personal Google account via OAuth2 PKCE')
    p_login.add_argument('--client-id-file', required=True, help='Path to Google Desktop OAuth client JSON')
    p_login.add_argument('--project', help='GCP Project ID with notebook.googleapis.com enabled')
    p_login.add_argument('--adc-out', default=str(DEFAULT_ADC_PATH), help='Output ADC JSON path')

    p_setup = sub.add_parser('setup', help='Configure DSH Claude Science MCP and LaunchAgent')
    p_setup.add_argument('--client-id-file', help='Optional Desktop OAuth client JSON if not logged in yet')
    p_setup.add_argument('--project', help='GCP Project ID (defaults to ADC quota_project_id or client JSON)')
    p_setup.add_argument('--adc-out', default=str(DEFAULT_ADC_PATH), help='Output ADC JSON path when logging in')
    p_setup.add_argument('--data-dir', default=str(DEFAULT_SANDBOX_DATA_DIR), help='DSH Science data directory')
    p_setup.add_argument('--org', help='Explicit Science org UUID')
    p_setup.add_argument('--exchange-dir', help='Override private exchange directory')
    p_setup.add_argument('--install-dir', default=str(DEFAULT_INSTALL_DIR), help='Installed bridge directory')
    p_setup.add_argument('--plist-path', default=str(DEFAULT_PLIST_PATH), help='LaunchAgent plist path')
    p_setup.add_argument('--no-launchd', action='store_true', help='Skip launchctl registration (for tests)')

    p_un = sub.add_parser('uninstall', help='Remove DSH Claude Science Gemini Notebook MCP')
    p_un.add_argument('--data-dir', default=str(DEFAULT_SANDBOX_DATA_DIR), help='DSH Science data directory')
    p_un.add_argument('--install-dir', default=str(DEFAULT_INSTALL_DIR), help='Installed bridge directory')
    p_un.add_argument('--plist-path', default=str(DEFAULT_PLIST_PATH), help='LaunchAgent plist path')
    p_un.add_argument('--no-launchd', action='store_true', help='Skip launchctl bootout')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == 'host':
        box = os.environ.get('SCIENCE_GEMINI_NOTEBOOK_EXCHANGE', '').strip()
        if not box:
            raise SystemExit('SCIENCE_GEMINI_NOTEBOOK_EXCHANGE is required')
        run_host(box)
    elif args.cmd == 'mcp':
        box = os.environ.get('SCIENCE_GEMINI_NOTEBOOK_EXCHANGE', '').strip()
        if not box:
            raise SystemExit('SCIENCE_GEMINI_NOTEBOOK_EXCHANGE is required')
        run_mcp_stdio(box)
    elif args.cmd == 'login':
        run_oauth_login(args.client_id_file, project=args.project, adc_out=args.adc_out)
    elif args.cmd == 'setup':
        run_setup(args)
    elif args.cmd == 'uninstall':
        run_uninstall(args)


if __name__ == '__main__':
    main()
