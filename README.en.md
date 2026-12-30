[中文](README.md) | [English](README.en.md)

# agent-desktop-bridge

Dispatch tasks to Windows desktop AI apps (Codex / WorkBuddy) from an
external program and read replies, without clicking the UI.
Runs locally as plain command-line scripts.

## Quick start

Requires: Codex / WorkBuddy desktop installed and signed in on Windows,
Python 3 available.

```powershell
git clone https://github.com/cccwuwuwu/agent-desktop-bridge
cd agent-desktop-bridge
powershell -ExecutionPolicy Bypass -File package\install.ps1
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py new "Title" "Task"
```

Continue an existing Codex thread:
`python dispatch.py send <threadId> "message" [model] [thinking]`

Approvals are manual by default; `APPROVE_AUTO=1` enables auto-click,
`APPROVE_DRY_RUN=1` only reports, `APPROVE_THREAD_ID` binds to a thread
(needs monitor CDP 9335 + websockets).

## How it works

### Codex desktop

- New task: internal app-tools named pipe `\\.\pipe\codex-app-tools-<guid>`,
  4-byte little-endian length prefix + JSON-RPC `tools/call`, tool
  `create_thread` with `target: {type: "projectless", directoryName}`.
  Desktop-owned thread: input unlocked, approvals pop normally.
  Deep link `codex://threads/<id>` refreshes the list.
- Continue with model/thinking: same pipe, `send_message_to_thread`.
  No fork, no restart. Same-model continue also via official `codex queue`.
- External compaction: archive, restore in an independent app-server,
  `thread/compact/start`, unarchive + deep link. See `codex_compact.py`.
- Writing outside the workspace needs two approvals (file, then directory).
- Other desktop apps:
  [codex-desktop-bridge (JeremiahM37)](https://github.com/JeremiahM37/codex-desktop-bridge)
  ([backup fork](https://github.com/cccwuwuwu/codex-desktop-bridge)).
  Its `run_task` locks input and stalls approvals; not for creating tasks.

app-tools is internal; desktop updates may change the protocol.

### WorkBuddy desktop

- Built-in `local_threads_management` MCP-over-HTTP, random 127.0.0.1 port,
  config `<wb-env>/host-http-mcp.json` (url + Bearer, rotates).
- Tools: `create`, `send_message`, `wait`, `read`, `list`, `list_models`.
  Client: `package/bin/wb_mcp.py`.
- Dead ends: wbipc has no session methods; assistant channel is Tencent
  IM SDK, not WeCom bot WebSocket; mouse simulation is just Computer Use.

## Layout

- `package/` installer + scripts
- `skill/windows-desktop-SKILL.md` full operating skill
- `codex/`, `workbuddy/` minimal clients

## License

MIT. Internal interfaces for personal automation; mind each app's terms.
