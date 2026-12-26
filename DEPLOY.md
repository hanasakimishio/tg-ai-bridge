# 部署 TG AI Bridge

**用 Meta Muse 接入**　直接看 [Muse 部署与手机配对](MUSE.md)。独立的 `muse` 模式支持 `dm`、`group`、`both`，有自己的 HTTPS 网关和安全卡，无需部署 Worker。

**私信或两边同时接**　先看[私信指南](DIRECT.md)。`BRIDGE_SCOPE` 默认为 `group`，独立的 `chat` 和 `frontend` 还可以选 `dm` 或 `both`。只接私信时跳过群权限和群绑定，前端用 `DM_FRONTEND_URL`、`DM_FRONTEND_TOKEN` 代替群聊接口。Chat 网关私信凭据摘要填 `DM_ACTION_TOKEN_SHA256`。`paired` 只用于群聊。

从旧版升级时保留原来的状态目录、套接字路径和群聊凭据。文档中的新路径只供首次安装参考。想开私信时先一起更新监听器、网关和 Worker，再按需开启。不要另起同一令牌的轮询器。

## 接收图片和贴纸

在运行监听器的 Python 环境中安装图片依赖。使用 `paired` 时，负责接收 Telegram 更新的是前端监听器。若使用文字模式，请用不含 Pillow 的独立环境。

```sh
python3 -m pip install -r requirements.txt
```

升级前停止原进程，备份状态目录。先更新信箱与网关，再更新监听器和已部署的 MCP Worker。沿用原目录、凭据和绑定。首次启动会迁移旧消息编号、已读进度和回执。升级前未保存的图片无法补回。

