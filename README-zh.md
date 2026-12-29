<h1 align="center">
  <img src="docs/assets/telegram-agentcli.png" alt="telegram-agentcli · MCP · Skill · CLI" width="100%">
</h1>

<p align="center">
  用一句话让 Agent 管理多个 Telegram 账号、群组和频道，也可以直接在终端运行 <code>tg</code>。
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="docs/guide-zh.md">📚 使用指南</a> ·
  <a href="docs/commands-zh.md">命令速查</a> ·
  <a href="https://github.com/moeacgx/telegram-agentcli/releases">下载版本</a>
</p>

## ✨ 当前功能

- 🔑 **账号登录**　扫码或用手机号登录，支持两步验证。批量添加账号时可自动命名，在临时网页逐个授权。
- 👥 **多账号管理**　临时指定账号、切换默认账号，或同时查看多个账号的未读会话。
- 💬 **聊天消息**　搜索聊天记录，发送、回复、编辑、转发消息，也能定时发送。
- 📎 **文件与媒体**　上传和下载文件，把多张图片合成相册发送，或发送语音消息。
- 📢 **群组与频道**　建群、建频道、设置公开用户名、转为私密，或转让所有权。
- 🛡️ **成员与权限**　邀请成员、设置管理员、禁言或封禁成员，管理论坛话题，查看管理日志。
- 📁 **文件夹分享**　创建、预览和撤销分享链接，选择要加入的群组，替换失效频道时保留原链接。
- 🤖 **自动化接入**　通过 MCP 或 Skill 让 Agent 操作，用命令行监听新消息，或用 REST API 同步文件夹。

> 试着对 Agent 说：“工作号和个人号都有哪些未读？按账号分开列，再帮我总结一下工作号里「读者交流」最近 20 条消息。”

💡 **想用可视化面板？** 推荐 [Telegram Panel](https://github.com/moeacgx/Telegram-Panel)。你可以在 Web 面板里集中管理多个账号、群组和频道，也可以用 CLI 操作，或通过 MCP 交给 Agent 管理。

## 太复杂了？让 Agent 帮你安装

把下面这段复制给能操作你电脑的 Agent，让它安装 **telegram-agentcli**。默认可直接登录，也可以[申请自己的 Telegram 开发者 API](https://my.telegram.org/apps)。

~~~text
请帮我在本机安装 https://github.com/moeacgx/telegram-agentcli 的 main 分支。
按仓库说明用 uv 安装，保留已有配置。扫码前让我自己在临时登录页选择内置 API（默认 ID 6）或自定义 API。
我可以从页面打开 https://my.telegram.org/apps 申请，再在页面成对填写 API ID 和 API Hash。
如需代理，我会在页面填写并检查连接。密钥和代理凭据只在本机输入。
按指南在本机设置 TG_MCP_TOKEN，启动 tg-mcp，优先用 Streamable HTTP 连接 http://127.0.0.1:8765/mcp。
客户端通过 Bearer 使用同一令牌，令牌只保存在本机。默认只读，需要 MCP 网页登录时加 --scopes read,login。
仅支持 stdio 时用 tg-mcp --transport stdio。只支持 Skill 时，安装仓库里的 telegram-agent 技能。
用 tg accounts --json 查看账号。需要登录时，运行 tg login --web，把完整链接发给我。
等我登录后，用 tg doctor --all --json-v1 核对账号并给我一句可以直接试用的指令。
~~~

## 自己装也很快

从 [GitHub Releases](https://github.com/moeacgx/telegram-agentcli/releases) 下载独立安装包，按 [Windows、Linux 和 macOS 安装指南](docs/standalone.md) 校验并解压即可使用。使用源码安装时，准备好 Python 3.10+ 和 [uv](https://docs.astral.sh/uv/)，在终端运行以下命令。

~~~bash
git clone --branch main https://github.com/moeacgx/telegram-agentcli.git
cd telegram-agentcli
uv tool install -e ".[mcp]"
tg login --web
~~~

打开链接，扫码或用手机号登录，然后运行 `tg chats -u` 查看未读会话。要让 Agent 操作，可以[配置 MCP](docs/guide-zh.md#mcp) 或[安装 Skill](docs/guide-zh.md#skill)。

> **从旧版升级 MCP**　从 v0.10.0 起，无参数的 `tg-mcp` 默认启动本机 HTTP 服务，需要配置 `TG_MCP_TOKEN`。原来由客户端拉起子进程的用户，请在启动参数中加上 `--transport stdio`，或[切换到 HTTP](docs/guide-zh.md#迁移旧版-stdio-配置)。

## 🗓️ 开发待办

勾选表示已在 **v0.10.1** 实现。点击各项查看验收进度或反馈使用体验。

- [x] [MCP 默认启动与接入优先使用 Streamable HTTP，兼容 stdio (#8)](https://github.com/moeacgx/telegram-agentcli/issues/8)
- [x] [网页配置 API 和代理，诊断账号状态 (#9)](https://github.com/moeacgx/telegram-agentcli/issues/9)
- [x] [按未读提及、回复、发件人和日期检索消息，查看上下文 (#10)](https://github.com/moeacgx/telegram-agentcli/issues/10)
- [x] [统一错误码、限流等待时间和重试提示 (#11)](https://github.com/moeacgx/telegram-agentcli/issues/11)
- [x] [多账号监听支持断线补读和进度保存 (#12)](https://github.com/moeacgx/telegram-agentcli/issues/12)
- [x] [按账号、会话授权，预览写操作 (#13)](https://github.com/moeacgx/telegram-agentcli/issues/13)
- [x] [Agent 自主回复支持人工接管、限频、去重和暂停 (#14)](https://github.com/moeacgx/telegram-agentcli/issues/14)
- [x] [Windows、Linux 和 macOS 独立安装包 (#15)](https://github.com/moeacgx/telegram-agentcli/issues/15)

## 按需查阅

[多账号](docs/guide-zh.md#多账号) · [批量登录](docs/guide-zh.md#批量添加账号) · [文件夹分享](docs/folders-zh.md) · [REST API](docs/folders-zh.md#rest-接口) · [常见问题](docs/guide-zh.md#常见问题)

[其他待办](docs/guide-zh.md#待办) · [协议与致谢](docs/guide-zh.md#协议与致谢)
