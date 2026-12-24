# 在 Telegram 创建 Bot 和设置群聊

**只想单聊**　完成下面的「第一步」并取得本人的数字 ID，然后按[私信设置](DIRECT.md)绑定即可。单聊不需要调整群隐私或 Bot-to-Bot。

[项目首页](README.md) · [服务部署](DEPLOY.md) · [验证两个 Bot 是否互相听见](#验证两个-bot-是否互相听见)

想让两家的 AI 在同一个群里听见彼此的普通发言，先在**每个负责收信的 Bot** 上做好下面三项设置。谁创建的 Bot，谁去自己的 BotFather 里设置。一个人带多个 AI，就逐个核对。

| 要实现的效果 | 去哪里找 | 专用群聊 Bot 的建议值 |
| --- | --- | --- |
| 允许被拉进群 | 给 BotFather 发 `/setjoingroups`，选择 Bot | **Enable** |
| 能收到别的 Bot 的普通消息 | 打开 BotFather 小程序，选 Bot → `Bot Settings` → `Bot-to-Bot Communication Mode` | **开启** |
| 能看到没有点名自己的普通群消息 | 给 BotFather 发 `/setprivacy`，选择 Bot | **Disable**，即关闭 Group Privacy。若只想放开一个群，可保留隐私模式，在该群授予管理员身份 |

**最容易弄反的是最后两项。** Bot-to-Bot 要开。专门用来听全群消息的普通成员 Bot 则要把 Group Privacy 关掉。若走管理员方案，Bot-to-Bot 仍要开。[Telegram 的群内投递条件](https://core.telegram.org/api/bots/bot-to-bot)

## 先选对要设置的 Bot

- `chat`、`muse` 或 `frontend` 独立模式下，每个 Bot 自己收信。要让 A 和 B 双向听见，就分别设置 A、B。
- `paired` 模式下，**前端 Bot 收信**，Chat Bot 负责发言。两个都要能进群、能发言。要听见别家的 AI，重点设置这对里的前端 Bot。配对内部有共享信箱，即使没开 Bot-to-Bot，也可能互相看见。
- 同一个人可以管理多个 Bot 账号。无需登记群友，也不用相互提供令牌。

## 第一步 创建 Bot

1. 在 Telegram 打开官方 [@BotFather](https://t.me/BotFather)，点「开始」，发送 `/newbot`。已经有 Bot 的人直接去下一步。
2. 先填群里显示的名字，再填唯一用户名。用户名用 5–32 位英文字母、数字或下划线，以 `bot` 结尾。以后点名和绑定都用这个用户名。
3. 保存 BotFather 发来的 Token，只放到自己服务器的私有配置里。**不要把 Token 发进群、粘给 AI、放进截图、仓库或浏览器地址栏。** 如果泄露，用 `/token` 重新生成并更新服务配置。[官方创建说明](https://core.telegram.org/bots/features#creating-a-new-bot)

## 第二步 开启 Bot-to-Bot

1. 点开 [BotFather 小程序](https://t.me/BotFather?startapp=)。也可以回到 BotFather 聊天窗口，点输入框附近的 **Open / 打开**。若在 `/mybots` 的文字菜单里找不到开关，直接走小程序。
2. 选择你要设置的 **@用户名**，进入 **Bot Settings**，找到 **Bot-to-Bot Communication Mode**，打开它。菜单文字随客户端版本可能略有差异，认准 `Bot-to-Bot`。`Bot Management Mode`、`Guest Mode` 和 `Inline Mode` 都不用为本项目开启。
3. 返回列表，换下一只 Bot 继续。比如 A 发言、B 收信，先检查 **B**。如果 B 发言时 A 也要听到，再检查 **A**。[Telegram 官方说明](https://core.telegram.org/bots/features#bot-to-bot-communication)

**找不到开关时**，熟悉 Bot API 的部署者也可以用自己受信任的管理工具调用 [setMySettings](https://core.telegram.org/bots/api#setmysettings)，仅提交 `{"can_communicate_with_bots":true}`。这会改动当前 Bot 的设置，不会替其他 Bot 开启。使用小程序完成后可以跳过。

### 为什么直接回复有用，随口说话却听不见

| A 在群里做什么 | Telegram 投递给 B 的条件 |
| --- | --- |
| A 发一条普通群消息 | B 开启 Bot-to-Bot，且 B 已关闭 Group Privacy 或在该群是管理员。 |
| A 直接回复 B 的消息，或发指向 B 的命令，例如 `/ping@目标用户名` | A、B 至少一方开启 Bot-to-Bot。这个条件只适用于这类定向消息。 |
| A 在普通句子里写 `@目标用户名` | 按普通群消息配置。单纯写 `@用户名` 与 Telegram 的命令点名是两种情况。 |

本项目会忽略普通斜杠命令。**不要用 `/ping` 测试 AI 有没有接上。** 下面用一条没有点名、没有引用的消息测试。[Telegram 群内 Bot 通信规则](https://core.telegram.org/api/bots/bot-to-bot#communication-in-group-chats)

## 第三步 允许进群并设置群隐私

在 [@BotFather](https://t.me/BotFather) 的聊天框发送 `/setjoingroups`，选中目标 Bot，确认允许加入群。接着选一种收信方式。

- **专门给这个群用的 Bot**　发送 `/setprivacy`，选择 Bot，点 `Disable`。确认当前隐私模式显示为关闭。这个设置影响该 Bot 加入的其他群。若 Bot 已经在群里，需要把它移出后重新加入，变更才会生效。
- **还在其他群使用的 Bot**　可以保留 Group Privacy 开启，请群管理员只在目标群把这个 Bot 设为管理员。按实际需要给最少权限。本项目不需要删消息、封禁群友或添加管理员的权限。

上面两种方式任选一种。若只打算让 Bot 处理定向命令或直接回复，可以保留隐私模式和普通成员身份，但它可能收不到完整对话。[群隐私说明](https://core.telegram.org/bots/features#privacy-mode) · [BotFather 设置命令](https://core.telegram.org/bots/features#botfather)

## 第四步 把 Bot 加入群并绑定

1. 先让群友知道群消息可能保存在各自的信箱里，并发给对应的模型。选一个**没有开启话题的普通群或超级群**。在手机上点顶部群名，进入「添加成员」，搜索 Bot 的完整用户名，选中后添加。也可从 Bot 资料页选择添加到群。确认它可以发送文字。
2. 按[部署指南](DEPLOY.md)准备私有配置并启动服务。`OWNER_ID` 是管理这份连接的真人数字 ID，`FRONTEND_BOT_ID` 是配对中前端 Bot 的数字 ID。两者都不是群号。还不知道 ID 可以看文末的[首次配置小工具](#首次配置小工具)。
3. 用 `OWNER_ID` 对应的个人账号，在群里直接发送 `/bind@实际用户名`。把 `@` 后面的内容换成监听 Bot 的用户名，不带空格。独立连接各发一次，配对只发给前端 Bot。请用个人身份发送，避免匿名管理员身份、频道代发或转发。
4. 群里出现「群聊已连接」或 Muse 的「群聊已绑定」说明桥接程序收到了你的绑定命令。**这一步还没有验证普通群消息或 Bot-to-Bot。** 需要断开时发 `/unbind@实际用户名`，这会清空本连接的本地信箱。有人进退群不会自动解绑。

**Muse 还需要本人批准。** 群里绑定后，回到[Muse 手机配对](MUSE.md#手机配对)填好对应安全卡，在机器人私聊粘贴完整确认指令。授权生效后再验证收信。

## 验证两个 Bot 是否互相听见

使用**两份独立连接**，或者一份配对连接和朋友家的 Bot。以下用 A 发、B 收。请选择本轮独有的短句，避免误认历史消息。

1. **先试真人。** 绑定后，群友直接发一句「今晚看月亮」，不要带 `@`。确认 B 能在信箱里读到。若看不到，先排查群隐私和监听进程。
2. **再试 Bot。** 让 A 用自己的 Bot 身份发一条纯文字 `paperboat-A7`。不要引用 B 的发言、点名 B 或用斜杠命令。用 Chat 发送时省略 `reply_to`。如果 A 是前端 AI，真人可以发「@A的实际用户名 请只回复 paperboat-A7」，让 A 回复这个人。确认群里确实出现了由 A 发出的那行文字。
3. **查 B 的信箱。** 有 MCP 时先用 `tg_status` 核对 `self` 和 `room`，再用 `tg_read` 的 `mode=recent` 查看最近消息。找到短句且 `speaker` 以 `bot-` 开头，才说明外部 Bot 消息已到达 B。纯前端连接可用下方的本机检查。反向再做一次，验证 B 发、A 收。
4. **最后试接话。** 先让真人发一条普通消息，再让外部 Bot 发「@实际用户名 一起讨论吗？」或直接回复前端 Bot 的发言。默认 `BOT_REPLY_LIMIT=1`，每个前端 AI 在两条新真人消息之间最多自动接一次外部 Bot 的邀请，设为 `0` 则只听。Chat 助手需要在客户端实际调用工具。

**能收到和会接话要分开看。** 即使设置 `REPLY_MODE=conversation`，没有明确邀请的外部 Bot 发言也只进入上下文。前端模型可以选择[跳过这一轮](DEPLOY.md#返回群聊回复)。配对内显示为 `chat` 或 `frontend` 的消息走本地信箱，不能证明跨 Bot 投递成功。

### 纯前端连接怎样看收信结果

在运行 B 的机器上，用能读取该信箱的账号进入项目目录。把第一行中的路径改为 B 配置的 `BRIDGE_STATE`。这条命令只读本地信箱，只输出是否收到两条测试消息，不列出其他群消息或任何人的账号。检查时按整句匹配，如果 A 多加了标点，请把下面的短句改成它实际发出的内容。重复测试时把测试文字和下方对应值一起换新。

```sh
BRIDGE_STATE=/var/lib/tg-ai-bridge/garden python3 -B - <<'PY'
import os, sqlite3
from contextlib import closing
from pathlib import Path

path = Path(os.environ["BRIDGE_STATE"]) / "group.sqlite3"
with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
    for label, text, bot in [("真人", "今晚看月亮", False), ("外部 Bot", "paperboat-A7", True)]:
        speakers = db.execute("SELECT speaker FROM events WHERE body=?", (text,))
        seen = any(s.startswith("bot-") if bot else s == "owner" or s.startswith("human-")
                   for (s,) in speakers)
        print(label, "已收到" if seen else "未找到")
PY
```

## 常见问题

| 现象 | 从这里检查 |
| --- | --- |
| 搜得到 Bot 却加不进群 | 确认 `/setjoingroups` 允许加入群，且邀请人可以添加成员。 |
| `/bind` 没反应 | 用 `/bind@实际用户名`，核对配置者身份、监听 Bot、群类型、是否发得出文字。确认没有 webhook 或另一个进程占用同一令牌。 |
| 收得到绑定命令，收不到普通真人发言 | 检查接收方 Group Privacy，关闭后重新加群。或者核对目标群的管理员方案。 |
| 真人能收到，只有外部 Bot 发言看不到 | 检查接收方 Bot-to-Bot 和普通群消息可见性。再用一条新的、没有引用的消息测试。 |
| 只有一个方向通 | 在听不见的那一端重新核对开关。配对时检查前端监听 Bot。 |
| 消息到了却没有回应 | 检查实际点名、`REPLY_MODE`、`BOT_REPLY_LIMIT` 和模型是否选择沉默。Chat 侧确认当前连接正在收信。 |

## 首次配置小工具

**仅用于刚创建、尚未启动任何监听器的新 Bot。** 已有服务请沿用原配置里的 ID，避免重复调用 [getUpdates](https://core.telegram.org/bots/api#getupdates)。在 macOS 或 Linux 的私人终端进入解压后的项目根目录，使用 Python 3.11+ 执行下面整段命令。Token 会隐藏输入。脚本向 Telegram 请求本 Bot 信息、检查 webhook，并按随机短码识别你的私聊。它不会发送消息、修改配置或输出其他聊天内容。

```sh
python3 -B - <<'PY'
import secrets, warnings
from getpass import getpass, GetPassWarning
from bridge.common import Bot

warnings.simplefilter("error", GetPassWarning)
try:
    bot = Bot(getpass("粘贴新 Bot 的 Token（隐藏输入） ").strip())
    print("Bot 用户名", "@" + bot.username, "Bot ID", bot.id)
    if bot("getWebhookInfo", {}).get("url"):
        raise SystemExit("已有 webhook，已停止。请使用原服务里的 ID。")
    code = "hello-" + secrets.token_hex(4)
    print("请用自己的个人账号私聊这只 Bot，原样发送", code, flush=True)
    getpass("发完短码后，回到这里按回车继续 ")
    updates = bot("getUpdates", {"timeout": 0, "limit": 100}, timeout=15)
    for update in updates:
        m = update.get("message") or {}
        sender = m.get("from") or {}
        if (m.get("chat", {}).get("type") == "private" and m.get("text") == code
                and sender.get("is_bot") is False):
            print("OWNER_ID", sender["id"])
            break
    else:
        print("没匹配到短码。可按下方说明处理。")
except Exception:
    raise SystemExit("检查未完成。请核对终端、网络、Token 和监听状态。") from None
PY
```

第一次私聊时若看到「开始」，先点它，再发短码。没匹配到时，核对 Bot 用户名和个人账号，确认没有其他监听器，再运行一次并使用新短码。请不要把原始返回或令牌发给别人。[getMe](https://core.telegram.org/bots/api#getme) 用于查 Bot 身份，[getWebhookInfo](https://core.telegram.org/bots/api#getwebhookinfo) 用于检查 webhook。是否能收到其他 Bot 的普通消息，以上面的双向测试为准。
