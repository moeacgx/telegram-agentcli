# telegram-agentcli

通过 MCP 或 Skill，让 Agent 用你的 Telegram 账号管理群组和频道。你可以指定账号查未读、核对管理员、发消息，或把群组改为公开。扫码登录和两步验证由你在临时网页上完成。需要手动操作时，直接在终端运行 `tg`。

[English](README.md) · [接入 MCP](#mcp) · [安装 Skill](#skill) · [TopicBackup](#topicbackup) · [命令表](#命令) · [待办](#待办) · [下载版本](https://github.com/moeacgx/telegram-agentcli/releases)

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
| 看看这个文件夹链接里有哪些群，只加入我选的两个。 | 预览后按会话 ID 添加 | MCP / Skill |

**MCP** 提供 20 个工具，适合需要按权限开放操作的客户端。**Skill** 通过本机 `tg` 调用完整命令表，覆盖建群、邀请成员、文件夹和媒体操作。**CLI** 可直接用于终端和脚本。三种入口共用账号标签和登录状态。

## 快速开始

准备 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)，在运行 Agent 的机器上执行以下命令。

```bash
git clone https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --account 工作号 --web
```

打开命令返回的完整 `url`，扫码或输入手机号登录。成功后运行 `tg me --account 工作号` 核对身份。要让后续省略账号的命令使用它，运行 `tg use 工作号`。

仅使用 Skill 或 CLI 时，安装命令可换为 `uv tool install -e .`。请确保 Agent 能在 `PATH` 中找到相应命令。首次使用 `uv tool` 时可运行 `uv tool update-shell` 并重启终端和 Agent。

## MCP

将以下配置合并到支持 stdio 的 MCP 客户端。示例授权读取和网页登录。连接后可以先问「我登录了哪些 Telegram 账号，当前默认用哪个？」

```json
{
  "mcpServers": {
    "telegram": {
      "command": "tg-mcp",
      "args": ["--scopes", "read,login"]
    }
  }
}
```

默认权限为 `read`。发送消息时增加 `write`，管理公开用户名、私密状态或所有权时增加 `admin`。例如 `read,login,write,admin` 开放全部工具。`--scopes` 优先于 `TG_MCP_SCOPES`。

| 权限 | 工具 |
| --- | --- |
| 账号和权限查询 | `telegram_accounts`、`telegram_context` |
| `read` | `telegram_chats`、`telegram_history`、`telegram_admins` |
| `login` | `telegram_login`、`telegram_login_batch`、`telegram_use_account` |
| `write` | `telegram_send` |
| `admin` | `telegram_set_username`、`telegram_set_private`、`telegram_transfer_owner` |
| `read` 或 `admin` | `telegram_folder_preview` |
| `admin` | `telegram_folder_share`、`telegram_folder_links`、`telegram_folder_link_edit`、`telegram_folder_link_revoke`、`telegram_folder_join` |
| `read`、`login` 或 `admin` | `telegram_task_status` |
| 登录任务用 `login`，转让任务用 `admin` | `telegram_task_cancel` |

<details>
<summary>调用参数、重试与 Streamable HTTP</summary>

账号相关工具接受 `account`。`telegram_chats` 支持 `account="工作号,个人号"` 和 `unread_only=true`。
切换默认账号时调用 `telegram_use_account`。写入、登录和切换使用唯一 `request_id`，取消按任务编号处理。
同一进程最多缓存 1024 个请求。显式指定账号时按账号和会话隔离。
重试时复用原编号和参数。省略账号的请求在缓存中绑定首次选择的账号，切换默认账号后仍复用首次结果。
转让时传 `chat_id` 和 `user_id`，`dry_run=true` 可先预览。
默认通过网页确认。已授权直接提交时可同时传 `confirm=true` 和 `two_factor_secret`，
注意 MCP 客户端可能保留参数记录。Skill 也可用 `--confirm --2fa-stdin` 从标准输入读取密码。

