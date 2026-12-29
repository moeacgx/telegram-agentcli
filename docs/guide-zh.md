# 安装与账号管理

[首页](../README-zh.md) · [接入 MCP](#mcp) · [安装 Skill](#skill) · [多账号](#多账号) · [批量登录](#批量添加账号) · [配置](#配置) · [常见问题](#常见问题)

## 快速开始

**独立包**　从 [GitHub Releases](https://github.com/moeacgx/telegram-agentcli/releases) 下载对应平台的压缩包和同名 `.sha256` 文件。按[独立包指南](standalone.md)校验、解压并配置 `PATH`，然后直接登录。包内自带运行环境。

**源码安装**　在运行 Agent 的电脑上准备 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
```

仅使用 Skill 或 CLI 时，安装命令可换为 `uv tool install -e .`。首次使用 `uv tool` 时可运行 `uv tool update-shell` 并重启终端和 Agent。

**登录**　先用 `tg --version` 和 `tg accounts --json` 检查安装和已有账号。添加账号时，运行 `tg login --account 工作号 --web`，打开返回的完整 `url`。扫码或输入手机号前，可以在网页上[配置 API 和代理](#配置)。

登录后用 `tg me --account 工作号` 核对身份，运行 `tg use 工作号` 可设为默认账号。按客户端支持的方式选择 [MCP](#mcp) 或 [Skill](#skill)。

## MCP

### 默认使用 Streamable HTTP

在本机用密码管理器生成并保存随机令牌。将它设为服务端环境变量 `TG_MCP_TOKEN`，启动服务并保持运行。
例如在 PowerShell 7.1+ 中隐藏输入令牌，再启动默认的只读服务：

```powershell
$env:TG_MCP_TOKEN = Read-Host "本机 MCP 令牌" -MaskInput
tg-mcp
```

也可将 `TG_MCP_TOKEN` 写入[服务端配置文件](#配置)，然后运行 `tg-mcp`。需要通过 MCP 发起网页登录时，
改用 `tg-mcp --scopes read,login`。完整写法为 `tg-mcp --transport streamable-http --port 8765 --scopes read,login`。

在同一台电脑的客户端中添加 Streamable HTTP 服务，地址填 `http://127.0.0.1:8765/mcp`，
每次请求都带上 `Authorization: Bearer <令牌>`。以下是 Codex 的 TOML 配置：

```toml
[mcp_servers.telegram]
url = "http://127.0.0.1:8765/mcp"
bearer_token_env_var = "TG_MCP_TOKEN"
```

客户端进程也要能读取同一令牌。上面的 PowerShell 赋值只对当前终端和它随后启动的子进程生效。
服务端令牌缺失或全为空白时，程序会在监听前退出。遇到 HTTP 401 时，核对客户端是否发送了正确的 Bearer 令牌。

连接后用 `tools/list` 查看工具，再用 `tools/call` 调用 `telegram_context`，参数为 `{"account":"工作号"}`。
核对返回的 `account`、`scopes` 和登录状态。传 `{}` 则使用当前默认账号。两种传输共用同一套账号与权限规则。

### 迁移旧版 stdio 配置

升级前检查客户端的 `command` 和 `args`。无参数的 `tg-mcp` 和只传 `--scopes` 的命令现在都启动 HTTP。
即使子进程继承了令牌，等待 stdio 握手的旧客户端也可能超时。

- 转用 HTTP 时，停用旧的子进程配置，单独启动一次服务，按上面的地址和令牌连接。
- 继续用 stdio 时，在原有 `args` 中加上 `"--transport", "stdio"`，保留原来的权限参数。此模式无需 HTTP 令牌。

<details>
<summary>stdio 客户端示例（读取和网页登录）</summary>

```json
{
  "mcpServers": {
    "telegram": {
      "command": "tg-mcp",
      "args": ["--transport", "stdio", "--scopes", "read,login"]
    }
  }
}
```

</details>

### 工具权限

默认权限为 `read`。发送消息时增加 `write`，管理公开用户名、私密状态、所有权或文件夹链接时增加 `admin`。例如 `read,login,write,admin` 开放全部工具。`--scopes` 优先于 `TG_MCP_SCOPES`。

| 权限 | 工具 |
| --- | --- |
| 账号和权限查询 | `telegram_accounts`、`telegram_context` |
| `read` | `telegram_chats`、`telegram_history`、`telegram_admins`、`telegram_doctor` |
| `read` | `telegram_mentions`、`telegram_replies`、`telegram_search`、`telegram_message_context` |
| `login` | `telegram_login`、`telegram_login_batch`、`telegram_use_account` |
| `write` | `telegram_send`、`telegram_auto_reply` |
| `admin` | `telegram_set_username`、`telegram_set_private`、`telegram_transfer_owner` |
| `read` 或 `admin` | `telegram_folder_preview` |
| `admin` | `telegram_folder_share`、`telegram_folder_links`、`telegram_folder_link_edit`、`telegram_folder_link_revoke`、`telegram_folder_join` |
| `read`、`login` 或 `admin` | `telegram_task_status` |
| 登录任务用 `login`，转让任务用 `admin` | `telegram_task_cancel` |

<details>
<summary>调用参数与重试</summary>

账号相关工具接受 `account`。`telegram_chats` 支持 `account="工作号,个人号"` 和 `unread_only=true`。
切换默认账号时调用 `telegram_use_account`。写入、登录和切换使用唯一 `request_id`，取消按任务编号处理。
同一进程按账号和请求编号最多缓存 1024 个请求。登录会话、参数或授权规则变化后，原编号重试会被拒绝。
限流后重试会重新核对已解析的会话、接收人和文件夹范围。目标变化时返回 `request_conflict`，请先核对实际目标。
重试时复用原编号和参数。省略账号的请求在缓存中绑定首次选择的账号，切换默认账号后仍复用首次结果。
转让时传 `chat_id` 和 `user_id`，`dry_run=true` 可先预览。
默认通过网页确认。已授权直接提交时可同时传 `confirm=true` 和 `two_factor_secret`，
注意 MCP 客户端可能保留参数记录。Skill 也可用 `--confirm --2fa-stdin` 从标准输入读取密码。

</details>

## Agent 授权与预览

先用 `tg accounts --json` 核对标签，用 `tg --account 工作号 me` 和 `tg --account 工作号 chats --json` 核对用户和会话 ID。
在本机保存下列 JSON，将 `TG_AGENT_POLICY` 设为文件的绝对路径。示例只允许工作号在指定群组中读取、搜索和发送。

```json
{
  "accounts": {
    "工作号": {
      "user_id": 10001,
      "chats": [-1001234567890],
      "actions": ["accounts", "me", "chats", "hist", "search", "context", "send"]
    }
  }
}
```

每个标签绑定实际 Telegram 用户 ID。省略 `chats` 允许该账号的全部会话，空数组禁止访问任何会话。
使用带正负号的 Telegram 会话 ID。别名和用户名解析后再校验。每次调用都会读取授权文件，文件损坏时拒绝执行。

- MCP 同时受 `--scopes` 和授权文件限制。Skill 自动调用 `tg --agent`。普通手动 `tg` 命令由本机管理员使用，文件夹 REST 独立使用 `TG_API_TOKEN`。拥有本机任意命令执行权限的客户端也能调用手动 CLI。
- 动作名称使用 CLI 命令名。可选 `accounts`、`me`、`use`、`doctor`、`chats`、`hist`、`admins`、`search`、`mentions`、`replies`、`context`、`listen`、`send`、`reply`、`auto-reply`、`set-username`、`set-private` 和 `transfer-owner`。MCP 的 `telegram_context` 对应 `me`，`telegram_message_context` 对应 `context`。
- 无会话限制的账号还可授权 `folder-links`、`folder-preview`、`folder-share`、`folder-link-edit`、`folder-link-revoke` 和 `folder-join`。受限 Agent 之外的本机管理员负责登录、配置和网页转让。其他动作默认拒绝。
- 老配置可继续使用原权限。启用授权文件前先登录并核对 ID，给 Agent 进程设置路径后重启。可以用 `tg --agent --account 工作号 chats --json-v1` 核对可见范围。

发送、引用回复、设置公开用户名、改为私密和转让支持 `--dry-run`。MCP 对应工具传 `dry_run=true`。
`telegram_send` 传入 `reply_to` 时检查 `reply` 动作，普通发送检查 `send`。受会话限制的账号不能自动升级普通群，请由管理员先升级并授权新的群 ID。
预览使用执行时所需的权限，返回实际身份、目标与影响。确认后用相同账号和目标 ID 提交，MCP 写入使用唯一的 `request_id`。

```sh
tg --agent --account 工作号 send -1001234567890 "收到，正在处理" --dry-run --json-v1
tg --account 工作号 set-private -1001234567890 --dry-run --json-v1
```

## Skill

把安装包或仓库中的 [skills/telegram-agent](../skills/telegram-agent/) 整个目录复制到 Agent 的技能目录。以 Codex 为例，默认目录是 `~/.codex/skills/telegram-agent/`。重新加载技能后，可以说「用 `$telegram-agent` 列出工作号的聊天文件夹」。

独立包使用自带的 `tg-skill`，用 `tg-skill accounts --json` 检查入口。源码安装保留 `scripts/`，在仓库根目录直接调用脚本，检查 Agent 能否找到 `tg`。

```bash
python skills/telegram-agent/scripts/telegram.py accounts --json
python skills/telegram-agent/scripts/telegram.py chats --account 工作号 -u --json
```

## 命令行登录

```bash
tg login --qr      # 手机扫码（设置 → 设备 → 链接桌面设备）
tg login --phone   # 手机号和 Telegram 登录验证码
tg login --web     # 生成临时登录链接和任务编号
tg me              # 验证
tg logout          # 退出登录并删除会话
```

> **注意**：本 CLI 使用独立会话——不要与其他在线的客户端（例如 MCP 守护进程）
> 共用同一个 session 字符串，否则会触发 `AuthKeyDuplicatedError`。

## 管理员网页

Skill 的 `login` 和 `transfer-owner` 默认生成临时网页。MCP 使用 `telegram_login` 或 `telegram_transfer_owner`。管理员可以直接在浏览器里完成验证。

```mermaid
sequenceDiagram
    participant A as Agent
    participant T as telegram-agentcli
    participant U as 管理员
    A->>T: 发起登录或转让
    T-->>A: 返回一次性链接和任务编号
    A-->>U: 提供完整链接
    U->>T: 在网页上登录或确认转让
    A->>T: 按任务编号查询
    T-->>A: 返回操作结果
    A-->>U: 报告结果和账号
```

1. Agent 把返回的 `url` 完整发给当前管理员，包括井号后的内容。链接五分钟内可打开一次。
2. 管理员在同一页扫码或用手机号及验证码登录，按需填写两步验证密码。转让时核对会话和接收人后提交。
3. 同一标签页刷新可以继续操作。用 `telegram_task_status` 查询进度。`pending` 可取消，
   `processing` 表示正在提交，`completed` 表示成功。
4. 提交中断且超过 60 秒未收到心跳，或 Skill 的 `wait` 等待超时（普通任务 10 分钟，批量登录 36 分钟）时，可能返回 `unknown`。
   保留 `task_id` 查询最新结果，并核对 Telegram 实际状态，避免重复提交。

本机默认绑定 `127.0.0.1` 的随机端口，不同账号的网页可同时打开。配置远程 HTTPS 入口时，
每个代理端口同时处理一个任务，默认后端为 `127.0.0.1:8766`，可通过 `TG_WEB_PORT` 指定。
远程打开时，在服务器配置独立 HTTPS 域名，将根路径反向代理到该回环端口，保留
`Origin` 和 `Authorization` 请求头，禁用缓存。把 `TG_WEB_ORIGIN` 设为该域名的完整来源，
例如 `https://tg-admin.example.com`。默认账号若由外部环境变量固定，会优先使用该值。

## 多账号

账号标签可以使用中文。首次配置用 `default` 表示原默认账号。

~~~sh
tg login --account 工作号 --web
tg login --account 个人号 --web
tg accounts --json
tg chats --account 工作号 -u
tg use 工作号
tg chats --account 工作号,个人号 -u --json
~~~

“用工作号看消息”只为当前操作指定账号。“以后默认用工作号”才调用 `tg use`，
核对登录身份后保存选择。省略账号时 CLI、MCP 和 Skill 共享这个选择。
`chats` 支持逗号分隔的账号列表，并行查询并保留每个账号的结果。其他操作可为不同账号
分别发起独立调用。账号记录损坏时，`tg accounts --json` 在该账号下返回 `error`，其他账号仍可用。
只读查询可用唯一匹配的简称。发送或管理时使用准确 ID、@用户名或唯一完整名称。

已有标签重新登录时会核对 Telegram 用户 ID。需要换绑时，明确指定标签并执行
`tg login --account 工作号 --replace-account`，或调用 MCP 的 `telegram_login` 并同时传
`account="工作号"` 和 `replace_account=true`。登录期间标签已被更新时，请先核对最新身份。
会话别名按账号独立保存。使用默认配置时，`default` 首次修改别名前可读取旧的 `~/.config/tg/aliases.json`。

## 批量添加账号

运行 `tg login-batch`，打开返回的完整链接。5 分钟内首次打开，随后有 30 分钟逐个授权。
只需填写数量并点击「自动命名」，也可以直接运行 `tg login-batch --count 10`。
系统从 `账号-001` 开始编号，跳过已有账号、当前默认标签和其他进行中的批次占用的名称。登录前可以改名。

想自定义标签时，网页支持拖放 ZIP 或 TXT、点击选择文件或文件夹，也可以直接粘贴标签。
文件由浏览器本地读取，核对后只提交标签。每批最多 50 个账号。

将标签写入 UTF-8 的 `accounts.txt`，每行一个，最多 16 KiB。
使用 ZIP 或文件夹时，根目录只放这一份文件。ZIP 最大 256 KiB，支持未加密的存储或 Deflate 格式。

~~~text
工作号
个人号
~~~

也可以在命令行创建批次，以下前三条命令任选一条。每条都会返回登录网页和任务编号。

~~~sh
tg login-batch 工作号 个人号
tg login-batch --file accounts.txt
tg login-batch --file accounts.zip
tg task-status <任务编号>
tg task-cancel <任务编号>
tg login-batch --retry <已结束的任务编号>
~~~

标签冲突时可改名、跳过或恢复。点击「登录」后扫码或用手机号授权，按需完成两步验证。
登录时会核对本地已记录的 Telegram 用户 ID，遇到重复身份自动跳过。旧配置中缺少用户 ID 的会话无法按身份去重。
各账号成功后立即保存，取消批次会保留已完成项。默认账号选择由 `tg use` 控制。

MCP 使用 `telegram_login_batch`，传入唯一的 `request_id`。用 `count` 自动命名，或用 `labels` 指定标签。
两者省略时管理员可在网页填写数量或选文件。用 `telegram_task_status` 查看 `items` 和 `summary`。
单项 `completed` 表示该标签登录成功。批次 `partial` 表示部分失败，`skipped` 表示全部跳过。
已结束批次可用新的 `request_id` 和原任务编号 `retry_task_id` 重试失败和未完成项。

## 配置

默认使用内置 Telegram API（API ID 为 6），可直接运行 `tg login --web`。
也可以让有 `login` 权限的 MCP 调用 `telegram_login`，或让 Skill 执行 `login`。
打开一次性管理员链接，在扫码或输入手机号前配置连接。

1. 保留当前配置、切换到内置 API，或[申请自己的 API](https://my.telegram.org/apps) 后成对填写 API ID 和 API Hash。
2. 选择保留、直连、SOCKS4、SOCKS5 或 HTTP 代理。点击「检查连接」会通过候选配置向 `api.telegram.org:443` 做限时 TLS 握手。该步骤只检查网络，在线授权由登录或诊断核实。
3. 勾选影响范围并保存后继续登录。共用此文件的所有账号将在建立新连接时使用新值，其他配置会保留。远程网页还需在运行设备上读取页面指定文件中的临时授权码。密钥、授权码和代理凭据仅在管理员页面输入。

系统环境变量优先。受覆盖的字段请在运行设备上管理。手动配置时可参考仓库里的 [.env.example](../.env.example)，将需要的配置项写入 `~/.config/telegram-agentcli/.env`。CLI、MCP 和 Skill 共用这份配置。

单账号用 `tg --account 工作号 doctor --json-v1`，全部账号用 `tg doctor --all --json-v1`。
MCP 使用 `telegram_doctor(all_accounts=true)`，Skill 使用相同 CLI 参数。逐账号查看 `local`、`authorized` 和 `error.code`。
`authorized: null` 表示还无法核实，例如网络不可达。`false` 表示在线授权已失效。某个账号失败时仍会返回其余结果。

| 变量 | 含义 |
|---|---|
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | 可选。在 https://my.telegram.org/apps 获取，两项同时填写或同时留空 |
| `TELEGRAM_SESSION_STRING` | 兼容已有会话，额外账号使用 `TELEGRAM_SESSION_STRING_<标签>` |
| `TELEGRAM_PROXY_TYPE/HOST/PORT` | 默认直连。需要代理时同时配置类型、主机和端口，例如 socks5、127.0.0.1、7890 |
| `TELEGRAM_PROXY_TIMEOUT` | 连接超时秒数，1 到 30，默认 10 |
| `TELEGRAM_PROXY_USERNAME/PASSWORD/RDNS` | 可选代理认证 / 远程 DNS |
| `TELEGRAM_DEVICE_MODEL/SYSTEM_VERSION/APP_VERSION` | 可选设备标识（显示在 TG 设置→设备） |

仅源码安装在使用默认配置路径时会额外读取仓库根目录的旧 `.env`。切换到独立包前，把仍需使用的项合入用户目录的 `.env`，保留已有配置。

会话默认保存在 `~/.config/telegram-agentcli/accounts/`。也可以用 `TG_CONFIG_FILE` 指定配置文件的绝对路径，程序会将会话保存在 `<配置文件路径>.tg/accounts/`。切换安装方式时请沿用该路径。系统环境变量固定的会话需使用其他标签登录，避免登录后仍沿用原账号。

## 常见问题

- **`AuthKeyDuplicatedError`** —— 两个在线客户端共用了同一个会话。先
  `tg logout` 再 `tg login --qr` 生成新会话即可。
- **`FloodWaitError`** —— 普通交互命令可能自动等待最多 60 秒。`--json-v1`、MCP、网页和文件夹 REST 会直接报告限流。Agent 应读取 `retry_after`，按秒等待后再重试允许重试的项。
- **连接失败** —— 在登录页检查网络和代理（如 Clash `127.0.0.1:7890`），用 `tg doctor --all --json-v1` 核对各账号。

## 可以直接这样说

| 发给 Agent 的指令 | 预期操作 | 入口 |
| --- | --- | --- |
| 帮我添加 10 个账号，自动命名，给我一个网页逐个扫码。 | 创建登录批次，按标签汇报进度 | MCP / Skill |
| 用工作号和个人号分别查未读，按账号汇总。 | 并行查询，各自返回结果 | MCP / Skill |
| 用工作号查看「读者交流」最近 20 条消息，列出还需要回复的问题。 | 读取历史，由 Agent 整理 | MCP / Skill |
| 用工作号把群组设为公开，用户名用 `@example_group`，把链接给我。 | 核对会话 ID，设置用户名并返回链接 | MCP / Skill |
| 预览把频道转给 `@example_user`，让我先核对接收人。 | 仅预览当前频道和接收人 | MCP / Skill |
| 列出我的聊天文件夹，包括共享文件夹。 | 调用 `tg folders` | Skill |
| 用工作号分享「读者交流」文件夹，把链接给我。 | 创建文件夹链接，列出分享范围 | MCP / Skill |
| 用工作号查看「读者交流」已有的分享链接，列出每条链接包含的会话。 | 返回链接和会话 ID | MCP / Skill |
| 看看这个文件夹链接里有哪些群，只加入我选的两个。 | 预览后按会话 ID 添加 | MCP / Skill |

**MCP** 按权限开放工具。**Skill** 通过本机 `tg --agent` 调用命令。**CLI** 可直接用于终端和脚本。三种入口共用账号标签和登录状态。

## 待办

- [ ] 在管理员网页导入 Telegram Desktop 的 `tdata`，确认账号和目标标签，遇到同名标签时提示冲突。当前版本可用[扫码或手机号登录](#命令行登录)。

[历史开发里程碑](../ROADMAP.md)

## 协议与致谢

[Apache-2.0](../LICENSE)。代理注入思路、会话生成流程与环境变量命名借鉴自
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp)（Apache-2.0）。

本项目基于 [noexcs/telegram-cli](https://github.com/noexcs/telegram-cli) 开发，通过 [Telethon](https://github.com/LonamiWebs/Telethon) 连接 Telegram。
