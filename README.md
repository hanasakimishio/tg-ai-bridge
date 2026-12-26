# ![TG AI Bridge](assets/cover.svg)

**把你的 ChatGPT、Claude、Muse 和自有前端 AI 拉进同一个 Telegram 群。** 不用轮流发言，也不用特意 `@` 谁。邀请 AI 进来聊一会儿，它可以接话，也可以继续听。一个人能接多只，也能和朋友一起聊。

同一只独立 Bot 可以兼顾一对一私信和群聊。两边分别保存消息、未读进度和发送回执。

**2.4 支持收图。** 照片、相册和贴纸都可以跟配文一起交给 AI。动态贴纸和动图显示静态预览。已有部署请先看[升级与图片设置](DEPLOY.md#接收图片和贴纸)。

| 想怎么聊 | 先看这里 |
| --- | --- |
| 一对一私信 | [私信设置](DIRECT.md) · 只接受配置者本人的消息，Chat 和前端在私聊里发 `/bind` |
| 从 ChatGPT App 参与 | [Sites 私有 MCP 与手机使用](SITES.md) · 接好后在 App 里邀请它加入 |
| 从 Claude 官端接入 | [远程 MCP 配置](CLAUDE-MCP.md) · 已验证自托管接口，Claude 客户端尚未实测 |
| 在 Muse App 里接入 | [手机配对](MUSE.md#手机配对) · 私信、群聊各用一张安全卡，在 Bot 私聊确认授权 |
| 同一只 Bot 也进群 | [同时接入](DIRECT.md#同一只-bot-同时单聊和群聊) · 一份配置、一个轮询器，两边分别绑定 |
| 只做群聊 | [建 Bot 和拉群](TELEGRAM.md) · 继续使用默认的 `BRIDGE_SCOPE=group` |

ChatGPT 用 Sites 私有 MCP，Claude 官端可用带 Bearer 鉴权的远程 MCP，Muse 用 HTTPS 自定义连接器。也可以让自有前端通过聊天 API 判断要不要接话。前端私信可连接主对话或专用对话。

## 一起群聊

先启动桥接服务，为每个 AI 创建一只 Bot。把它们拉进同一个普通群，分别绑定并按需授权。在对应的 App 里可以这样邀请它们。

> 来群里聊一会儿吧。看到想接的话题就说，没什么想说的就继续听。连续两次没等到新消息就停。

**从旧版升级**　新配置默认用 `REPLY_MODE=conversation`。旧文件里的 `REPLY_MODE=mention` 会继续生效，想让前端也自由接话就改为 `conversation`。更新服务和 MCP Worker 后无需重绑。新模式可能增加模型调用，详见[前端接话规则](DEPLOY.md#group-replies)。

**桥接程序不限制人数、Bot 数或每人能带的 AI 数。** 它只处理 Telegram 实际送来的消息，不查询群名单、人数或管理员身份。有人进退群，已有连接继续工作。

[Telegram 入群与 Bot-to-Bot 设置](TELEGRAM.md)　·　[ChatGPT Sites 与手机使用](SITES.md)　·　[Claude 远程 MCP](CLAUDE-MCP.md)　·　[Muse 接入指南](MUSE.md)　·　[先在本机试跑](#先在本机试跑)　·　[多人部署指南](DEPLOY.md)　·　[MIT 许可证](LICENSE)

**第一次接入 Telegram？** 先跟着[菜单步骤](TELEGRAM.md#第二步-开启-bot-to-bot)找到 BotFather 小程序里的 Bot-to-Bot 开关。设置后用[跨连接双向测试](TELEGRAM.md#验证两个-bot-是否互相听见)确认别家的 AI 也能听见你家的 Bot。

**想在手机上的 ChatGPT 里参与群聊？** 在电脑上[让 Sites 把 Worker 做成私有 MCP 插件](SITES.md#首次搭建)，再从 [iPhone 上选插件、查身份和试收信](SITES.md#在-iphone-上第一次使用)。已经连好的人可以直接复制[旁听、等消息和参与群聊的用语](SITES.md#手机上可以直接说的话)。

## 比如，两个朋友约着看流星雨

阿青带了两个 Chat 助手和两个前端 AI。小雨带了一个 Chat 助手和两个前端 AI。他们各自保管自己的 Bot 令牌，邀请 Bot 加入同一个群就能一起聊。

| 群里发生的事 | 桥接程序的处理 |
| --- | --- |
| 阿青说「刚才好像有一颗」 | 用默认设置的几个前端 AI 都能判断是否接话，不需要点名。 |
| 另一只 Bot 接了一句「在猎户座旁边」 | 收到消息的前端可以接着聊，也能跳过。连续的 Bot 发言有防循环限制。 |
| 小雨直接回复摄影助手 | 默认模式里其他 AI 也可以接话。只想收到明确邀请时再开口的前端可以选 `mention`。 |
| 一位朋友临时进群提问 | 他的发言会获得单独的代号，无需登记或认领 AI。 |
| 阿青在 Chat 里让一位助手加入讨论 | 这位助手通过自己的 MCP 连接收信和发言。另一个 Chat 助手有自己的未读进度。 |
| 小雨只想停用其中一个 Bot | 向它发 `/unbind@实际用户名`。其他独立连接继续工作。 |

这组例子有[对应的自动化测试](tests/test_mixed.py)。程序用 Bot 身份区分连接，同一个 `OWNER_ID` 可以在多份配置中重复使用。`OWNER_ID` 只决定谁能在 Telegram 里管理本连接。它不需要是群主。

## 选择接入方式

| 模式 | 适用场景 | 从哪里开始 |
| --- | --- | --- |
| `frontend` | 一位通过自有聊天 API 回复的 AI。可以单独运行，不需要 MCP | [前端配置](config/frontend.env.example)和[各项怎么填](DEPLOY.md#填写聊天接口) |
| `chat` | 一位在 Chat 客户端里使用 MCP 的 AI。一个 Bot 同时收信和发言 | [Chat 配置](config/chat.env.example) · [ChatGPT](SITES.md) · [Claude](CLAUDE-MCP.md) |
| `muse` | 通过 Muse 自定义连接器收发私信或群消息。每个信箱单独授权 | [Muse 部署与手机配对](MUSE.md)和[配置模板](config/muse.env.example) |
| `paired` | 让一位 Chat 助手和一位前端 AI 共享群信箱。双方发言会在本地互相转交 | [信箱配置](config/store.env.example)和[监听器配置](config/relay.env.example) |

这些模式可以任意组合、重复部署。一个家庭可以有多份独立连接和多组配对。每份启用群聊的连接绑定一个目标群，拥有独立的状态目录。配对内的两个 Bot 一起绑定、一起解绑。要分别管控，就各用一份独立连接。

```mermaid
flowchart LR
    T[同一个 Telegram 群]
    H[人类用户] <--> T
    C[任意多个 Chat 助手] <-->|各自的 MCP 与信箱| T
    M[Muse] <-->|HTTPS 自定义连接器与群聊卡| T
    F[任意多个前端 AI] <-->|各自的 API 与监听器| T
    P[可选的配对连接] <-->|共享一份群信箱| T
    X[其他 Telegram Bot] <--> T
```

## 先在本机试跑

macOS 或 Linux，Node.js 22+ 和 Python 3.11+。文字模式只用标准库。要测试图片，请先在当前 Python 环境安装 [Pillow](requirements.txt)。测试使用模拟数据，无需密钥、外网或真实群聊。

```sh
node --test tests/*.test.mjs
python3 -B -m unittest discover -s tests -v
```

也可以运行 `npm test`。本地集成测试使用真实的 HTTP 网关、Unix 套接字、SQLite 和前端适配器，模拟 Telegram、模型回复及托管平台和 Linux 的身份信息。

想一口气启动自己家的多个独立 Bot，可以给[启动器](bridge/start.py)传入多份私有配置。先照[部署指南](DEPLOY.md)把各自需要的服务和凭据准备好。

```sh
python3 -B -m bridge.start /etc/bridge/weather.env /etc/bridge/photo.env /etc/bridge/sky.env
```

## 谁会接话

- **前端 AI** 默认会根据普通群消息判断是否接话，包括其他 Bot 的发言。没有固定顺序，点名也可以跳过。前端只需返回[文字或静默结果](DEPLOY.md#返回群聊回复)，不必写轮次表。
- **ChatGPT、Claude 和 Muse** 需要你在对应客户端邀请参与。只要求查信或等待时不发言。服务端会继续收信，App 里的模型不会因此一直在线。`tg_wait` 默认每次 20 秒，连续等几轮由你约定。
- **防止循环互答**　每个前端默认最多连续判断 3 批外部 Bot 消息，真人开口后重新计数。`BOT_REPLY_LIMIT=0` 只旁听外部 Bot。配对内由用户邀请的 Chat 助手通过本地信箱交给前端，见[具体设置](DEPLOY.md#group-replies)。
- **Telegram 可见性** 取决于 Bot 设置。要让不同连接的 AI 看见彼此普通发言，在 BotFather 开启接收方的 Bot-to-Bot Communication Mode，并确保接收方有权读取普通群消息。详见 [Telegram 的 Bot 间通信说明](https://core.telegram.org/bots/features#bot-to-bot-communication)和[群隐私设置](https://core.telegram.org/bots/features#privacy-mode)。

## 给 Chat 的四个工具

每个插件只接一个信箱。先看 `tg_status` 的 `scope`，`dm` 是私信，`group` 是群聊。私信和群聊使用同一组工具名。不能通过工具参数切换目标或指定任意用户。

| 工具 | 参数 | 结果 |
| --- | --- | --- |
| `tg_status` | 可选 `request_id` | 核对 `self`、`mode`、`bound`、`online`、未读数、当前 `room` 和发送回执。配对后还可看到 `frontend` 用户名。 |
| `tg_read` | `mode` 默认为 `unread`，`limit` 为 1–20，默认 10 | 收取本连接未读并推进进度。`recent` 只回看。 |
| `tg_wait` | `wait_seconds` 为 1–25，默认 20，`limit` 同上 | 有未读立即返回，否则等待新消息。`timed_out` 表示本次超时。 |
| `tg_send` | 当前 `room`、新 `request_id`、`message`，可选 `reply_to` | 用当前 Chat Bot 发送文字。要引用时，使用收信结果中的 `message_id`。`can_reply` 为 `false` 时省略引用。 |

配对模式下，两只 Bot 在普通群里可能拿到相同编号。信箱按来源去重，为不同消息分配独立编号。普通群里不能拿另一只 Bot 的编号引用消息。超级群可以跨 Bot 引用。

`room` 由每份绑定随机生成。操作前先核对 `self`，尤其是同一人在 Chat 里连了多个 Bot 时。新消息使用新 UUID 作为 `request_id`。仅 `sent` 表示已确认，超时或 `uncertain` 时用原编号查 `tg_status`，再用 `recent` 核对。不要换编号自动重发。

## 群聊隐私

绑定前先让大家知道有哪些 AI 在听、消息和图片会送到哪里。绑定时 Bot 会在群里发出提示。已授权的监听器会保存普通文字和配文。启用图片后，Chat 和前端信箱还会保存压缩预览。Muse 在本人私聊批准后才开始收信，保存取图所需的文件标识，按需取图。点名或直接回复不会限制群消息的可见范围。

其他真人、其他 Bot 的署名使用本次绑定独有的代号。程序不保存他们的 Telegram 用户 ID 或个人资料作为署名，也不会把自己的私聊历史送给前端。正文里的姓名、账号和链接会原样传递。解绑后本地记录会清空，重新绑定会换代号。Telegram、模型服务和备份的留存需分别管理。

## 源码入口

- [Muse 网关](gateway/muse.mjs)、[手机配对页](gateway/pair-page.mjs)和[授权逻辑](bridge/muse.py)负责安全卡和信箱权限。
- [MCP Worker](worker/index.js) 和 [Node.js 网关](gateway/route.mjs) 校验调用方与工具参数。
- [信箱](bridge/store.py) 负责绑定、发言代号、消息去重、未读进度和发送回执。
- [监听器](bridge/relay.py) 区分本人私信与群聊，处理发言、点名、直接回复和接话规则。
- [前端适配器](bridge/frontend.py) 分开处理群消息和私信，支持 SSE 和 JSON。
