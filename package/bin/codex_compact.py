r"""Compact a Codex desktop thread with guaranteed archive rollback.

Usage:
    python codex_compact.py <threadId> [--dry-run] [--no-archive]
    python codex_compact.py <threadId> [--timeout 120]

Env:
    CODEX_HOME      Codex desktop home (default ~\.codex)
    CODEX_EXE       explicit path to codex.exe (optional override)
    APP_SERVER_EXE  explicit command for app-server (for tests / alternate builds)

Flow:
    1. set_thread_archived(true) via app-tools pipe (unless --no-archive)
    2. independent app-server stdio: initialize -> initialized ->
       thread/unarchive -> thread/resume -> thread/compact/start
    3. wait for structured item/completed with item.type == contextCompaction
    4. thread/unsubscribe
    5. ALWAYS set_thread_archived(false) in finally if step 1 succeeded,
       so a failure never leaves the thread archived / missing from the UI.
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
CODEX_HOME = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))


def codex_roots():
    """Codex install roots, honoring CODEX_HOME (env or default) before AppData."""
    roots = []
    ch = os.environ.get('CODEX_HOME', '').strip()
    if ch:
        roots.append(os.path.abspath(ch))
        parent = os.path.dirname(os.path.abspath(ch))
        if parent and parent not in roots:
            roots.append(parent)
    std = os.path.expanduser(r'~\AppData\Local\OpenAI\Codex')
    if std not in roots:
        roots.append(std)
    return roots


def _is_backup_path(p):
    parts = p.replace('/', '\\').split('\\')
    return any(re.search(r'(^|[._-])(previous|backup)', x, re.I) for x in parts)


def _latest_exe(paths):
    if not paths:
        return ''
    live = [p for p in paths if not _is_backup_path(p)]
    return max(live or paths, key=lambda p: (os.path.getmtime(p), p))


def find_node():
    for root in codex_roots():
        hits = glob.glob(os.path.join(root, 'runtimes', '**', 'node.exe'),
                         recursive=True)
        if hits:
            return _latest_exe(hits)
    return 'node'


def find_codex_exe():
    env = os.environ.get('CODEX_EXE', '')
    if env and os.path.isfile(env):
        return env
    for root in codex_roots():
        for pat in (os.path.join(root, 'bin', '*', 'codex.exe'),
                    os.path.join(root, 'runtimes', '**', 'codex.exe')):
            hits = glob.glob(pat)
            if hits:
                return _latest_exe(hits)
    raise RuntimeError('codex.exe not found; set CODEX_EXE')


def _source_thread(tid=''):
    """Resolve a valid app-tools sourceThreadId; prefer tid, else latest session."""
    if tid and re.fullmatch(r'[0-9a-f]{8}-[0-9a-f-]{27,}', tid):
        return tid
    files = glob.glob(os.path.join(CODEX_HOME, 'sessions', '**', '*.jsonl'),
                      recursive=True)
    if not files:
        raise RuntimeError('no Codex session found for app-tools sourceThreadId')
    m = re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}',
                  os.path.basename(max(files, key=os.path.getmtime)))
    return m.group(0) if m else ''


def app_tools_call(tool, args, source_thread_id='', timeout=30):
    """Call app-tools via app_call.mjs (Node); Windows Python has no AF_UNIX."""
    mjs = os.path.join(HERE, 'app_call.mjs')
    if not os.path.isfile(mjs):
        raise RuntimeError('app_call.mjs not found next to codex_compact.py')
    source = source_thread_id or _source_thread()
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False,
                                     encoding='utf-8') as f:
        json.dump(args, f, ensure_ascii=False)
        path = f.name
    try:
        r = subprocess.run([find_node(), mjs, tool, path, source],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
        out = (r.stdout or '').strip()
        err = (r.stderr or '').strip()
        if r.returncode != 0:
            raise RuntimeError(f'app-tools {tool} failed '
                               f'(exit {r.returncode}): {err or out}')
        try:
            d = json.loads(out)
        except Exception as e:
            raise RuntimeError(f'app-tools {tool} invalid response: {out[:300]}') from e
        if d.get('error'):
            raise RuntimeError(f'app-tools {tool} JSON-RPC error: {d["error"]}')
        res = d.get('result')
        if isinstance(res, dict) and res.get('success') is False:
            msg = ' '.join(str(c.get('text', '')) for c in (res.get('contentItems') or [])
                           if isinstance(c, dict)) or str(res)[:300]
            raise RuntimeError(f'app-tools {tool} rejected: {msg}')
        return d
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def response_for_id(lines, rid):
    for raw in lines:
        try:
            d = json.loads(raw)
        except Exception:
            continue
        if d.get('id') == rid:
            return d
    return None


def compaction_completed(lines):
    for raw in lines:
        try:
            d = json.loads(raw)
        except Exception:
            continue
        if d.get('method') == 'item/completed':
            item = (d.get('params') or {}).get('item') or {}
            if isinstance(item, dict) and item.get('type') == 'contextCompaction':
                return d
    return None


class AppServer:
    def __init__(self, exe=None, env=None, timeout=30):
        cmd = [os.environ.get('APP_SERVER_EXE') or exe or find_codex_exe(), 'app-server']
        e = dict(os.environ if env is None else env)
        e.setdefault('CODEX_HOME', CODEX_HOME)
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, env=e, text=True, encoding='utf-8',
            errors='replace', bufsize=1)
        self.lines = []
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        # Do not wait for id=1 here: compact() sends initialize as request(1).

    def _reader(self):
        for line in self.proc.stdout:
            with self._lock:
                self.lines.append(line.rstrip('\n'))
            print('[app-server]', line.strip()[:300])

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + '\n')
        self.proc.stdin.flush()

    def request(self, rid, method, params, timeout=30):
        self.send({'jsonrpc': '2.0', 'id': rid, 'method': method, 'params': params})
        def pred(ls):
            return response_for_id(ls, rid)
        r = self.wait_for(pred, timeout=timeout, what=f'{method} (id={rid})')
        if (r or {}).get('error'):
            raise RuntimeError(f'{method} failed: {r["error"]}')
        return r

    def wait_for(self, predicate, timeout=120, what='event'):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                snap = list(self.lines)
            hit = predicate(snap)
            if hit:
                return hit
            time.sleep(0.2)
        raise TimeoutError(f'timed out waiting for {what} after {timeout}s')

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def compact(tid, do_archive=True, timeout=120, dry_run=False):
    if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f-]{27,}', tid):
        raise SystemExit(f'invalid threadId: {tid}')
    if dry_run:
        print('DRY-RUN threadId', tid)
        print('  codex_exe', find_codex_exe())
        try:
            pipe = next(n for n in os.listdir(PIPE_DIR)
                        if n.startswith('codex-app-tools-'))
            print('  app_tools_pipe', pipe)
        except StopIteration:
            print('  app_tools_pipe MISSING')
        return True
    archived = False
    server = None
    try:
        if do_archive:
            r = app_tools_call('set_thread_archived',
                               {'threadId': tid, 'archived': True},
                               source_thread_id=tid)
            print('ARCHIVE', str(r)[:300])
            archived = True
        server = AppServer(timeout=min(timeout, 30))
        server.request(1, 'initialize',
                       {'clientInfo': {'name': 'agent-desktop-bridge', 'version': '1'}})
        server.send({'jsonrpc': '2.0', 'method': 'initialized', 'params': {}})
        server.request(2, 'thread/unarchive', {'threadId': tid})
        server.request(3, 'thread/resume', {'threadId': tid})
        server.request(4, 'thread/compact/start', {'threadId': tid})
        done = server.wait_for(compaction_completed, timeout=timeout,
                               what='contextCompaction completed')
        print('COMPACTED', str(done)[:300])
        server.send({'jsonrpc': '2.0', 'id': 5,
                     'method': 'thread/unsubscribe', 'params': {'threadId': tid}})
        return True
    finally:
        if server:
            server.close()
        if archived:
            try:
                r = app_tools_call('set_thread_archived',
                                   {'threadId': tid, 'archived': False},
                                   source_thread_id=tid)
                print('UNARCHIVE', str(r)[:300])
            except Exception as e:
                print('UNARCHIVE FAILED:', type(e).__name__, e, file=sys.stderr)
                raise


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(0)
    tid = sys.argv[1]
    dry = '--dry-run' in sys.argv[2:]
    no_archive = '--no-archive' in sys.argv[2:]
    timeout = 120
    if '--timeout' in sys.argv:
        timeout = float(sys.argv[sys.argv.index('--timeout') + 1])
    ok = compact(tid, do_archive=not no_archive, timeout=timeout, dry_run=dry)
    print('DONE', ok)
