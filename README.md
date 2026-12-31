[中文](README.md) | [English](README.en.md)

# agent-desktop-bridge

让外部程序给 Windows 桌面版 AI 应用（Codex / WorkBuddy）派任务、收回复，不点界面。
两端均为七命令闭环，本机直接跑脚本即可。

## 快速开始

前提：Windows 已安装并登录 Codex / WorkBuddy 桌面版，Python 3 可用。
自动审批还需 `websockets`（安装脚本会自检提示）。

```powershell
git clone https://github.com/cccwuwuwu/agent-desktop-bridge
cd agent-desktop-bridge
powershell -ExecutionPolicy Bypass -File package\install.ps1
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py doctor
python $env:USERPROFILE\.agent-desktop-bridge\dispatch.py new "标题" "任务内容"
```

Codex 与 WorkBuddy 对称命令（在 `%USERPROFILE%\.agent-desktop-bridge\` 下执行）：

| 命令 | Codex：`dispatch.py` | WorkBuddy：`wb_dispatch.py` |
|---|---|---|
| 新建 | `new "标题" "任务" [sourceThreadId]` | `new "标题" "任务" [cwd] [model]` |
| 续聊 | `send <threadId> "消息" [model] [thinking]` | `send <threadId> "消息" [model] [thinking]` |
| 状态 | `status <threadId>` → `done` / `running` | `status <threadId>` → `done` / `running` / `failed` |
| 等待 | `wait <threadId> [timeout_seconds]` | `wait <threadId> [timeout_ms]`（小数按秒） |
| 结果 | `read <threadId> [count]` | `read <threadId> [count]` |
| 列表 | `list [count]` | `list [count]` |
| 自检 | `doctor` | `doctor` |

`doctor` 一屏输出可执行性判断：Python / Node / `CODEX_HOME` / `latest_thread` /
`websockets` / `approve_policy` / `app_tools_pipe` / CDP 页面与只读审批按钮数 /
WB MCP 配置与端口，以及 `ready_to_dispatch yes|no: <阻塞项>`。
`dispatch.py list` 在 `session_index.jsonl` 缺失或全为坏行时回退扫描 `sessions/**/*.jsonl`。
失败可判定：`new` / `send` 遇 JSON-RPC 错误或 `result.success:false` 退出码 1；
`wait` 成功 0、超时 2（`timeout`）、中止 3（`aborted`）；
`wb_dispatch.py wait` 对失败/取消 turn 同样返回 3。

审批默认人工确认；`APPROVE_AUTO=1` 才自动点击，`APPROVE_DRY_RUN=1` 只报告不点击（优先级高于 auto），
`APPROVE_THREAD_TITLE=<标题>` 绑定会话（推荐：真实审批弹窗只显示会话标题、不含 thread UUID）；
`APPROVE_THREAD_ID`（UUID 前 8 位）为旧式绑定，因真实弹窗不暴露 UUID，通常不匹配，保留仅为对称。
均需监视器 CDP 9335 + websockets。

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
- 外部压缩：`package/bin/codex_compact.py <threadId> [--dry-run] [--no-archive] [--timeout 120]`。
  经 app-tools 临时归档 → 独立 app-server 恢复并 `thread/compact/start` →
  `finally` 保证取消归档 + 深链恢复列表；按 JSON-RPC 响应 id 与结构化
  `item/completed`（`contextCompaction`）判定完成，不用固定 sleep 与子串匹配。
  归档/取消归档通过 `app_call.mjs`（Node 命名管道；Windows Python 无 AF_UNIX）并校验 `result.success`；
  可用 `CODEX_EXE` / `APP_SERVER_EXE` / `CODEX_HOME` 覆盖路径。
- 写工作目录外文件需两次审批（文件级 + 目录级）。
- 操作桌面其他应用可用
  [codex-desktop-bridge（JeremiahM37）](https://github.com/JeremiahM37/codex-desktop-bridge)
  （[备份 fork](https://github.com/cccwuwuwu/codex-desktop-bridge)）；
  其 `run_task` 建会话会锁输入框、审批卡住，不用于新建任务。

app-tools 是桌面版内部接口，版本更新可能改协议，需重新适配。
路径解析优先 `CODEX_HOME`（默认 `~\.codex`）及其父目录，再回退 `~\AppData\Local\OpenAI\Codex`。

### WorkBuddy 桌面版

- 内置 `local_threads_management` MCP-over-HTTP，127.0.0.1 随机端口，
  配置在 `<wb-env>/host-http-mcp.json`（url + Bearer token，每次启动轮换）。
  配置搜索优先级：`WB_MCP_CONFIG` → 限定 D 盘/工作区路径 → `~\.workbuddy` / `~\AppData` 限定 glob；
  不做全盘递归。
- 工具：`create`、`send_message`（带模型+思考等级）、`wait`、`read`、
  `list`、`list_models` 等。一键派活见 `package/bin/wb_dispatch.py`；
  最小协议探针见 `package/bin/wb_mcp.py`。
- 走不通的路：wbipc 管道没有会话方法；助理远程通道走腾讯 IM SDK，
  不是企业微信智能机器人 WebSocket 协议；模拟鼠标键盘本质是 Computer Use。

## 目录与测试

- `package/` 本地安装包：`install.ps1` + `bin/`（dispatch / wb_dispatch / approve / compact / 客户端）
- `skill/windows-desktop-SKILL.md` 完整操作技能
- `codex/`、`workbuddy/` 最小客户端源码
- `tests/` 离线回归测试，不依赖真实桌面版：

```powershell
python -m unittest discover -s tests
```

默认环境跳过需要 `websockets` 的 mock CDP 用例；设置 `BRIDGE_TEST_DEPS`
指向含 `websockets` 的 site-packages 目录可运行全部用例。

## 许可

MIT。内部接口仅供个人自动化使用，注意各应用的服务条款。
