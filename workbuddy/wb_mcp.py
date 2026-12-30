"""Minimal client for WorkBuddy desktop local_threads_management MCP."""
import json, os, urllib.request
import glob
_cands=[os.environ.get("WB_MCP_CONFIG","")]+glob.glob(os.path.expanduser(r"~\**\host-http-mcp.json"),recursive=True)
CONFIG=next((c for c in _cands if c and os.path.exists(c)),"")
_cfg = json.load(open(CONFIG))["mcpServers"]["local_threads_management"]
URL = _cfg["url"]
HEADERS = dict(_cfg.get("headers") or {})
HEADERS.update({"Content-Type": "application/json",
                "Accept": "application/json, text/event-stream"})

def rpc(method, params=None, id=1):
    body = json.dumps({"jsonrpc": "2.0", "id": id, "method": method,
                       "params": params or {}}).encode()
    req = urllib.request.Request(URL, data=body, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())

def call(name, args):
    return rpc("tools/call", {"name": name, "arguments": args}, 3)
