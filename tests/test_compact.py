"""Offline tests for codex_compact.py: structured completion + guaranteed unarchive."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANDIDATES = [
    os.path.join(_ROOT, 'package', 'bin', 'codex_compact.py'),
    os.path.join(_ROOT, 'codex_compact.py'),
]
_SOURCE = next((p for p in _CANDIDATES if os.path.isfile(p)), '')
if not _SOURCE:
    raise RuntimeError('cannot locate codex_compact.py')

spec = importlib.util.spec_from_file_location('compact_mod', _SOURCE)
compact = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compact)

TID = '01a2c896-3140-7661-b928-f990aada30c7'


class FakeAppServer:
    fail_at = None
    instances = []

    def __init__(self, timeout=30):
        self.calls = []
        self.closed = False
        FakeAppServer.instances.append(self)

    def send(self, obj):
        self.calls.append(('send', obj.get('method')))

    def request(self, rid, method, params, timeout=30):
        self.calls.append(('request', method))
        if FakeAppServer.fail_at == method:
            raise RuntimeError(f'injected failure at {method}')
        return {'id': rid, 'result': {}}

    def wait_for(self, predicate, timeout=120, what='event'):
        if predicate is compact.compaction_completed:
            return {'method': 'item/completed',
                    'params': {'item': {'type': 'contextCompaction'}}}
        return None

    def close(self):
        self.closed = True


class TestCompactSafety(unittest.TestCase):
    def setUp(self):
        FakeAppServer.instances.clear()
        FakeAppServer.fail_at = None
        self.pipe_calls = []
        self.patcher_server = mock.patch.object(compact, 'AppServer', FakeAppServer)
        out = io.StringIO()
        self.addCleanup(out.close)
        quiet = mock.patch.object(sys, 'stdout', out)
        quiet.start()
        self.addCleanup(quiet.stop)
        err = io.StringIO()
        self.addCleanup(err.close)
        quiet_err = mock.patch.object(sys, 'stderr', err)
        quiet_err.start()
        self.addCleanup(quiet_err.stop)

    def _pipe(self, tool, args, *a, **kw):
        self.pipe_calls.append((tool, dict(args)))
        return {'id': 1, 'result': {'success': True}}

    def test_normal_flow_always_unarchives(self):
        with self.patcher_server, mock.patch.object(compact, 'app_tools_call', side_effect=self._pipe):
            self.assertTrue(compact.compact(TID))
        self.assertEqual(self.pipe_calls, [
            ('set_thread_archived', {'threadId': TID, 'archived': True}),
            ('set_thread_archived', {'threadId': TID, 'archived': False}),
        ])
        srv = FakeAppServer.instances[0]
        self.assertTrue(srv.closed)
        self.assertIn(('request', 'thread/compact/start'), srv.calls)
        self.assertIn(('send', 'thread/unsubscribe'), srv.calls)

    def test_failure_mid_compaction_still_unarchives(self):
        FakeAppServer.fail_at = 'thread/compact/start'
        with self.patcher_server, mock.patch.object(compact, 'app_tools_call', side_effect=self._pipe):
            with self.assertRaises(RuntimeError):
                compact.compact(TID)
        self.assertEqual([c[0] for c in self.pipe_calls],
                         ['set_thread_archived', 'set_thread_archived'])
        self.assertFalse(self.pipe_calls[-1][1]['archived'])
        self.assertTrue(FakeAppServer.instances[0].closed)

    def test_archive_failure_does_not_unarchive(self):
        def fail_archive(tool, args, *a, **kw):
            self.pipe_calls.append((tool, dict(args)))
            raise RuntimeError('pipe unavailable')
        with self.patcher_server, mock.patch.object(compact, 'app_tools_call', side_effect=fail_archive):
            with self.assertRaises(RuntimeError):
                compact.compact(TID)
        self.assertEqual(len(self.pipe_calls), 1)
        self.assertEqual(FakeAppServer.instances, [])

    def test_no_archive_flag_skips_both_calls(self):
        with self.patcher_server, mock.patch.object(compact, 'app_tools_call', side_effect=self._pipe):
            self.assertTrue(compact.compact(TID, do_archive=False))
        self.assertEqual(self.pipe_calls, [])

    def test_unarchive_failure_is_reported(self):
        def fail_unarchive(tool, args, *a, **kw):
            self.pipe_calls.append((tool, dict(args)))
            if args.get('archived') is False:
                raise RuntimeError('rollback failed')
            return {'id': 1, 'result': {}}
        with self.patcher_server, mock.patch.object(compact, 'app_tools_call', side_effect=fail_unarchive):
            with self.assertRaises(RuntimeError):
                compact.compact(TID)
        self.assertTrue(FakeAppServer.instances[0].closed)


class TestCompactParsing(unittest.TestCase):
    def test_structured_completion_only(self):
        noisy = ['{"method":"item/completed","params":{"item":{"type":"commandExecution","text":"contextCompaction"}}}',
                 'contextCompaction mentioned in plain text']
        self.assertIsNone(compact.compaction_completed(noisy))
        done = noisy + ['{"method":"item/completed","params":{"item":{"type":"contextCompaction"}}}']
        self.assertIsNotNone(compact.compaction_completed(done))

    def test_response_id_matching(self):
        lines = ['[app-server] listening',
                 json.dumps({'id': 4, 'result': {'ok': True}}),
                 json.dumps({'id': 4, 'error': {'code': -1}})]
        self.assertEqual(compact.response_for_id(lines, 4)['result'], {'ok': True})
        self.assertIsNone(compact.response_for_id(lines, 9))

    def test_node_pipe_protocol_and_temp_cleanup(self):
        seen = {}
        def fake_run(cmd, **kw):
            seen['cmd'] = cmd
            with open(cmd[3], encoding='utf-8') as fh:
                seen['args'] = json.load(fh)
            seen['temp_exists'] = os.path.isfile(cmd[3])
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({'id': 1, 'result': {'success': True}}), '')
        with mock.patch.object(compact.subprocess, 'run', side_effect=fake_run), \
             mock.patch.object(compact, 'find_node', return_value='node-stub'):
            r = compact.app_tools_call('set_thread_archived',
                                       {'threadId': TID, 'archived': False},
                                       source_thread_id=TID)
        self.assertTrue(r['result']['success'])
        self.assertEqual(seen['cmd'][0], 'node-stub')
        self.assertEqual(seen['cmd'][2], 'set_thread_archived')
        self.assertEqual(seen['cmd'][4], TID)
        self.assertEqual(seen['args'], {'threadId': TID, 'archived': False})
        self.assertFalse(os.path.exists(seen['cmd'][3]))

    def test_success_false_raises(self):
        out = json.dumps({'id': 1, 'result': {
            'success': False,
            'contentItems': [{'type': 'inputText', 'text': 'No Codex thread found'}]}})
        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, out, '')
        with mock.patch.object(compact.subprocess, 'run', side_effect=fake_run), \
             mock.patch.object(compact, 'find_node', return_value='node-stub'):
            with self.assertRaises(RuntimeError) as ctx:
                compact.app_tools_call('set_thread_archived',
                                       {'threadId': TID, 'archived': True},
                                       source_thread_id=TID)
        self.assertIn('No Codex thread found', str(ctx.exception))

    def test_jsonrpc_error_raises(self):
        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0,
                json.dumps({'error': {'code': -32602, 'message': 'Invalid app tool request'}}), '')
        with mock.patch.object(compact.subprocess, 'run', side_effect=fake_run), \
             mock.patch.object(compact, 'find_node', return_value='node-stub'):
            with self.assertRaises(RuntimeError) as ctx:
                compact.app_tools_call('set_thread_archived', {}, source_thread_id=TID)
        self.assertIn('-32602', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
