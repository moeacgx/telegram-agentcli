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
Install with uv as documented. Preserve my configuration and ask before replacing existing API credentials.
Before sign-in, ask whether I want to use my own Telegram API credentials.
- No (default) — Use the built-in credentials for Telegram's official client (API ID 6).
- Yes — If I need credentials, open https://my.telegram.org/apps and wait for me to return.
  Help me enter TELEGRAM_API_ID and TELEGRAM_API_HASH locally and save both in the active config file.
  Keep the API hash out of chat.
Configure MCP with read,login. If this client only supports Skills, install the telegram-agent Skill instead.
Run tg accounts --json. If I need to sign in, run tg login --web and send me the full URL.
I'll use the QR code or phone option in my browser. Verify the account and give me one prompt to try.
~~~

## Install it yourself

With Python 3.10+ and [uv](https://docs.astral.sh/uv/) installed, run these commands.

~~~bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --web
~~~

Open the complete login URL. Once signed in, try `tg chats -u` to see unread chats. To connect your agent, [configure MCP](docs/guide.md#mcp) or [install the Skill](docs/guide.md#skill).

## Documentation

[Multiple accounts](docs/guide.md#multiple-accounts) · [Batch login](docs/guide.md#cli-login) · [Folder links](docs/folders.md) · [REST API](docs/folders.md#rest-api) · [FAQ](docs/guide.md#faq)

[Planned work](docs/guide.md#planned-work) · [License & acknowledgments](docs/guide.md#license--acknowledgments)
