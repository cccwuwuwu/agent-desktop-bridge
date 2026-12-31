"""Failure-path tests: exit codes, aborted turns, app-tools rejection.

Run: python -m unittest discover -s tests -v (no desktop app required).
"""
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
_BIN = next((c for c in (os.environ.get('BRIDGE_BIN', ''),
                         os.path.join(_ROOT, 'package', 'bin'), _ROOT)
             if c and os.path.isfile(os.path.join(c, 'dispatch.py'))), '')
if not _BIN:
    raise RuntimeError('cannot locate package/bin (set BRIDGE_BIN)')


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_BIN, name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dispatch = _load('dispatch')
wb = _load('wb_dispatch')
TID = '01a2c896-3140-7661-b928-f990aada30c7'


class TestDispatchCallExit(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        self.err = io.StringIO()
        p = mock.patch.object(sys, 'stdout', self.out)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.out.close)
        pe = mock.patch.object(sys, 'stderr', self.err)
        pe.start()
        self.addCleanup(pe.stop)
        self.addCleanup(self.err.close)

    def _run_call(self, stdout, rc=0, stderr=''):
        def fake_run(cmd, **kw):
            self.cmd = cmd
            return subprocess.CompletedProcess(cmd, rc, stdout, stderr)
        with mock.patch.object(dispatch.subprocess, 'run', side_effect=fake_run), \
             mock.patch.object(dispatch, 'node', return_value='node-stub'):
            dispatch.call('create_thread', {'title': 'x'}, TID)

    def test_jsonrpc_error_exits_nonzero(self):
        out = json.dumps({'error': {'code': -32602, 'message': 'Invalid app tool request'}})
        with self.assertRaises(SystemExit) as ctx:
            self._run_call(out)
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn('create_thread failed', self.err.getvalue())
        # temp JSON is still cleaned up
        self.assertFalse(os.path.exists(self.cmd[3]))

    def test_result_success_false_exits_nonzero(self):
        out = json.dumps({'id': 1, 'result': {'success': False,
                                              'contentItems': [{'text': 'bad thread'}]}})
        with self.assertRaises(SystemExit) as ctx:
            self._run_call(out)
        self.assertEqual(ctx.exception.code, 1)

    def test_nonzero_node_exit_exits_nonzero(self):
        with self.assertRaises(SystemExit) as ctx:
            self._run_call('', rc=2, stderr='timeout')
        self.assertEqual(ctx.exception.code, 1)

    def test_success_stays_zero(self):
        self._run_call(json.dumps({'id': 1, 'result': {'success': True}}))
        self.assertIn('success', self.out.getvalue())


class TestDispatchWaitOutcome(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        p = mock.patch.object(sys, 'stdout', self.out)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.out.close)

    def _run_wait(self, state, terminal, timeout=10):
        with mock.patch.object(dispatch, '_state', return_value=state), \
             mock.patch.object(dispatch, '_last_terminal', return_value=terminal), \
             mock.patch.object(dispatch, '_last_messages', return_value=[('assistant', 'hi')]):
            code = 0
            try:
                dispatch._wait(TID, timeout)
            except SystemExit as e:
                code = e.code or 0
        return code, self.out.getvalue()

    def test_aborted_returns_3(self):
        code, out = self._run_wait((True, {'t1'}, 't1'), ('turn_aborted', 't1'))
        self.assertEqual(code, 3)
        self.assertIn('aborted', out)

    def test_completed_returns_0(self):
        code, out = self._run_wait((True, {'t1'}, 't1'), ('task_complete', 't1'))
        self.assertEqual(code, 0)
        self.assertIn('done', out)

    def test_timeout_returns_2(self):
        code, out = self._run_wait((False, set(), ''), ('', ''), timeout=0)
        self.assertEqual(code, 2)
        self.assertIn('timeout', out)


class TestWbWaitOutcome(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(wb._wait_outcome({'timedOut': True, 'results': [{'status': 'idle'}]}),
                         ('timeout', 2))
        self.assertEqual(wb._wait_outcome({'timedOut': False, 'results': [{'status': 'idle'}]}),
                         ('done', 0))
        for bad in ('failed', 'error', 'cancelled', 'aborted'):
            self.assertEqual(wb._wait_outcome({'timedOut': False,
                                               'results': [{'status': bad}]}),
                             (bad, 3))
        self.assertEqual(wb._wait_outcome({'timedOut': False, 'results': [{}]}), ('done', 0))


if __name__ == '__main__':
    unittest.main()
