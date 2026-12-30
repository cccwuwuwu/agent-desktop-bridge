[中文](README.md) | [English](README.en.md)

# Agent Desktop Bridge Notes (English)

How an external agent can dispatch tasks to desktop AI apps on Windows
without clicking the UI, verified 2026-12-30.

## Codex desktop (Windows)
- New task: [codex-desktop-bridge (JeremiahM37)](https://github.com/JeremiahM37/codex-desktop-bridge) ([backup fork](https://github.com/cccwuwuwu/codex-desktop-bridge)) run_task creates a real
  thread; open it with the official deep link codex://threads/<id> so the
  desktop list refreshes.
- Continue, same model: official `codex queue --thread <id> --message ...`.
  No fork, no restart. Queue cannot change model/effort.
- Continue with model/thinking override: app-tools named pipe
  `\\.\pipe\codex-app-tools-<guid>`, send_message_to_thread.
  See codex/app_call.mjs.

## WorkBuddy desktop (Windows)
- Built-in local_threads_management MCP-over-HTTP, config
  <wb-env>/host-http-mcp.json (url + Bearer, rotates; never commit).
- Tools: create, send_message (model + thinking), wait, read, list.
- Client: workbuddy/wb_mcp.py.

## Skill file

`skill/windows-desktop-SKILL.md`: full operating skill (pipe create/continue, compaction, approval clicks, usage monitor). Replace `<WORKDIR>`, `<USERPROFILE>`, `<ssh-alias>` with your own paths on a new machine.
