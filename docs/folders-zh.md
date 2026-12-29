# 文件夹分享与同步

[首页](../README-zh.md) · [安装与账号管理](guide-zh.md) · [TopicBackup](#topicbackup) · [REST 接口](#rest-接口)

## 文件夹分享链接

分享时使用文件夹 ID 或唯一完整名称。先查看已有链接，确实需要新地址时再执行 `folder-share`。通过 MCP 预览链接需要 `read` 或 `admin`，列出自己的链接、创建、编辑、撤销和加入需要 `admin`。

~~~sh
tg --account 工作号 folders
tg --account 工作号 folder-links 读者交流 --json
tg --account 工作号 folder-share 读者交流 --title 读者群
~~~

首次分享会把普通文件夹转成共享文件夹。带自动分类或排除规则的文件夹需要先用指定会话另建文件夹。
默认分享其中有邀请权限的群组和频道，以及可直接加入的公开会话。私聊和机器人会被过滤。
可重复使用 `--chat` 限定范围，支持会话 ID、@用户名和唯一完整名称。
编辑链接时，`--chat` 指定替换后的完整列表。仅修改标题时使用 `--title`。

例如，保留原地址，把分享范围改成两个指定频道。请替换示例链接和频道 ID。

~~~sh
tg --account 工作号 folder-link-edit 读者交流 https://t.me/addlist/Example --chat -1001234567890 --chat -1009876543210
~~~

如果只想替换其中一个频道并自动保留其余会话，用 [REST 增量同步](#rest-接口)。

收到 `https://t.me/addlist/…` 链接时，先预览，再按需选择。将示例链接和 ID 替换为实际值。

~~~sh
tg --account 个人号 folder-preview https://t.me/addlist/Example --json
tg --account 个人号 folder-join https://t.me/addlist/Example --chat -1001234567890
~~~

省略 `--chat` 时加入全部待添加会话。对已添加的文件夹，只补充缺少的会话。
MCP 对应参数为 `folder`、`link`、`title` 和字符串列表 `chats`，写操作还需唯一的 `request_id`。

## TopicBackup

`tg-api` 是 telegram-agentcli 提供的独立文件夹服务，可供 TopicBackup 或其他程序调用。
使用 TopicBackup 的远程模式时，在任务组里选择账号、文件夹和已有的分享链接。频道失效后移除旧频道，
历史消息克隆完成后再加入新频道。对外分发的链接沿用原地址。

1. 用 `tg accounts --json` 核对账号。在同一份配置的 `.env` 中设置独立的随机令牌 `TG_API_TOKEN`。
2. 运行 `tg-api`。默认只监听 `127.0.0.1:8767`，可用 `--port` 修改端口。每份配置同时运行一个实例。
3. 两个进程在同一主机且共享网络环境时，在 TopicBackup 系统设置中填写根地址 `http://127.0.0.1:8767` 和令牌，测试连接并保存，无需单独域名。
   如果 TopicBackup 在独立容器中，`127.0.0.1` 指向容器自身。跨网络访问时，填写后端可达的 HTTPS 反向代理地址，转发 `Authorization` 请求头并禁用缓存。
4. 打开任务组的文件夹同步，选择账号、文件夹和要维护的链接，保存后预览初始化范围。
   也可以先预览并确认创建文件夹或链接。所选账号需要能够访问目标频道，并有权分享。

同步只增删指定 ID，保留其他会话和原链接中手动选择的范围。移除会导致静态文件夹或指定链接为空时，
`deferred_ids` 会列出暂时保留的频道，恢复完成后随新频道一起替换。原链接失效时任务报错，
管理员需要重新核对绑定。已经加入该文件夹的用户可能需要在 Telegram 中确认添加新频道。

## REST 接口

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
| `POST /folders/{id}/add`、`POST /folders/{id}/remove`、`POST /folders/{id}/replace` | 添加或移除用 `chats`，替换用 `old_chat_id` 和 `new_chat_id` |
| `GET /tasks/{task_id}` | 查询写入结果 |

例如先向 `POST /api/v1/folders/3/preview` 提交以下 JSON，确认 `added`、`removed`、
`link_added`、`link_removed` 和 `skipped_ids` 后，将同一份 JSON 提交到 `POST /api/v1/folders/3/sync`。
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
服务端请求超时为 30 秒。兼容旧字段 `code`，Agent 用 `error_code` 读取[统一错误分类](commands-zh.md#agent-结果格式)。
`retryable: true` 时按原参数、原 `request_id` 重试，若有 `retry_after` 先等待指定秒数。
超时或收到 `result_unknown`（`write_unknown`）时，先查原任务并刷新列表核对实际结果，避免重复创建。
