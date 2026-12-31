"""Offline tests for symmetric WorkBuddy MCP dispatcher (wb_dispatch.py)."""
import importlib.util
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANDIDATES = [
    os.path.join(_ROOT, 'package', 'bin', 'wb_dispatch.py'),
    os.path.join(_ROOT, 'wb_dispatch.py'),
]
_SOURCE = next((p for p in _CANDIDATES if os.path.isfile(p)), '')
if not _SOURCE:
    raise RuntimeError('cannot locate wb_dispatch.py')

spec = importlib.util.spec_from_file_location('wb_dispatch_mod', _SOURCE)
wb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wb)

TID = '976bb250-06a9-4d01-9e0c-4339bafa698f'


class FakeClient:
    CONFIG = 'D:/fake/host-http-mcp.json'
    URL = 'http://127.0.0.1:1/mcp'

    def __init__(self):
        self.calls = []

    def rpc(self, method, params=None, id=1):
        self.calls.append((method, params, id))
        if method == 'initialize':
            return {'result': {'serverInfo': {'name': 'local_threads_management',
                                              'version': '1.0.0'}}}
        if method == 'tools/list':
            return {'result': {'tools': [{'name': n} for n in
                                         ('create', 'list', 'read',
                                          'send_message', 'wait')]}}
        name = (params or {}).get('name')
        args = (params or {}).get('arguments') or {}
        if name == 'create':
            return {'result': {'structuredContent': {
                'threadId': TID, 'turnId': 'turn-1', 'title': args['title'],
                'admissionOutcome': 'started'}}}
        if name == 'send_message':
            return {'result': {'structuredContent': {
                'threadId': TID, 'turnId': 'turn-2',
                'admissionOutcome': 'started'}}}
        if name == 'read':
            return {'result': {'structuredContent': {
                'threadId': TID, 'title': 'case',
                'latestTurn': {'id': 'turn-2', 'status': 'completed', 'error': None},
                'items': [
                    {'role': 'assistant', 'text': 'reply-2'},
                    {'role': 'user', 'text': 'prompt-2'},
                    {'role': 'assistant', 'text': 'reply-1'},
                ]}}}
        if name == 'wait':
            return {'result': {'structuredContent': {
                'timedOut': False,
                'results': [{'threadId': TID, 'status': 'idle',
                             'summary': 'reply-2'}]}}}
        if name == 'list':
            return {'result': {'structuredContent': {
                'threads': [{'threadId': TID, 'title': 'case', 'status': 'idle'}]}}}
        return {'result': {}}


class TestWbDispatch(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.buf = io.StringIO()
        self.q = mock.patch.object(sys, 'stdout', self.buf)
        self.q.start()
        self.addCleanup(self.q.stop)
        self.addCleanup(self.buf.close)

    def _run(self, *argv):
        self.buf.seek(0)
        self.buf.truncate(0)
        code = wb._cmd(self.client, ['wb_dispatch.py', *argv])
        return code, self.buf.getvalue()

    def test_status_mapping(self):
        self.assertEqual(wb._status_of({'latestTurn': {'status': 'completed'}}), 'done')
        self.assertEqual(wb._status_of({'latestTurn': {'status': 'failed'}}), 'failed')
        self.assertEqual(wb._status_of({'latestTurn': {'error': 'boom'}}), 'failed')
        self.assertEqual(wb._status_of({'latestTurn': {'status': 'running'}}), 'running')

    def test_new(self):
        code, out = self._run('new', 'case', 'hello')
        self.assertEqual(code, 0)
        self.assertIn(TID, out)
        self.assertIn('"admissionOutcome": "started"', out)
        args = self.client.calls[-1][1]['arguments']
        self.assertEqual(args['title'], 'case')
        self.assertEqual(args['prompt'], 'hello')

    def test_send_with_thinking(self):
        code, out = self._run('send', TID, 'followup', '', 'high')
        self.assertEqual(code, 0)
        args = self.client.calls[-1][1]['arguments']
        self.assertEqual(args['thinking'], 'high')
        self.assertNotIn('model', args)

    def test_status_wait_read(self):
        self.assertEqual(self._run('status', TID)[1].strip(), 'done')
        self.assertEqual(self._run('wait', TID)[1], 'done\nassistant reply-2\n')
        out = self._run('read', TID, '3')[1]
        self.assertEqual(out, 'assistant reply-1 ---\nuser prompt-2 ---\nassistant reply-2 ---\n')

    def test_list_and_doctor(self):
        _, out = self._run('list', '5')
        self.assertIn(TID, out)
        self.assertIn('[idle]', out)
        _, out = self._run('doctor')
        self.assertIn('mcp_tools 5 ok', out)
        self.assertIn('ready_to_dispatch yes', out)

    def test_tool_error_surfaces(self):
        bad = mock.Mock()
        bad.rpc.return_value = {'result': {'isError': True,
                                           'content': [{'type': 'text', 'text': 'bad tool'}]}}
        with self.assertRaises(SystemExit) as cm:
            wb.tool(bad, 'create', {'title': 'x', 'prompt': 'y'})
        self.assertIn('bad tool', str(cm.exception))

    def test_wait_timeout_exit_code(self):
        client = FakeClient()
        orig = client.rpc
        def rpc(method, params=None, id=1):
            if method == 'tools/call' and (params or {}).get('name') == 'wait':
                return {'result': {'structuredContent': {'timedOut': True, 'results': []}}}
            return orig(method, params, id)
        client.rpc = rpc
        code = wb._cmd(client, ['wb_dispatch.py', 'wait', TID, '30000'])
        self.assertEqual(code, 2)
        self.assertIn('timeout', self.buf.getvalue())


if __name__ == '__main__':
    unittest.main()
