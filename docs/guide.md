# Installation and accounts

[Home](../README.md) · [MCP](#mcp) · [Skill](#skill) · [Multiple accounts](#multiple-accounts) · [Configuration](#configuration) · [FAQ](#faq)

## Quick start

### Standalone packages

Download the archive for your system and its matching `.sha256` file from [GitHub Releases](https://github.com/moeacgx/telegram-agentcli/releases). The packages include the runtime, so you can skip Python and uv. Each filename starts with `telegram-agentcli-<version>-` and ends with one of the suffixes below. Put the two files in an empty directory and open a terminal there.

- **Windows x64** · Choose `windows-x64.zip`. In PowerShell, compare `(Get-FileHash .\*.zip -Algorithm SHA256).Hash` with the first field of the `.sha256` file, ignoring letter case. If they match, extract the ZIP.
- **Linux** · Choose `linux-x64.tar.gz` (glibc 2.35+) or `linux-arm64.tar.gz` (glibc 2.39+). Run `sha256sum --check *.tar.gz.sha256`. If it reports `OK`, run `tar -xzf telegram-agentcli-*.tar.gz`.
- **macOS 15+** · Choose `macos-x64.tar.gz` for Intel or `macos-arm64.tar.gz` for Apple silicon. Run `shasum -a 256 -c *.tar.gz.sha256`. If it reports `OK`, run `tar -xzf telegram-agentcli-*.tar.gz`.

Keep the extracted directory intact. Add the directory containing `tg`, `tg-mcp`, `tg-skill` and `tg-api` to `PATH`, restart your terminal and agent, then [sign in](#sign-in). To upgrade, extract to a new directory and update the command paths and Skill. Keep the [account and configuration files](#configuration) outside the installation directory when upgrading or uninstalling.

### Install from source

Install Python 3.10+ and [uv](https://docs.astral.sh/uv/) on the machine running your agent.

```bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
```

For just the Skill or CLI, install with `uv tool install -e .`. First-time uv users can run `uv tool update-shell` and restart the terminal and agent.

### Sign in

Run `tg --version` and `tg accounts --json` to check the installation and existing accounts. To add an account, run `tg login --account work --web` and open the complete `url`. You can [configure API credentials and a proxy](#configuration) before signing in by QR code or phone.

Run `tg me --account work` to check the identity and `tg use work` to make it the default. Connect your agent through [MCP](#mcp) or install the [Skill](#skill).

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
| `read` | `telegram_chats`, `telegram_history`, `telegram_admins`, `telegram_doctor` |
| `read` | `telegram_mentions`, `telegram_replies`, `telegram_search`, `telegram_message_context` |
| `login` | `telegram_login`, `telegram_login_batch`, `telegram_use_account` |
| `write` | `telegram_send`, `telegram_auto_reply` |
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
omit the account retain their original account across default changes. Changes to the session, arguments, policy or a previously resolved target cause a `request_conflict`. Check the original operation and target before proceeding. Transfer takes
`chat_id` and `user_id`. Use `dry_run=true` for a preview. For authorized direct
execution, pass both `confirm=true` and `two_factor_secret`. MCP clients may log
tool arguments. The Skill can also use `--confirm --2fa-stdin`.

</details>

## Agent permissions and previews

Use `tg accounts --json`, `tg --account work me` and `tg --account work chats --json` to verify the label, user ID and chat IDs.
Save the following JSON locally and point `TG_AGENT_POLICY` at its absolute path. Replace the sample IDs with your own.

```json
{
  "accounts": {
    "work": {
      "user_id": 10001,
      "chats": [-1001234567890],
      "actions": ["accounts", "me", "chats", "hist", "search", "context", "send"]
    }
  }
}
```

Each label is bound to the actual Telegram user ID. Omit `chats` to allow all chats for that account, or use an empty array to deny all chats.
Use Telegram’s signed chat IDs. The policy checks aliases and usernames after resolution. Each call reloads the file and rejects invalid rules.

- MCP checks both `--scopes` and the policy. The Skill invokes `tg --agent`. Direct `tg` commands are for the local operator. Folder REST uses its own `TG_API_TOKEN`. Clients with unrestricted shell access can also run the operator CLI.
- Actions use CLI names. Supported actions are `accounts`, `me`, `use`, `doctor`, `chats`, `hist`, `admins`, `search`, `mentions`, `replies`, `context`, `listen`, `send`, `reply`, `auto-reply`, `set-username`, `set-private` and `transfer-owner`. MCP maps `telegram_context` to `me` and `telegram_message_context` to `context`.
- Accounts without chat restrictions can also grant `folder-links`, `folder-preview`, `folder-share`, `folder-link-edit`, `folder-link-revoke` and `folder-join`. With a policy in place, the local operator handles sign-in, configuration and web transfers. Other actions are denied by default.
- Existing installations can keep their scopes. Before enabling a policy, sign in and verify the IDs, set the path in the agent environment and restart. Check visibility with `tg --agent --account work chats --json-v1`.

Preview sending, replies, username changes, switching to private and ownership transfers with `--dry-run` or MCP `dry_run=true`.
`telegram_send` requires the `reply` action when `reply_to` is set and `send` otherwise. A chat-restricted account needs the operator to upgrade a basic group first and authorize its new ID.
Previews check permissions and show the account, target and impact. After approval, use the same account and target ID, with a unique `request_id` for MCP writes.

```sh
tg --agent --account work send -1001234567890 "Looking into it" --dry-run --json-v1
tg --account work set-private -1001234567890 --dry-run --json-v1
```

## Skill

Copy the entire [skills/telegram-agent](../skills/telegram-agent/) directory from your package or source checkout into your agent’s skills directory. For Codex the default location is `~/.codex/skills/telegram-agent/`. Reload skills and ask “Use `$telegram-agent` to list the chat folders on work.”

For a standalone installation, run `tg-skill accounts --json`. For a source installation, keep `scripts/` and run the following commands from the repository root to check that the Skill can find `tg`.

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
Agents can open the same temporary page with `telegram_login` (MCP `login` scope) or `login` (Skill).

1. Before scanning the QR code or entering a phone number, keep the current API, choose the built-in API, or [apply for credentials](https://my.telegram.org/apps) and enter both API ID and hash.
2. Keep the current proxy, connect directly or select SOCKS4, SOCKS5 or HTTP. The connection check makes a timed TLS handshake to `api.telegram.org:443` through the proposed route. Sign-in or diagnostics verify account authorization separately.
3. Confirm the impact and save. All accounts sharing the file use these values on their next connection. Other entries are preserved. A remote page also needs the temporary code from the file shown on the host. Enter secrets only on the administrator page. Manage environment overrides on the host.

Use `tg --account work doctor --json-v1` for one account or `tg doctor --all --json-v1` for all accounts.
MCP supports `telegram_doctor(all_accounts=true)` and the Skill accepts the same CLI arguments. Check `local`, `authorized` and `error.code` for each account. An unknown authorization state (e.g. network failure) is `null`. Expired authorization is `false`. One failure preserves the other results.

For manual setup, use the repository’s [.env.example](../.env.example) as a reference and add the entries you need to
`~/.config/telegram-agentcli/.env`. The CLI, MCP server and Skill share this file.
Environment variables take precedence.

| Variable | Meaning |
|---|---|
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Optional. Set both values from https://my.telegram.org/apps or leave both blank. |
| `TELEGRAM_SESSION_STRING` | Existing session, with `_<LABEL>` suffix for named accounts |
| `TELEGRAM_PROXY_TIMEOUT` | Connection timeout in seconds, 1 to 30, default 10 |
| `TELEGRAM_PROXY_TYPE/HOST/PORT` | Proxy settings; **required** when Telegram is unreachable directly (e.g. CN networks). Common setup: `socks5` + `127.0.0.1:7890` (Clash) |
| `TELEGRAM_PROXY_USERNAME/PASSWORD/RDNS` | Optional proxy auth / remote DNS |
| `TELEGRAM_DEVICE_MODEL/SYSTEM_VERSION/APP_VERSION` | Optional stable device identity |

Only a source checkout with the default configuration also reads the legacy `.env` in the repository root. Before switching to a standalone package, merge the entries you still need into the user configuration file and preserve existing values.

Sessions default to `~/.config/telegram-agentcli/accounts/`. To use a separate configuration, set `TG_CONFIG_FILE` to an absolute file path. Sessions then live in `<TG_CONFIG_FILE>.tg/accounts/`. Keep the same path when switching installations.
Use a different label if an environment variable pins the current session.

## FAQ

- **`AuthKeyDuplicatedError`** — two live clients share one session. Run
  `tg logout` then `tg login --qr` to create a fresh one.
- **`FloodWaitError`** — Interactive commands may wait up to 60 seconds automatically. With `--json-v1`, MCP, the administrator page or folder REST, flood waits are reported directly. Wait `retry_after` seconds when provided and retry only eligible items.
- **Connection failure** — Check the network and proxy on the sign-in page, then inspect each account with `tg doctor --all --json-v1`.

## Try asking your agent

| Request | What happens | Access |
| --- | --- | --- |
| Check unread chats on work and personal. Report each account separately. | Queries both accounts in parallel | MCP / Skill |
| Read the last 20 messages in Readers on work and list open questions. | Retrieves history for the agent to summarize | MCP / Skill |
| Make the work group public as `@example_group` and give me the link. | Verifies the group ID, sets the username and returns its link | MCP / Skill |
| Preview a channel transfer to `@example_user` so I can check the recipient. | Shows the channel and recipient for review | MCP / Skill |
| List my chat folders, including shared folders. | Runs `tg folders` | Skill |

**MCP** exposes tools with configurable scopes. The **Skill** invokes `tg --agent`. The **CLI** works in your shell and scripts. All three share account labels and login state.

## Planned work

- [ ] Import Telegram Desktop `tdata` on the administrator page, confirm the account and label, and flag label conflicts. The current release supports [QR code and phone sign-in](#cli-login).

[Past milestones](../ROADMAP.md)

## License & acknowledgments

[Apache-2.0](../LICENSE). Proxy-injection approach, session-generation flow and
environment variable naming inspired by
[chigwell/telegram-mcp](https://github.com/chigwell/telegram-mcp)
(Apache-2.0).

Forked from [noexcs/telegram-cli](https://github.com/noexcs/telegram-cli) and powered by [Telethon](https://github.com/LonamiWebs/Telethon).
