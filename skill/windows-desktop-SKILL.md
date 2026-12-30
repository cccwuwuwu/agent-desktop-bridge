---
name: windows_desktop
description: Operate GUI apps on the user's China Mobile cloud PC visible desktop through official Computer Use over SSH. Use when user asks to open/click/type/screenshot Windows apps on the cloud PC, or delegate desktop GUI work there. Not for ordinary shell/file work (SSH directly) or web browsing (ego/browser).
---

# Windows desktop (cloud PC)

Connector: `~/workspace/custom-connectors/custom.windows-desktop/CONNECTOR.md`
Helper: `~/workspace/custom-connectors/custom.windows-desktop/bin/desktop.py`

## Workflow
1. `desktop.py guide` first in a session; follow official @oai/sky rules
   (list_apps -> exactly one window -> get_window -> activate -> observe ->
   act -> re-observe). Never reconstruct windows from guessed fields.
2. Prefer direct `js --code-file` (deterministic, no model turn). Use
   `run-task --prompt-file` only to delegate a whole GUI task to Windows
   Codex; it costs a model turn and upstream can fail — check structured
   toolCalls/isError, a "Done" claim is not evidence.
3. Native app approval: if blocked, report exact approval id; retry with
   `--allow-app <id>` only if user authorized that app/task.
4. Verify outcome from returned state/screenshot, not exit code. Helper
   auto-refreshes stale runtime config and releases after each call.
5. Desktop busy/locked/not logged in: report, don't kill locks or unlock.
   Lost connection = outcome uncertain: re-observe before repeating input.

## Dispatching Codex work (session-synced, user rule 2026-12-30)
- Channel: CF tunnel first (`<ssh-alias>`, <your-tunnel-host>). Helper
  auto-relaunches cloudflared access + restores /root/.ssh/config after VM
  restart. Tailscale only as fallback if CF unusable; never old Tailscale
  aliases by default.
- New task: `desktop.py run-task --prompt-file F` — creates a real Windows
  Codex thread; helper then deep-links `codex://threads/<id>` so the desktop
  recent list refreshes and opens it (list does not live-refresh upstream).
  Never use `codex exec` CLI to ask Codex (garbled Chinese, client gate,
  invisible/hung session).
- Continue an existing thread (any stored thread id, not only recent list):
  `desktop.py continue --thread-id <id> --prompt-file F` — uses official
  `codex queue` into the same thread, then deep-link opens it. No fork, no
  desktop close/restart (user rejected both). Busy thread queues to next turn.
  Direct thread/resume is blocked by desktop active-writer lock while the
  desktop app is open; do not use fork as workaround.
- Prompts to Codex/WorkBuddy: short, goal/what/why only, don't prescribe how.
- Continue with model/thinking override: `desktop.py continue --thread-id X
  --prompt-file F --model M --effort low|medium|high|xhigh` uses desktop
  app-tools named pipe `send_message_to_thread` (model+thinking fields,
  verified 2026-12-30). Plain continue uses codex queue (thread's own model).
- New task model/effort: `run-task --model M --effort low|medium|high|xhigh`
  (verified low 2026-12-30); omit to use desktop config default.
- WorkBuddy desktop dispatch (verified 2026-12-30): built-in
  local_threads_management MCP-over-HTTP on 127.0.0.1 random port; config
  <WORKDIR>\workbuddy\wb-env\host-http-mcp.json (url + Bearer, rotates each
  start, never print token). Tools: create/send_message (model+thinking)/
  wait/read/list/list_models. Helper <WORKDIR>\wb_mcp.py via CF tunnel SSH.
  No UI clicking, no CLI install. wbipc has no session methods; WeCom fake
  server does not work (assistant channel is Tencent IM SDK).
- Codex compact externally (verified 2026-12-31 by Codex hands-on test):
  app-tools set_thread_archived(true) -> independent app-server stdio
  initialize/thread/unarchive/thread/resume/thread/compact/start, wait
  contextCompaction completed, unsubscribe. Thread id unchanged, desktop
  reads result. /compact as message does NOT compact. codex-ipc pipe not
  present locally. Needs failure recovery so thread not left archived;
  only when target idle.
  After compact, desktop UI may still show archived: call app-tools
  set_thread_archived(false) then deep-link open to restore list entry.
- Prefer app-tools create_thread for new Codex tasks (verified 2026-12-31):
  args {title,prompt,target:{type:"projectless",directoryName:"<WORKDIR>\\Codex"}}
  via app_call.mjs create_thread. Desktop-owned: input unlocked, approvals
  handled in desktop UI. Bridge run_task locks input and approval requests
  stall (item/commandExecution/requestApproval). Continue via pipe too.
- Projectless folder changed by user 2026-12-31 to <WORKDIR>\Codex\Documents
  (Settings > General). create_thread tasks now land on D and can write
  there without approval; verified d-test.txt. Auto-review approvals fail
  (codex-auto-review model 404 on current channel); sandbox writes outside
  workspace are denied without popup.
- Codex Usage Monitor 3.7.1 installed <WORKDIR>\CodexUsageMonitor, desktop
  shortcut "Codex Usage Monitor" (CDP injection, launch Codex from it).
  Patched by Codex to add context % metric pinned to bottom bar.
- Approval via monitor CDP (127.0.0.1:9335) DOM click on 允许一次 works
  (verified 2026-12-31对照实验 manual vs cdp both created D:\1 files).
  Writing outside workspace needs TWO approvals: file-level then
  directory-level; click repeatedly until no dialog. <WORKDIR> tree is
  protected and still denied. Helper <WORKDIR>\click.py.
