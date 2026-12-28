# CLI 命令速查

[首页](../README-zh.md) · [安装与账号管理](guide-zh.md) · [文件夹分享与同步](folders-zh.md)

用 `tg <命令> --help` 查看参数。指定账号时，在命令前加 `--account 标签`。

## 基础

| 命令 | 说明 |
|---|---|
| `tg me` | 查看自己的账号信息 |
| `tg login --web` | 在临时网页扫码或用手机号登录 |
| `tg login-batch [标签 ...]` | [批量添加账号](guide-zh.md#批量添加账号)，支持 `--count` 自动命名、`--file` 和 `--retry` |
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

## 实时监听

| 命令 | 说明 |
|---|---|
| `tg listen [会话] [--media] [--once] [--timeout N]` | 实时流式输出新消息（默认全部会话）。`--media` 只看媒体，`--once` 收到第一条即退出，`--timeout` N 秒后放弃（退出码 3） |

等 bot 回复/音频的正确姿势：**先发完命令，最后启动** `tg listen <bot> --media --once --timeout 600`。Telegram 只把更新推给同一 session 的**最新连接**，listen 运行期间不要并发跑其他 `tg` 命令（它们会暂时抢走更新推送；单次 `tg` 调用本就=一条短生命周期连接）。

全局选项：`--account <标签>`（当前命令）、`--json`（原始 JSON 输出）。
退出码：`0` 成功、`1` 命令错误、`2` 配置/连接/会话错误、`3` listen 超时、`130` 中断。
