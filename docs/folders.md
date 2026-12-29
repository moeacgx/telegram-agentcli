# Telegram folders

[Home](../README.md) · [Installation and accounts](guide.md) · [REST API](#rest-api)

## Folder links

Use the account that owns the link. Check existing links before creating one. Replace `Readers` and the example URL with your folder and link.

~~~sh
tg --account work folders
tg --account work folder-links Readers --json
tg --account work folder-preview https://t.me/addlist/Example --json
~~~

Use `folder-share` to create a link. To keep an existing URL, use `folder-link-edit` with the complete list of chats to share. Repeat `--chat` for each one. To change just the title, pass only `--title`. [Examples (中文)](folders-zh.md#文件夹分享链接)

## REST API

Errors retain the legacy `code` and expose the shared `error_code`. When `retryable` is true, wait `retry_after` seconds if provided and reuse the original parameters and `request_id`. After a timeout or `result_unknown` (`write_unknown`), check the original task and folder state before attempting another write.

`tg-api` listens on `127.0.0.1:8767`. Choose a random token and enter the same value at both Bash prompts. Run both terminals on the same machine.

**Terminal 1** · `tg-api`

~~~bash
read -rsp 'TG_API_TOKEN: ' TG_API_TOKEN
export TG_API_TOKEN
tg-api --port 8767
~~~

**Terminal 2** · `GET /accounts` → `GET /folders`

~~~bash
read -rsp 'TG_API_TOKEN: ' TG_API_TOKEN
curl -H "Authorization: Bearer $TG_API_TOKEN" http://127.0.0.1:8767/api/v1/accounts
curl -H "Authorization: Bearer $TG_API_TOKEN" 'http://127.0.0.1:8767/api/v1/folders?account=work'
~~~

For incremental updates, send `account`, `user_id`, `invite_slug`, `add` and `remove` to `POST /api/v1/folders/{id}/preview`. Check the changes, then submit them with a unique `request_id` to `POST /api/v1/folders/{id}/sync`. Reuse the same ID and parameters for retries. [TopicBackup](folders-zh.md#topicbackup) · [API reference (中文)](folders-zh.md#rest-接口)
