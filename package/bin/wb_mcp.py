import json, urllib.request, sys
import os,glob
_cands=[os.environ.get('WB_MCP_CONFIG','')]+glob.glob(os.path.expanduser(r'~\**\host-http-mcp.json'),recursive=True)
_cfg_path=next((c for c in _cands if c and os.path.exists(c)),None)
if not _cfg_path: raise SystemExit('host-http-mcp.json not found; set WB_MCP_CONFIG')
cfg=json.load(open(_cfg_path))['mcpServers']['local_threads_management']
url=cfg['url']; headers=dict(cfg.get('headers') or {})
headers.update({'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
def rpc(method, params=None, id=1):
    body=json.dumps({"jsonrpc":"2.0","id":id,"method":method,"params":params or {}}).encode()
    req=urllib.request.Request(url,data=body,headers=headers)
    with urllib.request.urlopen(req,timeout=30) as r:
        return r.read().decode()
if __name__=='__main__':
    print(rpc('initialize',{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"muse","version":"1"}})[:2000])
    print(rpc('tools/list',{},2)[:6000])
