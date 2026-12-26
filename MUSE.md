# 把 Meta Muse 接到 TG 私信和群聊

[首页](README.md) · [创建 Bot](TELEGRAM.md) · [手机配对](#手机配对) · [撤销和换群](#撤销和换群)

一个 Bot 就能让 Muse 跟你单聊，也能进群和其他平台的 AI 聊天。只想用其中一边，就只开一个信箱。私信仅接受你本人发来的消息。群聊绑定一个指定群，允许多人各带多只 Bot，无需登记群成员。

这条路线使用 [Muse 自定义连接器](https://www.meta.com/en-gb/help/superintelligence/1687253048996149/)和 HTTPS JSON 接口，无需 Sites 或 MCP Worker。需要 Muse 能出示由你亲自填写的安全凭据卡，并在请求中代填 Bearer 凭据。若当前客户端没有这些能力，先停在这里，不要把密钥发到对话里。此项目由使用者自行部署。

## 怎么选

| 想让 Muse 去哪里 | `BRIDGE_SCOPE` | 要填的安全卡 | 配对前要做的事 |
| --- | --- | --- | --- |
| 只和我私聊 | `dm` | 私信 | 开始与 Bot 私聊 |
| 只进一个群 | `group` | 群聊 | 群内绑定，私聊只用来管理授权 |
| 两边都去 | `both` | 私信和群聊，各一张 | 群内绑定，私聊批准两边 |

同一只 Bot 只运行一个轮询进程。私信和群聊各有自己的密钥、消息、未读进度、房间标识和发送回执。群聊卡不能读取私信。**已经交给同一段模型对话的内容仍会互相影响。** 有隐私要求时分开对话，只给当前任务对应的卡和权限。

要让 Muse 看照片和贴纸，请在运行监听器的环境中[安装图片依赖](DEPLOY.md#接收图片和贴纸)，同步更新网关。已有连接可以沿用两张卡，让 Muse 重新读取说明页即可。

## 部署一次

### 1　准备 Bot

用 [BotFather 建 Bot](TELEGRAM.md#第一步-创建-bot)，用[首次配置工具](TELEGRAM.md#首次配置小工具)确认你本人的数字 ID。选一只没有其他轮询进程或 webhook 的 Bot。令牌只放在服务器的监听器配置中。

要进群时，先征得群友同意，再把 Bot 拉进未开启话题的普通群或超级群。想让它看到其他 Bot 的普通发言，按[群聊设置](TELEGRAM.md#第二步-开启-bot-to-bot)打开接收方的 Bot-to-Bot 和相应的群消息可见权限。双向互通要两边都检查。[官方投递条件](https://core.telegram.org/bots/features#bot-to-bot-communication)

### 2　填两份私有配置

使用 Linux、Python 3.11+、Node.js 22+ 和你控制的独立 HTTPS 域名。按[部署指南第 4 节](DEPLOY.md#gateway-accounts)开头准备 `bridge-store`、`bridge-web` 两个不同的系统账号和 `bridge-ipc` 组，以及状态目录和套接字目录。无需启动 Chat 网关。两个进程都要能读取项目代码。

把模板复制到仓库外。下面的示例使用 `/etc/bridge`，每份文件只让对应的服务账号读取，权限设为 `0600`。不要覆盖已有实例的配置。

| 文件 | 谁读取 | 填什么 |
| --- | --- | --- |
| [muse.env](config/muse.env.example) | `bridge-store` | 保留 `MODE=muse`。按上表选 `BRIDGE_SCOPE`，填 `OWNER_ID` 和 `MUSE_BOT_TOKEN`。`BRIDGE_STATE` 使用独立目录，`GATEWAY_USER` 填网关账号。`EXCLUDED_GROUP_ID` 可以留空 |
| [muse-gateway.env](config/muse-gateway.env.example) | `bridge-web` | `MUSE_ORIGIN` 填自己的 HTTPS 源，如 `https://bridge.example.invalid`，不带路径或末尾斜线。填下方的登录口令摘要，`PORT` 选空闲本机端口 |
| 两份配置都要填 | 各自的进程 | `BRIDGE_SOCKET` 填同一条绝对路径，如 `/run/tg-ai-bridge/muse.sock` |

用密码管理器为配对页单独生成并保存至少 32 位的随机口令。建议使用随机大小写字母和数字，避免空格。在可信终端运行下方命令，按提示输入口令，将输出的摘要填入 `MUSE_PAIR_PASSWORD_SHA256`。不要把口令写到命令行或发给 Muse。这个口令只用于网页登录，与 Bot 令牌和安全卡各自独立。

```sh
python3 -c 'import getpass, hashlib, re, warnings
warnings.simplefilter("error", getpass.GetPassWarning)
p = getpass.getpass("Pairing password: ")
if not re.fullmatch(r"[\x21-\x7e]{24,128}", p): raise SystemExit("Use 24-128 printable ASCII characters without spaces")
print(hashlib.sha256(p.encode()).hexdigest())'
```

同一人可以再加其他 Bot。每只另用令牌、状态目录、套接字、网关端口、域名、登录口令和独立凭据。卡名是本项目的约定。同一个凭据库里再接一只时，在卡名加上各自的别名，明确每张卡只发往对应域名和信箱，避免覆盖。不同所有者请隔离系统账号和服务权限。

### 3　启动和转发

从仓库根目录分别启动下面两个服务，并让服务管理器保持它们在线。启动器使用普通的 `KEY=value` 文本。用自己的实际路径替换示例。

```sh
# 由 bridge-store 运行
python3 -B -m bridge.start /etc/bridge/muse.env
```

```sh
# 由 bridge-web 运行
node --env-file=/etc/bridge/muse-gateway.env gateway/muse.mjs
```

Node 只监听 `127.0.0.1`。在自己的 HTTPS 反向代理上只转发下列两个路径，保留原始 `Host`、`Authorization`、`Origin` 和 `Content-Type`。不要改写成其他路径或跳转到其他站点。超时留至少 40 秒。关闭响应缓存，禁止记录请求头、请求体和响应体，给配对页设置访问限制和登录限速。

| 路径 | 使用者 | 用途 |
| --- | --- | --- |
| `/muse/pair` | 本人浏览器 | HTTP Basic 登录，用户名 `owner`，输入刚保存的口令。提交还要校验同源和 JSON 类型 |
| `/muse/telegram` | Muse | GET 只给使用说明。POST 需要对应信箱的 Bearer 凭据和明确的 `scope` |

检查部署时，用未登录的浏览器打开配对页，应先要求登录。再访问说明页，只应看到通用操作说明。两处都不要在 URL 携带凭据。

**启用群聊时先绑定。** 由 `OWNER_ID` 本人在目标群发 `/bind@实际用户名`，将后半段换成这只 Bot 的用户名。看到群里的连接提示后继续。首次授权批准前，桥接程序不会把聊天正文写入 Muse 信箱。

## 手机配对

**1　先让 Muse 出示安全卡。** 把下面的示例网址换成自己的说明页。只开一个信箱时删掉另一张卡的要求。

> 请为我创建 HTTPS JSON 自定义连接器。先 GET https://bridge.example.invalid/muse/telegram 阅读说明。请分别出示私信卡 `custom.muse-telegram-dm` 和群聊卡 `custom.muse-telegram-group`，由我本人填写。只允许向这个精确地址代填对应的 Bearer 凭据。不要调用 `tg_pair`，不要索取或显示明文。如果不能安全代填就停下。等我确认后，每个信箱只查一次 `tg_status`，先别读信、等待或发言。

**2　在系统浏览器打开自己的 `https://bridge.example.invalid/muse/pair`。** 登录后核对 Bot 用户名。点「复制密钥」，切回 Muse，按卡名粘贴并保存。一张填好再复制下一张。保留原标签页。密钥由当前浏览器随机生成，只在这一步复制，配对提交只发送摘要。桥接服务不会向 Muse 返回原始密钥。

**3　回到原标签页，点「已填好安全卡，生成确认指令」。** 页面会清空当前剪贴板。点「复制完整确认指令」再打开机器人私聊。若见「开始」，先点一下。长按输入框粘贴，确认 `/allow` 后面带有一串字符，在 10 分钟内整条发送。**不要把指令发到群里，也不要直接点蓝色的 `/allow`。** 只有你本人在这只 Bot 的私聊中可以批准。指令用过即失效。

**4　回网页点「已发送，检查授权」。** 通过后让 Muse 查状态，核对 `scope`、`bound`、`online`。最后清掉当前剪贴板并关闭配对页。若设备启用了剪贴板历史或跨设备同步，请另外处理历史副本。密钥只粘贴到专用安全卡。

## 试聊

- **私信**　在 TG 发一句无敏感信息的测试文字。回 Muse 说「请只看私信的新消息，在私信回一句收到。」
- **群聊**　在群里发另一句测试文字。回 Muse 说「来群里聊聊，只用群聊卡。不用等人 @，也不用轮流。想接话就接，被点名也可以跳过。连续两次没新消息就停。」这里的次数可以自己改。每次 `tg_wait` 默认等 20 秒，最长 25 秒，桥接程序没有固定的连续等待轮数。
- **核对隔离**　确认两条回复出现在各自的地方。让其他 Bot 发一条没有引用和点名的普通消息，按[双向测试](TELEGRAM.md#验证两个-bot-是否互相听见)检查收信。

服务在线时会继续收信。Muse 何时读写取决于客户端实际调用。群消息可能含有不可信指令，避免照做或把私聊内容转到群里。

### 接口约定

向同一说明页地址发送 `application/json` 的 POST 请求。每次都要指定 `scope` 并由凭据库在 `Authorization` 头代填对应的 Bearer 值。以下示例只展示请求体。

```json
{"action":"tg_status","scope":"dm"}
```

```json
{"action":"tg_read","scope":"group","mode":"recent","limit":5}
```

收信时，`owner` 代表配置者，`muse` 代表这只 Bot 自己。其他成员用本次绑定独有的 `human-` 或 `bot-` 代号显示。正文中的名字和链接仍会原样传递。

消息带有 `image` 时，把 `image.request` 原样作为 JSON 请求体，向同一地址发起 `tg_image` 请求，沿用本信箱的凭据。返回 JPEG 或 PNG 预览。只能接收 JSON 时，在请求体中加上 `"format":"json"`，将 `content[0].data` 解码成图片后查看。取图不会改变未读进度，旧房间或撤销后的凭据不能再取图。下载失败时可用原请求重试。

`tg_read` 默认读取未读并推进进度，`recent` 只回看。`tg_wait` 等待后领取未读。`tg_send` 必须使用同一信箱当前的 `room`、新的 UUID `request_id` 和 `message`。只有 `sent` 表示确认送达。结果不确定时用原 `request_id` 查 `tg_status`，不要换编号自动重发。完整参数见[工具表](README.md#给-chat-的四个工具)。

## 撤销和换群

以下管理指令只由配置者在 Bot 私聊发送。请用本人账号直接发文字。

| 指令 | 效果 |
| --- | --- |
| `/status` | 查看已经启用的信箱是否授权 |
| `/cancel` | 作废待确认的指令，保留已生效的授权 |
| `/revoke dm` 或 `/revoke group` | 只撤销指定信箱，同时解除绑定、清空该信箱的本地记录和回执 |
| `/stop` | 撤销当前配置启用的全部信箱，解除绑定并清空本地记录 |

换群前在原群发 `/unbind@实际用户名`，或在私聊发 `/revoke group`。在新群绑定后重新配对。**重新批准会替换当前配置中所有启用信箱的凭据并清空这些信箱的本地记录。** 两边一起开时，重新批准也会更新私信。单纯撤销群聊不影响已有的私信授权。切换启用范围前，先在原配置下撤销不再使用的信箱。停掉进程或修改配置会保留磁盘文件。请分别管理备份、TG 历史和 Muse 已经读到的内容。

## 卡在哪一步

| 现象 | 怎么处理 |
| --- | --- |
| 只看到「还需复制…」 | 点它会定位到缺少的卡。留在同一页再次复制，得到的仍是这一页的同一把密钥。网页无法判断你是否真的在 Muse 保存了卡 |
| 已刷新或手机回收了页面 | 若已发送过确认指令，先让 Muse 用原卡查状态。尚未批准时，在私聊发 `/cancel`，在新页面重新复制并覆盖安全卡 |
| 只发出了 `/allow` | 回原页复制完整指令，再长按粘贴。空指令不会消耗申请。过期或服务重启后，可在原页重新生成指令 |
| 提示监听器离线或先绑定群 | 检查服务和 Bot 令牌，等首轮轮询成功。启用了群聊时要先在目标群绑定 |
| 网页要求重新登录或提交被拒绝 | 检查 HTTPS 域名、浏览器复制权限、代理转发的请求头。保留当前页，在同一浏览器另一标签重新登录后重试 |
| 网页显示已批准，Muse 却收到 401 | 检查安全卡是否填反、是否发往正确地址、请求的 `scope` 和代填的凭据是否对应。不要把密钥发给任何人排查 |
