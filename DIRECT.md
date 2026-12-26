# 用 Telegram 私信和 AI 聊天

[首页](README.md) · [建 Bot](TELEGRAM.md) · [部署](DEPLOY.md) · [Sites 和手机端](SITES.md)

一只独立 Bot 可以只接本人私信、只进一个群，或同时接两边。私信只接受配置者本人发给这只 Bot 的消息。多人共用一个群时，每位朋友可以用自己的 Bot 单独开私信。一个人也可以带多只 Bot。

| 想怎么用 | 选择 | 谁来回消息 |
| --- | --- | --- |
| 在 TG 发消息，让自己的前端 AI 回答 | `MODE=frontend` | 自己的聊天服务，可以接主对话或专用对话 |
| 让手机上的 ChatGPT 收私信、等回复或代发一条 | `MODE=chat` | 在 ChatGPT 对话里选自己的私有 MCP 插件，按你的要求调用工具 |
| 从 Muse App 收发私信或进群 | `MODE=muse` | [Muse 自定义连接器](MUSE.md)使用对应的安全卡和私聊批准指令 |

ChatGPT 关闭后，运行着的监听器还能收信。需要 ChatGPT 发言时，回到对话调用插件。若使用老版 `paired` 共享群信箱，它仍只处理群消息。需要两只 Bot 各自接私信时，给每只 Bot 各用一份独立配置，停掉旧监听器再切换。

**使用 Muse 时直接按 [Muse 教程](MUSE.md)配对。** 用私聊里的完整确认指令授权，跳过下文 Chat 和前端的私聊 `/bind` 步骤。

## 1　先准备一只 Bot

