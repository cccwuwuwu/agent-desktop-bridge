# Symmetric one-command dispatch to WorkBuddy desktop via local_threads_management MCP.
#
# Usage:
#   python wb_dispatch.py new <title> <prompt> [cwd] [model]
#   python wb_dispatch.py send <threadId> <prompt> [model] [thinking]
#   python wb_dispatch.py status <threadId>
#   python wb_dispatch.py wait <threadId> [timeout_ms]
#   python wb_dispatch.py read <threadId> [count]
#   python wb_dispatch.py list [count]
#   python wb_dispatch.py doctor
#
# Config is resolved by wb_mcp.py (WB_MCP_CONFIG -> scoped D:/~/ paths).
import importlib.util
import json
import os
import sys
import urllib.error

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))


def _wb_mcp():
    path = os.path.join(HERE, 'wb_mcp.py')
    if not os.path.isfile(path):
        raise SystemExit(f'wb_mcp.py not found next to wb_dispatch.py: {path}')
    try:
        spec = importlib.util.spec_from_file_location('wb_mcp_client', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except SystemExit as e:
        raise SystemExit(f'workbuddy MCP config unavailable: {e}')
    except (OSError, ValueError, KeyError) as e:
        raise SystemExit(f'workbuddy MCP config invalid: {type(e).__name__}: {e}')


def tool(client, name, arguments, rid=10):
    """Call an MCP tool and return its structuredContent (or parsed text content)."""
    try:
        resp = client.rpc('tools/call', {'name': name, 'arguments': arguments}, rid)
    except urllib.error.URLError as e:
        raise SystemExit(f'workbuddy MCP unreachable: {e.reason}')
    except Exception as e:
        raise SystemExit(f'workbuddy MCP error: {type(e).__name__}: {e}')
    if resp.get('error'):
        raise SystemExit(f'workbuddy MCP error: {resp["error"]}')
    result = resp.get('result') or {}
    if result.get('isError'):
        text = ' '.join(c.get('text', '') for c in (result.get('content') or [])
                        if isinstance(c, dict))
        raise SystemExit(f'workbuddy tool {name} failed: {text[:500]}')
    sc = result.get('structuredContent')
    if isinstance(sc, dict):
        return sc
    for c in (result.get('content') or []):
        if isinstance(c, dict) and c.get('type') == 'text':
            try:
                return json.loads(c.get('text', ''))
            except Exception:
                return {'text': c.get('text', '')}
    return result


def _status_of(data):
    latest = data.get('latestTurn') or {}
    st = str(latest.get('status') or '').lower()
    if latest.get('error') or st in ('failed', 'error', 'cancelled', 'aborted'):
        return 'failed'
    if st in ('completed', 'done', 'idle', 'succeeded'):
        return 'done'
    return 'running'


BAD_STATUSES = ('failed', 'error', 'cancelled', 'aborted')


def _wait_outcome(data):
    """Return (label, exit_code) for a wait response; 0 done, 2 timeout, 3 failed."""
    if data.get('timedOut'):
        return 'timeout', 2
    res = (data.get('results') or [{}])[0]
    st = str(res.get('status') or '').lower()
    if st in BAD_STATUSES:
        return st, 3
    return 'done', 0


def _cmd(client, argv):
    if len(argv) < 2:
        print(__doc__)
        return 0
    cmd = argv[1]
    if cmd == 'new':
        title, prompt = argv[2], argv[3]
        args = {'title': title, 'prompt': prompt}
        if len(argv) > 4 and argv[4]:
            args['cwd'] = argv[4]
        if len(argv) > 5 and argv[5]:
            args['model'] = argv[5]
        d = tool(client, 'create', args)
        print(json.dumps({k: d.get(k) for k in
                          ('threadId', 'turnId', 'title', 'admissionOutcome', 'cwd')
                          if k in d}, ensure_ascii=False))
    elif cmd == 'send':
        tid, prompt = argv[2], argv[3]
        args = {'thread_id': tid, 'prompt': prompt}
        if len(argv) > 4 and argv[4]:
            args['model'] = argv[4]
        if len(argv) > 5 and argv[5]:
            args['thinking'] = argv[5]
        d = tool(client, 'send_message', args)
        print(json.dumps({k: d.get(k) for k in
                          ('threadId', 'turnId', 'admissionOutcome')
                          if k in d}, ensure_ascii=False))
    elif cmd == 'status':
        d = tool(client, 'read', {'thread_id': argv[2], 'limit': 1})
        print(_status_of(d))
    elif cmd == 'wait':
        tid = argv[2]
        timeout_ms = int(float(argv[3]) * 1000) if len(argv) > 3 and float(argv[3]) < 1000 \
            else (int(argv[3]) if len(argv) > 3 else 180000)
        d = tool(client, 'wait', {'targets': [{'thread_id': tid}],
                                  'timeout_ms': timeout_ms})
        res = (d.get('results') or [{}])[0]
        label, code = _wait_outcome(d)
        print(label)
        if res.get('summary'):
            print('assistant', res['summary'])
        return code
    elif cmd == 'read':
        n = int(argv[3]) if len(argv) > 3 else 5
        d = tool(client, 'read', {'thread_id': argv[2], 'limit': n})
        for item in reversed(d.get('items') or []):
            txt = (item.get('text') or '').strip()
            if txt:
                print(item.get('role'), txt, '---')
    elif cmd == 'list':
        n = int(argv[2]) if len(argv) > 2 else 10
        d = tool(client, 'list', {'children_only': False, 'limit': n})
        for t in (d.get('threads') or [])[:n]:
            print(t.get('threadId'), t.get('title'), f'[{t.get("status")}]')
    elif cmd == 'doctor':
        print('python', sys.version.split()[0])
        print('wb_mcp_config', client.CONFIG, 'ok')
        print('wb_mcp_url', client.URL)
        try:
            init = client.rpc('initialize', {'protocolVersion': '2025-03-26',
                                             'capabilities': {},
                                             'clientInfo': {'name': 'wb_dispatch',
                                                            'version': '1'}})
            tools = (client.rpc('tools/list', {}, 2).get('result') or {}).get('tools') or []
        except urllib.error.URLError as e:
            raise SystemExit(f'workbuddy MCP unreachable: {e.reason}')
        except Exception as e:
            raise SystemExit(f'workbuddy MCP error: {type(e).__name__}: {e}')
        info = (init.get('result') or {}).get('serverInfo') or {}
        print('mcp_server', info.get('name', 'N/A'), info.get('version', 'N/A'))
        names = sorted(t.get('name', '') for t in tools)
        needed = ('create', 'list', 'read', 'send_message', 'wait')
        missing = [x for x in needed if x not in names]
        print('mcp_tools', len(names), 'ok' if not missing else f'MISSING {missing}')
        print('ready_to_dispatch', 'yes' if not missing else 'no')
    else:
        print(__doc__)
    return 0


if __name__ == '__main__':
    raise SystemExit(_cmd(_wb_mcp(), sys.argv))
