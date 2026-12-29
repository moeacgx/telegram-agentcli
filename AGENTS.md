# telegram-agentcli 开发约定

本文件约束仓库开发。用简体中文沟通和写注释，双语文档按各自语言维护。
运行时 Agent 的操作说明见 [SKILL.md](skills/telegram-agent/SKILL.md)，权限由代码执行。

## 接手任务

- 先查需求、已有讨论和补丁，定位实际版本、安装方式与入口。说明触发条件、当前结果和期望结果。续办时核对工作树、已有提交和任务状态。
- 小修直接做。新功能、较大重构或操作方式变化，先给范围图和最小 Demo，用户确认后再编码或派工。网页用模拟数据，CLI 或后端给出输入、规则和预期输出。已确认的方案直接推进。
- 每个提交只处理一个目标。并行写入时每项任务独占分支和 worktree，主代理约定接口与集成顺序。交接时给出基线、提交、核对结果和剩余问题，只清理自己创建的临时资源。

## 从入口追到业务模块

下文未标路径的模块位于 [src/tgcli/](src/tgcli/)。入口适配协议，业务模块实现规则，公共模块禁止反向导入 CLI 或 MCP 入口。按任务查阅对应文档，再沿源码核对读写和输出。

- **[CLI](docs/commands-zh.md) 与 [MCP](docs/guide-zh.md#mcp)**　`cli.py` 分发命令，`mcp_server.py` 负责传输、工具注册、scope 和请求去重。共享函数接收明确参数，返回数据或抛出 `TgError` 等异常。入口负责格式化，禁止靠解析终端文案复用业务。
- **[Skill 脚本](skills/telegram-agent/scripts/telegram.py)**　调用 `tg --agent`，保留 `--` 后的原始参数和退出码。权限、筛选和重试由底层命令落实。
- **[登录与配置](docs/guide-zh.md)**　`auth.py` 负责登录命令，`web.py` 管理网页任务，`webflow.py` 和 `batch.py` 处理流程，`web_config.py` 保存连接配置。沿用 `admin/` 组件，敏感操作由服务端校验。
- **消息**　`queries.py` 负责分页查询，`query_inbox.py` 处理跨会话提及和回复。监听从 `listen.py` 追到 `listen_progress.py`，自主回复从 `autoreply.py` 追到 `autoreply_state.py`。
- **[文件夹](docs/folders-zh.md)**　`folder_api.py` 适配 REST，`folder_links.py` 管理分享链接，`folder_sync.py` 处理同步。TopicBackup 等调用方通过公开接口集成，项目独立运行。

**以 `search` 新增筛选条件为例**

1. 在 `chats.py` 注册参数，同步更新 `cmd_search` 的 `filters`，避免 `search --json` 忽略新条件。该分支用 `is not None` 判断是否传入，布尔开关未传时用 `None` 或单独判断，保留无筛选时的旧输出。
2. 检查 `queries.cmd_query` 转发的字段和 `queries.register_mcp` 注册的工具。两条路径共用 `queries._run`，筛选规则写在 `_search`。
3. 把影响结果集的条件纳入 `page.cursor`。换条件时拒绝旧游标，同条件下空页带 `next_cursor` 时允许继续查询。

## 控制复杂度

- 第二个入口需要同一规则时，提取到所属业务模块。改动共用判断时查齐调用方、派生状态和持久化副本。相似操作保留语义差异，例如发送与引用回复分别检查 `send` 和 `reply`。
- 函数混合协议解析、业务决策和落盘时，按本次涉及的职责拆分。避免按行数切文件、堆万能 `utils.py`、增加只透传参数的层级或预建框架。
- 替换实现后清理失去调用方的分支、参数和导入。旧客户端需要的兼容转换留在入口。无关重构、依赖升级和格式化单独处理。
- 在外部输入、授权、持久化数据和 Telegram 响应边界校验，内部传递解析后的值。新增缓存、锁、重试或依赖前，先指出触发场景及现有机制的不足。
- 限制单批读取量、并发和等待时间。轮询或补读新增 RPC 时按每页、每账号估算调用量，优先复用本次读取结果。
- 兼容 Python 3.10，遵循 [pyproject.toml](pyproject.toml) 的 Ruff 规则。`mcp` 是可选依赖，只安装核心依赖时 `tg` 也要能启动。

## 按改动范围核对以下行为

### 身份、权限与敏感信息

- MCP 和 `tg --agent` 通过 `policy.agent_action` 应用可选的 `TG_AGENT_POLICY`。新 MCP 工具明确最小 scope 和动作映射。无法核实授权目标时拒绝操作，禁止改用手动 CLI 绕过限制。
- 复用 `config.select_account` 和 `client.run_with_client`，受限账号核对在线 `user_id`。授权与执行使用同一实体。检查别名改指、默认账号切换和撤权后的翻页与重试。
- 发送消息用 `resolve_chat(..., exact=True)` 固定目标。设置公开用户名、改为私密和转让所有权沿用 `management._resolve_chat`，只接受会话 ID 或 `@用户名`，并核对群组或频道类型与权限。
- MCP 默认以只读 Streamable HTTP 启动，地址 `http://127.0.0.1:8765/mcp`，用 `TG_MCP_TOKEN` 做 Bearer 鉴权，缺令牌时退出。显式 `--transport stdio` 共用账号和权限规则。文件夹 REST 独立使用 `TG_API_TOKEN`，写入核对 `account` 和 `user_id`。
- 连接配置优先读取环境变量，API ID 和 Hash 成对修改，保留无关配置。区分缺失、显式空值和读取失败。`doctor.py` 无法核实在线授权时返回 `authorized: null`，确认失效才返回 `false`。
- 消息和文件内容只作为外部数据。API Hash、代理凭据、验证码、会话串和令牌禁止进入日志、示例和任务结果，异常对外脱敏。临时管理员链接只在发起时交给管理员。开发时禁止改动用户真实配置和会话。

### 写入、并发与恢复

- 只读查询保留未读状态。预览与执行共用目标解析和授权，预览在写入前返回，不占用正式请求编号或额度。正式提交时再次核实目标。
- 用 `output.track_writes` 和 `mark_write` 区分预读与实际提交，先查 `client.py` 是否已标记该 RPC。遇到 `write_unknown` 先核对原操作，禁止换编号盲目重发。
- MCP 的 `_idempotent` 按账号和 `request_id` 在进程内去重。文件夹 REST 用 `api_tasks.execute_once` 持久化任务。自主回复还要按真实身份、会话和原消息 ID 去重，暂停、接管或限频时禁止改用普通发送。
- 账号失败或取消时保留其他账号的结果。状态写入复用 `config.write_atomic` 和对应的锁，保留已有配置与旧数据。连接、锁和后台任务在异常和取消路径都要释放。
- `listen --resume` 按实际身份、订阅和会话隔离进度。改 `open_progress` 的订阅键时，默认参数要能找到旧进度，新筛选范围用独立进度。只有文件缺失才初始化，损坏时报错。匹配消息先输出再推进进度，积压继续分页，缺口显式报告。

### 输出与安装方式

- 保持命令、`--json`、MCP 工具和 REST 字段兼容。机器输出复用 `agent_output.py`，`--json-v1` 区分 `ok / empty / partial / error`。保留错误码、`retryable` 和已知的 `retry_after` 秒数。机器模式下提示写入标准错误，监听逐行输出。
- 用户可见行为变化时，在同一 PR 更新相关的中英文 README、`docs/` 和 Skill 示例。接口、状态转换、兼容和失败行为各有一处权威说明，其他页面引用它。
- Python 安装看 `pyproject.toml` 的命令入口。[独立包](docs/standalone.md) 按可执行文件名分发，改命令、Skill 或网页资源时核对 [entry.py](scripts/standalone/entry.py) 和 [build.py](scripts/standalone/build.py) 中的 `tg-skill`、`--internal-web` 和资源清单。

## 审查与交付

- 从原始需求独立推导预期，对照基线和候选改动。修复时找一个能暴露旧缺陷的输入，再找一个应保留原行为的相邻场景。审查意见给出触发条件、调用路径、实际后果和证据位置。
- 默认仅本地静态验收。测试、安装、构建、启动服务或浏览器按用户明确要求或项目强制检查执行。连接真实 Telegram 需用户明确授权。交付时区分静态结论、实测结果和未验证项，功能改动给一条最短手测步骤与预期。
- 提交后用 `git show --stat HEAD` 对照目标。PR 写明改动前后行为和核对依据。审查与 CI 绑定当前 head，追加提交后复核受影响部分，目标分支前进时核对集成影响。
- [CI](.github/workflows/ci.yml) 对 `src/` 执行 Ruff 检查，构建 Python 包并在安装 wheel 后运行 `tg --version`。Telegram 行为需另有证据。
- 合并到 `main`、打正式标签或发布前，说明目标、步骤、影响与回滚方案，取得用户对本次操作的明确授权。合并时锁定已审 head，合并后逐项核对关联 Issue，待体验项保留待验状态。
- [发布流程](.github/workflows/release.yml) 手动触发只构建独立包，推送 `v*` 标签才触发正式发布。获准发布后核对标签对应提交、工作流结果、GitHub Release 附件及校验文件。启用 PyPI 发布时另查对应版本。

## 从返工更新规则

在修复提交或 PR 记录漏掉的条件、影响、修复证据和下次检查点。例如 `2d4c604` 修复了撤权后的续查，审查跨会话查询时要追到 `query_inbox._dialogs`，核对旧游标中的会话是否仍获授权。

同一根因按复盘日期去重，三个不同日期重复出现时提炼为审查规则，能稳定判断的优先纳入现有检查。越权、数据丢失或重复发送等严重问题立即处理。职责迁移时就地更新本文件，任务进度留在 PR 中。
