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
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
CODEX_HOME = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))
CDP_URL = os.environ.get('APPROVE_CDP_URL', 'http://127.0.0.1:9335/json/list')
TERMINAL_EVENTS = ('task_complete', 'turn_aborted')
INJECT_MARKERS = ('AGENTS.md instructions', '<environment_context>')


def node():
    c = sorted(glob.glob(os.path.expanduser(
        r'~\AppData\Local\OpenAI\Codex\runtimes\**\node.exe'), recursive=True))
    return c[-1] if c else 'node'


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
        print(r.stdout.strip() or r.stderr.strip())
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


def _doctor():
    print('python', sys.version.split()[0])
    print('node', node())
    print('codex_home', CODEX_HOME, 'ok' if os.path.isdir(CODEX_HOME) else 'MISSING')
    print('latest_thread', latest_thread())
    try:
        import websockets
        print('websockets', getattr(websockets, '__version__', 'installed'))
    except ImportError:
        print('websockets MISSING (python -m pip install websockets)')
    print('approve_policy', 'dry-run' if os.environ.get('APPROVE_DRY_RUN') in ('1', 'true', 'yes')
          else ('auto' if os.environ.get('APPROVE_AUTO') in ('1', 'true', 'yes') else 'manual'))
    try:
        urllib.request.urlopen(CDP_URL, timeout=3)
        print('cdp 9335 ok')
    except Exception as e:
        print('cdp 9335 unavailable', type(e).__name__, e)
    cfg = os.environ.get('WB_MCP_CONFIG', '')
    print('wb_mcp_config', cfg if cfg else 'N/A (set WB_MCP_CONFIG to enable)')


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
        tid = sys.argv[2]
        timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 1800
        done0, completed0, _ = _state(tid)
        t0 = time.time()
        if done0:
            result = 'done'
        else:
            result = 'timeout'
            while time.time() - t0 < timeout:
                time.sleep(5)
                done, completed, _ = _state(tid)
                if done and (completed - completed0):
                    result = 'done'
                    break
        print(result)
        for role, txt in _last_messages(tid, 2):
            print(role, txt)
        if result == 'timeout':
            raise SystemExit(2)
    elif cmd == 'read':
        n = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        for role, txt in _last_messages(sys.argv[2], n):
            print(role, txt, '---')
    elif cmd == 'list':
        count = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        idx = os.path.join(CODEX_HOME, 'session_index.jsonl')
        if not os.path.exists(idx):
            raise SystemExit(f'session_index.jsonl not found: {idx}')
        lines = open(idx, encoding='utf-8', errors='replace').readlines()[-count:]
        bad = 0
        for line in lines:
            try:
                d = json.loads(line)
                print(d.get('id'), d.get('thread_name'))
            except Exception:
                bad += 1
        if bad:
            print(f'[warn] skipped {bad} invalid line(s)', file=sys.stderr)
    elif cmd == 'doctor':
        _doctor()
    else:
        print(__doc__)
