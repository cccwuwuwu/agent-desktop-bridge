# Reference implementation: WorkBuddy desktop local_threads_management MCP client.
# Config resolution priority (first existing wins):
#   1. WB_MCP_CONFIG env var
#   2. Explicit D-drive / workspace paths (D:\Agent\workbuddy\wb-env\host-http-mcp.json, etc.)
#   3. Scoped globs under D:\Agent and ~\.workbuddy / ~\AppData
# Avoids a full recursive home-directory scan (~44-52s on this machine).
import glob
import json
import os
import urllib.request

CONFIG = ''
_CANDIDATES = []
_env = os.environ.get('WB_MCP_CONFIG', '').strip()
if _env:
    _CANDIDATES.append(_env)
_CANDIDATES += [
    r'D:\Agent\workbuddy\wb-env\host-http-mcp.json',
    r'D:\Agent\workbuddy\**\host-http-mcp.json',
    os.path.expanduser(r'~\.workbuddy\**\host-http-mcp.json'),
    os.path.expanduser(r'~\AppData\**\host-http-mcp.json'),
]
for _pat in _CANDIDATES:
    _hits = sorted(glob.glob(_pat, recursive=True)) if any(ch in _pat for ch in '*?') else ([_pat] if os.path.exists(_pat) else [])
    for _p in _hits:
        if os.path.isfile(_p):
            CONFIG = _p
            break
    if CONFIG:
        break
if not CONFIG:
    raise SystemExit('host-http-mcp.json not found; set WB_MCP_CONFIG to its full path')

with open(CONFIG, encoding='utf-8') as _f:
    _cfg = json.load(_f)['mcpServers']['local_threads_management']
URL = _cfg['url']
HEADERS = dict(_cfg.get('headers') or {})
HEADERS.update({'Content-Type': 'application/json',
                'Accept': 'application/json, text/event-stream'})


def rpc(method, params=None, id=1):
    body = json.dumps({'jsonrpc': '2.0', 'id': id, 'method': method,
                       'params': params or {}}).encode()
    req = urllib.request.Request(URL, data=body, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def call(name, args):
    return rpc('tools/call', {'name': name, 'arguments': args}, 3)


if __name__ == '__main__':
    print('config', CONFIG)
    print(rpc('initialize', {'protocolVersion': '2025-03-26',
                             'capabilities': {},
                             'clientInfo': {'name': 'bridge-reference', 'version': '1'}}))
    print(rpc('tools/list', {}, 2))
