"""Unit tests for approve.py binding_decision (title vs legacy UUID binding).

Encodes the real-dialog finding: the Codex approval popup exposes the
conversation TITLE but NOT the thread UUID, so APPROVE_THREAD_ID (UUID prefix)
false-negatives while APPROVE_THREAD_TITLE matches.
"""
import importlib.util
import os
import sys
import unittest
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BIN = next((c for c in (os.environ.get('BRIDGE_BIN', ''),
                         os.path.join(_ROOT, 'package', 'bin'), _ROOT)
             if c and os.path.isfile(os.path.join(c, 'approve.py'))), '')
if not _BIN:
    raise RuntimeError('cannot locate package/bin (set BRIDGE_BIN)')

DEPS = os.environ.get('BRIDGE_TEST_DEPS', '')
if DEPS and os.path.isdir(DEPS) and DEPS not in sys.path:
    sys.path.insert(0, DEPS)

approve = None
LOAD_ERR = None
try:
    spec = importlib.util.spec_from_file_location('approve_mod',
                                                  os.path.join(_BIN, 'approve.py'))
    approve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(approve)
except (SystemExit, ImportError) as e:
    LOAD_ERR = str(e)
    approve = None

# Real-dialog-like text: contains the conversation title, NOT the thread UUID.
REAL_DIALOG = ('Codex 待审批 approval-probe | 你说：请写入文件 '
               'D://Agent//approval-probe//probe.txt | 允许一次 | 拒绝')


@unittest.skipUnless(approve is not None, f'approve.py not loadable ({LOAD_ERR})')
class TestBindingDecision(unittest.TestCase):
    def _decide(self, text, **env):
        with mock.patch.object(approve.os, 'environ',
                               dict(approve.os.environ, **{k: str(v) for k, v in env.items()})):
            # binding_decision reads module globals THREAD_TITLE/THREAD_ID set at
            # import time, so re-evaluate them per test.
            title = env.get('APPROVE_THREAD_TITLE', '')
            tid = env.get('APPROVE_THREAD_ID', '')
            with mock.patch.object(approve, 'THREAD_TITLE', title), \
                 mock.patch.object(approve, 'THREAD_ID', tid):
                return approve.binding_decision(text)

    def test_title_binding_matches_real_dialog(self):
        self.assertEqual(self._decide(REAL_DIALOG, APPROVE_THREAD_TITLE='approval-probe'), 'ok')

    def test_title_binding_mismatch(self):
        out = self._decide(REAL_DIALOG, APPROVE_THREAD_TITLE='other-task')
        self.assertIn('skipped:', out)
        self.assertIn('other-task', out)

    def test_uuid_binding_false_negatives_on_real_dialog(self):
        # Real dialog has no UUID -> legacy UUID binding must skip (documents the
        # defect that APPROVE_THREAD_TITLE exists to fix).
        out = self._decide(REAL_DIALOG,
                           APPROVE_THREAD_ID='01a2ca2b-fb84-7141-a075-2307b518857d')
        self.assertIn('skipped:', out)
        self.assertIn('01a2ca2b', out)

    def test_no_binding_is_ok(self):
        self.assertEqual(self._decide(REAL_DIALOG), 'ok')

    def test_multiple_bindings_require_all_match(self):
        # Title matches but legacy UUID is absent -> AND semantics: still skip.
        out = self._decide(REAL_DIALOG,
                           APPROVE_THREAD_TITLE='approval-probe',
                           APPROVE_THREAD_ID='deadbeef-dead-beef-dead-beefdeadbeef')
        self.assertIn('skipped:', out)
        self.assertIn('deadbeef', out)

    def test_exprs_skip_zero_size_ghost_button(self):
        # Regression (live single-file approval, 2026-12-31): the real dialog
        # renders a zero-size ghost '允许一次' button (w=0/h=0 at 0,0) before
        # the real ~90x28 one. A bare find() hits the ghost and its .click()
        # is a no-op, so both expressions must require a non-zero bounding box.
        for expr in (approve.FIND_EXPR, approve.CLICK_EXPR):
            self.assertIn('getBoundingClientRect().width>0', expr)


if __name__ == '__main__':
    unittest.main()
