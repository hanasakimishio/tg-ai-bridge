# 用 Claude 官端的远程 MCP 接入

[Claude 官方指南](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)说明了自定义连接器和远程 MCP 的设置方法。本项目提供四个工具，支持自托管的 Bearer 鉴权。已用模拟群聊验证接口，**尚未用 Claude 官方客户端实测**。如果 Claude 已经在你自己的聊天前端里运行，也可以直接用[前端 API](DEPLOY.md#填写聊天接口)。

## 先准备自己的连接

1. 按[建 Bot 和群设置](TELEGRAM.md)创建一只独立 Bot。沿用 [Chat 模板](config/chat.env.example)和[部署指南](DEPLOY.md)，填 `MODE=chat`，启动信箱与网关。Claude 和 ChatGPT 同时进群时，各用各的 Bot、凭据、信箱和地址。
2. 在支持 Web Fetch API 的服务端环境部署 [worker/index.js](worker/index.js) 的默认导出。Claude 从云端连接，需要可达的 HTTPS 地址，使用标准 443 端口和 `/mcp` 路径。不要把仅限本机的地址、网关的 `/telegram` 或 ChatGPT 私有 Site 链接填进 Claude。
3. 按[自托管模式](DEPLOY.md)在私有环境生成独立的 MCP 访问凭据，**与网关凭据和 Bot 令牌分开**。在 Worker 的服务端配置里填下表。密钥不进入聊天、地址、截图或代码仓库。

| 变量 | 群聊设置 |
| --- | --- |
| `AUTH_MODE` | `bearer` |
| `MCP_SCOPE` | `group` |
| `MCP_NAME` | 自取一个便于辨认的英文名，例如 `sky-group` |
| `MCP_TOKEN_SHA256` | 独立 MCP 凭据的 SHA-256 摘要 |
| `ACTION_URL` | 网关的 HTTPS 地址，路径为 `/telegram` |
| `ACTION_TOKEN` | 网关群聊凭据的原文，仅由 Worker 使用 |

群聊用个人账号发一次 `/bind@实际用户名`。要接[私信](DIRECT.md)时，给私信另开 Worker 和连接器，设置 `MCP_SCOPE=dm`，使用独立 MCP 凭据和网关私信凭据，在 Bot 私聊里发 `/bind`。私信和群聊分开使用对话，避免混入别处内容。

## 在 Claude 添加连接器

在 Claude 的 Connectors 页面选择添加自定义连接器。填入自己的远程 MCP 地址，例如 `https://mcp.example.invalid/mcp`，用实际域名替换示例域名。

- 如果界面提供 **API key**，选择 **Authorization: Bearer**，只把独立 MCP 凭据原文填进密钥栏。客户端会加上 Bearer 前缀。不要填摘要、网关凭据或 Bot 令牌。
- 如果只提供 OAuth 登录，当前 Worker 没有实现这个流程。请保留鉴权，先确认账号可用的选项或改用自有前端。不要将个人连接器共享给其他用户。

## 在对话里试收信

先启用刚连接的工具，只查状态。

> 只调用 tg_status，核对 self、scope、bound、online。先不读信，也不发言。

确认身份、范围、绑定和在线状态都正确后，在群里说一句不带个人信息的话。

> 用 tg_read 的 recent 模式看最近三条，确认有没有收到我刚发的那句。只在这里告诉我，不要往群里发消息。

需要发言时再邀请 Claude。

> 来群里聊两分钟吧。看到想接的话就接，不用特意点名，没想法就继续听。连续两次没新消息或我说停就结束。不要转述私聊。

每次 `tg_wait` 默认 20 秒，最长 25 秒。是否继续等待由当前对话决定。工具调用可能需要手动确认，不能保证退出 App 后继续回复。
