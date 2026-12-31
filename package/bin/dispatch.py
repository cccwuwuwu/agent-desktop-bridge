# Reference implementation: one-command dispatch to Codex desktop with a
# verifiable dispatch -> wait -> read -> send loop.
#
# Usage:
#   python dispatch.py new "title" "prompt" [sourceThreadId]
#   python dispatch.py send <threadId> "prompt" [model] [thinking]
#   python dispatch.py status <threadId>
#   python dispatch.py wait <threadId> [timeout_seconds]
#   python dispatch.py read <threadId> [count]
#   python dispatch.py list [count]
#   python dispatch.py doctor
#
# Approval policy: manual by default. Set APPROVE_AUTO=1 to enable background
# auto-clicking (optionally bind with APPROVE_THREAD_ID), APPROVE_DRY_RUN=1 to
# report without clicking. See approve.py.
import asyncio
import glob
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from urllib.parse import urlsplit

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
CODEX_HOME = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))
CDP_URL = os.environ.get('APPROVE_CDP_URL', 'http://127.0.0.1:9335/json/list')
TERMINAL_EVENTS = ('task_complete', 'turn_aborted')
INJECT_MARKERS = ('AGENTS.md instructions', '<environment_context>')
PIPE_DIR = r'\\.\pipe'
PIPE_PREFIX = 'codex-app-tools-'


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


def node():
    for root in codex_roots():
        hits = glob.glob(os.path.join(root, 'runtimes', '**', 'node.exe'),
                         recursive=True)
        if hits:
            return _latest_exe(hits)
    return 'node'


def approve_loop(stop):
    while not stop.is_set():
        try:
            r = subprocess.run(
                [sys.executable, os.path.join(HERE, 'approve.py'), '--once'],
                capture_output=True, text=True, encoding='utf-8',
                errors='replace', timeout=60)
            if os.environ.get('DISPATCH_DEBUG_APPROVE') == '1':
                print('[approve]', (r.stdout or r.stderr).strip())
        except Exception as e:
            if os.environ.get('DISPATCH_DEBUG_APPROVE') == '1':
                print('[approve] error', type(e).__name__, e)
        stop.wait(5)


def latest_thread():
    files = glob.glob(os.path.join(CODEX_HOME, 'sessions', '**', '*.jsonl'),
                      recursive=True)
    if not files:
        return 'local'
    name = os.path.basename(max(files, key=os.path.getmtime))
    m = re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}', name)
    return m.group(0) if m else 'local'


def call(tool, args, source):
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False,
                                     encoding='utf-8') as f:
        json.dump(args, f, ensure_ascii=False)
        path = f.name
    auto = os.environ.get('APPROVE_AUTO', '') in ('1', 'true', 'True', 'yes')
    dry = os.environ.get('APPROVE_DRY_RUN', '') in ('1', 'true', 'True', 'yes')
    stop = threading.Event()
    t = None
    if auto or dry:
        t = threading.Thread(target=approve_loop, args=(stop,), daemon=True)
        t.start()
    try:
        r = subprocess.run([node(), os.path.join(HERE, 'app_call.mjs'),
                            tool, path, source],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=300)
        out = (r.stdout or '').strip()
        err = (r.stderr or '').strip()
        print(out or err)
        failed = r.returncode != 0
        try:
            data = json.loads(out)
        except Exception:
            data = None
        if isinstance(data, dict):
            if data.get('error'):
                failed = True
            res = data.get('result')
            if isinstance(res, dict) and res.get('success') is False:
                failed = True
        if failed:
            print(f'{tool} failed (exit {r.returncode}): '
                  f'{(err or out)[:400]}', file=sys.stderr)
            raise SystemExit(1)
    finally:
        stop.set()
        if t:
            t.join(timeout=2)
        try:
            os.unlink(path)
        except OSError:
            pass


def _session_file(tid):
    fs = glob.glob(os.path.join(CODEX_HOME, 'sessions', '**', f'*{tid}*.jsonl'),
                   recursive=True)
    return fs[0] if fs else None


