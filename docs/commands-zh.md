# CLI 命令速查

[首页](../README-zh.md) · [安装与账号管理](guide-zh.md) · [文件夹分享与同步](folders-zh.md)

用 `tg <命令> --help` 查看参数。指定账号时，在命令前加 `--account 标签`。以 Agent 身份核对授权时使用 [`tg --agent`](guide-zh.md#agent-授权与预览)。

## Agent 结果格式

`tg` 和 Skill 的脚本都支持在命令前后加 `--json-v1`。原有 `--json` 继续供已有脚本使用。
`tg-mcp --json-v1` 对工具结果使用同一格式。MCP 工具调用异常会返回 `isError=true` 和结构化错误。

```sh
tg --account 工作号 chats -u --json-v1
tg --account 工作号,个人号 chats --json-v1
```

以下示例依次是成功、空结果、参数错误、权限不足和限流。`retry_after` 单位是秒，等待时间未知时省略该字段。

```jsonl
{"version":1,"status":"ok","account":"工作号","data":[{"id":123,"name":"示例"}]}
{"version":1,"status":"empty","account":"工作号","data":[]}
{"version":1,"status":"error","error":{"code":"invalid_request","message":"请求参数无效，请核对必填项、格式和目标后重试。","retryable":false}}
{"version":1,"status":"error","error":{"code":"permission_denied","message":"权限不足，请核对账号和操作权限。","retryable":false}}
{"version":1,"status":"error","error":{"code":"rate_limited","message":"Telegram 已限流，请等待 37 秒后重试。","retryable":true,"retry_after":37}}
```

多账号部分失败时 `status=partial`，保留 `data.results` 或 `data.accounts` 里的每个账号结果。即使退出码非零也要读取标准输出。只对可重试的失败项重试。
`session_expired` 需要重新登录，`config_error` 需要检查本机配置。`write_unknown` 时先核对任务和实际消息。仍在同一服务进程且去重记录有效时，使用原账号、原参数和原 `request_id`，避免重复提交。
网页登录用 `login --web`，仅把首次返回的临时链接交给管理员。持续监听每行返回一个 JSON 对象。
网页任务的错误见 `data.error`，批量登录按 `data.items[].error` 查看。提交中的任务失去心跳超过 60 秒会报告 `write_unknown`，请用原 `task_id` 复查。

批量转发、邀请和导入联系人按 `data.results` 核对每一项，`not_attempted` 表示还未提交邀请的用户。联系人导入的 `client_id` 从 0 起算，`contact_unmatched` 表示没有匹配用户，仅对 `retry_contacts` 列出的行重试。

## 基础

| 命令 | 说明 |
|---|---|
| `tg me` | 查看自己的账号信息 |
| `tg login --web` | 在临时网页扫码或用手机号登录 |
| `tg doctor [--all]` | 诊断指定账号或全部账号的本地记录、配置、网络与在线授权 |
| `tg login-batch [标签 ...]` | [批量添加账号](guide-zh.md#批量添加账号)，支持 `--count` 自动命名、`--file` 和 `--retry` |
| `tg task-status <任务编号>` | 查询网页操作结果 |
| `tg task-cancel <任务编号>` | 取消等待中的网页操作 |
| `tg chats [关键词]` | 会话列表；`-t user/group/channel`、`-u` 只看未读、`--archived` |
| `tg hist <会话> [条数] [--full] [--media]` | 最近消息（默认 10 条）；`--full` 不截断全文，`--media` 只看媒体消息 |
| `tg send <会话> <文本...>` | 发消息，支持 `-p md/html`、`--dry-run` 预览 |
| `tg reply <会话> <消息id> <文本...>` | 引用回复 |
| `tg edit <会话> <消息id> <新文本>` | 编辑自己发的消息 |
| `tg del <会话> <id...>` | 删消息（双方撤回） |
| `tg fwd <来源> <消息id...> <目标>` | 转发（最后一个参数是目标） |
| `tg dl <会话> <消息id> [-o 路径]` | 下载媒体（默认 `~/Downloads/telegram_<会话>_<消息id>`） |
| `tg sf <会话> <文件...> [-c 说明]` | 发文件；2–10 个自动合并为相册 |
| `tg voice <会话> <文件>` | 发语音条 |
| `tg search <会话> <关键词> [--sender 用户]` | 按发件人 ID 或用户名限定会话内搜索 |
| `tg mentions [--unread] [--groups]` | 查询提及，可限定未读和群组 |
| `tg replies [--groups]` | 核对被回复消息的作者，找出对当前账号的回复 |
| `tg context <会话> <消息ID> [--before 5] [--after 5]` | 按时间正序查看消息及前后文 |
| `tg gsearch <关键词> [-p 页]` | 全局搜索公开频道 |
| `tg contacts` | 联系人列表 |
| `tg pinned <会话>` | 查看置顶消息 |
| `tg poll <会话> "<问题>" <选项...>` | 创建投票；`--multiple/--quiz/--public` |
| `tg profile --name/--bio/--photo` | 修改个人资料 |
| `tg alias set/list/rm` | 当前账号的会话别名（`aliases/account-<标签>.json`） |

## 提及、回复和上下文

例如查找新加坡时间 12 月 29 日的未读提及，再按返回的会话和消息 ID 读取前后文。

```sh
tg --account 工作号 mentions --unread --groups --since 2026-12-29T00:00+08:00 --until 2026-12-30T00:00+08:00 --json-v1
tg --account 工作号 context -1001234567890 422 --before 3 --after 2 --json-v1
tg --account 工作号 replies --groups --limit 10 --json-v1
tg --account 工作号 search -1001234567890 上线 --sender @alice --json-v1
```

时间使用带时区的 ISO 8601 格式，含 `--since`、不含 `--until`，结果时间为 UTC。读取不会主动清除未读或提及。普通查询每页 1–100 条。跨会话按批扫描，页内按时间倒序。消息含 `account`、`chat_id` 和 `message_id`。

保留账号和筛选条件，将 `next_cursor` 传给 `--cursor`。空页仍有游标时继续翻页。`unverified_replies` 和 `unavailable_chat_ids` 分别表示无法核实的回复数量和无法访问的会话。每批最多 100 个会话，换批时核对首批和上一批的会话集合。检测到移位时请移除游标重新查询。第四批起 `boundary_warning` 提示中间批次可能有会话移位，汇总时请标出这个限制。

上下文前后各可取 0–100 条，分别传回 `before_cursor`、`after_cursor` 往更早或更新翻页。锚点只出现在首页，锚点缺失返回空结果。旧版 `search --json` 沿用原有的消息数组和 `(no matches)` 空结果标志。新筛选条件和 `--json-v1` 返回带分页信息的结果。

Skill 脚本使用相同参数。MCP 在 `read` 权限下调用 `telegram_mentions`、`telegram_replies`、`telegram_search` 和 `telegram_message_context`，参数用 `account`、`chat`、`message_id`、`sender`、`since`、`until`、`limit` 和 `cursor` 等对应名称。

## 消息增强与聊天管理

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

## 群组管理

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

## 联系人、隐私与其他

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
| `tg folder-share <文件夹> [--title 标题] [--chat 会话]…` | [生成文件夹分享链接](folders-zh.md#文件夹分享链接) |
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

## 按钮、成员与其他工具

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

## 自主回复与人工接管

默认关闭。管理员用普通 CLI 为一个实际账号和会话开启规则。Agent 负责生成回复文本，工具每次只处理一条指定的原消息。

```sh
tg --account 工作号 auto-reply-config enable -1001234567890 --min-interval 30 --max-per-hour 20 --max-length 1000
tg --account 工作号 auto-reply-config status -1001234567890
tg --agent --account 工作号 auto-reply -1001234567890 422 "收到，正在处理" --request-id help-422 --dry-run --json-v1
```

核对后去掉 `--dry-run` 提交。MCP 使用 `telegram_auto_reply`，传 `account`、`chat`、`message_id`、`text`、`request_id` 和可选 `dry_run`。Skill 使用同名 CLI 命令。群组里只处理提及当前账号或对它的回复。原消息后本人已有发言时停止自动答复。间隔按秒、次数按最近一小时、长度按 UTF-16 单元计算。

```sh
tg --account 工作号 auto-reply-config takeover -1001234567890
tg --account 工作号 auto-reply-config pause -1001234567890
tg --account 工作号 auto-reply-config resume -1001234567890
tg --account 工作号 auto-reply-config disable -1001234567890
tg auto-reply-config pause-all
tg auto-reply-config resume-all
```

解除总暂停后，各会话仍遵守自己的开关和接管状态。恢复时重新核对最新消息。Telegram 的普通限流按账号冷却，群慢速模式按会话冷却。已处理的原消息按实际账号、会话和原消息 ID 去重。结果未知时先人工核对，使用相同请求编号可复查已保存的发送结果。

## 实时监听

| 命令 | 说明 |
|---|---|
| `tg listen [会话] [--media] [--once] [--timeout N]` | 实时流式输出新消息（默认全部会话）。`--media` 只看媒体，`--once` 收到第一条即退出，`--timeout` N 秒后放弃（退出码 3） |

同一账号建立其他连接可能影响实时推送。持续监听使用 `--resume`，也可以用 `--subscription` 命名并保存独立进度。以下示例监听两个账号的群组提及。

```sh
tg --account 工作号,个人号 listen --groups --mentions --subscription 值班 --timeout 300 --json-v1
```

可指定会话或选择 `--private`、`--groups`，并叠加 `--mentions`、`--media`。`--resume` 首次从启动所在秒（含）开始，重启时按实际账号身份、订阅名、会话和过滤条件恢复。改变过滤条件会使用独立进度。被过滤的记录也会推进进度。先输出再保存，异常退出后可按账号、会话 ID 和消息 ID 消除重复。

保存进度时，连接初始化每次最多等待 40 秒。断线后间隔 5 秒重连，Telegram 给出 `retry_after` 时按指定秒数等待。每次重连和定时扫描都会补读可见历史。`backlog` 表示继续分页，`history_gap` 表示只确认到 `after_id`，下次扫描重试。已撤回且历史中不可见的消息可能无法恢复。

多账号 `--resume --once` 会等各账号保存起点或明确失败，再交付首条匹配消息。`--timeout` 是整条命令的总时限。未设总时限时，多账号单次监听最多等 60 秒初始化，超限账号停止，其他账号继续等待消息，最终退出码为 `3`。`start_gap=true` 表示该账号起点未确认，请从 `since` 起核对历史。按 `Ctrl+C` 可取消监听。

全局选项：`--account <标签>`（当前命令）、`--json`（原始 JSON 输出）。
退出码：`0` 成功、`1` 命令错误、`2` 配置/连接/会话错误、`3` listen 超时、`130` 中断。
