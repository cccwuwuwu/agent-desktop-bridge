[中文](README.md) | [English](README.en.md)

# agent-desktop-bridge

Dispatch tasks to Windows desktop AI apps (Codex / WorkBuddy) from an
external program and read replies, without clicking the UI.
Both directions expose a symmetric seven-command loop; runs locally as
plain command-line scripts.

## Quick start

Requires: Codex / WorkBuddy desktop installed and signed in on Windows,
Python 3 available. Auto-approval additionally needs `websockets`
(the installer checks and reports it).

```powershell
git clone https://github.com/cccwuwuwu/agent-desktop-bridge
cd agent-desktop-bridge
powershell -ExecutionPolicy Bypass -File package\install.ps1
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py doctor
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py new "Title" "Task"
```

Symmetric commands (run from `%USERPROFILE%\.agent-desktop-bridge\`):

| Command | Codex: `dispatch.py` | WorkBuddy: `wb_dispatch.py` |
|---|---|---|
| create | `new "title" "task" [sourceThreadId]` | `new "title" "task" [cwd] [model]` |
| continue | `send <threadId> "message" [model] [thinking]` | `send <threadId> "message" [model] [thinking]` |
| status | `status <threadId>` → `done` / `running` | `status <threadId>` → `done` / `running` / `failed` |
| wait | `wait <threadId> [timeout_seconds]` | `wait <threadId> [timeout_ms]` (fractions = seconds) |
| result | `read <threadId> [count]` | `read <threadId> [count]` |
| list | `list [count]` | `list [count]` |
| doctor | `doctor` | `doctor` |

`doctor` reports readiness in one screen: Python / Node / `CODEX_HOME` /
`latest_thread` / `websockets` / `approve_policy` / `app_tools_pipe` /
CDP page count and read-only approval button count / WB MCP config and port,
plus `ready_to_dispatch yes|no: <blockers>`.
`dispatch.py list` falls back to scanning `sessions/**/*.jsonl` when
`session_index.jsonl` is missing or contains only invalid lines.
Failure visibility: `new` / `send` exit 1 on JSON-RPC errors or
`result.success:false`; `wait` exits 0 on success, 2 on `timeout`,
3 on `aborted`; `wb_dispatch.py wait` also exits 3 on failed/cancelled turns.

Approvals are manual by default; `APPROVE_AUTO=1` enables auto-click,
`APPROVE_DRY_RUN=1` only reports (overrides auto). `APPROVE_THREAD_TITLE=<title>`
binds to a conversation (recommended: the real dialog shows the title, not the
UUID); legacy `APPROVE_THREAD_ID` (8-char UUID prefix) usually never matches
because the dialog does not expose the UUID. Both need CDP 9335 + websockets.

## How it works

### Codex desktop

- New task: internal app-tools named pipe `\\.\pipe\codex-app-tools-<guid>`,
  4-byte little-endian length prefix + JSON-RPC `tools/call`, tool
  `create_thread` with `target: {type: "projectless", directoryName}`.
  Desktop-owned thread: input unlocked, approvals pop normally.
  Deep link `codex://threads/<id>` refreshes the list.
- Continue with model/thinking: same pipe, `send_message_to_thread`.
  No fork, no restart. Same-model continue also via official `codex queue`.
- External compaction: `package/bin/codex_compact.py <threadId> [--dry-run]
  [--no-archive] [--timeout 120]`. Archive via app-tools, restore in an
  independent app-server, `thread/compact/start`, then a `finally` block
  ALWAYS unarchives so a failure never leaves the thread archived.
  Completion is matched by JSON-RPC response id and structured
  `item/completed` (`contextCompaction`), not fixed sleeps or substring scans.
  Archive/unarchive goes through `app_call.mjs` (Node named pipe; Windows
  Python has no AF_UNIX) and checks `result.success`.
  Override paths with `CODEX_EXE` / `APP_SERVER_EXE` / `CODEX_HOME`.
- Writing outside the workspace needs two approvals (file, then directory).
- Other desktop apps:
  [codex-desktop-bridge (JeremiahM37)](https://github.com/JeremiahM37/codex-desktop-bridge)
  ([backup fork](https://github.com/cccwuwuwu/codex-desktop-bridge)).
  Its `run_task` locks input and stalls approvals; not for creating tasks.

app-tools is internal; desktop updates may change the protocol.
Path resolution prefers `CODEX_HOME` (default `~\.codex`) and its parent,
then falls back to `~\AppData\Local\OpenAI\Codex`.

### WorkBuddy desktop

- Built-in `local_threads_management` MCP-over-HTTP, random 127.0.0.1 port,
  config `<wb-env>/host-http-mcp.json` (url + Bearer, rotates).
  Config search priority: `WB_MCP_CONFIG` → scoped D-drive/workspace paths →
  scoped globs under `~\.workbuddy` / `~\AppData`; no full recursive home scan.
- Tools: `create`, `send_message`, `wait`, `read`, `list`, `list_models`.
  One-command dispatcher: `package/bin/wb_dispatch.py`.
  Minimal protocol probe: `package/bin/wb_mcp.py`.
- Dead ends: wbipc has no session methods; assistant channel is Tencent
  IM SDK, not WeCom bot WebSocket; mouse simulation is just Computer Use.

## Layout and tests

- `package/` installer + scripts (dispatch / wb_dispatch / approve / compact / probes)
- `skill/windows-desktop-SKILL.md` full operating skill
- `codex/`, `workbuddy/` minimal clients
- `tests/` offline regression suite, no desktop app required:

```powershell
python -m unittest discover -s tests
```

The default environment skips mock CDP cases requiring `websockets`;
set `BRIDGE_TEST_DEPS` to a site-packages directory containing it to run all.

## License

MIT. Internal interfaces for personal automation; mind each app's terms.
