# One-command dispatch to Codex desktop. Usage:
#   python dispatch.py new "title" "prompt"
#   python dispatch.py send <threadId> "prompt" [model] [thinking]
# Approvals are auto-clicked in background (needs monitor CDP 9335).
import json, os, subprocess, sys, tempfile, threading, time, glob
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
    return name.rsplit('-', 5)[-5] + '-' + '-'.join(name[:-6].split('-')[-4:]) if False else name[25:-6]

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
    else:
        print(__doc__)
