# telegram-agentcli 独立安装包

从 [GitHub Releases](https://github.com/moeacgx/telegram-agentcli/releases) 下载与你的系统和处理器匹配的压缩包，以及同名的 `.sha256` 文件。包内自带运行环境，解压后即可使用 CLI、MCP、Skill 和文件夹 REST 服务，无需安装 Python 或 uv。

## 选择安装包

文件名以 `telegram-agentcli-<版本>-` 开头。Linux 和 macOS 可用 `uname -m` 查看处理器架构。

| 目标系统 | 处理器 | 文件名后缀 | 构建与冒烟检查环境 |
| --- | --- | --- | --- |
| Windows 10 / 11、Server 2025 | x64 | `windows-x64.zip` | Windows Server 2025 |
| Linux，glibc 2.35 及以上 | x86_64 | `linux-x64.tar.gz` | Ubuntu 22.04 |
| Linux，glibc 2.39 及以上 | aarch64 | `linux-arm64.tar.gz` | Ubuntu 24.04 ARM64 |
| macOS 15 及以上 | Intel | `macos-x64.tar.gz` | macOS 15 Intel |
| macOS 15 及以上 | Apple Silicon | `macos-arm64.tar.gz` | macOS 15 ARM64 |

其他平台可使用文末的 Python 安装方式。

## 校验和解压

在同一个空目录中放好这两个下载文件，然后在该目录打开终端。

**Windows PowerShell**

```powershell
$zip = Get-Item .\telegram-agentcli-*-windows-x64.zip
$expected = (Get-Content -Raw -LiteralPath "$($zip.FullName).sha256").Split(' ')[0]
if ((Get-FileHash -LiteralPath $zip.FullName -Algorithm SHA256).Hash -ne $expected) {
    throw 'SHA-256 不匹配，请重新下载。'
}
Expand-Archive -LiteralPath $zip.FullName -DestinationPath .
Set-Location -LiteralPath $zip.BaseName
.\tg.exe --version
```

**Linux 和 macOS**

Linux 运行 `sha256sum --check *.tar.gz.sha256`，macOS 运行 `shasum -a 256 -c *.tar.gz.sha256`。确认显示 `OK` 后解压。

```sh
tar -xzf telegram-agentcli-*.tar.gz
cd telegram-agentcli-*/
./tg --version
```

版本应与压缩包文件名一致。请保留整个解压目录，四个命令共用其中的 `_internal` 运行库和管理员网页资源。把包含 `tg` 的目录加入用户 `PATH`，重启终端和 Agent 后即可使用下列命令。也可直接用可执行文件的绝对路径，Windows 下带 `.exe` 后缀。

## 账号和入口

先运行 `tg accounts --json` 查看已有账号。添加账号时运行 `tg login --account 工作号 --web`，打开返回的完整链接登录，再用 `tg me --account 工作号` 核对身份。

- **CLI**　运行 `tg --help` 查看命令，`tg use 工作号` 可设置默认账号。
- **MCP**　为服务端设置随机令牌 `TG_MCP_TOKEN`，运行 `tg-mcp --transport streamable-http --port 8765 --scopes read,login`。客户端连接 `http://127.0.0.1:8765/mcp`，请求头填 `Authorization: Bearer <令牌>`。使用 stdio 时，客户端命令填 `tg-mcp` 的绝对路径，参数填 `--transport stdio --scopes read,login`。
- **Skill**　把包里的 `skills/telegram-agent` 整个目录复制到 Agent 的技能目录，让 Agent 能在 `PATH` 中找到 `tg-skill`。用 `tg-skill accounts --json` 核对账号。它调用同目录的 `tg`，支持 `tg-skill wait <任务编号>`。
- **文件夹 REST 服务**　设置独立的随机令牌 `TG_API_TOKEN`，使用可打印的 ASCII 字符。运行 `tg-api --port 8767`，服务地址为 `http://127.0.0.1:8767`。

所有入口共用当前系统用户的配置和账号。默认目录是 `~/.config/telegram-agentcli/`，Windows 下为 `%USERPROFILE%\.config\telegram-agentcli\`。其中 `.env` 保存配置，`accounts/` 保存会话，`current` 保存默认账号。设置过 `TG_CONFIG_FILE` 时，继续使用同一个配置文件绝对路径及其旁边的 `<配置文件名>.tg` 状态目录。

从源码版切换时，如果使用了仓库根目录的旧 `.env`，请把需要的配置项合入用户目录的 `.env`，保留已有账号和配置值。详见[安装与账号管理](https://github.com/moeacgx/telegram-agentcli/blob/main/docs/guide-zh.md#配置)。

## 升级和卸载

升级前完成进行中的网页任务，退出旧版进程。把新版校验后解压到新目录，更新 `PATH`、客户端命令路径及复制过的 Skill，用 `tg --version` 和 `tg accounts --json` 核对版本与账号后再移除旧目录。

卸载时退出相关进程，移除客户端接入项、复制的 Skill 和 `PATH` 中的安装路径，再移除解压目录。将账号配置与状态目录保存在安装目录之外，便于升级、重装或切回 Python 版时继续使用。

## 使用 Python 和 uv

已使用 Python 3.10+ 和 uv 的用户可以继续从源码安装。进入仓库目录执行下列命令。

```sh
uv tool install -e ".[mcp]"
tg --version
```

升级时在原仓库中运行 `git pull --ff-only`，再运行 `uv tool install --force -e ".[mcp]"`。卸载使用 `uv tool uninstall telegram-agentcli`，账号目录可继续保留。源码版 Skill 使用仓库内的 `skills/telegram-agent/scripts/telegram.py`。

## 构建产物

维护者可手动运行 GitHub Actions 的 `Release` 工作流获取各平台构建产物。每份产物内含压缩包和 SHA-256 校验文件。构建会重新解压，使用独立的配置路径检查版本、四个入口的帮助和管理员网页文件。只有推送 `v*` 版本标签才触发正式发布，PyPI 发布沿用仓库的 `PUBLISH_PYPI` 开关。
