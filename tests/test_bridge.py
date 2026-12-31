"""Self-check for the bridge-reference implementation (offline mocks + live regression)."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'package','bin')
DEPS = os.environ.get('BRIDGE_TEST_DEPS','')
if os.path.isdir(DEPS) and DEPS not in sys.path:
    sys.path.insert(0, DEPS)
ENV = dict(os.environ, PYTHONPATH=DEPS)
PASSED = []
FAILED = []


def check(name, ok, detail=''):
    (PASSED if ok else FAILED).append(name)
    print(('PASS' if ok else 'FAIL'), name, detail)
    return ok


def run_py(script, *args, env=None, timeout=60):
    e = dict(ENV if env is None else env)
    return subprocess.run([sys.executable, '-B', os.path.join(HERE, script), *args],
                          env=e, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=timeout)


# ---- 1. offline mock CDP for approve.py policy checks ----
import websockets

clicks = []
WS_PORT = 0


async def ws_handler(ws):
    async for msg in ws:
        req = json.loads(msg)
        expr = req.get('params', {}).get('expression', '')
        if 'b.click()' in expr:
            clicks.append(1)
            value = 'clicked'
        elif 'found:true' in expr:
            value = {'found': True, 'text': 'approval for thread 12345678-abcd-4xyz-8abc-000000000001'}
        else:
            value = 'none'
        await ws.send(json.dumps({'id': req.get('id', 1),
                                  'result': {'result': {'value': value}}}))


class CDPHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps([{'type': 'page',
                            'webSocketDebuggerUrl': f'ws://127.0.0.1:{WS_PORT}/cdp'}]).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def serve_cdp(ready):
    global WS_PORT
    asyncio.run(_serve_cdp(ready))


async def _serve_cdp(ready):
    global WS_PORT
    async with websockets.serve(ws_handler, '127.0.0.1', 0) as server:
        WS_PORT = server.sockets[0].getsockname()[1]
        http = HTTPServer(('127.0.0.1', 0), CDPHandler)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        ready.append((WS_PORT, http.server_address[1]))
        await asyncio.Future()


ready = []
threading.Thread(target=serve_cdp, args=(ready,), daemon=True).start()
for _ in range(50):
    if ready:
        break
    time.sleep(0.1)
ws_port, http_port = ready[0]
cdp_env = dict(ENV, APPROVE_CDP_URL=f'http://127.0.0.1:{http_port}/json/list')

cases = [
    ('default manual', {}, 'manual:', 0),
    ('dry-run', {'APPROVE_DRY_RUN': '1'}, 'dry-run', 0),
    ('dry-run overrides auto', {'APPROVE_AUTO': '1', 'APPROVE_DRY_RUN': '1'}, 'dry-run', 0),
    ('thread mismatch', {'APPROVE_AUTO': '1', 'APPROVE_THREAD_ID': '99999999-aaaa-bbbb-cccc-000000000000'}, 'skipped:', 0),
    ('auto with thread match', {'APPROVE_AUTO': '1', 'APPROVE_THREAD_ID': '12345678-abcd-4xyz-8abc-000000000001'}, 'clicked', 1),
]
for name, extra, expect, expect_clicks in cases:
    clicks.clear()
    r = run_py('approve.py', '--once', env=dict(cdp_env, **extra))
    check('approve ' + name,
          r.returncode == 0 and expect in r.stdout and len(clicks) == expect_clicks,
          f'out={r.stdout.strip()!r} clicks={len(clicks)}')

# dependency error must be explicit when websockets is unavailable
r = run_py('approve.py', '--once', env={k: v for k, v in ENV.items() if k != 'PYTHONPATH'})
check('approve missing dep message', r.returncode == 1 and 'missing dependency: websockets' in r.stderr)

# ---- 2. offline dispatch.py state/read/list/doctor checks ----
tmp = tempfile.mkdtemp(prefix='ref-verify-')
sess_dir = os.path.join(tmp, 'sessions', '2026', '12', '31')
os.makedirs(sess_dir)
TID = 'aaaaaaaa-1111-2222-3333-444444444444'
log = os.path.join(sess_dir, f'rollout-2026-12-31T00-00-00-{TID}.jsonl')
long_txt = '长文本不截断-' * 300
def ev(kind, turn, **kw):
    return json.dumps({'type': 'event_msg',
                       'payload': dict({'type': kind, 'turn_id': turn}, **kw)}, ensure_ascii=False)
def msg(role, text):
    return json.dumps({'type': 'response_item',
                       'payload': {'type': 'message', 'role': role,
                                   'content': [{'type': 'output_text', 'text': text}]}}, ensure_ascii=False)

open(log, 'w', encoding='utf-8').write('\n'.join([
    ev('task_started', 'turn-1'),
    msg('user', 'AGENTS.md instructions\n<environment_context>noise</environment_context>'),
    msg('assistant', long_txt),
    ev('task_complete', 'turn-1', last_agent_message='done1'),
    ev('task_started', 'turn-2'),
]) + '\n')
idx = os.path.join(tmp, 'session_index.jsonl')
open(idx, 'w', encoding='utf-8').write('{bad line\n' + json.dumps({'id': TID, 'thread_name': 'ref-case'}) + '\n')
denv = dict(ENV, CODEX_HOME=tmp)

r = run_py('dispatch.py', 'status', TID, env=denv)
check('dispatch status (continued turn)', r.stdout.strip() == 'running', r.stdout.strip())
r = run_py('dispatch.py', 'read', TID, '1', env=denv)
check('dispatch read (full text, no inject)',
      long_txt in r.stdout and 'AGENTS.md instructions' not in r.stdout,
      f'len={len(r.stdout)}')
r = run_py('dispatch.py', 'list', env=denv)
check('dispatch list (bad line tolerance)',
      r.returncode == 0 and TID in r.stdout and 'skipped 1 invalid line' in r.stderr)
r = run_py('dispatch.py', 'status', '00000000-0000-0000-0000-000000000000', env=denv)
check('dispatch status (missing thread)',
      r.returncode == 1 and 'thread not found' in r.stderr)
r = run_py('dispatch.py', 'doctor', env=denv)
check('dispatch doctor (deps + policy)',
      'websockets 17.4' in r.stdout and 'approve_policy manual' in r.stdout,
      r.stdout.strip().replace('\n', ' | '))

# ---- 3. wb_mcp config discovery speed & fallback ----
import importlib.util
spec = importlib.util.spec_from_file_location('wb_ref', os.path.join(HERE, 'wb_mcp.py'))
clean_env = dict(os.environ)
clean_env.pop('WB_MCP_CONFIG', None)
os.environ.clear(); os.environ.update(clean_env)
t0 = time.time()
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
elapsed = time.time() - t0
check('wb_mcp auto config found on D drive',
      os.path.basename(mod.CONFIG) == 'host-http-mcp.json' and elapsed < 5,
      f'{mod.CONFIG} in {elapsed:.2f}s')

# ---- 4. live regression against installed Codex desktop bridge ----
live = os.path.join(os.path.expanduser('~'), '.agent-desktop-bridge')
r = subprocess.run([sys.executable, '-B', os.path.join(live, 'dispatch.py'), 'doctor'],
                   capture_output=True, text=True, encoding='utf-8', errors='replace')
check('upstream doctor intact', r.returncode == 0 and 'cdp 9335 ok' in r.stdout)

print(f'\nSUMMARY: {len(PASSED)} passed, {len(FAILED)} failed')
if FAILED:
    print('FAILED:', FAILED)
    raise SystemExit(1)
