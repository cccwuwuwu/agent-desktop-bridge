"""Offline tests for CODEX_HOME-aware path resolution and `list` fallback."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BIN = next((p for p in (os.path.join(_ROOT, 'package', 'bin'), _ROOT)
             if os.path.isfile(os.path.join(p, 'dispatch.py'))), '')
if not _BIN:
    raise RuntimeError('cannot locate dispatch.py')


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_BIN, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dispatch = load('dispatch_paths', 'dispatch.py')
compact = load('compact_paths', 'codex_compact.py')


def touch(path, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('')
    if mtime is not None:
        os.utime(path, (mtime, mtime))


class TestPathResolution(unittest.TestCase):
    def test_codex_roots_honors_env_and_parent(self):
        tmp = tempfile.mkdtemp(prefix='bridge-roots-')
        home = os.path.join(tmp, 'home')
        with mock.patch.dict(os.environ, {'CODEX_HOME': home}):
            roots = dispatch.codex_roots()
        self.assertEqual(roots[0], os.path.abspath(home))
        self.assertEqual(roots[1], os.path.abspath(tmp))
        self.assertEqual(len(roots), len(set(roots)))
        self.assertTrue(roots[-1].endswith(r'OpenAI\Codex'))

    def test_node_prefers_live_runtime_over_backups(self):
        tmp = tempfile.mkdtemp(prefix='bridge-node-')
        base = os.path.join(tmp, 'Codex', 'runtimes')
        live = os.path.join(base, 'codex-primary-runtime', 'bin', 'node.exe')
        backup = os.path.join(base, 'codex-primary-runtime.previous-01', 'bin', 'node.exe')
        touch(backup, time.time() + 100)
        touch(live, time.time())
        with mock.patch.dict(os.environ, {'CODEX_HOME': os.path.join(tmp, 'Codex', 'home')}):
            self.assertEqual(dispatch.node(), live)
            self.assertTrue(dispatch._is_backup_path(backup))
            self.assertFalse(dispatch._is_backup_path(live))

    def test_node_falls_back_to_bundled_node(self):
        with mock.patch.dict(os.environ, {'CODEX_HOME': tempfile.mkdtemp(prefix='bridge-none-')}), \
             mock.patch.object(dispatch.glob, 'glob', return_value=[]):
            self.assertEqual(dispatch.node(), 'node')

    def test_compact_finds_exe_via_codex_home(self):
        tmp = tempfile.mkdtemp(prefix='bridge-exe-')
        exe = os.path.join(tmp, 'Codex', 'bin', '1.0', 'codex.exe')
        touch(exe)
        with mock.patch.dict(os.environ, {'CODEX_HOME': os.path.join(tmp, 'Codex', 'home'),
                                          'CODEX_EXE': ''}):
            self.assertEqual(compact.find_codex_exe(), exe)
        with mock.patch.dict(os.environ, {'CODEX_EXE': exe}):
            self.assertEqual(compact.find_codex_exe(), exe)

    def test_compact_roots_match_dispatch(self):
        home = r'D:\Agent\Codex\home'
        with mock.patch.dict(os.environ, {'CODEX_HOME': home}):
            self.assertEqual(compact.codex_roots(), dispatch.codex_roots())


class TestListFallback(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='bridge-listfb-')
        self.env = dict(os.environ, CODEX_HOME=self.tmp)
        self.t1 = 'aaaaaaaa-1111-2222-3333-444444444444'
        self.t2 = 'bbbbbbbb-1111-2222-3333-444444444444'
        d = os.path.join(self.tmp, 'sessions', '2026', '12', '31')
        os.makedirs(d, exist_ok=True)
        self.f1 = os.path.join(d, f'rollout-2026-12-31T00-00-00-{self.t1}.jsonl')
        self.f2 = os.path.join(d, f'rollout-2026-12-31T00-00-00-{self.t2}.jsonl')
        with open(self.f1, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'session_meta',
                                'payload': {'thread_name': 'older-task'}}) + '\n')
        with open(self.f2, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'session_meta',
                                'payload': {'thread_name': 'newer-task'}}) + '\n')
        os.utime(self.f1, (time.time() - 100, time.time() - 100))
        os.utime(self.f2, (time.time(), time.time()))

    def _run(self, *args):
        return subprocess.run([sys.executable, '-B', os.path.join(_BIN, 'dispatch.py'),
                               'list', *args], env=self.env, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=30)

    def test_index_missing_falls_back_to_sessions(self):
        r = self._run('5')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.t2, r.stdout)
        self.assertIn('newer-task', r.stdout)
        self.assertIn(self.t1, r.stdout)
        self.assertLess(r.stdout.index(self.t2), r.stdout.index(self.t1))
        self.assertIn('scanned sessions/', r.stderr)

    def test_index_all_bad_falls_back_to_sessions(self):
        with open(os.path.join(self.tmp, 'session_index.jsonl'), 'w', encoding='utf-8') as f:
            f.write('{bad json\n')
        r = self._run('5')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.t2, r.stdout)
        self.assertIn('skipped 1 invalid line', r.stderr)

    def test_valid_index_still_takes_priority(self):
        with open(os.path.join(self.tmp, 'session_index.jsonl'), 'w', encoding='utf-8') as f:
            f.write('{bad json\n')
            f.write(json.dumps({'id': self.t1, 'thread_name': 'from-index'}) + '\n')
        r = self._run('5')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('from-index', r.stdout)
        self.assertNotIn(self.t2, r.stdout)
        self.assertIn('skipped 1 invalid line', r.stderr)
        self.assertNotIn('scanned sessions/', r.stderr)


if __name__ == '__main__':
    unittest.main()
