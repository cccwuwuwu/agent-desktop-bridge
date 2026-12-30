[中文](README.md) | [English](README.en.md)

# 桌面版 Agent 派活通道笔记

外部程序怎么给 Windows 桌面版 AI 应用派任务、收回复，不点界面。本机直接跑脚本即可，SSH 只是远程操作时的可选通道，不是必需。
2026-12-30 实测验证。

## Codex 桌面版（Windows）
- 新建任务：app-tools 管道 create_thread（args 带 target projectless），
  会话归桌面版管、输入框不锁、审批正常弹。深链 codex://threads/<id> 打开刷新列表。
- 操作桌面其他应用：[codex-desktop-bridge（JeremiahM37）](https://github.com/JeremiahM37/codex-desktop-bridge)（[备份 fork](https://github.com/cccwuwuwu/codex-desktop-bridge)）。
  它的 run_task 建会话会锁输入框、审批卡住，不再用于新建任务。
- 续聊已有会话（不换模型）：官方 `codex queue --thread <id> --message ...`，
  CODEX_HOME 指向桌面版 home。不 fork、不重启。queue 不能改模型/思考等级。
- 续聊并指定模型/思考等级：桌面版内部 app-tools 命名管道
  `\\.\pipe\codex-app-tools-<guid>`，4 字节小端长度前缀 + JSON-RPC
  tools/call，工具 send_message_to_thread 带 model + thinking。
  见 codex/app_call.mjs。内部接口，桌面版更新可能改协议。

## WorkBuddy 桌面版（Windows）
- 内置 local_threads_management MCP-over-HTTP，127.0.0.1 随机端口。
  配置文件 <wb-env>/host-http-mcp.json，含 url + Bearer token
  （每次启动轮换）。
- 工具：create（新建）、send_message（续聊，带模型+思考等级）、
  wait（等回复）、read（读消息）、list（列会话）、list_models 等。
- 最小客户端见 workbuddy/wb_mcp.py。
- 走不通的路：wbipc 管道没有会话方法；助理远程通道（微信/QQ/飞书/
  钉钉）走腾讯 IM SDK，不是企业微信智能机器人 WebSocket 协议，
  自搭假企微服务器连不上；模拟鼠标键盘能用，但本质就是 Computer Use。
## 技能文件

`skill/windows-desktop-SKILL.md`：完整操作技能（管道新建/续聊、压缩、审批连点、监视器），换电脑时把 `<WORKDIR>`、`<USERPROFILE>`、`<ssh-alias>` 换成自己的路径即可。

## 本地安装包

`package/`：不用 SSH，本机命令行直接跑。右键 `package/install.ps1` 用 PowerShell 运行安装，之后派活、审批、压缩脚本都在 `%USERPROFILE%\.agent-desktop-bridge`。

更新（2026-12-31 实测）：新建 Codex 任务优先 app-tools 管道 `create_thread`（args 带 target projectless），会话归桌面版管、输入框不锁、审批正常弹；写工作目录外要批两次（文件级+目录级）。桥 run_task 会锁输入框、审批卡住，只作操作桌面用。
