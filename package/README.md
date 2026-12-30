# 本地安装包

本质是命令行脚本，装在 Windows 本机直接跑：

1. 右键 `install.ps1` 用 PowerShell 运行，装到 `%USERPROFILE%\.agent-desktop-bridge`
2. Codex 派活一条命令：`python dispatch.py new "标题" "任务"`，续聊 `python dispatch.py send <threadId> "消息" [model] [thinking]`
3. WorkBuddy 派活：`python wb_mcp.py`
4. 审批：默认人工；`APPROVE_AUTO=1 python approve.py` 自动点，`APPROVE_DRY_RUN=1` 只报告（需监视器 CDP 9335 + websockets）
5. 压缩：`python codex_compact.py <threadId>`

前提：Codex / WorkBuddy 桌面版已登录；Python 3 + websockets；Node 用 Codex 自带 runtime 即可。