要使用 Streamable HTTP，先在环境中设置 `TG_MCP_TOKEN`，再运行
`tg-mcp --transport streamable-http --port 8765`。客户端连接 `http://127.0.0.1:8765/mcp`，
请求头使用 `Authorization: Bearer <令牌>`。

</details>

## Skill

把仓库中的 [skills/telegram-agent](skills/telegram-agent/) 整个目录复制到 Agent 的技能目录，保留 `SKILL.md`、`agents/` 和 `scripts/`。以 Codex 为例，默认目录是 `~/.codex/skills/telegram-agent/`。重新加载技能后，可以说「用 `$telegram-agent` 列出工作号的聊天文件夹」。

也可以在仓库根目录直接调用脚本，检查 Agent 能否找到 `tg`。

```bash
python skills/telegram-agent/scripts/telegram.py accounts --json
python skills/telegram-agent/scripts/telegram.py chats --account 工作号 -u --json
```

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

## 文件夹分享链接

分享时使用文件夹 ID 或唯一完整名称。以下示例为工作号生成一条链接并查询已创建的链接。

~~~sh
tg --account 工作号 folder-share 读者交流 --title 读者群
tg --account 工作号 folder-links 读者交流 --json
~~~

首次分享会把普通文件夹转成共享文件夹。带自动分类或排除规则的文件夹需要先用指定会话另建文件夹。
默认分享其中有邀请权限的群组和频道，以及可直接加入的公开会话。私聊和机器人会被过滤。
可重复使用 `--chat` 限定范围，支持会话 ID、@用户名和唯一完整名称。
编辑链接时，`--chat` 指定替换后的完整列表。仅修改标题时使用 `--title`。

收到 `https://t.me/addlist/…` 链接时，先预览，再按需选择。将示例链接和 ID 替换为实际值。

~~~sh
tg --account 个人号 folder-preview https://t.me/addlist/Example --json
tg --account 个人号 folder-join https://t.me/addlist/Example --chat -1001234567890
~~~

省略 `--chat` 时加入全部待添加会话。对已添加的文件夹，只补充缺少的会话。
MCP 对应参数为 `folder`、`link`、`title` 和字符串列表 `chats`，写操作还需唯一的 `request_id`。

## TopicBackup

在 TopicBackup 里选择账号、文件夹和已有的分享链接。频道失效后移除旧频道，
历史消息克隆完成后再加入新频道。对外分发的链接沿用原地址。

1. 用 `tg accounts --json` 核对账号。在同一份配置的 `.env` 中设置独立的随机令牌 `TG_API_TOKEN`。
2. 运行 `tg-api`。默认只监听 `127.0.0.1:8767`，可用 `--port` 修改端口。每份配置同时运行一个实例。
3. 在 TopicBackup 系统设置中填写根地址 `http://127.0.0.1:8767` 和令牌，测试连接并保存。
   跨机器时通过 HTTPS 反向代理访问，转发 `Authorization` 请求头并禁用缓存。
4. 打开任务组的文件夹同步，选择账号、文件夹和要维护的链接，保存后预览初始化范围。
   也可以先预览并确认创建文件夹或链接。所选账号需要能够访问目标频道，并有权分享。

同步只增删指定 ID，保留其他会话和原链接中手动选择的范围。移除会导致静态文件夹或指定链接为空时，
`deferred_ids` 会列出暂时保留的频道，恢复完成后随新频道一起替换。原链接失效时任务报错，
管理员需要重新核对绑定。已经加入该文件夹的用户可能需要在 Telegram 中确认添加新频道。

### REST 接口

所有路径以 `/api/v1` 开头，所有请求携带 `Authorization: Bearer <TG_API_TOKEN>`。
令牌可以管理此配置下各账号的文件夹与分享链接，只在后端使用。

