import subprocess, json, os, sys, threading, time
sys.stdout.reconfigure(encoding='utf-8',errors='replace')
tid=sys.argv[1]
env=dict(os.environ); env.setdefault('CODEX_HOME',os.path.expanduser(r'~\.codex'))
import glob
exe=sorted(glob.glob(os.path.expanduser(r'~\AppData\Local\OpenAI\Codex\bin\*\codex.exe')))[-1]
p=subprocess.Popen([exe,'app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,text=True,encoding='utf-8',errors='replace',bufsize=1)
msgs=[]
def reader():
    for line in p.stdout:
        print(line.strip()[:500]); msgs.append(line)
t=threading.Thread(target=reader,daemon=True); t.start()
def send(obj):
    p.stdin.write(json.dumps(obj)+'\n'); p.stdin.flush()
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"muse","version":"1"}}})
time.sleep(2)
send({"jsonrpc":"2.0","method":"initialized","params":{}})
send({"jsonrpc":"2.0","id":2,"method":"thread/unarchive","params":{"threadId":tid}})
time.sleep(3)
send({"jsonrpc":"2.0","id":3,"method":"thread/resume","params":{"threadId":tid}})
time.sleep(3)
send({"jsonrpc":"2.0","id":4,"method":"thread/compact/start","params":{"threadId":tid}})
deadline=time.time()+120
while time.time()<deadline:
    if any('item/completed' in m and 'contextCompaction' in m for m in msgs): break
    if any('"id":4' in m and 'error' in m for m in msgs): break
    time.sleep(1)
send({"jsonrpc":"2.0","id":5,"method":"thread/unsubscribe","params":{"threadId":tid}})
time.sleep(2)
p.terminate()
print('DONE', any('contextCompaction' in m for m in msgs))
