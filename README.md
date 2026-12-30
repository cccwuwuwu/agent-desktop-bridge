[中文](README.md) | [English](README.en.md)

# agent-desktop-bridge

让外部程序给 Windows 桌面版 AI 应用（Codex / WorkBuddy）派任务、收回复，不点界面。
本机直接跑脚本即可。

## 快速开始

前提：Windows 已安装并登录 Codex / WorkBuddy 桌面版，Python 3 可用。

```powershell
git clone https://github.com/cccwuwuwu/agent-desktop-bridge
cd agent-desktop-bridge
powershell -ExecutionPolicy Bypass -File package\install.ps1
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py new "标题" "任务内容"
```

续聊已有 Codex 会话：

```powershell
python dispatch.py send <threadId> "消息" [model] [thinking]
```

审批默认人工确认；`APPROVE_AUTO=1` 才自动点击，`APPROVE_DRY_RUN=1` 只报告不点击，`APPROVE_THREAD_ID` 绑定会话校验（需监视器 CDP 9335 + websockets）。

## 原理

### Codex 桌面版

- 新建任务：桌面版内部 app-tools 命名管道 `\\.\pipe\codex-app-tools-<guid>`，
  4 字节小端长度前缀 + JSON-RPC `tools/call`，工具 `create_thread`
  （args 带 `target: {type: "projectless", directoryName}`）。
  会话归桌面版管理，输入框不锁，审批正常弹出。
  深链 `codex://threads/<id>` 打开可刷新桌面版列表。
- 续聊并指定模型/思考等级：同一管道 `send_message_to_thread`，
  带 `model` + `thinking`。不 fork、不重启桌面版。
- 续聊不换模型也可用官方 `codex queue --thread <id> --message ...`。
- 外部压缩：app-tools 临时归档 → 独立 app-server 恢复并
  `thread/compact/start` → 取消归档 + 深链恢复列表。见 `package/bin/codex_compact.py`。
- 写工作目录外文件需两次审批（文件级 + 目录级）。
- 操作桌面其他应用可用
  [codex-desktop-bridge（JeremiahM37）](https://github.com/JeremiahM37/codex-desktop-bridge)
  （[备份 fork](https://github.com/cccwuwuwu/codex-desktop-bridge)）；
  其 `run_task` 建会话会锁输入框、审批卡住，不用于新建任务。

app-tools 是桌面版内部接口，版本更新可能改协议，需重新适配。

### WorkBuddy 桌面版

- 内置 `local_threads_management` MCP-over-HTTP，127.0.0.1 随机端口，
  配置在 `<wb-env>/host-http-mcp.json`（url + Bearer token，每次启动轮换）。
- 工具：`create`、`send_message`（带模型+思考等级）、`wait`、`read`、
  `list`、`list_models` 等。最小客户端见 `package/bin/wb_mcp.py`。
- 走不通的路：wbipc 管道没有会话方法；助理远程通道走腾讯 IM SDK，
  不是企业微信智能机器人 WebSocket 协议；模拟鼠标键盘本质是 Computer Use。

## 目录

- `package/` 本地安装包：`install.ps1` + `bin/`（dispatch / approve / compact / 客户端）
- `skill/windows-desktop-SKILL.md` 完整操作技能，换电脑改占位路径即可
- `codex/`、`workbuddy/` 最小客户端源码

## 许可

MIT。内部接口仅供个人自动化使用，注意各应用的服务条款。
