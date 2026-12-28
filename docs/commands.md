# CLI reference

[Home](../README.md) · [Installation and accounts](guide.md) · [Folder links and REST API](folders.md)

## Core

| Command | Description |
|---|---|
| `tg me` | Show your account info |
| `tg login --web` | Open a temporary login session for QR or phone login |
| `tg login-batch [labels ...]` | `--count 10` / `--file accounts.txt` / `--file accounts.zip` / `--retry <task_id>` |
| `tg task-status <task_id>` | Check web login or transfer status |
| `tg task-cancel <task_id>` | Cancel a pending web task |
| `tg chats [keyword]` | List dialogs; `-t user/group/channel`, `-u` unread, `--archived` |
| `tg hist <chat> [n] [--full] [--media]` | Recent messages (default 10); `--full` no text truncation, `--media` only media messages |
| `tg send <chat> <text...>` | Send a message; `-p md/html` |
| `tg reply <chat> <msg_id> <text...>` | Reply to a message |
| `tg edit <chat> <msg_id> <new_text>` | Edit your own message |
| `tg del <chat> <ids...>` | Delete messages (revoke for both sides) |
| `tg fwd <src> <msg_ids...> <dst>` | Forward messages (last arg is the target) |
| `tg dl <chat> <msg_id> [-o path]` | Download media (default `~/Downloads/telegram_<chat>_<msgid>`) |
| `tg sf <chat> <files...> [-c caption]` | Send files; 2–10 files become an album |
| `tg voice <chat> <file>` | Send a voice note |
| `tg search <chat> <query>` | Search messages inside a chat |
| `tg gsearch <query> [-p page]` | Global search across public chats |
| `tg contacts` | List contacts |
| `tg pinned <chat>` | Show pinned messages |
| `tg poll <chat> "<question>" <opts...>` | Create a poll; `--multiple/--quiz/--public` |
| `tg profile --name/--bio/--photo` | Update your profile |
| `tg alias set/list/rm` | Per-account chat aliases (`aliases/account-<label>.json`) |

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

## Live updates

| Command | Description |
|---|---|
| `tg listen [chat] [--media] [--once] [--timeout N]` | Stream new messages live (default: all chats). `--media` media only, `--once` exit after the first match, `--timeout` give up after N seconds (exit 3) |

Waiting for a bot's reply/media is: do the requests first, then start
`tg listen <bot> --media --once --timeout 600` **last**. Telegram pushes
updates only to the newest connection of a session, so avoid running other
`tg` commands while `listen` is active — they temporarily take update delivery
over. (One `tg` invocation = one short-lived connection by design.)

Global flags: `--account <label>` (per command), `--json` (raw JSON output).
Exit codes: `0` ok, `1` command error, `2` config/connection/session error,
`3` listen timeout, `130` interrupted.
