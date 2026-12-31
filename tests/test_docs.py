"""Offline consistency checks for docs vs implemented behavior."""
import os
import re
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CANDIDATES = [
    _ROOT,
    os.path.join(_ROOT, 'docs'),
]
DOCS = [p for p in _CANDIDATES if os.path.isfile(os.path.join(p, 'README.md'))]


@unittest.skipUnless(DOCS, 'README.md not adjacent to tests/ or docs/')
class TestDocsConsistency(unittest.TestCase):
    def _read(self, *parts):
        p = os.path.join(DOCS[0], *parts)
        if not os.path.isfile(p):
            self.skipTest(f'{p} not present')
        with open(p, encoding='utf-8') as f:
            return f.read()

    def test_all_seven_commands_documented(self):
        for doc in ('README.md', 'README.en.md', 'package/README.md'):
            txt = self._read(doc)
            for cmd in ('new', 'send', 'status', 'wait', 'read', 'list', 'doctor'):
                self.assertIn(cmd, txt, f'{doc} missing {cmd}')

    def test_both_dispatchers_documented(self):
        self.assertIn('wb_dispatch.py', self._read('README.md'))
        self.assertIn('wb_dispatch.py', self._read('README.en.md'))
        self.assertIn('wb_dispatch.py', self._read('package/README.md'))
        self.assertIn('wb_dispatch.py', self._read('skill', 'windows-desktop-SKILL.md'))

    def test_approval_policy_not_misleading(self):
        for doc in ('README.md', 'README.en.md', 'package/README.md',
                    'skill/windows-desktop-SKILL.md'):
            txt = self._read(doc)
            for line in txt.splitlines():
                if '自动点击' in line or 'auto-click' in line.lower():
                    self.assertIn('APPROVE_AUTO=1', line, f'{doc}: {line}')

    def test_diagnostics_and_tests_documented(self):
        txt = self._read('README.md')
        self.assertIn('ready_to_dispatch', txt)
        self.assertIn('APPROVE_DRY_RUN=1', txt)
        self.assertIn('APPROVE_THREAD_ID', txt)
        self.assertIn('CODEX_HOME', txt)
        self.assertIn('WB_MCP_CONFIG', txt)
        self.assertIn('python -m unittest discover -s tests', txt)
        self.assertIn('result.success:false', txt)
        self.assertIn('aborted', txt)


if __name__ == '__main__':
    unittest.main()