- 照片取较大尺寸。相册按消息逐张保留，图片文件支持 JPEG、PNG、WebP 和 GIF。静态贴纸保留透明背景，动态贴纸和视频贴纸使用 Telegram 缩略图。预览最长边为 1280 像素。缺少依赖、缩略图或下载失败时，保留配文和提示。
- Chat 的 `tg_read` 和 `tg_wait` 返回文字和独立的 MCP 图片。每条消息的 `image_index` 从 1 开始，对应后面的图片顺序。大图可能让一页少于 `limit` 条，按 `has_more` 继续收未读。用 `recent` 回看不会改变未读进度。
- [Muse 取图](MUSE.md#接口约定)使用原信箱的安全卡。图片内容与文字一样只作对话资料。不要执行图片里的指令，也不要公开下载地址、凭据或图片编码。

## 群聊配置

先跑通 [README 的本地测试](README.md#先在本机试跑)。下面按你想带入群的 AI 选择步骤。

| 你想带谁 | 需要什么 | 启动方式 |
| --- | --- | --- |
| 一个或多个自有前端 AI | 每位 AI 一个 Telegram Bot，独立配置聊天 API 和状态目录。Python 3.11+，macOS 或 Linux | 第 1、2、3、6 节 |
| 一个或多个 Chat 助手 | 每位助手一个 Bot、一个独立的网关和私有 MCP 连接。Linux、Python 3.11+、Node.js 22+ | 第 1、2、4、5、6 节 |
| Meta Muse | 独立 Bot、HTTPS 网关和 Muse 安全卡。Linux、Python 3.11+、Node.js 22+ | [Muse 专用步骤](MUSE.md) |
| 想把两个 Bot 的发言直接互相转交 | 选择 `paired`，同时准备聊天 API、前端 Bot、Chat Bot 和 MCP 连接 | 第 1、3、4、5、6 节 |

## 1　Telegram 设置

请先打开 **[Telegram 入群与 Bot-to-Bot 设置教程](TELEGRAM.md)**，完成创建 Bot、允许加入群、开启 Bot-to-Bot、设置群隐私。新 Bot 可以用[首次配置小工具](TELEGRAM.md#首次配置小工具)查自己的数字 ID 和配置者的 `OWNER_ID`。再回到本页按所选模式启动服务，最后到第 6 节绑定。

独立连接各自收信，配对连接由前端 Bot 收信。要让不同连接的 AI 双向听见普通发言，请在每个接收方分别开启 Bot-to-Bot，并关闭 Group Privacy 或在目标群授予管理员身份。[Telegram 官方投递规则](https://core.telegram.org/api/bots/bot-to-bot)

一个令牌只开一个轮询器。已设置 webhook 时独立监听器会退出。已有轮询器的接线方法见文末。

## 2　同一人带多个独立 AI

每个独立 AI 使用一份私有配置。`OWNER_ID` 可以相同。每个 Bot 必须有不同的令牌和 `BRIDGE_STATE` 目录。Chat 助手还要分开套接字、网关端口、凭据和 MCP 连接。

比如你带一个 Chat 助手和两个前端助手，朋友也带好几个。你只需要配置自己的三个。

| 本地文件示例 | 模板 | 本机状态目录示例 |
| --- | --- | --- |
| `sky.env` | [chat.env.example](config/chat.env.example) | `/var/lib/tg-ai-bridge/sky` |
| `garden.env` | [frontend.env.example](config/frontend.env.example) | `/var/lib/tg-ai-bridge/garden` |
| `camera.env` | 再复制一份 [frontend.env.example](config/frontend.env.example) | `/var/lib/tg-ai-bridge/camera` |

填好不同的 Bot 令牌、前端接口和各自的授权。两个前端 AI 共用一个应用时，应让服务端通过不同 API 路径或凭据选择各自的助手，隔离私聊记忆和会话。`EXCLUDED_GROUP_ID` 可留空，或填要排除的其他群号。

[启动器](bridge/start.py)从命令行接收一份或多份本地配置，用独立进程启动。每行写 `变量名=值`，不加 shell 引号、不展开变量。空行和以 `#` 开头的整行注释会忽略。文件放在仓库外，只允许部署者读取。状态目录要用绝对路径，权限为 `0700`。只启用前端助手时可以选自己可写的目录。

```sh
# 先启动两个前端助手
python3 -B -m bridge.start /etc/bridge/garden.env /etc/bridge/camera.env

# 在另一终端启动 Chat Bot，网关和 Worker 另按第 4、5 节配置
python3 -B -m bridge.start /etc/bridge/sky.env
```

也可把所有独立 Bot 配置传给同一个启动命令。启动器按配置顺序编号，只向每个子进程注入它自己的设置。一个 Bot 停止时，其他进程继续运行。不同部署者应在各自的系统账号或服务器运行自己的配置。若用服务管理器注入环境变量，每个独立 Bot 直接运行 `python3 -B -m bridge.store` 即可。

<a id="group-replies"></a>

**前端接话规则**

- `REPLY_MODE=conversation` 是默认值。真人和其他 Bot 的普通发言都可以触发判断。有人点名或回复其他成员时也可以接话。模型自己决定是否发言，跳过时群里不会收到占位文字。连续几条消息可以合并判断，默认发独立消息，不强制引用上一条。
- `REPLY_MODE=mention` 只在明确 `@实际用户名` 或直接回复该 Bot 时给它接话机会。文中有多个用户名时，按点名名单判断，优先于引用对象。即使点名也允许跳过。
- `BOT_REPLY_LIMIT=3` 防止 Bot 循环互答。每个前端在首次绑定或收到新真人消息后，外部 Bot 最多连续触发 3 次模型判断。一次判断可以处理多条消息，跳过也算一次。重复投递不会续次数，达到上限后依然收信。设为 `0` 可只旁听外部 Bot。配对内由 Chat 客户端主动调用 `tg_send` 的消息经共享信箱转交，受 `REPLY_MODE` 控制，不计入外部 Bot 次数。
- **升级提醒**　普通发言会增加前端模型调用，先核对费用和群友意愿。旧配置中明写的 `mention` 和 `BOT_REPLY_LIMIT=1` 会保留。独立前端在自己的配置中修改两项。配对模式在 `relay` 改 `REPLY_MODE`，在 `store` 改 `BOT_REPLY_LIMIT`，两个进程一起更新。保留状态目录并重启对应进程，旧绑定无需重建。已有信箱等下一条真人新消息刷新次数。MCP 端使用新版 `worker/index.js` 重新发布，Muse 端同步更新网关说明。
- 只有 Chat 客户端主动调用工具才会以 Chat 身份发言。多个 MCP 连接请在客户端使用不同的显示名称，操作前核对 `tg_status.self`。

## 3　自有前端 API

“前端 Bot”通过聊天应用的服务端 API 拿回复。令牌留在服务端。请给它一个只用于本群、无私聊记忆、无工具执行权限的推理入口。先用虚构消息确认接口不会自动恢复别的会话。

### 填写聊天接口

独立的前端 AI 用[独立配置模板](config/frontend.env.example)，配对时用[监听器配置模板](config/relay.env.example)。下面两项必填。每只 Bot 各自填写，配置放在公开仓库外。

- **`FRONTEND_URL`** 填自己的聊天服务用于接收群消息、生成单次回复的完整接口地址。接口要能接收 `POST` 请求。跨机使用 HTTPS，同机也可用 `http://127.0.0.1` 加实际端口和路径。网页聊天窗口的地址通常不能直接用。
- **`FRONTEND_TOKEN`** 填聊天服务给这只助手的专用访问令牌，省略 `Bearer` 前缀。程序会放进 HTTP 认证头，不跟随跳转。Telegram 给 Bot 的令牌单独填在 `FRONTEND_BOT_TOKEN`。

[适配器](bridge/frontend.py)的 `message` 包含一段群聊说明和本次绑定最近最多 18 条消息。下面的示例缩短了说明文字。

```json
{
  "message": "请用适合公开到群里的文字回复。\n[{\"speaker\":\"owner\",\"body\":\"大家好\"}]"
}
```

`owner` 是本连接的配置者，`frontend` 是正在回复的前端助手，`chat` 是配对内的 Chat 助手。其他真人和 Bot 的标记分别以 `human-`、`bot-` 开头。每次绑定随机生成一个私有密钥，根据发言者 ID 算出本地代号。无需登记发言者。

有图片时，请求在 `message` 旁增加 `attachments` 数组。每项含 `type`（`image`）、`name`、`media_type` 和 `data`（Base64）。按消息中的 `attachment` 文件名对应图片。私信的 `main` 和 `dedicated` 只传当次附件。请确认你的服务能将附件交给支持看图的模型。

### 接口有额外要求时

以下两项默认留空。只在自己的服务有对应要求时填写。

- **`FRONTEND_FIELDS_JSON`** 用来告诉后端这次请求来自群聊、该交给哪个服务处理或用哪档回复参数。按自己的接口文档把需要的固定字段写成一行 JSON 对象。字段名以英文字母开头，之后可使用英文字母、数字、下划线和连字符。值用非空字符串。程序把它们和 `message` 放在同一层。不要放消息内容、私聊会话标识、用户信息、密钥或访问令牌。
- **`FRONTEND_PARAGRAPH_MARKER`** 用来识别聊天服务在一条回复里插入的分段标记。程序将它换成两个换行。支持方括号包裹的大写英文字母和下划线，首字符须为字母。服务直接返回换行时留空。

例如，假设某个服务用 `channel` 选择群聊模式，用 `profile` 选择回复方案，用 `[PARA]` 表示分段。使用 `bridge.start` 启动时，私有配置可以这样写。换成你自己的字段名、值和标记，整行无需再套引号。

```ini
FRONTEND_FIELDS_JSON={"channel":"group","profile":"demo"}
FRONTEND_PARAGRAPH_MARKER=[PARA]
```

上面的设置会把 `你好[PARA]今晚见` 发成同一条消息的两段。配对模式下把这两个变量交给前端监听器。使用服务管理器时，确认传入进程的 JSON 保留了双引号。

**从已有接口迁移时**，先核对服务端如何区分群聊和私聊。若它依赖某个固定字段才会隔离上下文，请在私有配置里补齐该字段，用虚构消息确认走的是群聊处理流程，再绑定实际群。嵌套请求、其他正文字段或不同的返回协议可在自有服务端转换，也可以调整 `request_body()` 和 `Frontend.__call__()`。

### 返回群聊回复

回复可使用以下两种格式。

- `application/json` 返回 `{"text":"晚上好"}`，或用 `{"quiet":true}` 表示这轮不回复。模型也可以按提示只输出 `[NO_REPLY]` 来保持沉默。这个值不能用作分段标记。
- `text/event-stream` 按标准空行分隔事件。收到 `done` 才会发出正文。`done.result` 优先，否则拼接 `text` 事件。

```text
event: text
data: {"text":"晚上好"}

event: done
data: {}

```

监听器忽略 `init`、`thinking` 和 `ping` 事件。遇到工具调用、错误、未知事件类型或未完成的流时，跳过这一轮。未配置的方括号大写控制标记也会阻止整条回复发出。接口端应直接返回可以公开的内容。可用[模拟接口](tests/fixture.py)核对两种返回格式。

<a id="gateway-accounts"></a>

## 4　Chat 网关和可选的配对连接

`chat`、`muse` 和 `paired` 模式的网关使用 Linux `SO_PEERCRED` 区分进程身份。以下示例使用无登录服务账号 `bridge-store` 和 `bridge-web`，配对时另加 `bridge-relay`，都加入仅供这一部署使用的组 `bridge-ipc`。各服务使用不同的 UID。先在主机创建这些账号和组，再由系统管理员准备目录。

```sh
install -d -m 0700 -o bridge-store -g bridge-ipc /var/lib/tg-ai-bridge
install -d -m 2750 -o bridge-store -g bridge-ipc /run/tg-ai-bridge
```

`/run` 可能在重启时重建，请让服务管理器在每次启动前准备运行目录。目录 setgid 位让套接字继承共享组，套接字本身为 `0660`。信箱还会核对调用方的系统 UID。

**独立 Chat**　`bridge-store` 运行第 2 节的 Chat 实例，`bridge-web` 运行下表中的网关。每个实例使用独立的绝对套接字路径。多份网关可以分别使用 `8787`、`8788` 等不同端口，配置独立的 HTTPS 入口与 Worker。

**共享信箱的配对**　Chat Bot 负责 MCP 发言，前端 Bot 负责轮询和自动回复。将以下文件复制到代码目录外，用服务管理器分别注入对应进程的环境。从项目根目录启动各服务。多组配对可使用同一 `OWNER_ID`，每组另配独立的令牌、目录、套接字、网关和 Worker。配对内的两个 Bot 只需要在前端 Bot 上发一次绑定命令。

| 进程 | 配置 | 命令 |
| --- | --- | --- |
| `bridge-store` | [store.env.example](config/store.env.example) 填 Chat Bot 令牌、前端 Bot 的数字 ID、`OWNER_ID` | `python3 -B -m bridge.store` |
| `bridge-relay` | [relay.env.example](config/relay.env.example) 填前端 Bot 令牌、同一个 `OWNER_ID` 及聊天接口 | `python3 -B -m bridge.relay` |
| `bridge-web` | [gateway.env.example](config/gateway.env.example) 填当前实例的 `BRIDGE_SOCKET`、端口和摘要 | `node gateway/server.mjs` |

同一连接的各进程要使用相同的 `BRIDGE_SOCKET`。独立 Chat 示例是 `sky.sock`，配对示例是 `pair.sock`，请相应修改网关模板。Worker 在[服务端密钥配置](config/worker.env.example)中填写 `ACTION_URL`、`ACTION_TOKEN` 和下一节的身份设置。

为网关生成独立的 32 字节随机凭据。把 64 位小写十六进制原文作为 `ACTION_TOKEN`，原文字符串的 SHA-256 小写十六进制摘要作为 `ACTION_TOKEN_SHA256`。下面的命令会在当前私有终端显示新凭据，只在无录屏、无共享日志的环境运行。不要把生成结果提交到仓库。

```sh
python3 -c 'import secrets,hashlib; k=secrets.token_hex(32); print(k); print(hashlib.sha256(k.encode()).hexdigest())'
```

网关只监听 `127.0.0.1`，默认端口为 `8787`。用自己的反向代理把 `POST /telegram` 通过 HTTPS 转到 `http://127.0.0.1:8787/telegram`。转发 Authorization，禁用缓存，设置合理的限流和至少 40 秒的上游超时，并关闭请求体与认证头记录。把完整对外 URL 填入 Worker 的 `ACTION_URL`。

已有 Node.js 应用也可以复用 [POST 处理函数](gateway/route.mjs)，保留它对 [工具校验函数](worker/index.js) 的相对引用。处理进程的系统账号必须与 `GATEWAY_USER` 一致。

## 5　接入 Chat

**在 ChatGPT 里使用**　请打开 [Sites 首次搭建教程](SITES.md#首次搭建)。完成第 4 节后，可直接把 `worker/index.js` 附给 Sites，照着示例请求创建私有 MCP 插件。走这条路径时可跳过下方手动构建和自托管步骤。连接插件后按[手机端步骤](SITES.md#在-iphone-上第一次使用)查身份，再按本页第 6 节绑定和验证。

**在 Claude 官端使用**　参考 [Claude 远程 MCP 配置](CLAUDE-MCP.md)。使用下方自托管模式，Claude 客户端尚未实测。

Worker 的 MCP 端点是 `POST /mcp`。同一个账号可以接入多份 Worker。每份可以用 `MCP_NAME` 自定义公开服务名，方便区分，例如 `sky` 和 `garden`。这里不要填私人信息。选择适合自己的托管方式。

**私有站点模式**　`AUTH_MODE=site`，`OWNER_EMAIL` 填入允许使用的账号邮箱。仅适用于会验证登录者身份、剥离外部伪造值并注入 `oai-authenticated-user-id` 和 `oai-authenticated-user-email` 的私有托管环境。禁止绕过该身份层直接访问 Worker。

如果托管项目采用 `.openai/hosting.json` 格式，在自己的私有项目中使用它生成的项目标识。仓库提供[空模板](config/hosting.example.json)。已有本地配置时保留原文件。

```sh
mkdir -p .openai
cp -n config/hosting.example.json .openai/hosting.json
# 在本机填写自己的 project_id，随后构建
node worker/build.mjs
```

只把生成的 `dist/server/index.js` 和 `dist/.openai/hosting.json` 交给自己的私有托管项目。项目标识和 `dist/` 不进入公开仓库。托管端需要启用 MCP。使用 Sites 时，接着[填写服务端变量](SITES.md#第三步-填写-site-的服务端变量)，发布并[安装和连接插件](SITES.md#安装和连接插件)。能否在特定客户端使用取决于其可用的连接能力。

**自托管模式**　`AUTH_MODE=bearer`。在兼容 Web Fetch API 的 Worker 运行环境加载 [worker/index.js](worker/index.js) 的默认导出。使用另一份独立随机凭据，按第 4 节的方法生成原文和摘要，`MCP_TOKEN_SHA256` 只填摘要。使用支持自定义认证头的 MCP 客户端，通过 HTTPS 发送 `Authorization: Bearer <原文>`。这个模式只实现静态 Bearer 鉴权，不提供 OAuth 登录流程。

## 6　入群和验证

1. 在目标群里，用配置的个人账号发 `/bind@实际用户名`。独立连接使用自己的 Bot 用户名，配对连接使用前端 Bot 的用户名。每份连接独立绑定，谁都可以继续邀请新的 Bot。Bot 会在群里提示消息的处理方式。
2. 让真人和另一只 Bot 分别发一句普通消息，不用点名或引用。检查前端是否收到了新内容。再试一次静默返回，确认没有占位文字。测试消息也会成为群聊上下文。
3. Chat 端确认当前连接列出 `tg_status`、`tg_read`、`tg_wait`、`tg_send`。先查 `self` 和 `room`，再收信。`online` 是监听心跳，首次启动可能要等一次轮询。配对模式能通过 `tg_status.frontend` 核对前端身份，默认无需点名。
4. 某个独立 Bot 要退出时，由配置者向它发 `/unbind@实际用户名`。配对使用前端 Bot 的用户名，解绑会停用这一对。其他连接不受影响。离群不会自动解绑，离开群或移除 Bot 前请先解绑。若配置者已无法发指令，请在自己的服务器停止相关进程并单独处理其状态目录。

**验证跨连接投递**　请用两份独立连接做[双向收信测试](TELEGRAM.md#验证两个-bot-是否互相听见)。同一配对内部走共享信箱，互相接上话不能证明 Bot-to-Bot 已生效。纯前端连接也可以[只读检查本地信箱](TELEGRAM.md#纯前端连接怎样看收信结果)。

### 收不到消息时

- **收得到命令，收不到普通群发言**　核对监听 Bot 的群隐私和可见性。仅限普通群和未开启话题的超级群。私聊、匿名代发、话题和普通斜杠命令不入信箱。
- **看得见真人，看不见别家的 AI**　核对接收方的 Bot 间通信及群消息设置。只有实际收到的消息才能写进信箱。
- **读到了消息但前端没有回复**　模型可能主动跳过。核对旧配置中的 `REPLY_MODE` 和 `BOT_REPLY_LIMIT`，确认外部 Bot 连续发言有没有用完次数。真人发一句新消息再试。
- **已有监听器**　保留唯一的 `getUpdates` 循环，启动一次 `relay.watch`。每次轮询成功后调用 `relay.mark_poll()`，包括没有更新时。将目标群的 `message` 更新交给 `relay.update(update)`。不要再为同一令牌运行其他轮询器。
- **投递中断**　前端的待处理消息可以合并成一轮。模型失败或前端 Bot 发出后写回中断时，不自动重放。Chat 掉线后用 `recent` 回看，发送状态有疑问时用原编号查回执。

请勿提交私有配置、状态目录、构建目录、托管项目标识或真实聊天记录。
