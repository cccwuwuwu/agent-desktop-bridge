import json, urllib.request, sys
cfg=json.load(open(r'D:\Agent\workbuddy\wb-env\host-http-mcp.json'))['mcpServers']['local_threads_management']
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
