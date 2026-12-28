# telegram-agentcli

Connect your AI agent to Telegram through MCP or the Telegram Skill. Ask it to compare unread chats across accounts, check admins, send messages or make a group public. Handle sign-in and two-step verification in a temporary browser page. Run `tg` directly for terminal work and scripts.

[简体中文](README-zh.md) · [MCP](#mcp) · [Skill](#skill) · [TopicBackup REST API](README-zh.md#topicbackup) · [CLI reference](#commands) · [Planned work](#planned-work) · [Releases](https://github.com/moeacgx/telegram-agentcli/releases)

## Try asking your agent

| Request | What happens | Access |
| --- | --- | --- |
| Check unread chats on work and personal. Report each account separately. | Queries both accounts in parallel | MCP / Skill |
| Read the last 20 messages in Readers on work and list open questions. | Retrieves history for the agent to summarize | MCP / Skill |
| Make the work group public as `@example_group` and give me the link. | Verifies the group ID, sets the username and returns its link | MCP / Skill |
| Preview a channel transfer to `@example_user` so I can check the recipient. | Shows the channel and recipient for review | MCP / Skill |
| List my chat folders, including shared folders. | Runs `tg folders` | Skill |

**MCP** exposes 20 tools with configurable scopes. The **Skill** uses the full local command set, including group creation, invitations, folders and media. The **CLI** works in your shell and scripts. All three share account labels and login state.

## Quick start

Install Python 3.10+ and [uv](https://docs.astral.sh/uv/) on the machine running your agent.

```bash
git clone https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --account work --web
```

Open the complete `url` from the command and sign in by QR code or phone. Run `tg me --account work` to check the identity. Run `tg use work` to make it the default for future calls.

For just the Skill or CLI, install with `uv tool install -e .`. Your agent must be able to find the commands on `PATH`. First-time uv users can run `uv tool update-shell` and restart the terminal and agent.

## MCP

Merge this example into an MCP client that supports stdio. It enables reading and sign-in. Once connected, ask “Which Telegram accounts are available and which one is the default?”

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

The default scope is `read`. Add `write` for sending messages and `admin` to manage public usernames, privacy or ownership. Use `read,login,write,admin` for all tools. `--scopes` takes precedence over `TG_MCP_SCOPES`.

| Scope | Tools |
| --- | --- |
| Account and permission lookup | `telegram_accounts`, `telegram_context` |
| `read` | `telegram_chats`, `telegram_history`, `telegram_admins` |
| `login` | `telegram_login`, `telegram_login_batch`, `telegram_use_account` |
| `write` | `telegram_send` |
| `admin` | `telegram_set_username`, `telegram_set_private`, `telegram_transfer_owner` |
| `read` / `admin` | `telegram_folder_preview` |
| `admin` | `telegram_folder_share`, `telegram_folder_links`, `telegram_folder_link_edit`, `telegram_folder_link_revoke`, `telegram_folder_join` |
| `read`, `login` or `admin` | `telegram_task_status` |
| `login` for sign-in, `admin` for transfers | `telegram_task_cancel` |

<details>
<summary>Tool arguments, retries and Streamable HTTP</summary>

List labels with `telegram_accounts`, pass `account` on individual calls, and use
`telegram_use_account` for an explicit default change. `telegram_chats` supports
`account="work,personal"` with `unread_only=true`. Use a unique `request_id`
for writes, login and account changes. Cancellation uses the task ID. Reuse the ID and arguments
for retries within one process (up to 1024 cached requests). Cached calls that
omit the account retain their original account across default changes. Transfer takes
`chat_id` and `user_id`. Use `dry_run=true` for a preview. For authorized direct
execution, pass both `confirm=true` and `two_factor_secret`. MCP clients may log
tool arguments. The Skill can also use `--confirm --2fa-stdin`.

For Streamable HTTP, set `TG_MCP_TOKEN` and run
`tg-mcp --transport streamable-http --port 8765`. Connect to
`http://127.0.0.1:8765/mcp` with `Authorization: Bearer <token>`.

</details>

## Skill

Copy the entire [skills/telegram-agent](skills/telegram-agent/) directory into your agent’s skills directory, including `SKILL.md`, `agents/` and `scripts/`. For Codex the default location is `~/.codex/skills/telegram-agent/`. Reload skills and ask “Use `$telegram-agent` to list the chat folders on work.”

From the repository root, check that the Skill can find `tg`.

```bash
python skills/telegram-agent/scripts/telegram.py accounts --json
python skills/telegram-agent/scripts/telegram.py chats --account work -u --json
```

## Administrator links

The Skill opens web tasks by default for `login` and `transfer-owner`. For MCP use `telegram_login` or `telegram_transfer_owner`. The administrator completes verification in the browser.

```mermaid
sequenceDiagram
    participant A as Agent
    participant T as telegram-agentcli
    participant U as Administrator
    A->>T: Start login or transfer
    T-->>A: Return single-use URL and task ID
    A-->>U: Share the full URL
    U->>T: Sign in or confirm the transfer on the page
    A->>T: Check the task ID
    T-->>A: Return the result
    A-->>U: Report the account and outcome
```

Send the complete returned `url` including its fragment to the requesting
administrator. The page handles QR or phone login, two-step verification and
ownership confirmation. Refreshing the same tab resumes the operation. Poll
`telegram_task_status` with `task_id` until a terminal result. Only pending
requests can be cancelled. Wait for processing requests to finish.
If the result is `unknown`, check the original task ID and verify the outcome
in Telegram before resubmitting. The Skill waits up to ten minutes (36 minutes for `login-batch`).

Each link is single-use and expires after five minutes. Local tasks use
independent loopback ports. HTTPS reverse proxy mode uses a single fixed port
per instance, `127.0.0.1:8766` by default, configured with `TG_WEB_PORT`. For remote
access, reverse proxy a dedicated HTTPS origin to this loopback listener,
preserve Origin and Authorization, disable caching and set `TG_WEB_ORIGIN`
to the public origin, for example `https://tg-admin.example.com`.

## Multiple accounts

~~~sh
tg login --account work --web
tg login --account personal --web
tg accounts --json
tg chats --account work -u
tg use work
tg chats --account work,personal -u --json
~~~

An explicit account applies to one command. Only `tg use` changes the default
shared by the CLI, Skill and MCP. The original account is named `default`.
Query multiple accounts concurrently with a comma-separated list for `chats`.
For other operations, send separate calls with explicit labels. Use exact IDs,
@usernames or unique full dialog names for message recipients. Only the `default`
account in the standard configuration inherits `~/.config/tg/aliases.json`.
To deliberately bind an existing label to another Telegram ID, use
`tg login --account work --replace-account` or pass `account="work"` and
`replace_account=true` to `telegram_login`.

## CLI login

[批量添加账号](README-zh.md#批量添加账号) · `telegram_login_batch` · `accounts.txt` (UTF-8)

~~~sh
tg login-batch
tg login-batch --count 10
tg login-batch work personal
tg login-batch --file accounts.zip
tg task-status <task_id>
tg login-batch --retry <task_id>
~~~

```bash
tg login --qr      # scan the QR with your phone (Settings → Devices → Link Desktop Device)
tg login --phone   # phone number and Telegram login code
tg login --web     # single-use administrator link and task ID
tg me              # verify
tg logout          # remove the session
```

> **Note:** the session is independent — do not reuse the session string of
> another live client (e.g. an MCP daemon). Two live clients sharing one
> session trigger `AuthKeyDuplicatedError`.

## Configuration

Run `tg login --web` with the built-in Telegram API credentials (API ID 6).
To use your own API credentials or a proxy, copy `.env.example` to
`~/.config/telegram-agentcli/.env`. The CLI, MCP server and Skill share these settings.
Environment variables take precedence.

| Variable | Meaning |
|---|---|
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Optional. Set both values from https://my.telegram.org/apps or leave both blank. |
| `TELEGRAM_SESSION_STRING` | Existing session, with `_<LABEL>` suffix for named accounts |
| `TELEGRAM_PROXY_TYPE/HOST/PORT` | Proxy settings; **required** when Telegram is unreachable directly (e.g. CN networks). Common setup: `socks5` + `127.0.0.1:7890` (Clash) |
| `TELEGRAM_PROXY_USERNAME/PASSWORD/RDNS` | Optional proxy auth / remote DNS |
| `TELEGRAM_DEVICE_MODEL/SYSTEM_VERSION/APP_VERSION` | Optional stable device identity |

System variables take precedence. Set `TG_CONFIG_FILE` to an absolute path for an
isolated configuration. The default installation also reads legacy settings
from the source checkout. Each login has its own file under
`~/.config/telegram-agentcli/accounts/` or under `<TG_CONFIG_FILE>.tg/accounts/`.
Use a different label if an environment variable pins the current session.

## Commands

### Core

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

### Messaging & chat management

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

### Group administration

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

### Contacts, privacy & misc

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
| `tg folder-share <folder> [--title <title>] [--chat <chat>]…` | [文件夹分享链接](README-zh.md#文件夹分享链接) |
| `tg folder-links <folder>` | `telegram_folder_links` |
| `tg folder-link-edit <folder> <link> [--title <title>] [--chat <chat>]…` | `telegram_folder_link_edit` |
| `tg folder-link-revoke <folder> <link>` | `telegram_folder_link_revoke` |
| `tg folder-preview <link>` | `telegram_folder_preview` |
| `tg folder-join <link> [--chat <chat>]…` | `telegram_folder_join` |
| `tg folder-create <name> --chat <c>...` | Create a folder with chats |
| `tg folder-assign <folder> <chat...>` | Add chats to a folder |
| `tg folder-del <folder>` | Delete a folder |
| `tg folder-order <folder...>` | Reorder folders (pass all in the wanted order) |
| `tg accounts [--json]` | List accounts and current selection |
| `tg use <label>` | Verify and save the default account |
| `tg login --account <label>` | Log in an additional account |
| `tg vtr <chat> <msg_id>` | Transcribe a voice note (Telegram Premium required) |

### Buttons, members and other tools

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

### Live updates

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

## FAQ

- **`AuthKeyDuplicatedError`** — two live clients share one session. Run
  `tg logout` then `tg login --qr` to create a fresh one.
- **`FloodWaitError`** — Telegram rate limit; the CLI waits up to 60s
  automatically, longer waits are reported.
- **"cannot reach Telegram"** — check the proxy (e.g. Clash on
  `127.0.0.1:7890`) and `TELEGRAM_PROXY_*` in `.env`.

## Planned work

- [ ] Import Telegram Desktop `tdata` through an administrator page and bind the account to a label. Track the planned web flow in [issue #1](https://github.com/moeacgx/telegram-agentcli/issues/1).

[Past milestones](ROADMAP.md)

## License & acknowledgments

[Apache-2.0](LICENSE). Proxy-injection approach, session-generation flow and
environment variable naming inspired by
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp)
(Apache-2.0).

Forked from [noexcs/telegram-cli](https://github.com/noexcs/telegram-cli) and powered by [Telethon](https://github.com/LonamiWebs/Telethon).
