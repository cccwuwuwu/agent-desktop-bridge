"""Regression tests for agent-desktop-bridge.

Run:  python -m unittest discover -s tests -v
Optional CDP mock suite requires `websockets` (or BRIDGE_TEST_DEPS pointing to a
directory containing it); it is skipped cleanly when websockets is unavailable.
No Codex / WorkBuddy desktop app or installed copy is required.
"""
import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# Locate package/bin whether this file lives at <repo>/tests/ or <ref>/tests/.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BIN_CANDIDATES = [
    os.environ.get('BRIDGE_BIN', ''),
    os.path.join(_ROOT, 'package', 'bin'),
    _ROOT,
]
BIN = next((c for c in _BIN_CANDIDATES
            if c and os.path.isfile(os.path.join(c, 'dispatch.py'))), '')
if not BIN:
    raise RuntimeError('cannot locate package/bin (set BRIDGE_BIN)')

DEPS = os.environ.get('BRIDGE_TEST_DEPS', '')
if DEPS and os.path.isdir(DEPS) and DEPS not in sys.path:
    sys.path.insert(0, DEPS)
ENV = dict(os.environ, PYTHONPATH=DEPS)

try:
    import websockets
    HAS_WEBSOCKETS = True
except ImportError:
    websockets = None
    HAS_WEBSOCKETS = False


def run_py(script, *args, env=None, timeout=60):
    e = dict(ENV if env is None else env)
    return subprocess.run([sys.executable, '-B', os.path.join(BIN, script), *args],
                          env=e, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=timeout)


def make_session(tmp, tid, events, messages, bad_index_line=False):
    sess_dir = os.path.join(tmp, 'sessions', '2026', '12', '31')
    os.makedirs(sess_dir, exist_ok=True)
    path = os.path.join(sess_dir, f'rollout-2026-12-31T00-00-00-{tid}.jsonl')
    lines = []
    for kind, turn, kw in events:
        lines.append(json.dumps({'type': 'event_msg',
                                 'payload': dict({'type': kind, 'turn_id': turn}, **kw)},
                                ensure_ascii=False))
    for role, text in messages:
        lines.append(json.dumps({'type': 'response_item',
                                 'payload': {'type': 'message', 'role': role,
                                             'content': [{'type': 'output_text', 'text': text}]}},
                                ensure_ascii=False))
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    if bad_index_line:
        with open(os.path.join(tmp, 'session_index.jsonl'), 'w', encoding='utf-8') as f:
            f.write('{bad line\n' + json.dumps({'id': tid, 'thread_name': 'ref-case'}) + '\n')
    return dict(ENV, CODEX_HOME=tmp)


class TestDispatchOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='bridge-test-')
        cls.tid = 'aaaaaaaa-1111-2222-3333-444444444444'
        cls.long_txt = '长文本不截断-' * 300
        cls.env = make_session(
            cls.tmp, cls.tid,
            [('task_started', 'turn-1', {}),
             ('task_complete', 'turn-1', {'last_agent_message': 'done1'}),
             ('task_started', 'turn-2', {})],
            [('user', 'AGENTS.md instructions\n<environment_context>noise</environment_context>'),
             ('assistant', cls.long_txt)],
            bad_index_line=True)

    def test_status_continued_turn(self):
        r = run_py('dispatch.py', 'status', self.tid, env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), 'running')

    def test_read_full_text_no_inject(self):
        r = run_py('dispatch.py', 'read', self.tid, '1', env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertIn(self.long_txt, r.stdout)
        self.assertNotIn('AGENTS.md instructions', r.stdout)

    def test_list_bad_line_tolerance(self):
        r = run_py('dispatch.py', 'list', env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertIn(self.tid, r.stdout)
        self.assertIn('skipped 1 invalid line', r.stderr)

    def test_status_missing_thread(self):
        r = run_py('dispatch.py', 'status', '00000000-0000-0000-0000-000000000000', env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn('thread not found', r.stderr)

    def test_doctor_deps_and_policy(self):
        r = run_py('dispatch.py', 'doctor', env=self.env)
        self.assertEqual(r.returncode, 0)
        self.assertIn('approve_policy manual', r.stdout)
        self.assertIn('codex_home', r.stdout)
        if HAS_WEBSOCKETS:
            self.assertIn('websockets ', r.stdout)
            self.assertNotIn('websockets MISSING', r.stdout)
        else:
            self.assertIn('websockets MISSING', r.stdout)


class TestWbMcpConfig(unittest.TestCase):
    def _load(self):
        if 'wb_ref' in sys.modules:
            del sys.modules['wb_ref']
        spec = importlib.util.spec_from_file_location('wb_ref', os.path.join(BIN, 'wb_mcp.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_explicit_config_priority(self):
        tmp = tempfile.mkdtemp(prefix='bridge-wb-')
        cfg = os.path.join(tmp, 'host-http-mcp.json')
        with open(cfg, 'w', encoding='utf-8') as f:
            json.dump({'mcpServers': {'local_threads_management':
                                      {'url': 'http://127.0.0.1:1/mcp'}}}, f)
        with mock.patch.dict(os.environ, {'WB_MCP_CONFIG': cfg}):
            mod = self._load()
        self.assertEqual(mod.CONFIG, cfg)
        self.assertEqual(mod.URL, 'http://127.0.0.1:1/mcp')

    @unittest.skipUnless(os.path.isfile(r'D:\Agent\workbuddy\wb-env\host-http-mcp.json'),
                         'local WB config not present')
    def test_auto_config_search_fast(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('WB_MCP_CONFIG', None)
            t0 = time.time()
            mod = self._load()
        self.assertEqual(os.path.basename(mod.CONFIG), 'host-http-mcp.json')
        self.assertLess(time.time() - t0, 5)


@unittest.skipUnless(HAS_WEBSOCKETS, 'websockets not installed')
class TestApprovalPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clicks = []
        cls.ws_port = 0
        cls.http_port = 0
        cls._ready = threading.Event()
        cls._loop = None
        cls._server = None
        cls._http = None

        holder = cls

        async def ws_handler(ws):
            async for msg in ws:
                req = json.loads(msg)
                expr = req.get('params', {}).get('expression', '')
                if 'b.click()' in expr:
                    holder.clicks.append(1)
                    value = 'clicked'
                elif 'found:true' in expr:
                    value = {'found': True,
                             'text': 'approval for thread 12345678-abcd-4xyz-8abc-000000000001'}
                else:
                    value = 'none'
                await ws.send(json.dumps({'id': req.get('id', 1),
                                          'result': {'result': {'value': value}}}))

        class CDPHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps([{'type': 'page',
                                    'webSocketDebuggerUrl':
                                        f'ws://127.0.0.1:{holder.ws_port}/cdp'}]).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        async def start():
            cls._loop = asyncio.get_running_loop()
            cls._stop = asyncio.Event()
            cls._server = await websockets.serve(ws_handler, '127.0.0.1', 0)
            cls.ws_port = cls._server.sockets[0].getsockname()[1]
            cls._http = HTTPServer(('127.0.0.1', 0), CDPHandler)
            threading.Thread(target=cls._http.serve_forever, daemon=True).start()
            cls.http_port = cls._http.server_address[1]
            cls._ready.set()
            await cls._stop.wait()

        cls._thread = threading.Thread(target=lambda: asyncio.run(start()), daemon=True)
        cls._thread.start()
        assert cls._ready.wait(5), 'mock CDP server failed to start'

    @classmethod
    def tearDownClass(cls):
        if cls._http:
            cls._http.shutdown()
            cls._http.server_close()
        if cls._loop:
            cls._loop.call_soon_threadsafe(cls._stop.set)
        cls._thread.join(timeout=5)

    def _approve(self, extra=None):
        env = dict(ENV, APPROVE_CDP_URL=f'http://127.0.0.1:{self.http_port}/json/list')
        if extra:
            env.update(extra)
        self.clicks.clear()
        r = run_py('approve.py', '--once', env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_default_manual(self):
        self.assertIn('manual:', self._approve())
        self.assertEqual(len(self.clicks), 0)

    def test_dry_run(self):
        self.assertEqual(self._approve({'APPROVE_DRY_RUN': '1'}), 'dry-run')
        self.assertEqual(len(self.clicks), 0)

    def test_dry_run_overrides_auto(self):
        self.assertEqual(self._approve({'APPROVE_AUTO': '1', 'APPROVE_DRY_RUN': '1'}), 'dry-run')
        self.assertEqual(len(self.clicks), 0)

    def test_thread_mismatch(self):
        out = self._approve({'APPROVE_AUTO': '1',
                             'APPROVE_THREAD_ID': '99999999-aaaa-bbbb-cccc-000000000000'})
        self.assertIn('skipped:', out)
        self.assertEqual(len(self.clicks), 0)

    def test_auto_with_thread_match(self):
        out = self._approve({'APPROVE_AUTO': '1',
                             'APPROVE_THREAD_ID': '12345678-abcd-4xyz-8abc-000000000001'})
        self.assertEqual(out, 'clicked')
        self.assertEqual(len(self.clicks), 1)

    def test_missing_dependency_message(self):
        env = {k: v for k, v in ENV.items() if k != 'PYTHONPATH'}
        r = run_py('approve.py', '--once', env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn('missing dependency: websockets', r.stderr)


if __name__ == '__main__':
    unittest.main()
