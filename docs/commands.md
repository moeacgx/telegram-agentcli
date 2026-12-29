# CLI reference

[Home](../README.md) · [Installation and accounts](guide.md) · [Folder links and REST API](folders.md)

Use [`tg --agent`](guide.md#agent-permissions-and-previews) to apply the agent policy to a CLI invocation.

## Agent results

Add `--json-v1` before or after the command in `tg` or the Skill script. Existing consumers can keep `--json`.
Start `tg-mcp --json-v1` to use the same envelope for tool results. MCP tool exceptions return `isError=true` and a structured error.

```sh
tg --account work chats -u --json-v1
tg --account work,personal chats --json-v1
```

Examples below show success, empty results, invalid arguments, insufficient permissions and rate limiting. `retry_after` is in seconds and omitted when unknown.

```jsonl
{"version":1,"status":"ok","account":"work","data":[{"id":123,"name":"Example"}]}
{"version":1,"status":"empty","account":"work","data":[]}
{"version":1,"status":"error","error":{"code":"invalid_request","message":"请求参数无效，请核对必填项、格式和目标后重试。","retryable":false}}
{"version":1,"status":"error","error":{"code":"permission_denied","message":"权限不足，请核对账号和操作权限。","retryable":false}}
{"version":1,"status":"error","error":{"code":"rate_limited","message":"Telegram 已限流，请等待 37 秒后重试。","retryable":true,"retry_after":37}}
```

On `partial`, check each account in `data.results` or `data.accounts`. Read stdout even on nonzero exit and retry only retryable failures.
Sign in again for `session_expired` and check local configuration for `config_error`. For `write_unknown`, check the task or actual messages first. Reuse the original account, parameters and `request_id` while the same server still holds the deduplication record.
Use `login --web` for sign-in and give the initial temporary link only to the administrator. Streaming listeners emit one JSON object per line.

Web tasks report failures in `data.error` and batch sign-ins use `data.items[].error`. When a submission loses its heartbeat for over 60 seconds, check the original `task_id` again after receiving `write_unknown`.

Check `data.results` for per-item forwarding, invitation and contact import results. `not_attempted` lists users whose invitations were never submitted. Contact imports use zero-based `client_id` values. `contact_unmatched` means no user matched. Retry only rows in `retry_contacts`.

## Core

| Command | Description |
|---|---|
| `tg me` | Show your account info |
| `tg login --web` | Open a temporary login session for QR or phone login |
| `tg doctor [--all]` | Diagnose local records, configuration, connectivity and authorization for one or all accounts |
| `tg login-batch [labels ...]` | `--count 10` / `--file accounts.txt` / `--file accounts.zip` / `--retry <task_id>` |
| `tg task-status <task_id>` | Check web login or transfer status |
| `tg task-cancel <task_id>` | Cancel a pending web task |
| `tg chats [keyword]` | List dialogs; `-t user/group/channel`, `-u` unread, `--archived` |
| `tg hist <chat> [n] [--full] [--media]` | Recent messages (default 10); `--full` no text truncation, `--media` only media messages |
| `tg send <chat> <text...>` | Send a message with optional `-p md/html` or preview with `--dry-run` |
| `tg reply <chat> <msg_id> <text...>` | Reply to a message |
| `tg edit <chat> <msg_id> <new_text>` | Edit your own message |
| `tg del <chat> <ids...>` | Delete messages (revoke for both sides) |
| `tg fwd <src> <msg_ids...> <dst>` | Forward messages (last arg is the target) |
| `tg dl <chat> <msg_id> [-o path]` | Download media (default `~/Downloads/telegram_<chat>_<msgid>`) |
| `tg sf <chat> <files...> [-c caption]` | Send files; 2–10 files become an album |
| `tg voice <chat> <file>` | Send a voice note |
| `tg search <chat> <query> [--sender user]` | Search inside a chat by sender ID or username |
| `tg mentions [--unread] [--groups]` | Find mentions, optionally restricted to unread or group messages |
| `tg replies [--groups]` | Verify the author of the original message to find replies to this account |
| `tg context <chat> <message_id> [--before 5] [--after 5]` | View a message and its neighbors in chronological order |
| `tg gsearch <query> [-p page]` | Global search across public chats |
| `tg contacts` | List contacts |
| `tg pinned <chat>` | Show pinned messages |
| `tg poll <chat> "<question>" <opts...>` | Create a poll; `--multiple/--quiz/--public` |
| `tg profile --name/--bio/--photo` | Update your profile |
| `tg alias set/list/rm` | Per-account chat aliases (`aliases/account-<label>.json`) |

## Mentions, replies and context

Find unread mentions for December 29 in Singapore time, then look up the returned chat and message IDs.

```sh
tg --account work mentions --unread --groups --since 2026-12-29T00:00+08:00 --until 2026-12-30T00:00+08:00 --json-v1
tg --account work context -1001234567890 422 --before 3 --after 2 --json-v1
tg --account work replies --groups --limit 10 --json-v1
tg --account work search -1001234567890 launch --sender @alice --json-v1
```

Use ISO 8601 timestamps with a time zone. The range includes `--since` and excludes `--until`. Dates in results use UTC. Queries preserve unread state. Regular pages contain up to 1–100 results. Cross-chat queries scan in batches and sort each page newest first. Messages identify the `account`, `chat_id` and `message_id`.

Reuse the same account and filters and pass `next_cursor` to `--cursor`, even on an empty page. Check `unverified_replies` and `unavailable_chat_ids` for gaps. Each batch covers up to 100 chats. When moving to another batch the first and previous batches are checked again. Restart without a cursor if chats have moved. From batch four, `boundary_warning` flags possible gaps from movement across intermediate batches.

For context, request 0–100 messages per side and use `before_cursor` or `after_cursor` to page in either direction. The first page includes the anchor once and returns an empty result for a missing anchor. Legacy `search --json` keeps its message array and `(no matches)` marker. New filters or `--json-v1` return pagination details.

Use the same flags in the Skill script. MCP exposes `telegram_mentions`, `telegram_replies`, `telegram_search` and `telegram_message_context` under `read` with matching arguments such as `account`, `chat`, `message_id`, `sender`, `since`, `until`, `limit` and `cursor`.

## Messaging & chat management

| Command | Description |
|---|---|
| `tg schedule <chat> <time> <text...>` | Schedule a message; time is `+30m`/`+2h`/`+1d`, `2026-09-07 14:30`, or a unix ts |
| `tg scheduled <chat>` | List scheduled messages (`--json` supported) |
| `tg unschedule <chat> <ids...>` | Delete scheduled messages |
| `tg draft <chat> [text]` | Save a draft (with text) or show the current draft |
| `tg draft-clear <chat>` | Clear the draft |
| `tg react <chat> <msg_id> <emoji>` | React to a message; `--big` for the big animation |
| `tg unreact <chat> <msg_id>` | Remove your reaction |
| `tg pin <chat> <msg_id>` / `tg unpin <chat> [msg_id]` | Pin / unpin (no id = unpin all) |
| `tg read <chat>` | Mark the chat as read (also clears mention badges) |
| `tg msg-link <chat> <msg_id>` | Export a t.me message link (channels/supergroups only) |
| `tg contact-card <chat> "<name>" <phone>` | Send a contact card |
| `tg sticker <chat> <file>` | Send a sticker file (`.webp` / `.tgs` / `.webm`) |
| `tg gif <chat> <query>` | Search GIFs and send the first match; `-n N` sends the Nth |
| `tg archive <chat>` / `tg unarchive <chat>` | Archive / unarchive a dialog |
| `tg mute <chat> [hours]` / `tg unmute <chat>` | Mute notifications (permanent unless hours given) / unmute |
| `tg chat-title <chat> <title>` | Change group/channel title |
| `tg chat-about <chat> <text>` | Change chat description |
| `tg chat-photo <chat> <file>` | Change the chat photo |
| `tg invite-link <chat>` | Export a chat invite link |
| `tg join <link>` | Join via `t.me/+hash`, `t.me/joinchat/…`, or `t.me/<username>` |
| `tg clear-history <chat>` | Delete all messages (both sides; `--self-only` keeps the other copy) |
| `tg status <user>` | Show a user's online status |
| `tg common-chats <user>` | List chats you share with a user |

## Group administration

| Command | Description |
|---|---|
| `tg new-group <title> <user...>` | Create a basic group with initial members |
| `tg new-channel <title> [--about text]` | Create a channel; `--group` creates a supergroup |
| `tg invite <chat> <user...>` | Invite users (supergroups & basic groups) |
| `tg kick <chat> <user...>` | Remove users (supergroup kick = view-messages ban; `unban` to reverse) |
| `tg leave <chat>` | Leave a group/channel |
| `tg ban <chat> <user> [days]` | Ban a user (permanent unless days given); supergroups only |
| `tg unban <chat> <user>` | Unban a user |
| `tg banned <chat>` | List banned users (`--json` supported) |
| `tg admins <chat>` | List admins with ranks |
| `tg set-username <chat> <username>` | Make public or rename. Basic groups upgrade automatically and return the new ID and link |
| `tg set-private <chat>` | Clear the main username and disable other active usernames. Manage invite links separately |
| `tg transfer-owner <chat> <user> [--dry-run]` | Preview ownership transfer. Use exact IDs or @usernames for these management commands |
| `tg transfer-owner <chat> <user> --web` | Return an administrator link to confirm and transfer ownership |
| `tg transfer-owner <chat> <user> --confirm` | Transfer with a hidden terminal prompt for two-step verification |
| `tg promote <chat> <user> [--title rank]` | Promote with the standard right set |
| `tg demote <chat> <user>` | Remove admin rights |
| `tg admin-rights <chat> <user> <flags...>` | Set exact rights: `--change-info --post-messages --edit-messages --delete-messages --ban-users --invite-users --pin-messages --add-admins --anonymous --manage-call --other --manage-topics …`; `--rank` |
| `tg slow-mode <chat> [seconds]` | Set slow mode (0 = disable); supergroups only |
| `tg topics <chat>` | List forum topics |
| `tg topic-create <chat> <title> [text]` | Create a forum topic, optionally with a first message |
| `tg admin-log <chat> [-n]` | Recent admin actions |

## Contacts, privacy & misc

| Command | Description |
|---|---|
| `tg contact add <user> [name] [--phone]` | Add/update a contact |
| `tg contact del <user...>` | Delete contacts (by name/id or `+phone`) |
| `tg contact import <file>` | Bulk import from `.json` / `.csv` (`phone,first_name,last_name`) |
| `tg contact export [file]` | Export contacts as re-importable JSON (default stdout) |
| `tg photo-del [--all]` | Delete your most recent profile photo (or all) |
| `tg privacy get [key...]` | Show privacy settings (default: all) |
| `tg privacy set <key> all\|contacts\|nobody` | Change a privacy setting; `--allow USER` / `--deny USER` refine it |
| `tg block <user>` / `tg unblock <user>` / `tg blocked` | Block management |
| `tg folders` | List regular and shared chat folders |
| `tg folder-share <folder> [--title <title>] [--chat <chat>]…` | [Share a folder](folders.md#folder-links) |
| `tg folder-links <folder>` | List your links and the chats each one shares |
| `tg folder-link-edit <folder> <link> [--title <title>] [--chat <chat>]…` | Rename a link or replace its full chat list |
| `tg folder-link-revoke <folder> <link>` | Revoke a folder link |
| `tg folder-preview <link>` | Preview the chats in a shared folder |
| `tg folder-join <link> [--chat <chat>]…` | Join a shared folder or add selected chats |
| `tg folder-create <name> --chat <c>...` | Create a folder with chats |
| `tg folder-assign <folder> <chat...>` | Add chats to a folder |
| `tg folder-del <folder>` | Delete a regular folder. Manage shared folders in Telegram. |
| `tg folder-order <folder...>` | Reorder folders (pass all in the wanted order) |
| `tg accounts [--json]` | List accounts and current selection |
| `tg use <label>` | Verify and save the default account |
| `tg login --account <label>` | Log in an additional account |
| `tg vtr <chat> <msg_id>` | Transcribe a voice note (Telegram Premium required) |

## Buttons, members and other tools

| Command | Description |
|---|---|
| `tg buttons <chat> <msg_id>` | List a message's inline buttons (with press indexes) |
| `tg press <chat> <msg_id> <text\|idx> [--by-text/--by-index]` | Press an inline button (shows the bot's answer). An **exact button text wins** over a 0-based index, so `tg press … 1` clicks the button labelled "1", not the second button; the flags force one mode |
| `tg reactions <chat> <msg_id>` | Show reactions (counts + recent reactors) |
| `tg members <chat> [-n]` | Full member list (recent first) |
| `tg chat-permissions <chat> [--no-send-stickers …]` | Show/set default member permissions |
| `tg forum <chat> on\|off` | Enable/disable forum mode |
| `tg chat-photo-del <chat>` | Remove the group/channel photo |
| `tg folder-rm <folder> <chat...>` | Remove chats from a folder |
| `tg upload <file>` | Upload a file without sending (prints id/md5) |
| `tg search-public <query>` | Search public chats/users by name |
| `tg resolve <@username>` | Resolve a username to an id |
| `tg stickers` | List your sticker sets |
| `tg user-photos <user> [-n]` | List a user's profile photos |
| `tg bot-info <bot>` | Show a bot's description and commands |
| `tg bot-commands <cmd> <desc>...` | Set your bot's commands (bot accounts only; `--clear`) |

## Automatic replies and human takeover

Automatic replies are off by default. A local operator enables a specific account and chat. The external agent supplies the reply text and source message ID for each submission.

```sh
tg --account work auto-reply-config enable -1001234567890 --min-interval 30 --max-per-hour 20 --max-length 1000
tg --account work auto-reply-config status -1001234567890
tg --agent --account work auto-reply -1001234567890 422 "Looking into it" --request-id help-422 --dry-run --json-v1
```

Remove `--dry-run` after review. MCP uses `telegram_auto_reply` with `account`, `chat`, `message_id`, `text`, `request_id` and optional `dry_run`. The Skill uses the same CLI command. Groups require a mention or a reply to the account. A newer outgoing message stops automatic replies. Limits use seconds, a rolling hour and UTF-16 units.

```sh
tg --account work auto-reply-config takeover -1001234567890
tg --account work auto-reply-config pause -1001234567890
tg --account work auto-reply-config resume -1001234567890
tg --account work auto-reply-config disable -1001234567890
tg auto-reply-config pause-all
tg auto-reply-config resume-all
```

Resuming globally respects per-chat takeover and pause rules. Check the latest messages again before submitting. Telegram flood waits apply across the account, while slow mode applies to the chat. Deduplication uses the actual identity, chat ID and source message ID. Check uncertain results manually and reuse the original request ID to look up a saved receipt.

## Live updates

| Command | Description |
|---|---|
| `tg listen [chat] [--media] [--once] [--timeout N]` | Stream new messages live (default: all chats). `--media` media only, `--once` exit after the first match, `--timeout` give up after N seconds (exit 3) |

Another connection using the same account can interrupt push delivery. Use `--resume` or a named `--subscription` to persist progress.

```sh
tg --account work,personal listen --groups --mentions --subscription inbox --timeout 300 --json-v1
```

Choose a chat, `--private` or `--groups`, then optionally add `--mentions` or `--media`. The first `--resume` run includes the second when the command started. Progress is scoped to the actual account identity, subscription name, chat and filters. Changing filters starts a separate subscription. Filtered messages also advance progress. Output precedes persistence, so deduplicate replays by account, chat and message ID.

With saved progress, each connection attempt has a 40-second initialization timeout. The listener reconnects after 5 seconds on disconnect and honors Telegram's `retry_after` in seconds. It checks visible history on reconnect and periodically. `backlog` indicates paging. A `history_gap` preserves progress through `after_id` for the next scan. Deleted messages missing from history may be unrecoverable.

Multi-account `--resume --once` waits for each account to save its starting point or report a failure before delivering the first match. `--timeout` covers the entire command. Without a total timeout, this mode allows 60 seconds for startup, stops accounts that time out and continues listening on healthy accounts, with eventual exit code `3`. If `start_gap=true`, check that account's history from `since`. Press Ctrl+C to cancel.

Global flags: `--account <label>` (per command), `--json` (raw JSON output).
Exit codes: `0` ok, `1` command error, `2` config/connection/session error,
`3` listen timeout, `130` interrupted.