| 方法和路径 | 用途 |
| --- | --- |
| `GET /health` | 核对服务和令牌 |
| `GET /accounts`、`GET /accounts/{account}` | 列出本地账号、查询指定账号的 Telegram 身份 |
| `GET /folders?account=工作号` | 列出普通和共享文件夹，返回实际 `user_id` |
| `GET /folders/{id}/chats`、`GET /folders/{id}/links` | 用查询参数 `account` 列出会话及可分享状态、自己创建的链接 |
| `POST /folders/preview`、`POST /folders` | 用 `chats` 预览，创建时增加 `title` |
| `POST /folders/{id}/links` | 指定 `chats` 或显式传 `include_all_shareable: true` 创建链接，可传 `title` |
| `PATCH /folders/{id}/links/{slug}`、`DELETE /folders/{id}/links/{slug}` | 手动更改标题或完整分享范围、撤销链接 |
| `POST /folders/{id}/preview`、`POST /folders/{id}/sync` | 预览、执行增量同步。省略 `invite_slug` 时只操作文件夹 |
| `POST /folders/{id}/add`、`/remove`、`/replace` | 添加或移除用 `chats`，替换用 `old_chat_id` 和 `new_chat_id` |
| `GET /tasks/{task_id}` | 查询写入结果 |

例如先向 `POST /api/v1/folders/3/preview` 提交以下 JSON，确认 `added`、`removed`、
`link_added`、`link_removed` 和 `skipped_ids` 后，将同一份 JSON 提交到 `/folders/3/sync`。
请用实际的账号、ID 和链接标识替换示例值。

~~~json
{
  "account": "工作号",
  "user_id": 123456789,
  "request_id": "recovery-781-completed",
  "invite_slug": "Example",
  "remove": [-1001234567890],
  "add": [-1009876543210]
}
~~~

所有写入均核对 `account` 和 `user_id`，按账号和 `request_id` 保存结果。预览可省略 `request_id`。
写入成功返回 `task_id`，指定链接时同步结果包含 `invite_url` 和 `invite_url_unchanged`。
服务端请求超时为 30 秒。超时或 `retryable: true` 时按原参数、原编号重试。
若返回 `result_unknown`，先刷新列表核对创建结果。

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

## 配置

默认使用内置 Telegram API（API ID 为 6），可直接运行 `tg login --web`。
CLI、MCP 和 Skill 共用配置。需要自定义 API 或代理时，将 `.env.example` 复制到
`~/.config/telegram-agentcli/.env` 后填写，系统环境变量优先。

| 变量 | 含义 |
|---|---|
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | 可选。在 https://my.telegram.org/apps 获取，两项同时填写或同时留空 |
| `TELEGRAM_SESSION_STRING` | 兼容已有会话，额外账号使用 `TELEGRAM_SESSION_STRING_<标签>` |
| `TELEGRAM_PROXY_TYPE/HOST/PORT` | 默认直连。需要代理时同时配置类型、主机和端口，例如 socks5、127.0.0.1、7890 |
| `TELEGRAM_PROXY_USERNAME/PASSWORD/RDNS` | 可选代理认证 / 远程 DNS |
| `TELEGRAM_DEVICE_MODEL/SYSTEM_VERSION/APP_VERSION` | 可选设备标识（显示在 TG 设置→设备） |

程序优先读取系统环境变量，也支持用 `TG_CONFIG_FILE` 指定配置文件绝对路径。
默认使用专用目录，源码安装仍可读取本仓库根目录的旧配置。会话分别保存在
`~/.config/telegram-agentcli/accounts/`。指定配置文件时，状态目录为配置文件路径追加
`.tg`。系统环境变量固定的会话需使用其他标签登录，避免登录后仍沿用原账号。

## 命令

### 基础

