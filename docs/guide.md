# Installation and accounts

[Home](../README.md) · [MCP](#mcp) · [Skill](#skill) · [Multiple accounts](#multiple-accounts) · [Configuration](#configuration) · [FAQ](#faq)

## Quick start

Install Python 3.10+ and [uv](https://docs.astral.sh/uv/) on the machine running your agent.

```bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --account work --web
```

Open the complete `url` from the command and sign in by QR code or phone. Run `tg me --account work` to check the identity. Run `tg use work` to make it the default for future calls.

Connect your agent through [MCP](#mcp) or install the [Skill](#skill). For just the Skill or CLI, install with `uv tool install -e .`. Your agent must be able to find the commands on `PATH`. First-time uv users can run `uv tool update-shell` and restart the terminal and agent.

## MCP

### Streamable HTTP by default

Generate a random token locally and keep it in your secret store. Set `TG_MCP_TOKEN` in the server's environment and leave the server running.
For example, in PowerShell 7.1+ you can enter the token with masked input and start the default read-only server.

```powershell
$env:TG_MCP_TOKEN = Read-Host "Local MCP token" -MaskInput
tg-mcp
```

You can also set `TG_MCP_TOKEN` in the [server configuration file](#configuration) and run `tg-mcp`. For web sign-in through MCP, use
`tg-mcp --scopes read,login` or its explicit form `tg-mcp --transport streamable-http --port 8765 --scopes read,login`.

On the same machine, add a Streamable HTTP server at `http://127.0.0.1:8765/mcp` in your MCP client.
Send `Authorization: Bearer <token>` with every request. For Codex, use this TOML configuration.

```toml
[mcp_servers.telegram]
url = "http://127.0.0.1:8765/mcp"
bearer_token_env_var = "TG_MCP_TOKEN"
```

Make the same token available to the client process. The PowerShell assignment above applies only to this shell and processes it starts afterwards.
The server exits before binding if the token is missing or blank. For HTTP 401, check that the client sends the correct Bearer token.

After connecting, use `tools/list` to find `telegram_context`. Call it with `tools/call` and arguments `{"account":"work"}`.
Check `account`, `scopes` and the sign-in status. Passing `{}` selects the current default account. Both transports use the same account and permission rules.

### Migrating existing stdio clients

Check `command` and `args` before upgrading. Both bare `tg-mcp` and invocations with only `--scopes` now start HTTP.
Even if the child process inherits a token, a client waiting for a stdio handshake can time out.

- To switch to HTTP, disable the old subprocess entry, start the server once and connect using the URL and token above.
- To keep stdio, add `"--transport", "stdio"` to `args` and keep your existing scope arguments. This mode needs no HTTP token.

<details>
<summary>Example stdio configuration for reading and web sign-in</summary>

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

### Tool permissions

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
<summary>Tool arguments and retries</summary>

List labels with `telegram_accounts`, pass `account` on individual calls, and use
`telegram_use_account` for an explicit default change. `telegram_chats` supports
`account="work,personal"` with `unread_only=true`. Use a unique `request_id`
for writes, login and account changes. Cancellation uses the task ID. Reuse the ID and arguments
for retries within one process (up to 1024 cached requests). Cached calls that
omit the account retain their original account across default changes. Transfer takes
`chat_id` and `user_id`. Use `dry_run=true` for a preview. For authorized direct
execution, pass both `confirm=true` and `two_factor_secret`. MCP clients may log
tool arguments. The Skill can also use `--confirm --2fa-stdin`.

</details>

## Skill

Copy the entire [skills/telegram-agent](../skills/telegram-agent/) directory into your agent’s skills directory, including `SKILL.md`, `agents/` and `scripts/`. For Codex the default location is `~/.codex/skills/telegram-agent/`. Reload skills and ask “Use `$telegram-agent` to list the chat folders on work.”

From the repository root, check that the Skill can find `tg`.

```bash
python skills/telegram-agent/scripts/telegram.py accounts --json
python skills/telegram-agent/scripts/telegram.py chats --account work -u --json
```

## CLI login

[批量添加账号](guide-zh.md#批量添加账号) · `telegram_login_batch` · `accounts.txt` (UTF-8)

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

## FAQ

- **`AuthKeyDuplicatedError`** — two live clients share one session. Run
  `tg logout` then `tg login --qr` to create a fresh one.
- **`FloodWaitError`** — Telegram rate limit; the CLI waits up to 60s
  automatically, longer waits are reported.
- **"cannot reach Telegram"** — check the proxy (e.g. Clash on
  `127.0.0.1:7890`) and `TELEGRAM_PROXY_*` in `.env`.

## Try asking your agent

| Request | What happens | Access |
| --- | --- | --- |
| Check unread chats on work and personal. Report each account separately. | Queries both accounts in parallel | MCP / Skill |
| Read the last 20 messages in Readers on work and list open questions. | Retrieves history for the agent to summarize | MCP / Skill |
| Make the work group public as `@example_group` and give me the link. | Verifies the group ID, sets the username and returns its link | MCP / Skill |
| Preview a channel transfer to `@example_user` so I can check the recipient. | Shows the channel and recipient for review | MCP / Skill |
| List my chat folders, including shared folders. | Runs `tg folders` | Skill |

**MCP** exposes 20 tools with configurable scopes. The **Skill** uses the full local command set, including group creation, invitations, folders and media. The **CLI** works in your shell and scripts. All three share account labels and login state.

## Planned work

- [ ] Import Telegram Desktop `tdata` through an administrator page and bind the account to a label. Track the planned web flow in [issue #1](https://github.com/moeacgx/telegram-agentcli/issues/1).

[Past milestones](../ROADMAP.md)

## License & acknowledgments

[Apache-2.0](../LICENSE). Proxy-injection approach, session-generation flow and
environment variable naming inspired by
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp)
(Apache-2.0).

Forked from [noexcs/telegram-cli](https://github.com/noexcs/telegram-cli) and powered by [Telethon](https://github.com/LonamiWebs/Telethon).
