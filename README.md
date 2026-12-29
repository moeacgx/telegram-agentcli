<h1 align="center">
  <img src="docs/assets/telegram-agentcli.png" alt="telegram-agentcli · MCP · Skill · CLI" width="100%">
</h1>

<p align="center">
  Ask your agent to manage multiple Telegram accounts, groups and channels, or run <code>tg</code> in your terminal.
</p>

<p align="center">
  <a href="README-zh.md">简体中文</a> ·
  <a href="docs/guide.md">📚 Guide</a> ·
  <a href="docs/commands.md">CLI reference</a> ·
  <a href="https://github.com/moeacgx/telegram-agentcli/releases">Releases</a>
</p>

## ✨ Features

- 🔑 **Sign-in** · Use a QR code or phone number with two-step verification. Add accounts in batches with automatic labels and authorize each on a temporary web page.
- 👥 **Multiple accounts** · Pick an account for one action, switch the default or check unread chats across accounts in parallel.
- 💬 **Messages** · Search chat history, send, reply, edit, forward and schedule messages.
- 📎 **Files and media** · Upload and download files, group photos into albums and send voice messages.
- 📢 **Groups and channels** · Create groups and channels, set public usernames, go private or transfer ownership.
- 🛡️ **Moderation** · Invite members, appoint admins, mute or ban users, manage forum topics and review the admin log.
- 📁 **Shared folders** · Create, preview and revoke links, choose which chats to join and replace channels while keeping the same URL.
- 🤖 **Automation** · Connect an agent via MCP or a Skill, watch for new messages with the CLI or sync folders through the REST API.

> Try asking your agent “List unread chats separately for my work and personal accounts, then summarize the last 20 messages in Readers on my work account.”

💡 **Prefer a dashboard?** Try [Telegram Panel](https://github.com/moeacgx/Telegram-Panel). Manage multiple accounts, groups and channels from a web dashboard, the CLI or your agent via MCP.

## Want your agent to install it?

To install **telegram-agentcli**, copy this into an agent that can run commands on your computer. You can sign in with the defaults or [apply for your own Telegram API credentials](https://my.telegram.org/apps).

~~~text
Install the main branch of https://github.com/moeacgx/telegram-agentcli on this machine.
Install with uv as documented. Preserve my configuration. Before signing in, let me choose the built-in API
(default ID 6) or a custom API in the temporary sign-in page. I can apply at https://my.telegram.org/apps
from that page and enter both API ID and API hash there. I can also configure and check a proxy.
Keep credentials local and out of chat.
Follow the guide to set TG_MCP_TOKEN locally and start tg-mcp over Streamable HTTP at http://127.0.0.1:8765/mcp.
Use the same Bearer token in the client and keep it local. Start with read access and add --scopes read,login for web sign-in through MCP.
For stdio-only clients use tg-mcp --transport stdio. For Skill-only clients install the telegram-agent Skill.
Run tg accounts --json. If I need to sign in, run tg login --web and send me the full URL.
After I sign in through the browser, run tg doctor --all --json-v1 and give me one prompt to try.
~~~

## Install it yourself

Download a standalone package from [GitHub Releases](https://github.com/moeacgx/telegram-agentcli/releases) and follow the [Windows, Linux and macOS installation guide](docs/standalone.md) to verify and extract it. To install from source with Python 3.10+ and [uv](https://docs.astral.sh/uv/), run these commands.

~~~bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --web
~~~

Open the complete login URL. Once signed in, try `tg chats -u` to see unread chats. To connect your agent, [configure MCP](docs/guide.md#mcp) or [install the Skill](docs/guide.md#skill).

> **Upgrading MCP** · Starting with v0.10.0, `tg-mcp` defaults to a local HTTP server and requires `TG_MCP_TOKEN`. If your client launches a subprocess, add `--transport stdio` to its arguments or [migrate to HTTP](docs/guide.md#migrating-existing-stdio-clients).

## 🗓️ Development roadmap

Checked items are implemented in **v0.10.1**. Open each issue to see verification progress or share feedback.

- [x] [Prefer Streamable HTTP for MCP startup and setup, with stdio compatibility (#8)](https://github.com/moeacgx/telegram-agentcli/issues/8)
- [x] [Configure API credentials and proxies in the browser and check account health (#9)](https://github.com/moeacgx/telegram-agentcli/issues/9)
- [x] [Find mentions and replies, filter by sender or date and read surrounding messages (#10)](https://github.com/moeacgx/telegram-agentcli/issues/10)
- [x] [Standardize error codes, rate limits and retry guidance (#11)](https://github.com/moeacgx/telegram-agentcli/issues/11)
- [x] [Resume multi-account monitoring and catch up after disconnects (#12)](https://github.com/moeacgx/telegram-agentcli/issues/12)
- [x] [Scope access by account and chat and preview changes (#13)](https://github.com/moeacgx/telegram-agentcli/issues/13)
- [x] [Add automatic replies with human takeover, rate limits, deduplication and pause controls (#14)](https://github.com/moeacgx/telegram-agentcli/issues/14)
- [x] [Standalone packages for Windows, Linux and macOS (#15)](https://github.com/moeacgx/telegram-agentcli/issues/15)

## Documentation

[Multiple accounts](docs/guide.md#multiple-accounts) · [Batch login](docs/guide.md#cli-login) · [Folder links](docs/folders.md) · [REST API](docs/folders.md#rest-api) · [FAQ](docs/guide.md#faq)

[Other planned work](docs/guide.md#planned-work) · [License & acknowledgments](docs/guide.md#license--acknowledgments)