| 命令 | 说明 |
|---|---|
| `tg me` | 查看自己的账号信息 |
| `tg login --web` | 在临时网页扫码或用手机号登录 |
| `tg login-batch [标签 ...]` | [批量添加账号](#批量添加账号)，支持 `--count` 自动命名、`--file` 和 `--retry` |
| `tg task-status <任务编号>` | 查询网页操作结果 |
| `tg task-cancel <任务编号>` | 取消等待中的网页操作 |
| `tg chats [关键词]` | 会话列表；`-t user/group/channel`、`-u` 只看未读、`--archived` |
| `tg hist <会话> [条数] [--full] [--media]` | 最近消息（默认 10 条）；`--full` 不截断全文，`--media` 只看媒体消息 |
| `tg send <会话> <文本...>` | 发消息；`-p md/html` |
| `tg reply <会话> <消息id> <文本...>` | 引用回复 |
| `tg edit <会话> <消息id> <新文本>` | 编辑自己发的消息 |
| `tg del <会话> <id...>` | 删消息（双方撤回） |
| `tg fwd <来源> <消息id...> <目标>` | 转发（最后一个参数是目标） |
| `tg dl <会话> <消息id> [-o 路径]` | 下载媒体（默认 `~/Downloads/telegram_<会话>_<消息id>`） |
| `tg sf <会话> <文件...> [-c 说明]` | 发文件；2–10 个自动合并为相册 |
| `tg voice <会话> <文件>` | 发语音条 |
| `tg search <会话> <关键词>` | 会话内搜索 |
| `tg gsearch <关键词> [-p 页]` | 全局搜索公开频道 |
| `tg contacts` | 联系人列表 |
| `tg pinned <会话>` | 查看置顶消息 |
| `tg poll <会话> "<问题>" <选项...>` | 创建投票；`--multiple/--quiz/--public` |
| `tg profile --name/--bio/--photo` | 修改个人资料 |
| `tg alias set/list/rm` | 当前账号的会话别名（`aliases/account-<标签>.json`） |

### 消息增强与聊天管理

| 命令 | 说明 |
|---|---|
| `tg schedule <会话> <时间> <文本...>` | 定时发送；时间支持 `+30m`/`+2h`/`+1d`、`2026-09-07 14:30` 或 unix 时间戳 |
| `tg scheduled <会话>` | 列出定时消息（支持 `--json`） |
| `tg unschedule <会话> <id...>` | 撤销定时消息 |
| `tg draft <会话> [文本]` | 存草稿（带文本）或查看当前草稿 |
| `tg draft-clear <会话>` | 清空草稿 |
| `tg react <会话> <消息id> <emoji>` | 对消息发表情回应；`--big` 大动画 |
| `tg unreact <会话> <消息id>` | 撤销自己的表情回应 |
| `tg pin <会话> <消息id>` / `tg unpin <会话> [消息id]` | 置顶 / 取消置顶（不带 id = 全部取消） |
| `tg read <会话>` | 标记已读（同时清除 @ 提醒） |
| `tg msg-link <会话> <消息id>` | 导出 t.me 消息链接（仅频道/超级群组） |
| `tg contact-card <会话> "<姓名>" <电话>` | 发送联系人名片 |
| `tg sticker <会话> <文件>` | 发贴纸文件（`.webp` / `.tgs` / `.webm`） |
| `tg gif <会话> <关键词>` | 搜索 GIF 并发送第一条；`-n N` 发第 N 条 |
| `tg archive <会话>` / `tg unarchive <会话>` | 归档 / 取消归档会话 |
| `tg mute <会话> [小时]` / `tg unmute <会话>` | 免打扰（不带小时数 = 永久）/ 取消免打扰 |
| `tg chat-title <会话> <标题>` | 修改群/频道标题 |
| `tg chat-about <会话> <文本>` | 修改群简介 |
| `tg chat-photo <会话> <文件>` | 修改群头像 |
| `tg invite-link <会话>` | 导出群邀请链接 |
| `tg join <链接>` | 通过 `t.me/+hash`、`t.me/joinchat/…` 或 `t.me/<用户名>` 加群 |
| `tg clear-history <会话>` | 清空聊天记录（双方删除；`--self-only` 仅删自己一侧） |
| `tg status <用户>` | 查看用户在线状态 |
| `tg common-chats <用户>` | 列出与该用户的共同群组 |

### 群组管理

| 命令 | 说明 |
|---|---|
| `tg new-group <标题> <用户...>` | 建基本群并拉入初始成员 |
| `tg new-channel <标题> [--about 简介]` | 建频道；`--group` 建超级群组 |
| `tg invite <会话> <用户...>` | 邀请用户（超级群组与基本群都支持） |
| `tg kick <会话> <用户...>` | 移出用户（超级群组的踢人 = 禁言封禁，`unban` 可恢复） |
| `tg leave <会话>` | 退出群组/频道 |
| `tg ban <会话> <用户> [天数]` | 封禁（不带天数 = 永久）；仅超级群组 |
| `tg unban <会话> <用户>` | 解除封禁 |
| `tg banned <会话>` | 封禁名单（支持 `--json`） |
| `tg admins <会话>` | 管理员列表（含头衔） |
| `tg set-username <会话> <用户名>` | 设为公开或改名。普通群自动升级为超级群，返回新 ID 和链接 |
| `tg set-private <会话>` | 清除主用户名并停用其他公开用户名。邀请链接单独管理 |
| `tg transfer-owner <会话> <用户> [--dry-run]` | 预览群主或频道所有权转让。以上三条命令用准确的数字 ID 或 @用户名 |
| `tg transfer-owner <会话> <用户> --web` | 生成一次性网页链接，由管理员核对并转让 |
| `tg transfer-owner <会话> <用户> --confirm` | 在终端隐藏输入两步验证密码并转让 |
| `tg promote <会话> <用户> [--title 头衔]` | 升级为管理员（标准权限集） |
| `tg demote <会话> <用户>` | 撤销管理员 |
| `tg admin-rights <会话> <用户> <权限...>` | 设置精确权限：`--change-info --post-messages --edit-messages --delete-messages --ban-users --invite-users --pin-messages --add-admins --anonymous --manage-call --other --manage-topics …`；`--rank` 定头衔 |
| `tg slow-mode <会话> [秒]` | 设置慢速模式（0 = 关闭）；仅超级群组 |
| `tg topics <会话>` | 列出论坛话题 |
| `tg topic-create <会话> <标题> [首条消息]` | 创建论坛话题 |
| `tg admin-log <会话> [-n]` | 近期管理操作日志 |

### 联系人、隐私与其他

| 命令 | 说明 |
|---|---|
| `tg contact add <用户> [姓名] [--phone]` | 新增/更新联系人 |
| `tg contact del <用户...>` | 删除联系人（按名称/id 或 `+手机号`） |
| `tg contact import <文件>` | 从 `.json` / `.csv` 批量导入（`phone,first_name,last_name`） |
| `tg contact export [文件]` | 导出为可再导入的 JSON（默认输出到终端） |
| `tg photo-del [--all]` | 删除最近一张头像（`--all` 删除全部） |
| `tg privacy get [键...]` | 查看隐私设置（默认全部） |
| `tg privacy set <键> all\|contacts\|nobody` | 修改隐私设置；`--allow 用户` / `--deny 用户` 精细化 |
| `tg block <用户>` / `tg unblock <用户>` / `tg blocked` | 封锁管理 |
| `tg folders` | 列出普通和共享聊天文件夹 |
| `tg folder-share <文件夹> [--title 标题] [--chat 会话]…` | [生成文件夹分享链接](#文件夹分享链接) |
| `tg folder-links <文件夹>` | 查看当前账号创建的链接和会话 ID |
| `tg folder-link-edit <文件夹> <链接> [--title 标题] [--chat 会话]…` | 修改链接标题或替换全部分享范围 |
| `tg folder-link-revoke <文件夹> <链接>` | 撤销指定链接 |
| `tg folder-preview <链接>` | 预览会话列表和添加状态 |
| `tg folder-join <链接> [--chat 会话]…` | 加入共享文件夹或补加指定会话 |
| `tg folder-create <名称> --chat <会话>...` | 创建文件夹并加入会话 |
| `tg folder-assign <文件夹> <会话...>` | 向文件夹追加会话 |
| `tg folder-del <文件夹>` | 删除普通文件夹。共享文件夹的退出和删除在 Telegram 内完成 |
| `tg folder-order <文件夹...>` | 重排文件夹（按想要的顺序全部列出） |
| `tg accounts [--json]` | 列出账号和默认选择 |
| `tg use <标签>` | 核对身份并设为默认账号 |
| `tg login --account <标签>` | 登录额外账号 |
| `tg vtr <会话> <消息id>` | 语音转文字（需要 Telegram Premium） |

### 按钮、成员与其他工具

| 命令 | 说明 |
|---|---|
| `tg buttons <会话> <消息id>` | 列出消息的内联按钮（带按压序号） |
| `tg press <会话> <消息id> <文本\|序号> [--by-text/--by-index]` | 点击内联按钮（显示 bot 应答）。**按钮精确文本优先于 0 基序号**——`tg press … 1` 点的是写着 "1" 的按钮而不是第二个按钮；两个旗标可强制指定一种模式 |
| `tg reactions <会话> <消息id>` | 查看消息反应（计数 + 最近反应者） |
| `tg members <会话> [-n]` | 完整成员列表（最近加入优先） |
| `tg chat-permissions <会话> [--no-send-stickers …]` | 查看/设置群默认成员权限 |
| `tg forum <会话> on\|off` | 开启/关闭论坛模式 |
| `tg chat-photo-del <会话>` | 删除群/频道头像 |
| `tg folder-rm <文件夹> <会话...>` | 从文件夹移出会话 |
| `tg upload <文件>` | 上传文件到 Telegram 但不发送（输出 id/md5） |
| `tg search-public <关键词>` | 按名称搜索公开群组/用户 |
| `tg resolve <@用户名>` | 把用户名解析为 id（不依赖会话列表） |
| `tg stickers` | 列出你的贴纸包 |
| `tg user-photos <用户> [-n]` | 列出用户的头像 |
| `tg bot-info <bot>` | 查看 bot 的简介与命令 |
| `tg bot-commands <命令> <描述>...` | 设置自己 bot 的命令（仅 bot 账号；`--clear`） |

### 实时监听

| 命令 | 说明 |
|---|---|
| `tg listen [会话] [--media] [--once] [--timeout N]` | 实时流式输出新消息（默认全部会话）。`--media` 只看媒体，`--once` 收到第一条即退出，`--timeout` N 秒后放弃（退出码 3） |

等 bot 回复/音频的正确姿势：**先发完命令，最后启动** `tg listen <bot> --media --once --timeout 600`。Telegram 只把更新推给同一 session 的**最新连接**，listen 运行期间不要并发跑其他 `tg` 命令（它们会暂时抢走更新推送；单次 `tg` 调用本就=一条短生命周期连接）。

全局选项：`--account <标签>`（当前命令）、`--json`（原始 JSON 输出）。
退出码：`0` 成功、`1` 命令错误、`2` 配置/连接/会话错误、`3` listen 超时、`130` 中断。

## 常见问题

- **`AuthKeyDuplicatedError`** —— 两个在线客户端共用了同一个会话。先
  `tg logout` 再 `tg login --qr` 生成新会话即可。
- **`FloodWaitError`** —— Telegram 限流；60 秒内自动等待，更长的会明确提示。
- **"cannot reach Telegram"** —— 检查代理是否存活（如 Clash 127.0.0.1:7890）
  以及 `.env` 里的 `TELEGRAM_PROXY_*`。

## 待办

- [ ] 通过管理员网页导入 Telegram Desktop 的 `tdata` 并绑定账号标签。首版计划提供网页操作，进度见 [Issue #1](https://github.com/moeacgx/telegram-agentcli/issues/1)。

[历史开发里程碑](ROADMAP.md)

## 协议与致谢

[Apache-2.0](LICENSE)。代理注入思路、会话生成流程与环境变量命名借鉴自
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp)（Apache-2.0）。

本项目基于 [noexcs/telegram-cli](https://github.com/noexcs/telegram-cli) 开发，通过 [Telethon](https://github.com/LonamiWebs/Telethon) 连接 Telegram。
