# Interface

`interface/` 是这个仓库里的轻量后端 + Lite 前端目录，负责把多用户 Hermes 运行时包装成统一的网页入口。

## 当前职责

- 认证：使用 `interface` 自己的 SQLite 用户库
- 注册：创建 signup job，由后台 worker 执行用户开通流程
- 会话列表/消息：直接读取每个用户自己的 Hermes `state.db`
- 聊天：通过受认证的 `tui_gateway` bridge 接入每用户会话化交互后端
- 模型：通过 `tui_gateway` 读取当前模型/模型列表
- 文件树/下载/上传：由 `interface` 自己提供
- 展示态消息：把页面展示用 transcript 持久化到 `interface.db`
- 聊天分享：生成登录后导入的不可变快照链接，并在独立私有 SQLite 中维护有效期、接收者额度和导入幂等状态
- 会话归档：后台定时把旧会话归档到 `archive.db`
- 前端：Lite 页面位于 `interface/static/lite/`
- 空间转录组查看器：公开页面 `/spatial`，数据从 `/srv/spatial_data/current` 只读加载
- WGCNA 共表达网络查看器：公开页面 `/wgcna`，运行时通过 `WGCNA_DATABASE_URL` 查询 PostgreSQL
- Bulk RNA-Seq 表达查看器：公开页面 `/bulk-rnaseq`，数据从
  `/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite` 只读加载
- Tissue Expression Map (eFP)：公开页面 `/efp`，复用 Gene Expression 的 Tissue mean
  接口，支持 TPM、log2、Z-score 和矢量 PDF 导出；`/api/efp/` 提供技能可调用的查询与 PDF 下载接口，
  接口说明及测试预览见 [`static/efp/README.md`](static/efp/README.md)
- Gene Catalog：公开页面 `/genes` 及 `/genes/<gene-id>`，数据从
  `/srv/gene_catalog/current/gene_catalog.sqlite` 以 SQLite immutable read-only mode 加载
- Pan-genome：Genomes 下拉菜单中的公开页面 `/pan-genome`，图谱和材料列表位于
  `static/pan_genome/`；Orthogroups 公开 API `/api/pan-genome/`，数据从
  `/srv/pan_genome/current/pan_genome.sqlite` 以 SQLite immutable read-only mode 加载；构建和发布见
  [`PAN_GENOME.md`](PAN_GENOME.md)
- Genome Browser：Genomes 下拉菜单中的公开页面 `/genome-browser`，数据从
  `/mnt/data/public_data/Genome_browser_DB` 只读加载
- Daily Updates：未登录页公开展示 PubMed 马铃薯研究，由独立 systemd worker 每日生成双语总结，
  Interface 从 `/srv/daily_updates/data/daily_updates.sqlite` 只读加载；部署和迁移见
  [`DAILY_UPDATES.md`](DAILY_UPDATES.md)
- Dashboard：公开英文页面 `/dashboard`，展示已记录 Token 用量与两类更新。

Genomes 导航分组包含 Pan-genome 和 Genome Browser。旧 `/genomes` 以 308 跳转到
`/pan-genome` 并保留查询参数；旧 `/genomes/browser` 与 `/genome-browser` 由同一处理器直接返回页面，
避免浏览器缓存的旧反向 308 导致重定向循环。所有新链接使用规范地址。旧 `/static/genomes/` 挂载为
`static/pan_genome/` 的兼容别名，保留旧图谱资源以支持缓存页面；页面模块和 Agent 示例内部统一使用
`pan_genome`，入口兼容旧 `genomes` 标识。两个模块的数据 API 路径及契约不变。

## Public Dashboard

