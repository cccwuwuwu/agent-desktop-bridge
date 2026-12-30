---
name: windows_desktop
description: Dispatch tasks to Windows Codex / WorkBuddy desktop apps without UI clicking. Use when asked to create or continue Codex/WorkBuddy tasks, approve prompts, or compact threads. One-command entry dispatch.py in package/.
---

# Windows desktop dispatch

Local package: `package/` (install with `package/install.ps1`).
Entry point: `python dispatch.py new "title" "task"` /
`python dispatch.py send <threadId> "message" [model] [thinking]`.
Approvals manual by default; APPROVE_AUTO=1 auto-clicks, APPROVE_DRY_RUN=1 reports only, APPROVE_THREAD_ID binds thread (CDP 9335 + websockets).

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
- Compact externally (target idle only): app-tools
  `set_thread_archived(true)` -> independent app-server stdio
  initialize / thread/unarchive / thread/resume / thread/compact/start,
  wait for contextCompaction completed, unsubscribe; then
  `set_thread_archived(false)` + deep link to restore the list entry.
  Sending "/compact" as a message does not compact.
  Keep failure recovery so a thread is never left archived.
- Approvals: writing outside the workspace needs two approvals
  (file-level, then directory-level); click repeatedly until no dialog.
  DOM click on the allow button via monitor CDP works.
- Projectless folder: Settings > General > folder for chats outside
  projects; point it at a writable drive if needed.
- Controlling other desktop apps: codex-desktop-bridge (JeremiahM37).
  Its `run_task` locks input and stalls approvals; not for creating tasks.

app-tools is an internal interface; desktop updates may change it.

## WorkBuddy

- Built-in `local_threads_management` MCP-over-HTTP, random 127.0.0.1
  port; config `<wb-env>/host-http-mcp.json` (url + Bearer, rotates;
  never print the token).
- Tools: `create`, `send_message` (model + thinking), `wait`, `read`,
  `list`, `list_models`. Client: `package/bin/wb_mcp.py`.
- Dead ends: wbipc pipe has no session methods; assistant remote channel
  is Tencent IM SDK, not WeCom bot WebSocket; mouse simulation is
  Computer Use.
