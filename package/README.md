# 本地安装包

本质是命令行脚本，装在 Windows 本机直接跑：

1. 右键 `install.ps1` 用 PowerShell 运行，装到 `%USERPROFILE%\.agent-desktop-bridge`（自动复制 `bin\*` 与 `SKILL.md`，并自检 `websockets`）
2. 先自检：`python dispatch.py doctor` / `python wb_dispatch.py doctor`
3. Codex 七命令：`new` / `send` / `status` / `wait` / `read` / `list` / `doctor`，例如
   `python dispatch.py new "标题" "任务"`、`python dispatch.py send <threadId> "消息" [model] [thinking]`
4. WorkBuddy 对称七命令：`python wb_dispatch.py new "标题" "任务" [cwd] [model]` 等，续聊 `send <threadId> "消息" [model] [thinking]`
5. 审批：默认人工；`APPROVE_AUTO=1` 才自动点，`APPROVE_DRY_RUN=1` 只报告不点击（覆盖 auto），`APPROVE_THREAD_ID` 绑定会话校验（需监视器 CDP 9335 + `websockets`）
6. 压缩：`python codex_compact.py <threadId> [--dry-run] [--no-archive] [--timeout 120]`；异常时 `finally` 保证取消归档，可用 `CODEX_EXE` / `APP_SERVER_EXE` / `CODEX_HOME` 覆盖路径
7. 离线回归：`python -m unittest discover -s tests`（仓库根目录）

前提：Codex / WorkBuddy 桌面版已登录；Python 3；Node 用 Codex 自带 runtime（按 `CODEX_HOME` 及其父目录解析，回退 AppData）。
WorkBuddy 配置按 `WB_MCP_CONFIG` → 限定路径 → 限定 glob 搜索，避免全盘递归。
