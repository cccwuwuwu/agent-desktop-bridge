---
name: windows_desktop
description: Dispatch tasks to Windows Codex / WorkBuddy desktop apps without UI clicking. Use when asked to create or continue Codex/WorkBuddy tasks, approve prompts, or compact threads. One-command symmetric entry points dispatch.py and wb_dispatch.py in package/.
---

# Windows desktop dispatch

Local package: `package/` (install with `package/install.ps1`).
Entry points (both have `new / send / status / wait / read / list / doctor`):

- Codex: `python dispatch.py new "title" "task"` /
  `python dispatch.py send <threadId> "message" [model] [thinking]`
- WorkBuddy: `python wb_dispatch.py new "title" "task"` /
  `python wb_dispatch.py send <threadId> "message" [model] [thinking]`

Run `doctor` first to confirm `ready_to_dispatch yes`.
Approvals manual by default; APPROVE_AUTO=1 auto-clicks, APPROVE_DRY_RUN=1
reports only (overrides auto). Bind with APPROVE_THREAD_TITLE=<title>
(recommended: the real dialog shows the title, not the UUID); legacy
APPROVE_THREAD_ID (UUID prefix) usually never matches. CDP 9335 + websockets.
`websockets` is not required for dispatch itself.

## Codex

- New task: app-tools named pipe `\\.\pipe\codex-app-tools-<guid>`,
  4-byte little-endian length prefix + JSON-RPC `tools/call`,
  tool `create_thread`, args `{title, prompt, target:{type:"projectless",
  directoryName}}`. Desktop-owned thread: input unlocked, approvals pop.
  Deep link `codex://threads/<id>` refreshes the desktop list.
- Continue: same pipe `send_message_to_thread` with optional
  `model` + `thinking`. No fork, no desktop restart.
  Same-model continue also works via official `codex queue`.
  Direct `thread/resume` is blocked by the desktop active-writer lock.
- Never dispatch via `codex exec` CLI (invisible session, client gates).
- Prompts: short, goal/what/why only, do not prescribe how.
- `status` / `wait` / `read` parse structured `event_msg` payloads with
  `turn_id`; `read` filters AGENTS.md / `<environment_context>` injection
  and does not truncate. `list` falls back to `sessions/**/*.jsonl` when
  `session_index.jsonl` is missing. Missing thread IDs fail explicitly.
  Exit codes: `new`/`send` 1 on failure; `wait` 0 done / 2 timeout / 3 aborted
  (same for `wb_dispatch.py wait` on failed turns).
- Compact externally (target idle only):
  `python codex_compact.py <threadId> --dry-run` first, then without dry-run.
  Flow: app-tools `set_thread_archived(true)` via `app_call.mjs` (Node pipe,
  checks `result.success`) -> independent app-server stdio
  initialize / thread/unarchive / thread/resume / thread/compact/start,
  wait for structured `item/completed` (`contextCompaction`), unsubscribe;
  `finally` calls `set_thread_archived(false)` + deep link to restore the
  list entry. Supports `--no-archive`, `--timeout`, `CODEX_EXE`,
  `APP_SERVER_EXE`. Sending "/compact" as a message does not compact.
- Approvals: writing outside the workspace needs two approvals
  (file-level, then directory-level); click repeatedly until no dialog.
  DOM click on the allow button via monitor CDP works.
- Projectless folder: Settings > General > folder for chats outside
  projects; point it at a writable drive if needed.
- Controlling other desktop apps: codex-desktop-bridge (JeremiahM37).
  Its `run_task` locks input and stalls approvals; not for creating tasks.
- Path resolution: `CODEX_HOME` (default `~\.codex`) and its parent first,
  then `~\AppData\Local\OpenAI\Codex`; backup `.previous` / `.backup`
  runtimes are skipped.

app-tools is an internal interface; desktop updates may change it.

## WorkBuddy

- Built-in `local_threads_management` MCP-over-HTTP, random 127.0.0.1
  port; config `<wb-env>/host-http-mcp.json` (url + Bearer, rotates;
  never print the token).
- Search priority: `WB_MCP_CONFIG` -> scoped D-drive/workspace paths ->
  scoped globs under `~\.workbuddy` / `~\AppData`. No recursive home scan.
- Tools: `create`, `send_message` (model + thinking), `wait`, `read`,
  `list`, `list_models`. Full dispatcher: `package/bin/wb_dispatch.py`;
  minimal probe: `package/bin/wb_mcp.py`.
- Dead ends: wbipc pipe has no session methods; assistant remote channel
  is Tencent IM SDK, not WeCom bot WebSocket; mouse simulation is
  Computer Use.

## Tests

`python -m unittest discover -s tests` (offline, no desktop app required).