def _events(tid):
    """Return structured [(kind, turn_id)] from event_msg payloads only."""
    f = _session_file(tid)
    if not f:
        raise SystemExit(f'thread not found: {tid}')
    out = []
    with open(f, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get('type') != 'event_msg':
                continue
            p = d.get('payload') or {}
            kind = p.get('type')
            if kind == 'task_started' or kind in TERMINAL_EVENTS:
                out.append((kind, p.get('turn_id') or ''))
    return out


def _state(tid):
    """Return (done: bool, completed_turns: set, last_turn: str)."""
    done = False
    completed = set()
    last_turn = ''
    for kind, turn_id in _events(tid):
        if turn_id:
            last_turn = turn_id
        if kind == 'task_started':
            done = False
        elif kind in TERMINAL_EVENTS:
            done = True
            if turn_id:
                completed.add(turn_id)
    return done, completed, last_turn


def _is_done(tid):
    return _state(tid)[0]


def _last_terminal(tid):
    """Return (kind, turn_id) of the most recent terminal event, or ('', '')."""
    evs = [(k, t) for k, t in _events(tid) if k in TERMINAL_EVENTS]
    return evs[-1] if evs else ('', '')


def _last_messages(tid, n=3):
    f = _session_file(tid)
    if not f:
        raise SystemExit(f'thread not found: {tid}')
    out = []
    with open(f, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except Exception:
                continue
            p = d.get('payload') or {}
            if d.get('type') != 'response_item' or p.get('type') != 'message':
                continue
            if p.get('role') not in ('user', 'assistant'):
                continue
            txt = ''.join(c.get('text', '') for c in (p.get('content') or [])
                          if isinstance(c, dict))
            if txt.strip() and not any(m in txt for m in INJECT_MARKERS):
                out.append((p['role'], txt))
    return out[-n:]


def _list_from_index(count):
    """Read last `count` rows from session_index.jsonl; None when file missing."""
    idx = os.path.join(CODEX_HOME, 'session_index.jsonl')
    if not os.path.isfile(idx):
        return None, 0
    lines = open(idx, encoding='utf-8', errors='replace').readlines()[-count:]
    rows, bad = [], 0
    for line in lines:
        try:
            d = json.loads(line)
            rows.append((d.get('id'), d.get('thread_name')))
        except Exception:
            bad += 1
    return rows, bad


def _list_from_sessions(count):
    """Fallback: most recent session files by mtime, with id parsed from filename."""
    files = glob.glob(os.path.join(CODEX_HOME, 'sessions', '**', '*.jsonl'),
                      recursive=True)
    files = sorted(files, key=os.path.getmtime, reverse=True)[:count]
    rows = []
    for f in files:
        m = re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}', os.path.basename(f))
        tid = m.group(0) if m else ''
        name = ''
        try:
            with open(f, encoding='utf-8', errors='replace') as fh:
                first = json.loads(fh.readline())
                p = first.get('payload') or {}
                name = p.get('thread_name') or p.get('title') or ''
        except Exception:
            pass
        rows.append((tid, name or None))
    return rows


def _wait(tid, timeout=1800):
    done0, completed0, _ = _state(tid)
    t0 = time.time()
    if done0:
        result = 'aborted' if _last_terminal(tid)[0] == 'turn_aborted' else 'done'
    else:
        result = 'timeout'
        while time.time() - t0 < timeout:
            time.sleep(5)
            done, completed, _ = _state(tid)
            if done and (completed - completed0):
                kind, _ = _last_terminal(tid)
                result = 'aborted' if kind == 'turn_aborted' else 'done'
                break
    print(result)
    for role, txt in _last_messages(tid, 2):
        print(role, txt)
    if result == 'timeout':
        raise SystemExit(2)
    if result == 'aborted':
        raise SystemExit(3)


def _list(count):
    rows, bad = _list_from_index(count)
    if rows is None or (not rows and bad):
        rows = _list_from_sessions(count)
        print('[info] session_index.jsonl not found or empty; '
              f'scanned sessions/ ({len(rows)} rows)', file=sys.stderr)
    for tid, name in rows:
        print(tid, name)
    if bad:
        print(f'[warn] skipped {bad} invalid line(s)', file=sys.stderr)


def _app_tools_pipes():
    """List Codex desktop app-tools named pipes (empty on non-Windows / not running)."""
    try:
        return sorted(n for n in os.listdir(PIPE_DIR) if n.startswith(PIPE_PREFIX))
    except OSError:
        return []


def _cdp_button_count(ws_url, websockets):
    """Read-only count of visible approval buttons on one CDP page; never clicks."""
    expr = ("[...document.querySelectorAll('button')]"
            ".filter(b=>/允许一次|拒绝|总是允许|Approve|Allow|Deny/i.test(b.textContent||''))"
            ".length")
    async def _eval():
        async with websockets.connect(ws_url, max_size=50_000_000) as ws:
            await ws.send(json.dumps({
                'id': 1, 'method': 'Runtime.evaluate',
                'params': {'expression': expr, 'returnByValue': True},
            }))
            while True:
                r = json.loads(await ws.recv())
                if r.get('id') == 1:
                    v = ((r.get('result') or {}).get('result') or {}).get('value')
                    return int(v or 0)
    return asyncio.run(asyncio.wait_for(_eval(), timeout=3))


def _cdp_probe(url=CDP_URL, check_buttons=True):
    """Read-only CDP probe: returns (ok: bool, detail: str)."""
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            targets = json.loads(r.read().decode('utf-8', 'replace'))
    except Exception as e:
        return False, f'unavailable ({type(e).__name__})'
    pages = [t for t in targets
             if isinstance(t, dict) and t.get('type') == 'page'
             and t.get('webSocketDebuggerUrl')]
    unit = 'page' if len(pages) == 1 else 'pages'
    if not check_buttons or not pages:
        return True, f'ok ({len(pages)} {unit})'
    try:
        import websockets
    except ImportError:
        return True, f'ok ({len(pages)} {unit}, approvals N/A: websockets MISSING)'
    total = None
    for p in pages[:3]:
        try:
            n = _cdp_button_count(p['webSocketDebuggerUrl'], websockets)
            total = (total or 0) + n
        except Exception:
            pass
    if total is None:
        return True, f'ok ({len(pages)} {unit}, approvals N/A: CDP eval failed)'
    return True, f'ok ({len(pages)} {unit}, {total} approval buttons)'


def _wb_probe():
    """Resolve WorkBuddy MCP config via wb_mcp.py rules; return (config, url, tcp_ok)."""
    cfg = os.environ.get('WB_MCP_CONFIG', '').strip()
    url = ''
    if cfg and os.path.isfile(cfg):
        try:
            with open(cfg, encoding='utf-8') as f:
                url = json.load(f)['mcpServers']['local_threads_management']['url']
        except Exception:
            url = ''
    else:
        path = os.path.join(HERE, 'wb_mcp.py')
        if os.path.isfile(path):
            try:
                spec = importlib.util.spec_from_file_location('wb_mcp_probe', path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                cfg, url = mod.CONFIG or '', mod.URL or ''
            except BaseException:
                pass
    if not url:
        return cfg, '', None
    p = urlsplit(url)
    if not p.hostname or not p.port:
        return cfg, url, False
    try:
        with socket.create_connection((p.hostname, p.port), timeout=1.5):
            return cfg, url, True
    except OSError:
        return cfg, url, False


def _doctor():
    print('python', sys.version.split()[0])
    n = node()
    print('node', n)
    ch_ok = os.path.isdir(CODEX_HOME)
    print('codex_home', CODEX_HOME, 'ok' if ch_ok else 'MISSING (set CODEX_HOME)')
    lt = latest_thread()
    print('latest_thread', lt)
    try:
        import websockets
        print('websockets', getattr(websockets, '__version__', 'installed'))
    except ImportError:
        print('websockets MISSING (python -m pip install websockets)')
    _pol = ('dry-run' if os.environ.get('APPROVE_DRY_RUN') in ('1', 'true', 'yes')
            else ('auto' if os.environ.get('APPROVE_AUTO') in ('1', 'true', 'yes')
                  else 'manual'))
    _bind = os.environ.get('APPROVE_THREAD_TITLE') or os.environ.get('APPROVE_THREAD_ID') or ''
    print('approve_policy', _pol, ('bind=' + _bind) if _bind else 'unbound')
    pipes = _app_tools_pipes()
    print('app_tools_pipe',
          f'ok ({len(pipes)}: {pipes[0]})' if pipes
          else 'MISSING (start Codex desktop)')
    cdp_ok, cdp_detail = _cdp_probe()
    cdp_port = urlsplit(CDP_URL).port or 9335
    print(f'cdp {cdp_port}',
          cdp_detail if cdp_ok else f'{cdp_detail} (start Codex Usage Monitor)')
    cfg, url, port_ok = _wb_probe()
    if cfg and url:
        print('wb_mcp_config', cfg, 'ok', url)
        p = urlsplit(url)
        print('wb_mcp_endpoint', f'{p.hostname}:{p.port}',
              'tcp-ok (MCP handshake not probed)' if port_ok
              else 'MISSING (start WorkBuddy desktop)')
    elif cfg:
        print('wb_mcp_config', cfg,
              'MISSING (invalid mcpServers.local_threads_management.url)')
    else:
        print('wb_mcp_config MISSING (set WB_MCP_CONFIG to host-http-mcp.json)')
    blockers = []
    if not ch_ok:
        blockers.append('codex_home')
    if not pipes:
        blockers.append('app_tools_pipe')
    if lt == 'local':
        blockers.append('latest_thread (no sessions)')
    if n == 'node' and not shutil.which('node'):
        blockers.append('node')
    print('ready_to_dispatch', 'yes' if not blockers else 'no: ' + ', '.join(blockers))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(0)
    cmd = sys.argv[1]
    if cmd == 'new':
        title, prompt = sys.argv[2], sys.argv[3]
        call('create_thread',
             {'title': title, 'prompt': prompt,
              'target': {'type': 'projectless',
                         'directoryName': title[:30] or 'task'}},
             sys.argv[4] if len(sys.argv) > 4 else latest_thread())
    elif cmd == 'send':
        args = {'threadId': sys.argv[2], 'hostId': 'local',
                'prompt': sys.argv[3]}
        if len(sys.argv) > 4:
            args['model'] = sys.argv[4]
        if len(sys.argv) > 5:
            args['thinking'] = sys.argv[5]
        call('send_message_to_thread', args, sys.argv[2])
    elif cmd == 'status':
        print('done' if _is_done(sys.argv[2]) else 'running')
    elif cmd == 'wait':
        _wait(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 1800)
    elif cmd == 'read':
        n = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        for role, txt in _last_messages(sys.argv[2], n):
            print(role, txt, '---')
    elif cmd == 'list':
        _list(int(sys.argv[2]) if len(sys.argv) > 2 else 10)
    elif cmd == 'doctor':
        _doctor()
    else:
        print(__doc__)
