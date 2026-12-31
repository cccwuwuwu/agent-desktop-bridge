# Reference implementation: safe Codex approval helper via monitor CDP (127.0.0.1:9335).
#
# Default behavior is REPORT ONLY (manual approval): nothing is clicked unless
# APPROVE_AUTO=1 is explicitly set. Optional thread-level binding, checked
# against the approval page text before any click:
#   APPROVE_THREAD_TITLE=<title>   recommended: the real dialog shows the
#                                  conversation TITLE (not its UUID), so bind
#                                  on the title substring.
#   APPROVE_THREAD_ID=<uuid>       legacy: matches an 8-char UUID prefix, which
#                                  the real dialog does NOT expose -> always
#                                  'skipped'. Kept for symmetry only.
# APPROVE_DRY_RUN=1 always reports 'dry-run' without clicking, even if
# APPROVE_AUTO=1.
#
# Env:
#   APPROVE_AUTO=1             allow clicking (default: off)
#   APPROVE_DRY_RUN=1          never click; report 'dry-run'
#   APPROVE_THREAD_TITLE=str   only click when page text contains this title
#   APPROVE_THREAD_ID=uuid     only click when page text contains the 8-char prefix
#   APPROVE_CDP_URL=...        override http://127.0.0.1:9335/json/list
#   APPROVE_MAX_LOOPS=6        scan rounds (default 6)
#   APPROVE_INTERVAL=15        seconds between rounds (default 15)
# Usage: approve.py [--once]
import asyncio
import json
import os
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
try:
    import websockets
except ImportError:
    raise SystemExit(
        'missing dependency: websockets (install: python -m pip install websockets)'
    )

CDP_URL = os.environ.get('APPROVE_CDP_URL', 'http://127.0.0.1:9335/json/list')
AUTO = os.environ.get('APPROVE_AUTO', '') in ('1', 'true', 'True', 'yes')
DRY_RUN = os.environ.get('APPROVE_DRY_RUN', '') in ('1', 'true', 'True', 'yes')
THREAD_ID = os.environ.get('APPROVE_THREAD_ID', '').strip()
THREAD_TITLE = os.environ.get('APPROVE_THREAD_TITLE', '').strip()
ONCE = '--once' in sys.argv[1:]
MAX_LOOPS = 1 if ONCE else int(os.environ.get('APPROVE_MAX_LOOPS', '6'))
INTERVAL = float(os.environ.get('APPROVE_INTERVAL', '15'))

# The real approval dialog renders TWO '允许一次' buttons: a zero-size ghost
# node (React leftover, w=0/h=0 at 0,0) followed by the real clickable one. A
# plain find() hits the ghost first and its .click() is a no-op, so require a
# non-zero bounding box (the real button is ~90x28).
FIND_EXPR = """(()=>{
  const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('允许一次')&&x.getBoundingClientRect().width>0);
  if(!b) return {found:false};
  return {found:true, text: document.body ? document.body.innerText.slice(0,20000) : ''};
})()"""
CLICK_EXPR = """(()=>{
  const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('允许一次')&&x.getBoundingClientRect().width>0);
  if(!b) return 'none';
  b.click();
  return 'clicked';
})()"""


def binding_decision(text):
    """Return 'ok' or a 'skipped: ...' reason given the approval page text."""
    if THREAD_TITLE and THREAD_TITLE not in text:
        return f'skipped: thread mismatch (title {THREAD_TITLE!r} not on page)'
    if THREAD_ID and THREAD_ID[:8] not in text:
        return f'skipped: thread mismatch ({THREAD_ID[:8]} not on page)'
    return 'ok'


async def evaluate(ws, expr):
    await ws.send(json.dumps({
        'id': 1,
        'method': 'Runtime.evaluate',
        'params': {'expression': expr, 'returnByValue': True},
    }))
    while True:
        r = json.loads(await ws.recv())
        if r.get('id') == 1:
            return r.get('result', {}).get('result', {}).get('value')


async def scan_once():
    try:
        data = json.load(urllib.request.urlopen(CDP_URL, timeout=5))
    except Exception as e:
        return f'cdp unavailable: {e}'
    pages = [t for t in data
             if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
    for page in pages:
        try:
            async with websockets.connect(page['webSocketDebuggerUrl'],
                                          max_size=50_000_000) as w:
                found = await evaluate(w, FIND_EXPR)
                if not found or not found.get('found'):
                    continue
                decision = binding_decision(found.get('text', ''))
                if decision != 'ok':
                    return decision
                if DRY_RUN:
                    return 'dry-run'
                if not AUTO:
                    return 'manual: approval found (set APPROVE_AUTO=1 to click)'
                return await evaluate(w, CLICK_EXPR)
        except Exception as e:
            print(f'cdp page error: {type(e).__name__}: {e}')
            continue
    return 'none'


for i in range(MAX_LOOPS):
    result = asyncio.run(scan_once())
    print(result)
    if result in ('none', 'dry-run') or result.startswith(('manual:', 'skipped:', 'cdp unavailable')):
        break
    if result == 'clicked':
        # After a click, re-scan only if there may be a second approval dialog.
        time.sleep(INTERVAL)
    else:
        break
