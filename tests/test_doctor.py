"""Offline tests for enhanced `dispatch.py doctor` diagnostics."""
import contextlib
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANDIDATES = [
    os.path.join(_ROOT, 'package', 'bin', 'dispatch.py'),
    os.path.join(_ROOT, 'dispatch.py'),
]
_SOURCE = next((p for p in _CANDIDATES if os.path.isfile(p)), '')
if not _SOURCE:
    raise RuntimeError('cannot locate dispatch.py')

spec = importlib.util.spec_from_file_location('dispatch_doctor', _SOURCE)
dispatch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatch)


class FakeHTTPResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestDoctorHelpers(unittest.TestCase):
    def test_pipe_detection(self):
        with mock.patch.object(dispatch.os, 'listdir',
                               return_value=['codex-app-tools-abc', 'other-pipe']):
            self.assertEqual(dispatch._app_tools_pipes(), ['codex-app-tools-abc'])
        with mock.patch.object(dispatch.os, 'listdir', side_effect=OSError('no pipe dir')):
            self.assertEqual(dispatch._app_tools_pipes(), [])

    def test_cdp_probe_unavailable(self):
        ok, detail = dispatch._cdp_probe(
            'http://127.0.0.1:1/json/list', check_buttons=False)
        self.assertFalse(ok)
        self.assertIn('unavailable', detail)

    def test_cdp_probe_pages_without_buttons(self):
        targets = [{'type': 'page', 'webSocketDebuggerUrl': 'ws://127.0.0.1:9/cdp'},
                   {'type': 'worker'}]
        with mock.patch.object(dispatch.urllib.request, 'urlopen',
                               return_value=FakeHTTPResponse(targets)):
            ok, detail = dispatch._cdp_probe(check_buttons=False)
        self.assertTrue(ok)
        self.assertEqual(detail, 'ok (1 page)')

    def test_cdp_probe_buttons_readonly(self):
        targets = [{'type': 'page', 'webSocketDebuggerUrl': 'ws://127.0.0.1:9/cdp'}]
        observed = []

        class FakeWS:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def send(self, msg):
                observed.append(json.loads(msg))

            async def recv(self):
                return json.dumps({'id': 1, 'result': {'result': {'value': 2}}})

        fake_mod = mock.Mock()
        fake_mod.connect = lambda *a, **kw: FakeWS()
        with mock.patch.dict(sys.modules, {'websockets': fake_mod}), \
             mock.patch.object(dispatch.urllib.request, 'urlopen',
                               return_value=FakeHTTPResponse(targets)):
            ok, detail = dispatch._cdp_probe(check_buttons=True)
        self.assertTrue(ok)
        self.assertIn('2 approval buttons', detail)
        self.assertEqual(len(observed), 1)
        expr = observed[0]['params']['expression']
        self.assertNotIn('.click(', expr)
        self.assertIn('querySelectorAll', expr)

    def test_cdp_probe_buttons_no_websockets(self):
        targets = [{'type': 'page', 'webSocketDebuggerUrl': 'ws://127.0.0.1:9/cdp'}]
        with mock.patch.dict(sys.modules, {'websockets': None}), \
             mock.patch.object(dispatch.urllib.request, 'urlopen',
                               return_value=FakeHTTPResponse(targets)):
            ok, detail = dispatch._cdp_probe(check_buttons=True)
        self.assertTrue(ok)
        self.assertIn('websockets MISSING', detail)

    def test_wb_probe_explicit_config(self):
        tmp = tempfile.mkdtemp(prefix='bridge-doctor-')
        cfg = os.path.join(tmp, 'host-http-mcp.json')
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
            s.listen(1)
            with open(cfg, 'w', encoding='utf-8') as f:
                json.dump({'mcpServers': {'local_threads_management':
                                          {'url': f'http://127.0.0.1:{port}/mcp'}}}, f)
            with mock.patch.dict(os.environ, {'WB_MCP_CONFIG': cfg}):
                got_cfg, got_url, tcp_ok = dispatch._wb_probe()
        self.assertEqual(got_cfg, cfg)
        self.assertEqual(got_url, f'http://127.0.0.1:{port}/mcp')
        self.assertTrue(tcp_ok)

    def test_wb_probe_closed_port(self):
        tmp = tempfile.mkdtemp(prefix='bridge-doctor-')
        cfg = os.path.join(tmp, 'host-http-mcp.json')
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        with open(cfg, 'w', encoding='utf-8') as f:
            json.dump({'mcpServers': {'local_threads_management':
                                      {'url': f'http://127.0.0.1:{port}/mcp'}}}, f)
        with mock.patch.dict(os.environ, {'WB_MCP_CONFIG': cfg}):
            got_cfg, got_url, tcp_ok = dispatch._wb_probe()
        self.assertEqual(got_cfg, cfg)
        self.assertFalse(tcp_ok)


class TestDoctorOutput(unittest.TestCase):
    def _run(self, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            dispatch._doctor()
        return buf.getvalue()

    def test_ready_when_all_dispatch_prereqs_present(self):
        # Hermetic: do not depend on a real ~/.codex dir or a `node` on PATH.
        # CODEX_HOME points at a live temp dir (isdir -> True) and node() is
        # stubbed so the `node` blocker cannot fire on node-less hosts.
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(dispatch, 'CODEX_HOME', tmp), \
             mock.patch.object(dispatch, 'node', return_value='node.exe'), \
             mock.patch.object(dispatch, '_app_tools_pipes', return_value=['codex-app-tools-x']), \
             mock.patch.object(dispatch, '_cdp_probe', return_value=(True, 'ok (1 page)')), \
             mock.patch.object(dispatch, '_wb_probe', return_value=('', '', None)), \
             mock.patch.object(dispatch, 'latest_thread', return_value='12345678-1234-1234-1234-123456789012'):
            out = self._run()
        for key in ('python ', 'node ', 'codex_home ', 'latest_thread ',
                    'websockets ', 'approve_policy ', 'app_tools_pipe ok',
                    'cdp 9335 ok', 'wb_mcp_config MISSING', 'ready_to_dispatch yes'):
            self.assertIn(key, out)

    def test_blockers_reported(self):
        with mock.patch.object(dispatch, '_app_tools_pipes', return_value=[]), \
             mock.patch.object(dispatch, '_cdp_probe', return_value=(False, 'unavailable (URLError)')), \
             mock.patch.object(dispatch, '_wb_probe', return_value=('', '', None)), \
             mock.patch.object(dispatch, 'latest_thread', return_value='local'), \
             mock.patch.object(dispatch.os.path, 'isdir', return_value=False):
            out = self._run()
        self.assertIn('app_tools_pipe MISSING (start Codex desktop)', out)
        self.assertIn('cdp 9335 unavailable (URLError) (start Codex Usage Monitor)', out)
        self.assertIn('ready_to_dispatch no:', out)
        self.assertIn('codex_home', out)
        self.assertIn('app_tools_pipe', out)
        self.assertIn('latest_thread', out)


if __name__ == '__main__':
    unittest.main()
