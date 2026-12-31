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
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
PIPE_DIR = '\\\\.\\pipe\\'
CODEX_HOME = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))


def _recv_exact(sock, n):
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError('pipe closed')
        buf += chunk
    return buf[:n]


def app_tools_call(tool, args, source_thread_id='', timeout=30):
    """4-byte LE length-prefixed JSON-RPC tools/call on codex-app-tools pipe."""
    try:
        pipe = next(n for n in os.listdir(PIPE_DIR)
                    if n.startswith('codex-app-tools-'))
    except StopIteration:
        raise RuntimeError('no codex-app-tools pipe found')
    call_id = 'bridge-' + uuid.uuid4().hex
    payload = json.dumps({
        'id': 1, 'jsonrpc': '2.0', 'method': 'tools/call',
        'params': {'arguments': args, 'callerSource': 'codex', 'callId': call_id,
                   'namespace': 'codex_app', 'threadId': source_thread_id,
                   'tool': tool, 'turnId': call_id},
    }, ensure_ascii=False).encode('utf-8')
    sock = socket.socket()
    sock.settimeout(timeout)
    try:
        sock.connect(PIPE_DIR + pipe)
        sock.sendall(struct.pack('<I', len(payload)) + payload)
        size = struct.unpack('<I', _recv_exact(sock, 4))[0]
        return json.loads(_recv_exact(sock, size).decode('utf-8'))
    finally:
        sock.close()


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


def find_codex_exe():
    env = os.environ.get('CODEX_EXE', '')
    if env and os.path.isfile(env):
        return env
    for root in codex_roots():
        for pat in (os.path.join(root, 'bin', '*', 'codex.exe'),
                    os.path.join(root, 'runtimes', '**', 'codex.exe')):
            hits = sorted(glob.glob(pat))
            if hits:
                return hits[-1]
    raise RuntimeError('codex.exe not found; set CODEX_EXE')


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
        self.wait_for(lambda ls: response_for_id(ls, 1) is not None
                      or any('Listening' in l or 'app-server' in l for l in ls),
                      timeout=timeout, what='app-server startup')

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
            r = app_tools_call('set_thread_archived', {'threadId': tid, 'archived': True})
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
                r = app_tools_call('set_thread_archived', {'threadId': tid, 'archived': False})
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