部署依赖、两侧代码发布与重启顺序、匿名验收和更新记录维护见
[`HPC_DEPLOYMENT.md` 的 16.2 节](../HPC_DEPLOYMENT.md#162-公开-dashboard)。Dashboard 无需独立服务或定时任务。

`/api/dashboard/usage` 固定返回北京时间截至昨日的 30 个完整自然日，前端从同一份数据计算
7/30 天概览。Interface 复用 admin 用户目录，包含当前正式用户、临时用户和已清理临时用户，
排除服务账户；公开响应仅包含日期、时区、可用状态及 Token 汇总。
代理侧 `/internal/admin/usage/daily` 复用内部认证与时间范围校验，通过只读 SQLite 查询按日期、
用户聚合，无数据库迁移。总量包含输入、输出、缓存读和缓存写，口径与 admin 相同；
页面展示总量、输入、输出和缓存读，不单独展示缓存写。
用量缓存在每个 Interface 进程中按北京时间日期失效，并合并并发请求；失败后冷却 60 秒。
缺失数据源返回 `unavailable`，完整空窗口返回零用量。

`/api/dashboard/resources` 复用 Genome Browser manifest、Gene Catalog 和 Bulk RNA-Seq
统计入口，仅输出计数及模块信息，缓存五分钟，各资源独立处理失败；Dashboard 页面不再请求此接口。
Potato Agent 更新直接读取 `static/lite/update-notes.json`；PotatoOmics 更新手工维护于
`static/dashboard/potato-omics-updates.json`，保留 `source_commits` 供溯源，运行时不读取 Git。

后端测试：`python -m pytest interface/test_dashboard.py`。
浏览器测试：`POTATO_DASHBOARD_BROWSER_TESTS=1 python -m pytest interface/test_dashboard_browser.py`，
需要 Playwright/Chromium，可通过 `POTATO_PLAYWRIGHT_EXECUTABLE` 指定浏览器，
`POTATO_DASHBOARD_SCREENSHOTS` 指定截图目录。浏览器测试使用模拟用量数据。

## 目录

- `app.py`
  FastAPI 入口；同时包含 signup worker 和归档调度逻辑
- `tui_gateway_bridge.py`
  每登录用户一个 `tui_gateway` 子进程的 bridge 与 JSON-RPC 转发
- `auth_db.py`
  网页用户、密码、signup jobs
- `display_store.py`
  页面展示态 transcript 持久化
- `chat_share_store.py`
  聊天分享快照、bearer token 哈希、接收者计数、导入 receipt 和限流账本
- `session_db_rpc.py`
  通过用户自己的 Linux 身份访问 Hermes `state.db`，并把分享快照导入为真实 `tui` 会话
- `archive_store.py`
  归档会话和归档运行记录
- `feedback_store.py`
  公开反馈提交的全站限流、内容存储和邮件投递元数据；不保存客户端 IP
- `mapping.py`
  加载 `users_mapping.yaml` 并解析每用户 Hermes 目标
- `hermes_service.py`
  写入每用户 `~/.hermes/config.yaml`、`.env` 和 systemd service；模型凭据写为本地 proxy token
- `model_proxy.py`
  由独立 `potato-model-proxy` systemd 身份运行的本地 OpenAI-compatible proxy，负责校验逐用户随机
  `pmp_...` token、执行配额并转发到真实上游
- `secret_config.py`
  从 systemd credential 或私有 `*_FILE` 加载 Interface session secret 和 Resend key
- `spatial_viewer.py`
  空间转录组查看器的公开 FastAPI router；只读查询外部数据目录
- `wgcna_viewer.py`
  WGCNA 共表达网络查看器的公开 FastAPI router；只读查询 PostgreSQL
- `bulk_rnaseq_viewer.py`
  Bulk RNA-Seq 表达查看器的公开 FastAPI router；只读查询外部 SQLite
- `gene_catalog.py`
  Gene Catalog 的公开页面和 `/api/v1/genes/` API；以 immutable read-only connection 查询外部 SQLite
- `build_gene_catalog_db.py`
  从经过审查的注释、序列、文献、相似性和功能预测来源构建版本化 Gene Catalog SQLite
- `pan_genome.py`
  Pan-genome 公开页面、旧 Genomes 地址兼容跳转和 Orthogroups 只读 API router
- `build_pan_genome_db.py`
  将 OrthoFinder `Orthogroups.tsv` 规范化为带索引的版本化 SQLite
- `genome_browser.py`
  Genome Browser 的公开 FastAPI router；只读加载 bgzip FASTA/GFF3 及索引文件
- `import_genome_browser_assembly.py`
  校验、排序并索引样本级 FASTA/GFF3，支持单倍体和分相二/四倍体、普通 gzip 输入；集中式特征索引单独更新
- `build_bulk_rnaseq_db.py`
  从整理后的 bulk RNA-Seq TSV 构建只读 SQLite；默认排除非马铃薯材料
- `requirements.txt`
  直接依赖维护输入；不能用于生产安装
- `requirements-py312-linux-x86_64.lock`、`wheelhouse-py312-linux-x86_64.json`
  CPython 3.12/Linux x86_64 生产依赖的全量 hash lock 和精确 wheel inventory
- `static/lite/`
  Lite 前端页面、样式、脚本、图标
- `static/about/`、`static/shared/`
  公开 About 页面、架构图，以及所有公开页面共用的 Feedback 前端资源
- `static/spatial/`
  空间转录组查看器前端页面、样式、脚本、图标
- `static/wgcna/`
  WGCNA 共表达网络查看器前端页面、样式、脚本和 vendor 资源
- `static/bulk_rnaseq/`
  Bulk RNA-Seq 表达热图前端页面、样式和脚本
- `static/genes/`
  Gene Catalog 搜索、详情和 deep-link 前端页面、样式及脚本
- `static/genome_browser/`
  Genome Browser 前端页面、样式、脚本和 JBrowse vendor 资源
- `static/pan_genome/`
  Pan-genome 图谱、材料列表和筛选页面；顶部图谱为 `assets/pan-genome.png`

## 依赖的数据源

- `/var/lib/potato-agent/config/users_mapping.yaml`
- `/var/lib/potato-agent/config/model_proxy.yaml`
- `/var/lib/potato-agent/data/interface.db`
- `/var/lib/potato-agent/data/archive.db`
- `/var/lib/potato-agent/data/feedback.db`
- `/var/lib/potato-agent/model-proxy/usage.db`
- 每用户 `~/.hermes/state.db`
- 空间转录组数据目录，默认 `/srv/spatial_data/current`
- WGCNA PostgreSQL 数据库，默认通过 `WGCNA_DATABASE_URL` 配置
- Bulk RNA-Seq SQLite 数据库，默认 `/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite`
- Gene Catalog SQLite 数据库，默认 `/srv/gene_catalog/current/gene_catalog.sqlite`
- Pan-genome SQLite 数据库，默认 `/srv/pan_genome/current/pan_genome.sqlite`
- Genome Browser 数据库，默认 `/mnt/data/public_data/Genome_browser_DB`
- Daily Updates 数据库，默认 `/srv/daily_updates/data/daily_updates.sqlite`

## 关键环境变量

- `POTATO_AGENT_STATE_DIR`
- `POTATO_AGENT_MAPPING_PATH`
- `POTATO_MODEL_PROXY_CONFIG_PATH`
- `POTATO_MODEL_PROXY_USAGE_DB`
- `INTERFACE_AUTH_DB`
- `INTERFACE_ARCHIVE_DB`
- `INTERFACE_FEEDBACK_DB`
- `INTERFACE_ENVIRONMENT`
- `INTERFACE_ALLOW_INSECURE_HTTP`
- `INTERFACE_BIND_HOST`
- `INTERFACE_SESSION_SECRET_FILE`
- `INTERFACE_SESSION_COOKIE_SECURE`
- `INTERFACE_RESEND_API_KEY_FILE`
- `INTERFACE_MAIL_FROM`
- `INTERFACE_MAIL_REPLY_TO`
- `INTERFACE_SESSION_TTL_SECONDS`
- `INTERFACE_MAX_UPLOAD_BYTES`
- `INTERFACE_FILE_BROWSER_MODE`
- `INTERFACE_UPLOAD_DIR_NAME`
- `INTERFACE_ARCHIVE_RETENTION_DAYS`
- `INTERFACE_ARCHIVE_STORAGE_RETENTION_DAYS`
- `INTERFACE_ARCHIVE_SCHEDULE_HOUR`
- `SPATIAL_VIEWER_DATA_ROOT`
- `WGCNA_DATABASE_URL`
- `BULK_RNASEQ_DB_PATH`
- `GENE_CATALOG_DB_PATH`
- `PAN_GENOME_DB_PATH`
- `GENOME_BROWSER_DB_ROOT`
- `GENOME_BROWSER_FEATURE_INDEX_PATH`
- `GENOME_BROWSER_SAMTOOLS`
- `DAILY_UPDATES_DB_PATH`

说明：

- 开发环境未设置 session secret 时会临时生成随机值；生产环境缺少 credential/私有文件、直接把 secret
  放进进程环境，或 secret 少于 32 bytes 时都会拒绝启动
- 生产默认 profile 使用 `INTERFACE_ALLOW_INSECURE_HTTP=false`、`Secure` Cookie 和
  `127.0.0.1:3000`，由 HTTPS 反向代理提供外部入口
- 无域名隔离测试服务器只有同时显式设置 `INTERFACE_ALLOW_INSECURE_HTTP=true`、
  `INTERFACE_SESSION_COOKIE_SECURE=false` 并通过 `INTERFACE_BIND_HOST` 指定一个明确的非 loopback IPv4
  时才能启动；该 profile 会明文传输密码、session 和聊天内容，只能用于可信隔离 LAN
- `INTERFACE_ARCHIVE_RETENTION_DAYS` 默认和生产 unit 均为 `99999`，即默认不开启常规自动
  会话归档；未经 owner 明确要求不得降低该值
- 归档正文默认保留 30 天；启动和每日归档任务都会清理更早的数据
- `INTERFACE_FILE_BROWSER_MODE` 默认为 `home_only`
  - `home_only`：Files 面板只显示 `~/`，不显示目录输入框
  - `home_and_public_data`：在 `~/` 之外额外允许解析到 `/mnt/data/public_data` 的路径，仍不显示目录输入框
  - `user_readable`：显示目录输入框，允许打开任意当前 Linux 用户有权限读取的目录
- `INTERFACE_MAX_UPLOAD_BYTES` 默认为 200 MB，用于限制单个上传请求，并限制单条消息的附件总大小
- 上传文件会保存到每用户工作区下的 `.<INTERFACE_UPLOAD_DIR_NAME>` 目录，默认是 `.potato-interface-uploads/`
- `POTATO_AGENT_STATE_DIR` 只为未显式配置的 mapping、运行时状态库、proxy 配置和 usage DB 推导默认前缀；
  它不会重定位 credentials、外部数据集、每用户状态、源码或 release。生产 unit 应使用各专用路径变量
- `SPATIAL_VIEWER_DATA_ROOT` 默认 `/srv/spatial_data/current`；建议目录 owner 为 `root`、group 为 `potato-interface`，目录 `0750`、文件 `0640`
- `WGCNA_DATABASE_URL` 指向 WGCNA PostgreSQL 数据库，例如 `postgresql:///potato_wgcna?host=/var/run/postgresql`
- `BULK_RNASEQ_DB_PATH` 默认 `/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite`；建议 `/srv/bulk_rnaseq` owner 为 `root`、group 为 `potato-interface`，目录 `0750`、SQLite 文件 `0640`
- `GENE_CATALOG_DB_PATH` 默认 `/srv/gene_catalog/current/gene_catalog.sqlite`；建议 `/srv/gene_catalog` owner
  为 `root`、group 为 `potato-interface`，目录 `0750`、SQLite 文件 `0640`
- `PAN_GENOME_DB_PATH` 默认 `/srv/pan_genome/current/pan_genome.sqlite`；建议 `/srv/pan_genome` owner
  为 `root`、group 为 `potato-interface`，目录 `0750`、SQLite 文件 `0640`
- `GENOME_BROWSER_DB_ROOT` 默认 `/mnt/data/public_data/Genome_browser_DB`；目录内 FASTA/GFF3 需要是 bgzip 压缩并带 `.fai/.gzi/.tbi` 索引
- `GENOME_BROWSER_FEATURE_INDEX_PATH` 指向集中式多 assembly 特征索引；未设置时默认使用
  `$GENOME_BROWSER_DB_ROOT/feature_index.sqlite`
- `GENOME_BROWSER_SAMTOOLS` 可指定坐标序列 API 使用的 `samtools` 可执行文件，默认从 `PATH` 解析 `samtools`

## 通用网页搜索

`general-web-search` 技能通过本地模型代理的认证接口 `POST /v1/search` 调用
`https://api.deepseek.com/v1/tools/search`。用户使用本地 `pmp_` token。
[搜索指南](https://api-docs.deepseek.com/zh-cn/guides/search) ·
[API Schema](https://api-docs.deepseek.com/zh-cn/api/search)

请求使用 DeepSeek 字段：`query`（1～128 个 Unicode 字符）、`count`（1～50，默认 10）、
`ori_question`（可选，最多 128 字符）、`localization`（可选 IP 地址）和
`need_content`（默认 false）。查询原样传递，站点、语言和日期条件直接使用搜索语法。

响应为 `{"results": [...]}`，保留 `title`、`url`、`snippet`、`summary`、`content`、
`rerank_score`、`site_name`、`site_icon`、`date`、`authority`。代理校验字段类型和公开网页
URL，保留正文换行，并限制上游响应为 8 MiB、返回数据为 4 MiB；超限返回错误。
技能将 JSON 包裹为不可信网页数据。用量记录只保存账号、请求状态、耗时、结果数量和请求 ID。

生产凭据使用 `deepseek-search-api-key` systemd credential，或由
`DEEPSEEK_SEARCH_API_KEY_FILE` 指定私密文件。部署模板为
`packaging/systemd/potato-model-proxy-deepseek-search.conf`，凭据文件为
`/etc/potato-agent/credentials/deepseek-search-api-key`（root 所有，权限 `0600`）。
非生产环境可设置 `DEEPSEEK_SEARCH_API_KEY`。密钥不进入技能、用户配置或源码。

修改服务端或技能后，备份并发布相关文件，刷新用户技能副本、重启相关服务，
使用账号内的搜索脚本验证请求和返回结果。生产操作遵循仓库 `AGENTS.md`。

## 公开 Feedback

- 所有公开页面加载 `/static/shared/feedback.css` 和 `/static/shared/feedback.js`，通过无需登录的
  `POST /api/feedback` 投递反馈；Lite 登录工作区实际显示时会隐藏入口，并关闭尚未成功提交的反馈弹窗
- 请求正文上限为 32 KiB；反馈正文必填且最多 5,000 字符，联系邮箱可选且最多 254 字符，来源仅接受站内绝对路径
- 邮件沿用 Resend 配置，收件人在 `interface/mailer.py` 中固定为 `jiayuxin@ynnu.edu.cn`；发件人使用
  `INTERFACE_MAIL_FROM`，Reply-To 只使用服务端 `INTERFACE_MAIL_REPLY_TO`，客户端不能指定收件人、
  发件人、主题或 Reply-To
- 全站采用滚动一小时最多 20 次的原子 SQLite claim；邮件发送失败也占用额度，超限返回 `429` 和
  `Retry-After`。该 API 不认证用户、不刷新运行时活跃时间，也不启动 Hermes 运行时
- `feedback.db` 以明文保存反馈正文、可选联系邮箱、提交 ID、`pending/sent/failed` 状态、Resend ID
  和时间戳，保留 30 天；不保存客户端 IP。数据库及其目录使用私有权限，日志仍不得包含反馈正文、
  联系邮箱或 Resend 响应正文

## 聊天分享

- 正式账号可以为已保存的聊天生成分享链接；接收者登录正式账号后，聊天会作为独立副本
  自动导入，不提供未登录公开预览
- 分享只复制页面可见的问答内容，不复制推理、工具过程、附件或原会话身份。有效期、限额、私有存储、删除、
  归档、账号清理和恢复规则统一见根目录 [`HPC_DEPLOYMENT.md`](../HPC_DEPLOYMENT.md) 的聊天分享章节

## 当前边界

- Hermes 每用户运行时由 systemd 管理；会话列表不是走 Hermes HTTP，而是直接读 `state.db`
- `interface` 只能按已认证用户的唯一 `mapping_username` 解析目标；mapping 中共享 Linux 用户、home、
  `HERMES_HOME/state.db`、systemd service、API port 或 proxy token 的条目会 fail closed
- `interface` 服务身份能够按 mapping 读取目标用户的 home、`work` 和 `.hermes/state.db`，普通用户之间不能
  互读；归档状态和正文查询也按当前 `mapping_username` 隔离
- 真实模型 API key 仅允许独立 proxy 身份读取；`potato-interface` 和普通 Hermes 用户都不应有权限
- proxy 专用 `usage.db` 只保存计量和配额，不保存认证表、聊天正文或 Interface session
- signup worker 会调用系统级用户开通逻辑；如果进程权限不足，注册任务会失败
- `users_mapping.yaml` 里仍保留一些历史 `openwebui_*` 字段；`interface` 运行时不会使用它们

## 生产部署要求

- Interface 生产 venv 只支持 CPython 3.12/Linux x86_64，并必须按
  `requirements-py312-linux-x86_64.lock` 使用 `--require-hashes --no-index` 从通过
  `wheelhouse-py312-linux-x86_64.json` 精确校验的 wheelhouse 安装；不得直接安装 `requirements.txt`
- 正式生产必须使用 HTTPS 反向代理、loopback listener 和 Secure Cookie；owner 明确批准的无域名隔离测试
  环境可使用根目录 README 记录的显式 HTTP site drop-in，不得改成 development 绕过生产 secret 检查
- HTTP profile 必须从实际 LAN origin 验证登录后刷新、Cookie 的 `Secure=false`/`HttpOnly=true`/
  `SameSite=Lax`/`Path=/` 和退出清除；不得记录 Cookie 值，完整步骤见根目录 README
- 宿主 `/proc` 必须持久化 `hidepid=2`；unit 级 `ProtectProc` 不能替代宿主隔离，必要的监控例外只能使用
  不包含普通用户或 Potato 服务身份的专用 GID
- session secret 和 Resend key 使用 root-only systemd credentials 或私有 `*_FILE`，不能放进 unit
  `Environment=`、argv、源码或日志
- `model_proxy.yaml` 必须为 `root:potato-model-proxy 0640`，专用 proxy 目录为
  `potato-model-proxy:potato-model-proxy 0700`，`usage.db` 为 `0600`
- 首次升级会轮换 session secret并注销现有浏览器会话；现有 Resend key 保留原值，只迁移 secret source
- Resend key 是本次升级中唯一明确保留的旧 key；曾写入普通用户目录的 primary、fallback 和所有 model
  option 上游 key 都必须创建新值，并在代理验收后撤销旧值
- 最终验收必须逐用户确认 `model.api_key` 精确等于 mapping 中的随机 proxy token，配置其它位置没有
  `api_key`，`.env` 没有 `OPENAI_API_KEY`；不能只看 cleanup dry-run 的布尔摘要
- 新版首次启动会清理归档时间超过 30 天的正文；生产升级必须先由受保护 cutover 生成并校验
  `archive.db` 一致性快照，且存在 `sensitive-state.complete`
- 生产 unit 固定使用 99999 天在线会话归档阈值和 30 天归档正文保留；cutover 会清除旧
  drop-in 中的历史覆盖值
- 一次性迁移、严格停服顺序、随机 proxy token 下发、usage/quota 迁移和普通用户权限复测见根目录
  `README.md` 的“升级已有部署”章节

### Gene Catalog 数据发布

- 新版构建器生成 schema 2。整合版 JSONL 使用 `grade_sources` 的顺序，将
  `prediction.reliability_grade` 和 `prediction.grade_reason` 按模型名配对写入
  `gene_reliability_grades`。同级的两条理由均保留，人工校对范围存入
  `gene_descriptions.manual_review`。原版单评级文件仍可导入，未知来源存为 NULL。
- 详情接口的 `description.reliabilityGrades` 提供各项 `source` 和 `grade`。证据接口另含
  每项的 `gradeReason` 以及顶层 `manualReview`。兼容字段 `reliabilityGrade` 返回去重后的等级
  （如 `F4 / F3`），顶层 `gradeReason` 在双评级时按来源分行。页面仅在等级不同时展示两个标签。
- 先更新并重启支持 schema 1 和 2 的 Interface，再切换数据库。回滚时先将 `current` 指回旧版，
  确认旧库可读后再按需回退 Interface。
- builder 的个人开发默认路径不是生产配置；生产构建必须显式传入全部来源文件、catalog version、prediction
  release 和新的 staging output
- 发布前必须关闭 builder connection，执行 SQLite `integrity_check`、schema/metadata 校验，并确认不存在
  `-wal`、`-shm` 或 `-journal` sidecar
- 每版数据库安装到 `/srv/gene_catalog/releases/<release-id>/gene_catalog.sqlite`，owner/mode 为
  `root:potato-interface 0640`，版本目录为 `root:potato-interface 0750`；通过原子替换 `current` symlink 发布，
  不得原地修改活动数据库
- Interface 必须可读该文件，普通 mapped Linux 用户必须不可读；发布后验收 `/genes`、
  `/api/v1/gene-catalog` 和 `/api/v1/genes/search`，完整构建、发布及回滚保留命令见根 README

### Genome Browser 特征索引与序列 API

新增组装先在独立数据库副本中运行导入器，发布前完成特征索引同步和检查。例如输入已经包含四套单倍型时：

```bash
python -m interface.import_genome_browser_assembly \
  --db-root /path/to/staging/Genome_browser_DB \
  --sample HS4 --category phased_tetraploid \
  --display-name 'HS4 (HuaShu4, 4 haplotypes)' \
  --fasta /path/to/HS4.genome.hap1234.v1.fa.gz \
  --gff3 /path/to/HS4.genome.hap1234.v1.gene.gff.gz \
  --species 'Solanum tuberosum cv. HuaShu4' \
  --doi 10.1186/s13059-026-03980-9 --normalize-gene-bounds
python -m interface.build_genome_feature_index \
  --db-root /path/to/staging/Genome_browser_DB \
  --output /path/to/staging/Genome_browser_DB/feature_index.sqlite \
  --sync --assembly phased_tetraploid/HS4
python -m interface.build_genome_feature_index \
  --db-root /path/to/staging/Genome_browser_DB \
  --output /path/to/staging/Genome_browser_DB/feature_index.sqlite --check
```

`--category` 默认 `monoploid`；分相输入必须已合并为一个 FASTA/GFF，保留唯一序列名。
`--normalize-gene-bounds` 是显式选项，仅扩展 gene 范围以覆盖所属转录本，逐条记录在
`annotation/gene_bounds_changes.tsv`，处理计数写入 `sample.json`。原始输入和 CDS phase 不改写；
缺失 phase 的数据仍需独立验证 CDS 拼接、起止密码子及蛋白翻译。可用 `--bgzip/--tabix/--samtools`
指定现有工具的绝对路径。

导入器通过数据库根目录 `.assembly-import.lock` 排斥并发导入。生产发布工具也须持有该锁，
检查准备期间原数据库未变更，并准备元数据及 SQLite 的一致备份。先安装新组装和已校验的候选索引，
再更新 TSV/README，最后原子替换 JSON 清单；保留文件属主和权限，失败时恢复整组备份。
导入器自身不更新集中索引，因此不应直接用它向在线清单发布尚未建立特征索引的组装。

- `interface.build_genome_feature_index --full` 从 `assemblies.json` 构建一个集中式 SQLite；
  `--sync --assembly CATEGORY/SAMPLE` 每次事务性替换一个 assembly，`--check` 用于发布前校验。
- 有来源明确、可溯源的代表转录本表时，可将表放在数据库根目录内，并在对应 assembly 中用相对路径
  `representativeMap` 声明；构建器会校验文件哈希。命令行的 `--representative-map` 仅用于一次性构建
  覆盖。不能把 GO/KEGG ID 归一化表当作代表转录本依据；没有可信映射或明确 GFF 选择标记时，按最长
  CDS、最长 exon、transcript ID 的确定性顺序选择。
- 构建器先写同目录临时数据库，并在 schema、行为版本、外键和 SQLite 检查通过后原子替换输出；已有输出的
  owner、group 和 mode 会被保留。生产发布也可先在 staging 路径构建，再用明确 owner/group/mode 安装。
- `GET /api/genome-browser/features/resolve` 按 assembly + gene/transcript ID 返回基因、代表转录本及有序 exon/CDS 坐标。
- 当前站点公网边缘只暴露原有 assembly 列表和 JBrowse 数据文件，不会转发新增语义 API；服务器内技能应使用
  Interface 内部 origin。若后续在边缘放行清晰 API 路径，外部调用方可直接使用同一后端契约。
- `phased_tetraploid/*` assembly 内跨 `seqid` 重复的原始 gene/transcript ID 会索引为 `raw_id@seqid`，原始 ID 保留为 alias；
  用未限定的原始 ID 查询时返回 `409` 及全部候选，调用方必须使用响应中的精确候选重试，不能任意选择或合并位点。
- `POST /api/genome-browser/sequences` 按 1-based inclusive 坐标批量提取正链或反向互补序列；每段及每个请求的
  总请求长度上限均为 1,000,000 bp，最多 256 段。只有显式 `clip=true` 时才裁剪越界区间。
- Genome Browser 数据下载路由只允许 manifest 明确列出的 JBrowse 文件；集中索引不会作为静态文件公开。

2026-10-09 已接入 Atlantic（ATL_v3，2023-02-17 更新）和 Castle Russet（CR_v2.0），
发布时共 156 个材料、17 个四倍体材料，保留完整参考序列及未定位 scaffold。
Atlantic 注释补充了 mRNA Parent，并由通用导入器生成 gene 行；原始下载文件、ID、坐标和
CDS phase 保持不变，逐转录本审计表保存在其 annotation 目录。
本批次来源、验收报告及截图保存在
`/mnt/data/public_data/.genome-browser-imports/20261009-atlantic-castle-russet/`，
发布前清单和索引备份保存在数据库 `.deployment-backups/20261009-atlantic-castle-russet/`。
一次性批次脚本已清理；后续导入使用上文的通用导入器及特征索引工具。

## 新增的 TUI Gateway Bridge 骨架

- `GET /api/tui/ws`
  - 受登录态保护的 WebSocket
  - 每个登录用户首次连接时，`interface` 会以该用户自己的 Linux 身份拉起一个 `python -m tui_gateway.entry` 子进程
  - 浏览器通过 WebSocket 发送 `{id, method, params}`，`interface` 负责转成 `tui_gateway` JSON-RPC，并把事件流转回浏览器
- 这一层就是 Lite 前端当前的主聊天链路

### Lite 前端当前状态

模型配置统一来源、版本快照、SQLite 字段含义和迁移命令见
[MODEL_CATALOG.md](MODEL_CATALOG.md)。迁移后模型、显示名称和运行参数只在受保护的
`model_proxy.yaml` 中定义，旧模型更新脚本停止写入并提示使用统一管理命令。

- Lite 前端默认已切换到 `tui_gateway` 聊天主链路
- Lite 前端不再保留浏览器侧 `api_server` 回退开关，聊天固定走 `tui_gateway`
- 启用 `hermes.model_catalog: true` 后，默认选项由目录中的 `default_option_id` 明确指定。
  首次迁移优先选择 Fast，没有 Fast 时回退 primary；运行时不再从上游模型名推断 Fast。
  新用户的模型启动配置来自目录，旧的全局和用户 `config_overrides` 不能覆盖目录中的
  模型、API 模式、主模型推理强度及上下文窗口。显式辅助模型配置也必须使用目录中的稳定选项 ID。
- Lite 聊天按逻辑对话独立保存模型。新建空白聊天、导入聊天和尚未保存独立选择的历史聊天使用
  目录默认选项（初始迁移为 Fast，缺少 Fast 时为 primary）；从消息创建的分支继承源对话当前模型，之后独立保存。
  刷新、重新登录、网关重启和上下文压缩不会丢失选择。同一对话响应、等待审批或子任务完成前
  禁止切换模型，其他对话可以继续选择模型和发送消息，共享网关连接不会因此重启。
- `GET /api/models` 的 `default_id` 用于新聊天；会话快照和 live polling 返回 `model_id`、
  `model_revision`。`PUT /api/sessions/{id}/model` 接收 `{"id":"模型白名单 ID"}`；草稿首次
  `POST /api/sessions/draft/turns` 可指定 `model_id`，已有对话按服务端保存的选择发送。
  用户级 `/api/models/active` 及其特权操作已删除。实际响应只接收后端
  解析的代理路由、API 模式、推理强度和上下文窗口；浏览器不能传入网关模型配置、端点或密钥。
- `session_model_state.model_id` 保存 `deep`、`fast` 等稳定选项 ID，`model_revision` 只表示选择版本。
  每轮的实际上游模型和配置版本另存于 `session_model_runs`，Lite 的 `sessions.model` 显示实际模型名。
  管理员更换上游模型不会重命名选项 ID 或改写历史运行记录；每轮接纳时冻结配置，其他对话或后续
  配置更新不会改变该轮的模型。模型标签来自目录的 `display_name`，前端不再硬编码名称映射。

日常模型修改使用统一管理命令，默认只输出公开预览：

```bash
sudo /opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py
sudo /opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py \
  --option deep --model NEW_MODEL --apply
```

将 `NEW_MODEL` 替换为上游支持的模型名。命令不探测上游服务，新回合读取新配置，已接纳回合继续使用
原快照。新主机直接用 `configure_model_catalog.py --initialize-from PRIVATE_FILE` 预览，确认后加
`--apply` 初始化 schema v2；旧格式站点必须先用过渡版本完成升级，再部署当前代码。
`configure_model_proxy.py`、`update_fast_model.py`、旧格式解析和选项 ID 迁移代码已删除。
旧代理路由别名的解析、授权与配置匹配代码也已删除，部署前通过 `--check-user-configs` 检查用户配置。
升级前提与保密边界见
[模型配置说明](MODEL_CATALOG.md#removed-compatibility-code-and-remaining-dependencies)。

### 已验证的最小 bridge 探针

- 默认探针：`python3 interface/test_tui_bridge.py <mapping_username>`
- 自定义 prompt 必须通过 `--prompt-stdin` 或 caller-only 的 `--prompt-file` 提供；三个 bridge 诊断脚本都拒绝
  明文 `--prompt`，避免内容进入进程 argv
- `tui_bridge_trace.py` 默认只记录事件结构和长度；只有显式使用 `--include-content` 才会把完整 prompt、回复、
  stderr 和 RPC payload 写入 trace，且 `--log-file` 的直接父目录必须由调用者所有并为 `0700`
- 当前已确认：
  - bridge 能以目标 Linux 用户身份启动
  - `session.create` 能返回 live `tui_gateway` session id
  - `prompt.submit` 能进入 streaming 状态
  - 能收到 `message.delta`、`reasoning.delta`、`message.complete`

部署方式、systemd 启动、模型配置和根目录用户管理脚本的具体用法，请看仓库根目录 `README.md`。

### 聊天历史置顶

历史操作区的图钉按钮按账号保存置顶状态。排序为：最新置顶优先，其次排队、
启动、响应和等待审批的会话，然后是新对话草稿和普通历史。置顶组内不受消息、
标题或运行状态更新影响；取消置顶恢复按运行状态和原活动时间排序。后台子代理
工作本身不增加优先级。进入聊天页面仍默认打开排序后的第一条持久会话。

`PUT /api/sessions/{session_id}/pin` 接受严格布尔值 `{"pinned": true|false}`。
会话快照包含 `pinned`、`pin_order` 和 `pin_revision`；重复设置相同状态不改变
顺序。状态保存在 Interface 数据库的 `session_pin_state` 表中，启动时自动建表，
无需回填或修改 Hermes 数据库。删除、归档或清理账号会删除对应状态，原归档
策略保持不变。旧版本可忽略新增表回滚。其他设备重新加载历史时获得最新状态。

置顶回归：`python -m pytest interface/test_session_pinning.py`；浏览器回归：
`POTATO_WORKSPACE_BROWSER_TESTS=1 python -m pytest interface/test_lite_session_pinning_browser.py`。
浏览器测试使用 Mock API，可用 `POTATO_WORKSPACE_SCREENSHOTS` 保存评审截图。