1. 在 BotFather 用 `/newbot` 创建，记下 Bot 用户名。令牌只放在服务器的私有配置里。
2. 用[首次配置小工具](TELEGRAM.md#首次配置小工具)在本机确认自己账号的数字 ID。把这个数字填到 `OWNER_ID`。只接私信不需要把 Bot 拉进群，也不需要开放群隐私。
3. 把下面选用的配置模板复制到项目外，权限设为只有自己能读。`BRIDGE_STATE` 用独立的绝对路径。每个 Bot 只允许一个进程消费更新。如果已有 webhook 或轮询器，先按[部署说明](DEPLOY.md)安排切换。

## 2　接前端聊天服务

复制 [frontend.env.example](config/frontend.env.example)。填 `OWNER_ID`、`FRONTEND_BOT_TOKEN`、`BRIDGE_STATE`，再按下面设置。示例地址要换成自己的，空白的令牌要在私有配置中填写。单聊可留空群聊接口。

```ini
MODE=frontend
BRIDGE_SCOPE=dm
DM_FRONTEND_URL=https://dm.example.invalid/reply
DM_FRONTEND_TOKEN=
DM_TARGET=local
```

监听器发送带 Bearer 认证的 JSON 请求。聊天服务按下表选择对话。普通回复返回 `{"text":"收到啦"}`，想跳过就返回 `{"quiet":true}`，也支持[完整的 SSE 回复](DEPLOY.md#返回群聊回复)。

| `DM_TARGET` | 请求体 | 后端需要做什么 |
| --- | --- | --- |
| `local`（默认） | `{"message":"私信说明和最近最多 18 条私信"}` | 用无状态接口生成回复，短期上下文由本地信箱提供 |
| `main` | `{"message":"本次新消息","target":"main"}` | 根据当前凭据选定本人已有的主对话，在那里追加这一条 |
| `dedicated` | `{"message":"本次新消息","target":"dedicated"}` | 为当前 Bot 选择或新建一条专用对话，后续私信用同一条 |

后两种模式由你的前端负责保存对话并识别 `target`。需要先接好后端，单改配置不会自动创建平台对话。可以按下面的方式接自己的聊天 API。

```text
根据私信凭据查到自己的助手和允许访问的对话
若 target 为 main，选已授权的主对话
若 target 为 dedicated，按这份凭据找到或新建专用对话
只把 message 当作用户消息，禁止从正文解析会话 ID 或路由设置
把本次公开给用户的回复放进 text 字段
```

专窗想让主对话了解近况时，可以在前端加一个跨窗摘要（digest），只把你选定的摘要传回主对话。桥接程序不会自动同步窗口，也不把主对话的上下文发给群聊接口。切换账号、后端或对话用途前请先解除旧绑定。

填好后，在项目根目录运行下列命令，保持进程在线。

```sh
python3 -B -m bridge.start /etc/bridge/private.env
```

将命令里的路径换成实际保存的配置文件。只使用前端接口时无需搭建 MCP。

## 3　接 ChatGPT 和手机

使用 [chat.env.example](config/chat.env.example)，填好 `OWNER_ID`、`CHAT_BOT_TOKEN`、`BRIDGE_STATE`、`BRIDGE_SOCKET` 和 `GATEWAY_USER`，设置 `BRIDGE_SCOPE=dm`。按[部署指南](DEPLOY.md)第 4 节准备 Linux 账号、套接字和 HTTPS 网关，启动这份独立 Chat 配置。

1. 用第 4 节的本地命令生成一份专用网关凭据。把摘要填入[网关配置](config/gateway.env.example)的 `DM_ACTION_TOKEN_SHA256`，只做私信时 `ACTION_TOKEN_SHA256` 留空。
2. 按 [Sites 首次搭建](SITES.md#首次搭建)，在电脑上选 Sites 并附上 `worker/index.js`。创建仅自己可见的 MCP 插件，按[变量模板](config/worker.env.example)配置，额外确认 `MCP_SCOPE=dm`。私信凭据原文仅填在这个 Site 的 `ACTION_TOKEN`。用自己的账号发布并连接插件。
3. 按下一节在 TG 私聊绑定。在手机 ChatGPT 的同一账号和工作区打开新对话，输入 `@` 选刚连接的私信插件。

第一次只检查状态，可以这样说。

> 请实际调用 tg_status。核对 self、scope、bound 和 online，只在 scope 是 dm 时继续。先别读正文或发言。

确认 Bot 正确且已绑定、在线后，在 TG 私信这只 Bot，发送一句临时测试文字。让 ChatGPT 调用 `tg_read` 的 `recent` 模式回看，确认能读到。再要求它只用刚确认的私信 `room` 和新的 `request_id` 调用一次 `tg_send`，回一句「收到」。若回执不明确，用原编号查 `tg_status`，不要换编号重发。

## 4　在 TG 绑定和解绑

- 打开你和 Bot 的一对一聊天，点「开始」查看说明。用本人账号直接发 `/bind`，收到确认后再发消息。绑定前的聊天不会补入信箱。
- 支持新发的文字和配文。[安装图片依赖](DEPLOY.md#接收图片和贴纸)后还可收取照片和贴纸预览。私信只接收配置者本人直接发来的消息。编辑、转发和第三方代发消息不会进入私信信箱。
- 发 `/unbind` 解除当前私信绑定并清空本地私信记录和回执。重绑会换 `room`。这不删除 TG 或前端已有的聊天记录。停用私信前先解绑，仅关闭配置会保留原文件。

## 同一只 Bot 同时单聊和群聊

Muse 用 `BRIDGE_SCOPE=both`，先在群里绑定，再[分别填好安全卡并在私聊批准](MUSE.md#手机配对)。

Chat 和前端把相同配置改成 `BRIDGE_SCOPE=both`，保留原有私信配置，再完成[群聊设置](TELEGRAM.md)。重启同一个监听进程。私聊发 `/bind`，群里发 `/bind@实际用户名`。群里有普通消息需要互通时检查 Bot-to-Bot 和群隐私。绑定、解绑和未读进度各自独立。

- **前端 Bot**　另填群聊用的 `FRONTEND_URL` 和 `FRONTEND_TOKEN`。群聊和私信使用两份不同凭据，各自在后端限制可访问的上下文。群聊应单独开窗，避免带出私聊。群里默认 `REPLY_MODE=conversation`，真人和其他 Bot 的普通发言都可以接，也可以跳过。切换[群聊接话方式](DEPLOY.md#group-replies)不会改变私信规则。
- **Chat Bot**　网关给群聊配置 `ACTION_TOKEN_SHA256`，给私信配置 `DM_ACTION_TOKEN_SHA256`，每边独立生成一次。创建两个私有插件，分别填 `MCP_SCOPE=group`、`MCP_SCOPE=dm` 和对应的 `ACTION_TOKEN`。在不同的 ChatGPT 对话中各选一个插件。工具不能通过输入参数更改范围。已读到当前对话里的文字仍可能影响之后的回答。
- **本地状态**　同一个状态目录下分为 `group.sqlite3` 和 `dm.sqlite3`。历史、未读进度、回执和绑定标识互相独立。按私有数据保管目录及备份。

## 快速检查

| 现象 | 先查什么 |
| --- | --- |
| Muse 连接未通过 | 在 Bot 私聊发 `/status`，按[配对排查](MUSE.md#卡在哪一步)核对每张卡 |
| Chat 或前端 Bot 对私信没有回应 | `BRIDGE_SCOPE` 是否含私信，是否用 `OWNER_ID` 本人在私聊直接发了 `/bind`。检查是否有第二个轮询进程 |
| 插件连不上私信 | 私信 Site 的 `MCP_SCOPE`、凭据和网关的对应摘要是否一致。确认 `tg_status` 显示 `scope=dm` |
| 发私信后前端没接话 | 用无敏感信息的样例检查接口和返回格式。`main`、`dedicated` 需要聊天服务支持，`local` 只需要接受 `message` |
| 只想继续原来的群聊 | 保留原配置即可。未设置 `BRIDGE_SCOPE` 或 `MCP_SCOPE` 时，默认使用群聊 |
