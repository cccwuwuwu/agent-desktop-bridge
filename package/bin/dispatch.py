# One-command dispatch to Codex desktop. Usage:
#   python dispatch.py new "title" "prompt"
#   python dispatch.py send <threadId> "prompt" [model] [thinking]
# Approvals are auto-clicked in background (needs monitor CDP 9335).
import json, os, re, subprocess, sys, tempfile, threading, time, glob
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))

def node():
    c = sorted(glob.glob(os.path.expanduser(
        r'~\AppData\Local\OpenAI\Codex\runtimes\**\node.exe'), recursive=True))
    return c[-1] if c else 'node'

def approve_loop(stop):
    while not stop.is_set():
        try:
            subprocess.run([sys.executable, os.path.join(HERE, 'approve.py')],
                           capture_output=True, timeout=120)
        except Exception:
            pass
        time.sleep(5)

def latest_thread():
    home = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))
    files = glob.glob(os.path.join(home, 'sessions', '**', '*.jsonl'),
                      recursive=True)
    if not files:
        return 'local'
    name = os.path.basename(max(files, key=os.path.getmtime))
    m=re.search(r'[0-9a-f]{8}-[0-9a-f-]{27,}',name)
    return m.group(0) if m else 'local'

def call(tool, args, source):
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False,
                                     encoding='utf-8') as f:
        json.dump(args, f, ensure_ascii=False)
        path = f.name
    stop = threading.Event()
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
        try: os.unlink(path)
        except OSError: pass

# --- status / wait / read / list / doctor (appended commands) ---
def _session_file(tid):
    home = os.environ.get('CODEX_HOME', os.path.expanduser(r'~\.codex'))
    fs = glob.glob(os.path.join(home, 'sessions', '**', f'*{tid}*.jsonl'),
                   recursive=True)
    return fs[0] if fs else None

def _last_messages(tid, n=3):
    f = _session_file(tid)
    if not f:
        return []
    out = []
    for line in open(f, encoding='utf-8', errors='replace'):
        try:
            d = json.loads(line)
        except Exception:
            continue
        p = d.get('payload', {})
        if p.get('type') == 'message' and p.get('role') in ('user', 'assistant'):
            txt = ''.join(c.get('text', '') for c in p.get('content', []))
            if txt and 'AGENTS.md instructions' not in txt and '<environment_context>' not in txt:
                out.append((p['role'], txt))
    return out[-n:]

def _is_done(tid):
    f = _session_file(tid)
    if not f:
        raise SystemExit(f'thread not found: {tid}')
    last = None
    for line in open(f, encoding='utf-8', errors='replace'):
        if 'task_started' in line:
            last = 'running'
        elif 'task_complete' in line or 'turn_aborted' in line:
            last = 'done'
    return last == 'done'

if __name__ == '__main__':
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
        tid=sys.argv[2]; t0=time.time()
        while not _is_done(tid) and time.time()-t0 < 1800:
            time.sleep(5)
        print('done' if _is_done(tid) else 'timeout')
        for role,txt in _last_messages(tid,2): print(role,txt)
    elif cmd == 'read':
        for role,txt in _last_messages(sys.argv[2],5): print(role,txt,'---')
    elif cmd == 'list':
        home=os.environ.get('CODEX_HOME',os.path.expanduser(r'~\.codex'))
        idx=os.path.join(home,'session_index.jsonl')
        if os.path.exists(idx):
            for l in open(idx,encoding='utf-8',errors='replace').readlines()[-10:]:
                try:
                    d=json.loads(l); print(d.get('id'),d.get('thread_name'))
                except Exception: continue
    elif cmd == 'doctor':
        print('node',node())
        print('codex_home',os.environ.get('CODEX_HOME',os.path.expanduser(r'~\.codex')))
        print('latest_thread',latest_thread())
        import urllib.request
        try:
            urllib.request.urlopen('http://127.0.0.1:9335/json/list',timeout=3)
            print('cdp 9335 ok')
        except Exception as e:
            print('cdp 9335 unavailable',e)
    else:
        print(__doc__)

