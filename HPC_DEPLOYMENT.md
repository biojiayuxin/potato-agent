# Potato Agent HPC 部署指南

Potato Agent 是 Hermes Agent 的多用户网页入口。当前部署模型面向共享服务器：网页服务不以
root 运行，每个网页账号绑定到一个独立 Linux 用户，每个 Linux 用户拥有自己的 Hermes
runtime、home、工作目录和 systemd service。

本指南适用于新主机及已有部署。各站点分别管理模型目录、用户数据与 release，部署前从目标机确认当前配置和版本。数据库、映射和凭据存放在受保护的运行目录。

## 架构

- 网页入口：`interface/` 中的 FastAPI 应用，前端路径是 `/lite`。
- interface 服务用户：`potato-interface`，非 root Linux 用户。
- 提权入口：`/usr/local/libexec/potato-agent-privileged-helper`，只通过 sudoers 放行固定命令。
- 用户运行时：每个网页用户对应一个 Linux 用户和一个 `hermes-<username>.service`。
- 代码目录：`/srv/potato_agent`。
- interface 状态目录：`/var/lib/potato-agent`。
- 模型配置唯一来源：受保护的 `/var/lib/potato-agent/config/model_proxy.yaml`（schema v2）。
  Interface 通过固定 helper 获取公开快照，浏览器和用户 runtime 不读取真实上游地址或密钥；
  选项、SQLite 字段及兼容规则见 [MODEL_CATALOG.md](interface/MODEL_CATALOG.md)。
- 空间转录组查看器数据目录：`/srv/spatial_data`，运行时默认读取
  `/srv/spatial_data/current`。
- WGCNA 共表达网络查看器入口：`/wgcna`；运行数据快照放在 `/srv/wgcna_data/current`，
  在线查询使用 PostgreSQL 数据库 `potato_wgcna`。
- Bulk RNA-Seq 表达查看器入口：`/bulk-rnaseq`；运行数据库放在
  `/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite`，从公开整理结果目录构建只读 SQLite。
- Gene Catalog 入口：`/genes`；运行数据库放在
  `/srv/gene_catalog/current/gene_catalog.sqlite`，Interface 以 SQLite immutable read-only mode 查询。
- Pan-genome Orthogroups 公开 API：`/api/pan-genome/`；运行数据库放在
  `/srv/pan_genome/current/pan_genome.sqlite`，完整构建和发布见
  [`interface/PAN_GENOME.md`](interface/PAN_GENOME.md)。
- Public Dashboard 入口：`/dashboard`；通过 Interface 公开汇总 model proxy 已记录用量，并读取静态更新记录，
  部署和维护见 [16.2 节](#162-公开-dashboard)。
- 新 Hermes 源码和构建入口：仓库内的 `hermes-lite/`。
- Lite 运行时入口为 `/opt/potato-hermes-lite/current`。版本、wheel hash 和回滚目标通过目标机的 release manifest 与 symlink 核对。
- interface Python 环境：`/opt/interface-env`。

`POTATO_AGENT_STATE_DIR` 只是在未设置专用变量时，为 mapping、Interface auth/archive/chat share DB、model proxy
配置和 usage DB 推导默认路径的前缀；它不会迁移 credentials、外部数据集、每用户 `HERMES_HOME`、源码或 release。
生产 unit 已显式固定各专用路径，通常不应设置这个总前缀。确需更换状态位置时，应分别设置
`POTATO_AGENT_MAPPING_PATH`、`INTERFACE_AUTH_DB`、`INTERFACE_ARCHIVE_DB`、`INTERFACE_CHAT_SHARE_DB`、
`POTATO_MODEL_PROXY_CONFIG_PATH` 和 `POTATO_MODEL_PROXY_USAGE_DB`，并同步审查 owner/mode、备份迁移及 systemd
sandbox 路径。

interface 进程不应该以 root 运行。需要 root 的动作由 privileged helper 完成，包括创建用户、
安装或启停每用户 Hermes service、读取每用户 Hermes session 数据库、按目标 Linux 用户权限
处理文件浏览和下载上传。

## Hermes Lite 运行时

[`hermes-lite/`](hermes-lite/) 是 Potato Hermes 唯一的新产品源码、构建输入和运行入口。完整的
[`hermes-agent/`](hermes-agent/) 以及 [`packaging/hermes/`](packaging/hermes/) 只保留为 upstream 审计和
回滚资料；新 release 不得从它们导入模块、editable install 或生成 wheel。Interface 只启动 Lite wheel 中的
`python -m tui_gateway.entry`；每用户 unit 使用的 `hermes gateway run --replace` 只是 systemd 前台兼容
guard，不会启动上游消息平台 gateway。

Lite 源码中的主要边界如下：

| 路径 | 职责 |
| --- | --- |
| `potato_hermes_lite/` | 最小 CLI、运行时 guard、附件和 skills 边界 |
| `agent/`、`tools/`、`providers/` | 从 Hermes 保留的核心 agent loop、允许的工具和 provider 基础设施 |
| `tui_gateway/` | Potato Web 使用的 stdio RPC gateway |
| `runtime-profile.yaml` | provider、API mode、工具、plugin、MCP 和自动安装的 fail-closed 策略 |
| `manifests/` | 精确 source/wheel inventory、依赖、入口、浏览器资产、工具和 forbidden path 合约 |
| `scripts/` | 隔离验证、可复现构建、inactive 安装、状态指纹和生产切换 |
| `tests*` | Lite 单测、打包边界测试和真实 stdio gateway mock E2E |

保留的产品能力：

- Potato Web 的 create/resume/prompt/interrupt/approval/command RPC 和 message/tool/error 流式事件；
- `custom` model provider，以及 `codex_responses`、`chat_completions` 两种 API mode；
- terminal/process、文件、现有模型视觉链路、本地 browser、skills、代码执行、todo、内置 memory、
  session search 和 delegation；
- 图片附件、`read_image` 和 `browser_vision` 按对话模型的视觉能力提供图片。

物理删除或由 profile 禁用的能力：

- 完整 Hermes CLI/TUI、dashboard、ACP、cron、kanban、MoA、MCP 和消息平台 gateway；
- web/search、外部 provider adapter、媒体生成、voice、computer use 和运行时自动依赖安装；
- user/project/entry-point plugin，以及 Lite 不支持的 Codex App Server 运行面。

profile 最多允许 27 个模型工具。27 是逻辑上限，不是每次请求的固定数量：availability check 可以隐藏
当前不可用的 `browser_cdp`、`browser_dialog` 等工具，但请求不能增加清单外工具。在线
runtime 在 `HERMES_RUNTIME_PROFILE_PATH` 缺失或 provider/API mode 不在 allowlist 时 fail closed，不回退到
完整 Hermes。source/wheel inventory 漂移和 forbidden path/import 则由 verifier/build 门禁阻止候选 release
生成；它们不是在线进程的持续完整性监控。

用户数据不属于任何源码或 release。`HERMES_HOME`、用户工作目录、mapping、Interface 数据库和托管 skills
始终保留在外部路径；构建和切换 release 不得复制、清空或重建这些数据。

实际部署版本应在目标主机读取，不能从仓库版本号或其他服务器的部署记录推断：

```bash
readlink -f /opt/potato-hermes-lite/current
/opt/potato-hermes-lite/current/venv/bin/python3 -B - <<'PY'
import json
from pathlib import Path
manifest = json.loads(Path('/opt/potato-hermes-lite/current/manifest.json').read_text())
print('version:', manifest['project']['version'])
print('wheel SHA256:', manifest['wheel']['sha256'])
PY
```

每次切换都记录当时的 `current` 目标，在新版本验收和观察期结束前保留该 immutable release 作回滚目标。
全部 mapped 用户 unit 和 Interface gateway Python 应使用 Lite；用户数量必须从受保护的
mapping 动态读取。构建、切换、验收和回滚流程见
本文第 6.3 至 6.7 小节及 [`hermes-lite/README.md`](hermes-lite/README.md)。

Lite 与 Interface 在 CPython 3.12、Linux x86_64 上分别使用带 hash 的依赖锁和 wheelhouse manifest。版本以相应 release 的 lock 为准。离线安装使用 `--require-hashes --no-index`，Lite 项目 wheel 另以 `--no-deps` 安装，安装后执行 `pip check`。[Lite 依赖锁](hermes-lite/manifests/requirements-py312-linux-x86_64.lock) · [Interface 依赖锁](interface/requirements-py312-linux-x86_64.lock)

## 安全边界

部署后按以下边界验收。

1. `/srv/potato_agent` 只允许 `root` 和 `potato-interface` 组读取，普通 Hermes 用户不能读源码。
2. `/var/lib/potato-agent/data` 由 `potato-interface` 独占，普通 Hermes 用户不能读
   Interface 用户数据库、归档数据库、聊天分享快照数据库或包含明文反馈正文和联系邮箱的 Feedback 数据库。
3. `/srv/spatial_data` 由 `root:potato-interface` 只读维护，空间转录组页面可公开访问，但底层
   SQLite 和轮廓数据不暴露给普通 Linux 用户直接读取。
4. `/srv/wgcna_data` 由 `root:potato-interface` 只读维护，WGCNA 页面可公开访问，但底层导出
   TSV 和 PostgreSQL 写入权限不开放给普通 Linux 用户。
5. `/srv/bulk_rnaseq` 由 `root:potato-interface` 只读维护，Bulk RNA-Seq 页面可公开访问，但底层
   SQLite 不暴露给普通 Linux 用户直接读取。
6. `/srv/gene_catalog` 由 `root:potato-interface` 只读维护，Gene Catalog 页面可公开访问，但底层
   SQLite 不暴露给普通 Linux 用户直接读取，也不允许 Interface 原地修改。
7. `/srv/pan_genome` 由 `root:potato-interface` 只读维护，Pan-genome 数据通过公开 API 查询，底层
   SQLite 不暴露给普通 Linux 用户直接读取，也不允许 Interface 原地修改。
8. 每用户 Hermes service 以各自 Linux 用户运行，并在 systemd unit 中隐藏
   `/srv/potato_agent`、`/var/lib/potato-agent`、`/etc/potato-agent` 和
   `/opt/interface-env`。
9. Interface session secret 和 Resend key 只通过 systemd credential 提供，不写入 unit
   `Environment=`、源码或进程 argv。
10. 本地模型代理以独立 `potato-model-proxy` 身份运行；真实上游 key 文件为
   `root:potato-model-proxy 0640`，`potato-interface` 和普通 Hermes 用户都不能读取。
11. Interface 默认只监听 `127.0.0.1:3000`，公网入口由 HTTPS 反向代理提供，Cookie 使用 `Secure`、
   `HttpOnly` 和 `SameSite=Lax`。只有经 owner 明确批准的无域名隔离测试环境，才可使用本文记录的显式
   HTTP profile；该例外仍保留 `HttpOnly` 和 `SameSite=Lax`，但网络传输不再加密。
12. 宿主 `/proc` 使用 `hidepid=2`，普通登录用户看不到其它 UID 的进程目录、argv 或 environ；即使每用户 unit
    另设 `ProtectProc=invisible`/`ProcSubset=pid`，也只是纵深防御，不能替代宿主级挂载选项。
13. Daily Updates 由 `potato-daily-updates` oneshot 独占写入 `/srv/daily_updates`；Interface 仅通过专用
   数据组读取，模型调用使用独立 systemd credential，不借用普通 Web 用户 token。完整部署、历史三库迁移、
   验收和回滚步骤见 [`interface/DAILY_UPDATES.md`](interface/DAILY_UPDATES.md)。
14. 网页文件、终端、Python、子任务和网关按映射加载 `potato-web-task`。全量启用时 SSH 仍沿用宿主机已有策略。独立浏览器通过本账号的 Unix socket 按需启动。[安装与截图验收](#web-browser-isolation)

推荐权限：

```bash
chown -R root:potato-interface /srv/potato_agent
chmod 0750 /srv/potato_agent

chown root:potato-interface /var/lib/potato-agent
chown root:potato-interface /var/lib/potato-agent/config
chown potato-interface:potato-interface /var/lib/potato-agent/data
chmod 0750 /var/lib/potato-agent /var/lib/potato-agent/config
chmod 0700 /var/lib/potato-agent/data

chown root:potato-interface /var/lib/potato-agent/config/users_mapping.yaml
chmod 0640 /var/lib/potato-agent/config/users_mapping.yaml
chown potato-interface:potato-interface /var/lib/potato-agent/data/*.db 2>/dev/null || true
chmod 0600 /var/lib/potato-agent/data/*.db 2>/dev/null || true

chown root:potato-model-proxy /var/lib/potato-agent/config/model_proxy.yaml
chmod 0640 /var/lib/potato-agent/config/model_proxy.yaml
chown potato-model-proxy:potato-model-proxy /var/lib/potato-agent/model-proxy
chmod 0700 /var/lib/potato-agent/model-proxy
chown potato-model-proxy:potato-model-proxy /var/lib/potato-agent/model-proxy/*.db 2>/dev/null || true
chmod 0600 /var/lib/potato-agent/model-proxy/*.db 2>/dev/null || true

chown root:root /etc/potato-agent/credentials
chmod 0700 /etc/potato-agent/credentials
chown root:root /etc/potato-agent/credentials/interface-session-secret \
  /etc/potato-agent/credentials/resend-api-key
chmod 0600 /etc/potato-agent/credentials/interface-session-secret \
  /etc/potato-agent/credentials/resend-api-key

chown -R root:potato-interface /srv/spatial_data 2>/dev/null || true
find /srv/spatial_data -type d -exec chmod 0750 {} + 2>/dev/null || true
find /srv/spatial_data -type f -exec chmod 0640 {} + 2>/dev/null || true

chown -R root:potato-interface /srv/wgcna_data 2>/dev/null || true
find /srv/wgcna_data -type d -exec chmod 0750 {} + 2>/dev/null || true
find /srv/wgcna_data -type f -exec chmod 0640 {} + 2>/dev/null || true

chown -R root:potato-interface /srv/bulk_rnaseq 2>/dev/null || true
find /srv/bulk_rnaseq -type d -exec chmod 0750 {} + 2>/dev/null || true
find /srv/bulk_rnaseq -type f -exec chmod 0640 {} + 2>/dev/null || true

chown -R root:potato-interface /srv/gene_catalog 2>/dev/null || true
find /srv/gene_catalog -type d -exec chmod 0750 {} + 2>/dev/null || true
find /srv/gene_catalog -type f -exec chmod 0640 {} + 2>/dev/null || true

chown -R root:potato-interface /srv/pan_genome 2>/dev/null || true
find /srv/pan_genome -type d -exec chmod 0750 {} + 2>/dev/null || true
find /srv/pan_genome -type f -exec chmod 0640 {} + 2>/dev/null || true
```

Files 使用 `home_only` 或 `home_and_public_data`。启用网页隔离时，即使站点设置 `user_readable`，有效范围也会收窄为个人目录和配置的公共数据根。文件访问还需通过目标 Linux 账号权限和敏感文件检查。

### Files 预览、下载和上传 worker

文件预览、下载和上传必须同时满足源码隔离与目标用户权限检查。privileged helper 以 root 身份校验映射、
浏览器根目录和敏感路径，并在降权前读取可信的 `interface/file_stream_worker.py` 或
`interface/file_upload_worker.py` 源码；预览和下载还会生成完整的只读路径策略。随后以 `runuser` 切换至目标 Linux 用户，执行 Python 内联 worker。启用网页隔离时会先通过 `setpriv --no-new-privs --apparmor-profile potato-web-task` 加载策略。文件内容仍由目标 Linux 用户身份打开或
写入，worker 不需要、也不允许在降权后重新读取 `/srv/potato_agent`。

部署时必须保持以下约束：

- `/srv/potato_agent` 继续使用 `root:potato-interface`、`0750`，不要为了修复预览而改成 `0751`/`0755`，
  也不要把普通 Hermes 用户加入 `potato-interface` 组；
- `interface/file_stream_worker.py`、`interface/file_upload_worker.py` 和
  `interface/file_browser_policy.py` 必须作为同一次代码发布同步，文件由 root 拥有且不能由
  `potato-interface` 写入；
- 代码更新后必须重启 `potato-interface.service`。生产升级应使用后文的
  `cutover_lite_production.sh`，由脚本在同步 Interface 代码前停止服务，避免新旧策略代码混用；
- 不需要在 `/usr/local/libexec` 额外安装 worker，也不需要为目标用户添加任何 `/srv` ACL。

发布前至少运行对应权限回归：

```bash
python3 -m pytest -c /dev/null \
  interface/test_security_boundaries.py \
  interface/test_privileged_helper.py \
  interface/test_file_preview.py \
  interface/test_file_browser_policy.py

test "$(stat -c '%a %U %G' /srv/potato_agent)" = "750 root potato-interface"
sudo -u potato-interface test -r /srv/potato_agent/interface/file_stream_worker.py
```

## 前置条件

马铃薯/生信 skills 的系统软件、共享 micromamba 环境、调度器、容器和下载工具不应在初次部署时无差别
全部安装。先按目标 skill 或工作流确认实际需要，再遵循本节的共享依赖规则逐项安装和验收。

以下命令默认以 root 执行，目标机器需要 x86_64 Linux 和 systemd。Lite 与 Interface 的构建、wheelhouse
校验及生产 venv 统一要求 CPython 3.12；其它 Python 实现、Python minor 或 CPU 架构不能复用这里的 lock 和
wheelhouse manifest。

需要安装：

- CPython 3.12 和对应的 `venv`
- `git`
- `curl`
- `rsync`
- `sudo`
- `systemctl`
- `micromamba`，用于生信技能共享环境和按用户隔离安装工具环境
- `PostgreSQL` server/client，用于 WGCNA 共表达网络查看器
- 系统默认 Python 可直接导入 GO/KEGG 分析依赖
- Hermes Python 依赖需要的编译工具

Debian 或 Ubuntu 可先安装基础包：

```bash
apt-get update
apt-get install -y python3.12 python3.12-venv python3-pip git curl rsync sudo build-essential postgresql postgresql-client
```

`micromamba` 推荐系统级安装到 `/opt/micromamba/bin/micromamba`，但环境根目录使用每个
Linux 用户自己的 `$HOME/.micromamba`。这样网页用户运行 Hermes skill 时，可以在自己的 home
下创建和维护自己的环境。网页 AppArmor 基础策略覆盖 `/opt/potato-bio/` 和 Lite release；对位于其他 `/opt` 前缀的 micromamba 或工作流依赖，要按实际工具配置只读/执行权限，并从网页任务验收。

已部署服务器上的约定配置是：

```text
binary: /opt/micromamba/bin/micromamba
profile: /etc/profile.d/micromamba.sh
MAMBA_ROOT_PREFIX: $HOME/.micromamba
```

### 生物信息系统软件和共享环境

所需软件由要上线的 skill、工作流和数据资产决定。部署前先检查目标账号在实际任务入口的
干净 `PATH` 和 `/opt/potato-bio/current`，只有两处都不能提供所需能力时才安装。安装分析依赖不得顺带修改
仓库 `skills/` 或覆盖用户 `~/.hermes/skills`；环境部署与 skill 发布是两个独立变更面。

#### 安装边界和目录

依赖按以下规则选择安装面：

- 需要宿主集成、供多数用户直接调用且版本冲突风险低的工具，可通过系统包或 root 管理的
  `/usr/local/bin` wrapper/symlink 提供。第三方 APT 仓库必须记录来源、发行版、签名指纹和实际包版本。
- 带 Python、R、Java 或复杂二进制依赖的分析工作流，安装到版本化共享环境。不要写入
  `/opt/interface-env`、Potato Hermes Lite release、系统默认 Python 或 Git checkout。
- 依赖闭包明显冲突时拆分共享环境；不要为了强行合并而降级到失去维护的软件版本。
- 难以稳定打包的闭包可以使用固定 digest/hash 的只读容器。共享服务器优先使用 non-setuid/user namespace
  模式，并以真实普通用户验证镜像检查、挂载和命令执行。
- 普通用户对共享安装只读，不获得 `/opt` 写权限，也不通过 `sudo` 运行分析工具。任务输出、缓存和自定义
  数据库必须写入用户自己的 home、workdir 或获准的数据目录。

共享环境统一使用以下布局：

```text
/opt/potato-bio/mamba-root
/opt/potato-bio/releases/<environment>/<release-id>
/opt/potato-bio/current/<environment> -> ../releases/<environment>/<release-id>
/opt/potato-bio/manifests
```

`releases` 中的版本安装后不可原地升级；升级时创建新 release，验收后原子切换 `current` symlink。
`/opt/potato-bio/mamba-root` 只供 root 构建共享环境，不能设置为普通用户的默认
`MAMBA_ROOT_PREFIX`。目录、release、symlink 和清单均由 `root:root` 管理，普通用户不能修改。

共享分析任务的默认并发预算为 12。提交到调度器时取调度器分配值与 12 的较小者，并把该值显式传给工具；
还要审计工作流内部的线程参数、并行子进程和 parallel sort，不能只限制最外层命令：

```bash
TASK_THREADS="${SLURM_CPUS_PER_TASK:-12}"
if (( TASK_THREADS > 12 )); then
  TASK_THREADS=12
fi
```

#### 构建和发布共享环境

每次安装先固定 channel 顺序和直接依赖版本，并在最终 prefix 上完成当日 dry-run。以下是通用模板；
`PINNED_SPECS` 由目标工作流的实际依赖填写，不把清单固化在 README：

```bash
set -euo pipefail

: "${BIO_ENV_NAME:?set BIO_ENV_NAME to the reviewed environment name}"
BIO_RELEASE_ID="$(date -u +%Y%m%dT%H%M%SZ)"
BIO_PREFIX="/opt/potato-bio/releases/${BIO_ENV_NAME}/${BIO_RELEASE_ID}"
BIO_MANIFEST_BASE="/opt/potato-bio/manifests/${BIO_ENV_NAME}-${BIO_RELEASE_ID}"
MAMBA=/opt/micromamba/bin/micromamba
PINNED_SPECS=(
  # 每行填写一个经过审查的 "package=version"，不要使用无约束的包名。
)

test "$(id -u)" -eq 0
[[ "$BIO_ENV_NAME" =~ ^[a-z0-9][a-z0-9._-]*$ ]]
(( ${#PINNED_SPECS[@]} > 0 ))
[[ ! -e "$BIO_PREFIX" && ! -L "$BIO_PREFIX" ]]
install -d -o root -g root -m 0755 \
  "$(dirname "$BIO_PREFIX")" /opt/potato-bio/current /opt/potato-bio/manifests

MAMBA_ROOT_PREFIX=/opt/potato-bio/mamba-root \
  "$MAMBA" create --dry-run -p "$BIO_PREFIX" -c conda-forge -c bioconda \
  "${PINNED_SPECS[@]}" | tee "${BIO_MANIFEST_BASE}.dry-run.log"

MAMBA_ROOT_PREFIX=/opt/potato-bio/mamba-root \
  "$MAMBA" create -y -p "$BIO_PREFIX" -c conda-forge -c bioconda \
  "${PINNED_SPECS[@]}" | tee "${BIO_MANIFEST_BASE}.install.log"

MAMBA_ROOT_PREFIX=/opt/potato-bio/mamba-root \
  "$MAMBA" list -p "$BIO_PREFIX" --explicit \
  >"${BIO_MANIFEST_BASE}.explicit.txt"

chown -R root:root "$BIO_PREFIX" "${BIO_MANIFEST_BASE}."*
chmod -R go-w "$BIO_PREFIX"
chmod a+r "${BIO_MANIFEST_BASE}."*
```

外部源码、二进制、JAR、模型或容器还必须保存来源版本、commit/digest 和 SHA-256。清单不得包含 API key、
密码、token 或用户数据。先用 release 绝对路径完成 CLI/import、最小功能测试、权限检查和普通用户测试，
全部通过后才发布稳定入口：

```bash
BIO_PREVIOUS_TARGET="$(readlink -f "/opt/potato-bio/current/$BIO_ENV_NAME" 2>/dev/null || true)"
ln -sfn "$BIO_PREFIX" "/opt/potato-bio/current/.${BIO_ENV_NAME}.new"
mv -Tf "/opt/potato-bio/current/.${BIO_ENV_NAME}.new" \
  "/opt/potato-bio/current/$BIO_ENV_NAME"
```

必须在安装记录中保留 `BIO_PREVIOUS_TARGET`；失败的 release 不得发布，也不要覆盖已工作的 `current`。

#### 安装 `potato-bio-run`

专业分析环境统一用 `potato-bio-run ENV COMMAND [ARG ...]` 调用，无需 `conda activate`。环境是否可用由
root 在 `/opt/potato-bio/current` 发布的 symlink 决定，启动器本身不维护环境名称清单。下面的安装使用
临时文件做语法检查，再原子替换系统入口：

```bash
POTATO_BIO_RUN_TMP="$(mktemp)"
trap 'rm -f -- "$POTATO_BIO_RUN_TMP"' EXIT

cat >"$POTATO_BIO_RUN_TMP" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "Usage: potato-bio-run ENV COMMAND [ARG ...]" >&2
  exit 2
fi

env_name="$1"
shift
if [[ ! "$env_name" =~ ^[a-z0-9][a-z0-9._-]*$ ]]; then
  echo "Invalid Potato bioinformatics environment: $env_name" >&2
  exit 2
fi

current_root=/opt/potato-bio/current
release_root=/opt/potato-bio/releases
prefix="$current_root/$env_name"
if [[ ! -L "$prefix" ]]; then
  echo "Environment is not published: $prefix" >&2
  exit 127
fi

if ! resolved_prefix="$(readlink -f -- "$prefix")"; then
  echo "Environment target cannot be resolved: $prefix" >&2
  exit 126
fi
case "$resolved_prefix" in
  "$release_root"/*) ;;
  *)
    echo "Environment target is outside $release_root: $resolved_prefix" >&2
    exit 126
    ;;
esac
if [[ ! -d "$resolved_prefix/bin" ]]; then
  echo "Environment has no bin directory: $resolved_prefix" >&2
  exit 127
fi

export PATH="$resolved_prefix/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-${TMPDIR:-/tmp}/potato-xdg-cache-${UID}}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-${TMPDIR:-/tmp}/potato-matplotlib-${UID}}"
install -d -m 0700 "$XDG_CACHE_HOME" "$MPLCONFIGDIR"

exec "$@"
EOF

bash -n "$POTATO_BIO_RUN_TMP"
install -o root -g root -m 0755 \
  "$POTATO_BIO_RUN_TMP" /usr/local/bin/potato-bio-run.new
mv -Tf /usr/local/bin/potato-bio-run.new /usr/local/bin/potato-bio-run
rm -f -- "$POTATO_BIO_RUN_TMP"
trap - EXIT
```

只把无版本冲突、适合所有用户的稳定 CLI 暴露到 `/usr/local/bin`；不要暴露共享环境中的 `python`、`pip`、
`R` 或 `Rscript`。同一命令在不同工作流中需要不同版本时，必须通过 `potato-bio-run` 选择环境。
系统工具、调度器客户端和容器运行时可直接从干净 `PATH` 调用，不需要经过该启动器。

#### 验收、审计和回退

选择一个真实 mapped 普通用户做最终验收，不能用 root 或 `potato-interface` 替代。版本命令不能代替功能测试；
至少执行一个小型、确定性的输入输出流程，并在需要调度器的场景提交一次受限资源任务：

稳定入口发布后必须再通过 `potato-bio-run` 做最终验收；若失败，立即把 `current` 指回旧 target。

```bash
: "${AUDIT_USER:?set AUDIT_USER to a mapped Linux user}"
: "${BIO_ENV_NAME:?set BIO_ENV_NAME to the environment under test}"
: "${BIO_PREFIX:?set BIO_PREFIX to the immutable release under test}"
: "${AUDIT_COMMAND:?set AUDIT_COMMAND to one command in that environment}"
AUDIT_HOME="$(getent passwd "$AUDIT_USER" | cut -d: -f6)"

sudo -u "$AUDIT_USER" env -i \
  HOME="$AUDIT_HOME" \
  PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  BIO_ENV_NAME="$BIO_ENV_NAME" AUDIT_COMMAND="$AUDIT_COMMAND" \
  bash --noprofile --norc -c '
    cd "$HOME"
    potato-bio-run "$BIO_ENV_NAME" "$AUDIT_COMMAND" --version
  '

if sudo -u "$AUDIT_USER" find "$BIO_PREFIX" -xdev -writable -print -quit | grep -q .; then
  echo "shared release is writable by $AUDIT_USER" >&2
  exit 1
fi
```

每次变更向 `/opt/potato-bio/manifests/INSTALL_LOG.md` 追加 UTC 时间、操作者、来源和固定版本、release 路径、
前后 `current` target、普通用户、测试命令和结果、已知告警、证据文件及回退目标。系统包还要记录安装前后
`dpkg-query`/repository 状态；容器要记录镜像 digest、SIF hash、运行模式和普通用户执行结果。

回退时只把 `current` 原子指回记录的旧 release；没有旧 release 时只取消该稳定入口。旧 release、失败日志和
manifest 在观察期结束且确认没有进程使用前不得删除。不要对 `/opt/potato-bio`、公共数据目录或用户 home
执行递归删除、全局可写权限修改或未经影响评估的共享 micromamba cache 清理。

## 全新部署

从审查过的 checkout 开始。空主机先同步代码、建立服务账号和状态目录，再安装 Lite（第 6.1–6.5 节）与 Interface Python 环境（第 11 节）。第 7–10 节中的数据构建命令需要这个 Python 环境，按站点启用的查看器执行。第 12 节初始化模型目录后，按第 6.8 节设置网页隔离，安装 helper 和服务，再开放注册。已有站点切换 Lite release 使用第 6.6 节。

### 1. 同步代码到 `/srv/potato_agent`

本步骤只用于空主机初装。已有生产环境不要直接对 `/srv/potato_agent` 运行这条 `rsync --delete`；应使用后文
的 inactive release + `cutover_lite_production.sh` 流程，让脚本先备份代码、记录服务状态并比较用户状态指纹。

```bash
mkdir -p /srv/potato_agent
rsync -a --delete \
  --exclude '.git/' \
  --exclude '.codex-tmp/' \
  --exclude '.deploy-backups/' \
  --exclude '.mypy_cache/' \
  --exclude '.pytest_cache/' \
  --exclude '.ruff_cache/' \
  --exclude '.tox/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '*.pyo' \
  --exclude '*.egg-info/' \
  --exclude 'build/' \
  --exclude 'dist/' \
  --exclude 'htmlcov/' \
  --exclude 'node_modules/' \
  --exclude '.coverage' \
  --exclude '.DS_Store' \
  --exclude '/storcli.log*' \
  --exclude '*.bak' \
  --exclude '*.bak-*' \
  --exclude '*.orig' \
  --exclude '*~' \
  --exclude '*.db' \
  --exclude '*.db-wal' \
  --exclude '*.db-shm' \
  --exclude '*.db-journal' \
  --exclude '*.sqlite' \
  --exclude '*.sqlite-wal' \
  --exclude '*.sqlite-shm' \
  --exclude '*.sqlite-journal' \
  --exclude '*.sqlite3' \
  --exclude '*.sqlite3-wal' \
  --exclude '*.sqlite3-shm' \
  --exclude '*.sqlite3-journal' \
  --exclude '.env' \
  --exclude 'hermes-agent/' \
  --exclude 'packaging/hermes/' \
  --exclude 'hermes-lite/build/' \
  --exclude 'users_mapping.yaml' \
  --exclude 'model_proxy.yaml' \
  ./ /srv/potato_agent/
cd /srv/potato_agent
```

同步结果不得包含 legacy Hermes 或运行时状态：

```bash
test ! -d /srv/potato_agent/hermes-agent
test ! -e /srv/potato_agent/users_mapping.yaml
test ! -e /srv/potato_agent/model_proxy.yaml
find /srv/potato_agent -type f \
  \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o \
     -name '*.sqlite' -o -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite-journal' -o \
     -name '*.sqlite3' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.sqlite3-journal' -o \
     -name '.env' \
     -o -name 'users_mapping.yaml' -o -name 'model_proxy.yaml' \
     -o -name '*.pyc' -o -name '*.pyo' \) -print
```

最后一条命令应无输出。mapping、Interface 数据库和所有用户 `HERMES_HOME` 必须在 `/var/lib` 或用户 home
等外部状态路径中，不能通过源码同步创建。

About 和 Feedback 都属于 Interface 代码发布，不需要独立安装。整树同步必须同时包含后端、全部公开页面和共享
静态资源；`feedback.db` 是运行时状态，不能从源码 checkout 同步：

```bash
test -f /srv/potato_agent/interface/feedback_store.py
test -f /srv/potato_agent/interface/static/shared/feedback.css
test -f /srv/potato_agent/interface/static/shared/feedback.js
test -f /srv/potato_agent/interface/static/about/index.html
test -f /srv/potato_agent/interface/static/about/potato-agent-architecture.png
```

### 2. 创建服务用户和状态目录

```bash
useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin potato-interface 2>/dev/null || true
groupadd --system potato-model-proxy 2>/dev/null || true
useradd --system --gid potato-model-proxy --groups potato-interface \
  --home-dir /nonexistent --shell /usr/sbin/nologin \
  potato-model-proxy 2>/dev/null || true
usermod -a -G potato-interface potato-model-proxy

mkdir -p /var/lib/potato-agent/config /var/lib/potato-agent/data
install -d -o potato-model-proxy -g potato-model-proxy -m 0700 \
  /var/lib/potato-agent/model-proxy
if [ ! -s /var/lib/potato-agent/config/users_mapping.yaml ]; then
  printf 'users: []\n' >/var/lib/potato-agent/config/users_mapping.yaml
fi

chown -R root:potato-interface /srv/potato_agent
chmod 0750 /srv/potato_agent

chown root:potato-interface /var/lib/potato-agent /var/lib/potato-agent/config
chown potato-interface:potato-interface /var/lib/potato-agent/data
chmod 0750 /var/lib/potato-agent /var/lib/potato-agent/config
chmod 0700 /var/lib/potato-agent/data

chown root:potato-interface /var/lib/potato-agent/config/users_mapping.yaml
chmod 0640 /var/lib/potato-agent/config/users_mapping.yaml
```

`potato-model-proxy` 加入 `potato-interface` 组仅用于只读穿越 `/srv/potato_agent` 和读取
`users_mapping.yaml`；不要反向把 `potato-interface` 加入 `potato-model-proxy` 组。代理专用目录只存
usage/quota 数据，不存聊天正文，也不能与 `/var/lib/potato-agent/data` 共用权限。

### 3. 安装 micromamba

如果机器上还没有 `/opt/micromamba/bin/micromamba`，按下面方式安装。该安装只放置
micromamba 二进制和系统 profile 配置；实际 conda-style 环境默认创建到各 Linux 用户自己的
`$HOME/.micromamba`。

```bash
mkdir -p /opt/micromamba/bin
curl -L https://micro.mamba.pm/api/micromamba/linux-64/latest \
  | tar -xvj -C /opt/micromamba/bin --strip-components=1 bin/micromamba

chown -R root:root /opt/micromamba
chmod 0755 /opt/micromamba /opt/micromamba/bin
chmod 0755 /opt/micromamba/bin/micromamba

cat >/etc/profile.d/micromamba.sh <<'EOF'
# micromamba setup - system-wide
export PATH="/opt/micromamba/bin:$PATH"
export MAMBA_ROOT_PREFIX="$HOME/.micromamba"
EOF

chown root:root /etc/profile.d/micromamba.sh
chmod 0644 /etc/profile.d/micromamba.sh
```

验证：

```bash
/opt/micromamba/bin/micromamba --version
su -s /bin/bash -c 'source /etc/profile.d/micromamba.sh && command -v micromamba && micromamba info | sed -n "1,30p"' potato-interface
```

部署脚本、skill 或 Slurm 作业里不要假设登录 shell 一定已加载 profile。需要可靠调用时，直接使用
`/opt/micromamba/bin/micromamba`，或者先执行：

```bash
source /etc/profile.d/micromamba.sh
```

### 4. 安装系统 Python GO/KEGG 分析依赖

GO 富集和 KEGG 分析脚本会从用户 shell、Slurm 作业或 skill 脚本里直接调用系统默认
`python3`。新部署不能只把这些包安装到 `/opt/interface-env` 或 Hermes runtime venv，必须保证
普通 Linux 用户运行 `/usr/bin/python3` 时可以直接 `import`。

在 Ubuntu 24.04 上，下面的 pip 安装会写入系统 Python 可见的
`/usr/local/lib/python3.12/dist-packages`。该路径默认在 `/usr/bin/python3` 的 `sys.path` 中，
所有普通用户都能读取：

```bash
python3 -m pip install --only-binary=:all: --break-system-packages --root-user-action=ignore \
  numpy==1.26.4 \
  pandas==2.2.3 \
  matplotlib==3.10.9 \
  scipy==1.17.1 \
  statsmodels==0.14.6 \
  goatools==1.6.5
```

版本固定如下，保证 GO/KEGG 分析结果环境可复现：

- `numpy==1.26.4`
- `pandas==2.2.3`
- `matplotlib==3.10.9`
- `scipy==1.17.1`
- `statsmodels==0.14.6`
- `goatools==1.6.5`

验证默认 Python 和普通用户都能导入这些包：

```bash
python3 -c "import numpy, pandas, matplotlib, scipy, statsmodels, goatools; print('system python GO/KEGG deps ok')"
sudo -u potato-interface /usr/bin/python3 -c "import numpy, pandas, matplotlib, scipy, statsmodels, goatools; print('shared users can import GO/KEGG deps')"
```

如果分析脚本在没有可写 home 的 service 用户下使用 Matplotlib，需要给该进程设置可写的
`MPLCONFIGDIR`。普通 Hermes Linux 用户有自己的 home 目录，通常不需要额外设置。

### 5. 安装 sgRNA Design 共享依赖

`skills/potato-knowledge-bioinformatics/sgrna-design` 默认调用系统 PATH 中的
`crispor`、`crispor-add-genome`、`flashfry` 和 `samtools`。这些工具必须作为共享依赖安装到
`/opt` 和 `/usr/local/bin`，不要让每个 Hermes Linux 用户在自己的 home 下重复安装。

约定路径：

```text
CRISPOR source: /opt/crispr_design/crisporWebsite
CRISPOR env:    /opt/crispor_py39
FlashFry jar:   /opt/crispr_design/flashfry/FlashFry.jar
tool env:       /opt/crispr_tools
global PATH:    /usr/local/bin
```

安装 CRISPOR 源码和 Python 3.9 环境。这里固定 `scikit-learn==1.0.2`，用于兼容 CRISPOR
自带的 Azimuth/Doench 模型 pickle；`rs3` 用于 Rule Set 3 评分：

```bash
mkdir -p /opt/crispr_design
if [ ! -d /opt/crispr_design/crisporWebsite ]; then
  git clone https://github.com/maximilianh/crisporWebsite.git /opt/crispr_design/crisporWebsite
fi
mkdir -p /opt/crispr_design/crisporWebsite/genomes

/opt/micromamba/bin/micromamba create -y -p /opt/crispor_py39 \
  -c conda-forge -c bioconda \
  python=3.9 \
  bwa=0.7.19 \
  biopython=1.85 \
  numpy=1.26.4 \
  scipy=1.13.1 \
  pandas=2.3.1 \
  matplotlib=3.9.4 \
  scikit-learn=1.0.2 \
  rs3=0.0.18 \
  pytabix=0.1 \
  twobitreader=3.1.7 \
  lmdbm=0.0.6 \
  xlwt=1.3.0
```

安装 FlashFry、Java 和 `samtools`。FlashFry 官方 quickstart 使用
`FlashFry-assembly-1.15.jar`：

```bash
mkdir -p /opt/crispr_design/flashfry
curl -L \
  -o /opt/crispr_design/flashfry/FlashFry-assembly-1.15.jar \
  https://github.com/mckennalab/FlashFry/releases/download/1.15/FlashFry-assembly-1.15.jar
ln -sf FlashFry-assembly-1.15.jar /opt/crispr_design/flashfry/FlashFry.jar

/opt/micromamba/bin/micromamba create -y -p /opt/crispr_tools \
  -c conda-forge -c bioconda \
  openjdk=11 \
  samtools=1.23.1 \
  htslib=1.23.1
```

创建全局 wrapper。`crispor` wrapper 使用每用户独立的 Matplotlib cache，避免多个普通用户共享
`/tmp/matplotlib-cache` 造成权限冲突：

```bash
cat >/usr/local/bin/crispor <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

ENV=/opt/crispor_py39
CRISPOR_DIR=/opt/crispr_design/crisporWebsite

if [[ -z "${MPLCONFIGDIR:-}" ]]; then
  export MPLCONFIGDIR="/tmp/matplotlib-cache-${UID}"
  mkdir -p "$MPLCONFIGDIR"
  chmod 700 "$MPLCONFIGDIR" 2>/dev/null || true
fi

exec /opt/micromamba/bin/micromamba run -p "$ENV" python "$CRISPOR_DIR/crispor.py" "$@"
EOF

cat >/usr/local/bin/crispor-add-genome <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

ENV=/opt/crispor_py39
CRISPOR_DIR=/opt/crispr_design/crisporWebsite

exec /opt/micromamba/bin/micromamba run -p "$ENV" python "$CRISPOR_DIR/tools/crisporAddGenome" --baseDir "$CRISPOR_DIR/genomes" "$@"
EOF

cat >/usr/local/bin/flashfry <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

ENV=/opt/crispr_tools
JAR=/opt/crispr_design/flashfry/FlashFry.jar

exec /opt/micromamba/bin/micromamba run -p "$ENV" java -jar "$JAR" "$@"
EOF

ln -sf /opt/crispr_tools/bin/samtools /usr/local/bin/samtools

chown root:root /usr/local/bin/crispor /usr/local/bin/crispor-add-genome /usr/local/bin/flashfry
chown -h root:root /usr/local/bin/samtools
chmod 0755 /usr/local/bin/crispor /usr/local/bin/crispor-add-genome /usr/local/bin/flashfry
chmod -R a+rX /opt/crispr_design /opt/crispor_py39 /opt/crispr_tools
```

验证共享安装在干净 PATH 下可用：

```bash
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  bash -lc 'command -v crispor crispor-add-genome flashfry samtools'

env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  crispor --help >/dev/null
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  flashfry >/dev/null
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  samtools --version | sed -n '1p'

/opt/crispor_py39/bin/python -c "import Bio, lmdbm, matplotlib, numpy, pandas, rs3, scipy, sklearn, tabix, twobitreader, xlwt; print('CRISPOR Python deps ok')"
sudo -u potato-interface env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  bash -lc 'crispor --help >/dev/null && flashfry >/dev/null && samtools --version >/dev/null'
```

不要在共享部署时给普通 Hermes 用户开放 `/opt/crispr_design/crisporWebsite/genomes` 写权限。用户需要
自定义基因组时，在自己的 home 或任务目录中建 index，并在运行时显式传同一个目录：

```bash
mkdir -p "$HOME/crispor_genomes"
crispor-add-genome --baseDir "$HOME/crispor_genomes" fasta genome.fa \
  --desc "genomeId|Scientific name|Common name|Version" \
  --gff annotation.gff3
crispor --genomeDir "$HOME/crispor_genomes" genomeId targets.fa guides.tsv -o offs.tsv -p NGG --mm 4
```

### 6. 构建和安装 Hermes Lite 运行时

#### 6.1 准备独立构建环境

Lite 生产 venv 故意不安装 `setuptools`、`packaging`、pytest 等构建依赖，不能用
`/opt/potato-hermes-lite/current/venv` 或任一 immutable release venv 构建下一版。legacy Hermes venv 也不再是
支持的 Lite 构建输入；所有机器都使用独立 build venv：

```bash
python3.12 -m venv /opt/potato-hermes-lite-build-env
BUILD_PYTHON=/opt/potato-hermes-lite-build-env/bin/python3

"$BUILD_PYTHON" -c \
  'import platform,sys; assert sys.implementation.name == "cpython"; assert sys.version_info[:2] == (3, 12); assert sys.platform == "linux"; assert platform.machine() == "x86_64"'

"$BUILD_PYTHON" -m pip install --upgrade pip
mapfile -t lite_requirements < <(
  "$BUILD_PYTHON" -c \
    'import json; print(*json.load(open("hermes-lite/manifests/direct-dependencies.json"))["requirements"], sep="\n")'
)
"$BUILD_PYTHON" -m pip install \
  setuptools==82.0.1 wheel packaging pytest \
  "${lite_requirements[@]}"
```

`hermes-lite/manifests/source-inventory.json` 和 `wheel-inventory.json` 是经过审查的精确 hash、size、mode
allowlist。普通构建只能验证它们；不能为了消除 verifier 报错就运行 `--write-source-inventory` 或
`--write-wheel-inventory`。真正修改 Lite 产品源码时，应先提升 Lite 版本、审查源码差异，再按维护者流程更新
两份 inventory 并检查重复构建的 wheel SHA。

#### 6.2 准备 clean browser assets

可部署 release 必须给 builder 传 `--browser-assets`。资产根是一个真实目录，布局至少包含：

```text
browser/bin/agent-browser
browser/chrome/chrome-linux64/chrome
browser/chrome/chrome-linux64/chrome_sandbox
```

版本、下载地址、archive size 和 SHA256 以
[`hermes-lite/manifests/browser-assets.json`](hermes-lite/manifests/browser-assets.json) 为准。Chrome archive
必须在解压前核对 size 和 SHA；`agent-browser` 必须来自可信发布资产。builder 会再次检查 agent-browser hash
以及两个可执行文件的 `--version`。

资产树只能包含上游的 `chrome_sandbox`，不能预先包含 `chrome-sandbox`。installer 会在 immutable release
中创建后者的 root-owned hardlink 并设置 `04755`；这是明确的 SUID 信任边界。不要直接把已安装的
`/opt/potato-hermes-lite/current` 传给 builder：它既是 symlink，内容中也已经有 `chrome-sandbox`。
升级现有 Lite 时，可以先从当前 release 复制一份 clean tree：

```bash
BROWSER_ASSETS=/var/tmp/potato-hermes-lite-browser-assets
test ! -e "$BROWSER_ASSETS"
test ! -L "$BROWSER_ASSETS"
install -d -o root -g root -m 0755 "$BROWSER_ASSETS/browser"
rsync -a --exclude 'chrome-sandbox' \
  "$(readlink -f /opt/potato-hermes-lite/current)/browser/" \
  "$BROWSER_ASSETS/browser/"
test -x "$BROWSER_ASSETS/browser/bin/agent-browser"
test -x "$BROWSER_ASSETS/browser/chrome/chrome-linux64/chrome"
test -f "$BROWSER_ASSETS/browser/chrome/chrome-linux64/chrome_sandbox"
test ! -e "$BROWSER_ASSETS/browser/chrome/chrome-linux64/chrome-sandbox"
```

#### 6.3 测试、隔离验证和重复构建

Lite 单测与 packaging 测试一起运行。端到端测试会启动 FastAPI 模型代理，将 `TEST_PYTHON` 设为已安装 `interface/requirements.txt` 和 pytest 的测试环境解释器。网关子进程使用第 6.1 节的 `BUILD_PYTHON` 加载 Lite 依赖。

```bash
PYTHONDONTWRITEBYTECODE=1 "$BUILD_PYTHON" -B -m pytest \
  -q -p no:cacheprovider -c /dev/null \
  hermes-lite/tests hermes-lite/tests_packaging

: "${TEST_PYTHON:?set to the Interface test environment Python}"
HERMES_LITE_E2E_PYTHON="$BUILD_PYTHON" "$TEST_PYTHON" -B -m pytest \
  -q -p no:cacheprovider -c /dev/null \
  hermes-lite/tests_e2e/test_mock_provider_e2e.py

PYTHONDONTWRITEBYTECODE=1 "$BUILD_PYTHON" -B \
  hermes-lite/scripts/verify_lite.py --python "$BUILD_PYTHON"
```

verifier 使用 `python -S -B -P`，只注入 Lite tree 和明确的 dependency site-packages，并检查固定依赖、
console entrypoint、27 工具上限、forbidden paths/imports 和关键模块 origin。正式发布建议从相同输入独立构建
两次并比较 wheel；manifest 的创建时间可以不同，wheel 内容必须一致：

```bash
BUILD_ROOT=/var/tmp/potato-hermes-lite-build-$(date -u +%Y%m%dT%H%M%SZ)
RELEASE_A=$BUILD_ROOT/release-a
RELEASE_B=$BUILD_ROOT/release-b
test ! -e "$BUILD_ROOT"
test ! -L "$BUILD_ROOT"
install -d -o root -g root -m 0700 "$BUILD_ROOT"

(
umask 022
"$BUILD_PYTHON" -B hermes-lite/scripts/build_lite_release.py \
  --dry-run \
  --python "$BUILD_PYTHON" \
  --browser-assets "$BROWSER_ASSETS"

"$BUILD_PYTHON" -B hermes-lite/scripts/build_lite_release.py \
  --python "$BUILD_PYTHON" \
  --browser-assets "$BROWSER_ASSETS" \
  --output "$RELEASE_A"

"$BUILD_PYTHON" -B hermes-lite/scripts/build_lite_release.py \
  --python "$BUILD_PYTHON" \
  --browser-assets "$BROWSER_ASSETS" \
  --output "$RELEASE_B"
)

sha256sum "$RELEASE_A"/wheel/*.whl "$RELEASE_B"/wheel/*.whl
cmp "$RELEASE_A"/wheel/*.whl "$RELEASE_B"/wheel/*.whl
```

`--output` 和可选的 `--work-dir` 必须位于 `/opt`、`/srv` 和源码树之外，且目标不能预先存在。build 只生成
候选 release，不创建生产 venv、不切换 symlink、不重启服务，也不读取或写入用户状态。

构建和安装子进程必须使用一致的 `umask 022`。`077` 会影响 wheel ZIP 权限元数据及校验值，还可能生成
`0700` 的 release 根目录、`config` 或 `share`，导致 root 的构建/安装探针通过，但 mapped 用户无法启动。
上面的子 shell 只调整构建权限；外层 `$BUILD_ROOT` 仍为 `0700`，配置、凭据和数据库备份继续使用各自的
私有权限。遇到该问题应重新构建并使用新 release ID，不要放宽模型配置或用户数据的权限。

#### 6.4 准备离线 wheelhouse 并安装 inactive release

installer 全程使用 `--no-index`。候选 release 已复制经过审查的 CPython 3.12/Linux x86_64 hash lock 和
wheelhouse manifest；必须按该 lock 下载全部直接及传递依赖，不能从项目 wheel 重新解析一套依赖：

```bash
WHEELHOUSE=$BUILD_ROOT/wheelhouse
LITE_LOCK=$RELEASE_A/config/manifests/requirements-py312-linux-x86_64.lock
LITE_WHEELHOUSE_MANIFEST=$RELEASE_A/config/manifests/wheelhouse-py312-linux-x86_64.json
install -d -o root -g root -m 0755 "$WHEELHOUSE"
"$BUILD_PYTHON" -m pip download \
  --require-hashes --no-deps --only-binary=:all: \
  --dest "$WHEELHOUSE" -r "$LITE_LOCK"
find "$WHEELHOUSE" -maxdepth 1 -type f ! -name '*.whl' -print
```

最后一条命令应无输出。不要向 wheelhouse 添加 Lite 项目 wheel：installer 会从候选 release 的 `wheel/`
单独以 `--no-deps` 安装它。`install_lite_release.sh` 会在创建 venv 前核对 manifest 的 target 和 lock SHA256，
并要求 wheelhouse 的文件名集合、文件大小和 SHA256 与 `$LITE_WHEELHOUSE_MANIFEST` 完全一致；任何缺失、额外或
重新打包的 wheel 都会失败。安装后还会归档 `config/installed-distributions.json`。

release、wheelhouse 和后文的 code staging 在交给 root 脚本前必须归 root 所有且不可由普通用户写入：

```bash
chown -R root:root "$BUILD_ROOT" "$BROWSER_ASSETS"
chmod -R go-w "$BUILD_ROOT" "$BROWSER_ASSETS"
install -o root -g root -m 0755 \
  hermes-lite/scripts/install_lite_release.sh \
  "$BUILD_ROOT/install_lite_release.sh"
```

从构建 manifest 生成从未使用过的 release ID；时间戳用于区分同一版本的安装尝试，version 中的 `+`
需要替换为 release ID 允许的 `-`：

```bash
RELEASE_VERSION=$(
  "$BUILD_PYTHON" -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["project"]["version"])' \
    "$RELEASE_A/manifest.json"
)
WHEEL_SHA=$(
  "$BUILD_PYTHON" -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["wheel"]["sha256"])' \
    "$RELEASE_A/manifest.json"
)
RELEASE_ID="$(date -u +%Y%m%dT%H%M%SZ)-${RELEASE_VERSION//+/-}-${WHEEL_SHA:0:8}"
printf 'release id: %s\n' "$RELEASE_ID"

sudo /bin/sh -c '
  umask 022
  exec "$@"
' install-lite "$BUILD_ROOT/install_lite_release.sh" \
  "$RELEASE_A" "$RELEASE_ID" "$WHEELHOUSE"
```

`install_lite_release.sh` 会检查 manifest 的项目元数据及其指定的 wheel、runtime profile、agent-browser SHA
和 Chrome version，建立独立 venv、离线安装、执行 `pip check`、拒绝 `hermes-agent` 泄漏、检查关键模块
origin，并创建 root-owned immutable release：

```text
/opt/potato-hermes-lite/releases/<release-id>
```

此时 release 仍是 inactive：脚本不修改 `current`、不重启服务、不接触 mapping、Interface 数据库或任何
`HERMES_HOME`。如果 venv 或 pip 阶段失败，可能留下 incomplete final 目录；确认它未被 `current` 引用后再
人工处理，不能直接复用同一个 release ID。

已有 mapped 用户的站点还须在切换前验证实际账号的访问权限。将 `AUDIT_USER` 设置为其中一个 Linux
账号，不要使用 root 代替；以下检查应无输出且全部成功：

```bash
: "${AUDIT_USER:?set an existing mapped Linux account}"
LITE_CANDIDATE=/opt/potato-hermes-lite/releases/$RELEASE_ID
test "$(stat -c '%U:%G:%a' "$LITE_CANDIDATE")" = 'root:root:755'
sudo -u "$AUDIT_USER" test -x "$LITE_CANDIDATE/venv/bin/python3"
sudo -u "$AUDIT_USER" test -x "$LITE_CANDIDATE/venv/bin/hermes"
sudo -u "$AUDIT_USER" test -r "$LITE_CANDIDATE/config/runtime-profile.yaml"
sudo -u "$AUDIT_USER" test -r "$LITE_CANDIDATE/config/installed-distributions.json"
sudo -u "$AUDIT_USER" test -x "$LITE_CANDIDATE/share/hermes/skills"
```

#### 6.5 空主机首次激活

本小节只适用于没有旧 runtime、没有 mapped 用户数据，并且 `current` 与 `/usr/local/bin/hermes` 都不存在的
空主机。任何路径已经存在时都不要用 `ln -sf` 覆盖，应改走下一小节的受保护 cutover。

```bash
test ! -e /opt/potato-hermes-lite/current
test ! -L /opt/potato-hermes-lite/current
test ! -e /usr/local/bin/hermes
test ! -L /usr/local/bin/hermes

ln -s "/opt/potato-hermes-lite/releases/$RELEASE_ID" \
  /opt/potato-hermes-lite/current
ln -s /opt/potato-hermes-lite/current/venv/bin/hermes \
  /usr/local/bin/hermes
```

随后继续安装 Interface、privileged helper 和 systemd unit，再 provision 用户。Interface unit 的
`INTERFACE_TUI_GATEWAY_PYTHON` 必须是 `/opt/potato-hermes-lite/current/venv/bin/python3`，每用户 unit 的
executable、skills、browser 和 runtime profile 也必须指向 current release。

#### 6.6 已有生产环境的受保护切换

`cutover_lite_production.sh` 只适用于已有生产：要求现有 `/usr/local/bin/hermes` 是 symlink、mapping 至少有
一个用户、全部 mapped unit 已存在，并且 inactive release 已由上一小节安装完成。切换会停止 Interface 和
切换前 active 的 Hermes 服务；Interface 停止后，同端口的独立维护服务会返回 HTTP 503 页面。应安排维护窗口
并确认 `/var/backups/potato-agent/hermes-lite-cutover` 所在文件系统空间充足。cutover 会在所有写入方停止后生成
本节所列的私有一致性数据备份；异机或离线灾难恢复副本仍是独立运维范围。状态指纹仅用于证明停服后的切换
期间持久状态零变化，不是备份；用户 workdir、`HERMES_HOME/home` 和 `HERMES_HOME/tmp` 都被完全排除，
既不读取内容，也不遍历目录或采集 metadata。后台分析可继续写私有临时目录；数据库和配置仍完整校验。

维护服务首次安装会覆盖 `/etc/systemd/system/potato-maintenance.service` 并写入 `/usr/local`，必须先取得 owner
明确批准，不能把下列命令当作普通代码部署的一部分自动执行。批准后在 Interface 仍在线时安装；脚本只执行
`daemon-reload`，不会 start 或 enable 维护服务，也不会修改已有站点配置。首次启用时应先按下文创建
root-owned `CODE_SOURCE` staging，再从 staging 安装，不能依赖尚未完成 cutover 的旧 `/srv` 源码：

```bash
sudo "$CODE_SOURCE/packaging/install_maintenance_mode.sh" "$CODE_SOURCE"

INTERFACE_BIND_HOST=$(
  systemctl show potato-interface.service --property=Environment --value |
    tr ' ' '\n' |
    sed -n 's/^INTERFACE_BIND_HOST=//p'
)
MAINTENANCE_BIND_HOST=${INTERFACE_BIND_HOST%%,*}
test -n "$MAINTENANCE_BIND_HOST"
sudoedit /etc/potato-maintenance.conf

test "$(stat -c '%U:%G:%a' /etc/potato-maintenance.conf)" = root:root:644
grep -Fx "bind_host = $MAINTENANCE_BIND_HOST" /etc/potato-maintenance.conf
grep -Fx 'bind_port = 3000' /etc/potato-maintenance.conf
! systemctl is-active --quiet potato-maintenance.service
sudo /usr/local/sbin/potato-maintenancectl status
```

`sudoedit` 时必须把 `bind_host` 设置为当前部署服务器上 Interface 的实际主监听 IPv4；HTTPS profile 通常是
`127.0.0.1`，显式 HTTP profile 则使用经 owner 批准的实际 LAN IPv4。该值属于站点配置，不得复制测试服务器
地址或写死到通用部署说明中。

维护 server 使用系统 Python 标准库和安装到 `/usr/local/share/potato-agent/maintenance/` 的只读 HTML/logo，
不读取 `/srv/potato_agent`、Interface venv、数据库或 Hermes 状态。unit 使用 `DynamicUser`、只读文件系统和空
capability set；不要为它增加写目录。站点配置只接受具体 IPv4 地址，拒绝 `0.0.0.0`。正常人工切换命令为
`sudo potato-maintenancectl enter|leave|status`；`enter` 失败会恢复 Interface，`leave` 失败会恢复维护页。
不要 enable 维护 unit，开机正常入口仍是 `potato-interface.service`。

维护页只保证部署服务器实际配置的监听地址和端口；外部反向代理或隧道能否继续访问取决于其上游配置。
已经加载且没有继续请求服务器的旧标签页不会被主动替换，用户刷新、导航或重新访问后才会看到维护页。
未发送草稿和进行中的上传不会由维护服务恢复。

常规 runtime 或 wheel 内容变更必须使用新建并验证的 inactive release。只有代码切换不改变 Lite wheel，且
`verify_lite.py` 已同时证明当前 immutable release 的 wheel inventory、依赖 lock 和 staging source boundary
全部匹配时，才可显式复用当前 release ID；这类切换仍执行完整备份、源码镜像、unit refresh 和健康验收。

脚本会在停服前强制检查 `CODE_SOURCE` 和 inactive release 归 root 所有且不可由 group/other 写入，并拒绝
staging 中的 symlink 或特殊文件；mapping 必须为 `root:potato-interface 0640`，Interface data 目录必须为
`potato-interface:potato-interface 0700`，`interface.db` 必须为 `0600`。不满足时先按“安全边界”的权限命令
修复并复核，不能跳过 preflight。

不能把 dirty checkout 直接作为 `CODE_SOURCE`。先创建全新的 root-owned staging，排除 legacy 源码、状态、
缓存和生成文件：

`interface/data/` 中随仓库发布的 `README.md` 和 `dm6.1_dm8.2.tsv` 是公开基因映射资源，必须保留。
cutover 只允许该目录包含这两个普通文件；旧数据库、journal、额外目录和 symlink 仍会使预检失败。

```bash
REPO=$PWD
CODE_SOURCE=$BUILD_ROOT/code-source
test ! -e "$CODE_SOURCE"
install -d -o root -g root -m 0755 "$CODE_SOURCE"
rsync -a \
  --exclude '.git/' \
  --exclude '.codex-tmp/' \
  --exclude '.deploy-backups/' \
  --exclude '.mypy_cache/' \
  --exclude '.pytest_cache/' \
  --exclude '.ruff_cache/' \
  --exclude '.tox/' \
  --exclude '__pycache__/' \
  --exclude '*.egg-info/' \
  --exclude 'build/' \
  --exclude 'dist/' \
  --exclude 'htmlcov/' \
  --exclude 'node_modules/' \
  --exclude '.coverage' \
  --exclude '.DS_Store' \
  --exclude '/storcli.log*' \
  --exclude '*.bak' \
  --exclude '*.bak-*' \
  --exclude '*.orig' \
  --exclude '*~' \
  --exclude '*.pyc' \
  --exclude '*.pyo' \
  --exclude '*.db' \
  --exclude '*.db-wal' \
  --exclude '*.db-shm' \
  --exclude '*.db-journal' \
  --exclude '*.sqlite' \
  --exclude '*.sqlite-wal' \
  --exclude '*.sqlite-shm' \
  --exclude '*.sqlite-journal' \
  --exclude '*.sqlite3' \
  --exclude '*.sqlite3-wal' \
  --exclude '*.sqlite3-shm' \
  --exclude '*.sqlite3-journal' \
  --exclude '.env' \
  --exclude '/users_mapping.yaml' \
  --exclude '/model_proxy.yaml' \
  --exclude '/hermes-agent/' \
  --exclude '/packaging/hermes/' \
  "$REPO/" "$CODE_SOURCE/"

chown -R root:root "$CODE_SOURCE"
chmod -R a+rX,go-w "$CODE_SOURCE"
test -f "$CODE_SOURCE/interface/app.py"
test ! -e "$CODE_SOURCE/hermes-agent"
test ! -e "$CODE_SOURCE/users_mapping.yaml"
test ! -e "$CODE_SOURCE/model_proxy.yaml"
test -f "$CODE_SOURCE/interface/data/dm6.1_dm8.2.tsv"
test -z "$(find "$CODE_SOURCE" -type l -print -quit)"
test -z "$(find "$CODE_SOURCE" -type d ! -perm -0050 -print -quit)"
test -z "$(find "$CODE_SOURCE" -type f ! -perm -0040 -print -quit)"
test -z "$(find "$CODE_SOURCE" -type f \
  \( -name '*.db' -o -name '*.sqlite' -o -name '*.sqlite3' -o \
     -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o \
     -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite-journal' -o \
     -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.sqlite3-journal' -o \
     -name '.env' -o -name 'users_mapping.yaml' -o -name 'model_proxy.yaml' -o \
     -name '*.pyc' -o -name '*.pyo' \) -print -quit)"
```

cutover 还会拒绝 `/srv/potato_agent` 中任何遗留的 SQLite/DB 及 WAL/SHM 文件。命中时必须先辨认其用途，
完成独立备份和受控迁移并验证新位置，再人工删除源码树中的旧副本；不能把预检报出的文件当作缓存盲删，
尤其不能直接删除可能承载用户聊天记录的数据库。

每次切换都从目标机的受保护 mapping 读取用户数，并在执行前核对。

```bash
MAPPING=/var/lib/potato-agent/config/users_mapping.yaml
EXPECTED_USER_COUNT=$(
  /opt/interface-env/bin/python -c \
    'import sys,yaml; print(len((yaml.safe_load(open(sys.argv[1])) or {}).get("users") or []))' \
    "$MAPPING"
)
printf 'reviewed mapped users: %s\n' "$EXPECTED_USER_COUNT"
```

人工确认数量、inactive release 和备份文件系统可用空间后执行：

```bash
sudo "$CODE_SOURCE/hermes-lite/scripts/cutover_lite_production.sh" \
  "$CODE_SOURCE" "$RELEASE_ID" "$EXPECTED_USER_COUNT"
```

cutover 会：

- 从预检到最终验收持有 `/run/lock/potato-agent/maintenance.lock`，拒绝并行维护切换或 cutover，并要求
  Interface、maintenance、model proxy 和全部 mapped unit 处于稳定状态；
- 在 Interface 在线时最多等待 60 秒，直到没有 `pending` 或 `provisioning` signup job；超时保持 Interface 在线
  并中止。随后进入维护模式，依靠 Interface graceful shutdown 收尾已经开始的 provisioning，并在停服后确认
  没有遗留 `provisioning`；活动 Agent 回合、runtime lease 和 turn receipt 不阻塞维护切换；
- 备份 mapping、全部 mapped unit、旧 `current`/`hermes` target、Interface drop-in，并在停服后把整个现有源码树
  保存到 `code-before/`，写完后才创建 `code-before.complete`；
- 记录切换前 active 的服务，只停止并最终恢复这些服务，原本 inactive 的 unit 保持 inactive；
- 仅在专用 model proxy usage DB 尚不存在时迁移旧 usage/quota；已有专用 DB 时保持其当前配额和 usage 不变；
- 停止所有写入方并完成上述迁移后，使用 SQLite backup API 生成聊天和 usage 数据的一致性快照，逐库执行
  `PRAGMA integrity_check`，稳定复制模型代理配置并校验 SHA-256；全部内容和 manifest 落盘后才创建
  `sensitive-state.complete`；
- 随后采集 mapping、Interface data 和 mapped `HERMES_HOME` 指纹；该指纹完全跳过
  `HERMES_HOME/home` 和 `HERMES_HOME/tmp`，但仍校验 `HERMES_HOME/state.db` 等持久状态；
- 使用 `rsync -aHAX --checksum --delete-delay` 把部署树精确同步到 `CODE_SOURCE`，删除 staging 中不存在的旧代码
  和构建残留，再以相同 metadata/checksum 规则 dry run 确认零 drift；随后原子切换 `current` 与
  `/usr/local/bin/hermes` 并刷新既有 unit 集；
- 再次采集并比较指纹，要求 `added`、`changed`、`removed` 全为空；
- 先恢复 model proxy 和原 active Hermes 服务，最后停止维护服务并恢复 Interface；检查真实 `/health`、进程使用
  新 release、无 `slash_worker`、`pip check` 和 CLI help。

备份写入 root-only 的
`/var/backups/potato-agent/hermes-lite-cutover/<timestamp>-<release-id>`。其中
`sensitive-state/` 包含：

- `interface/interface.db`：认证、协调状态和聊天展示记录；
- `interface/archive.db`：归档会话及消息/展示 JSON；
- `interface/chat_shares.db`：聊天分享快照、导入 receipt 和 tombstone；
- `users/<mapping-index>/state.db`：每个 mapped 用户的 Hermes 会话和消息数据库；目录使用 mapping 序号，
  恢复目标以 root-only manifest 中记录的原始 `state.db` 路径为准；
- `model-proxy/model_proxy.yaml`：上游模型代理配置和密钥；
- `model-proxy/usage.db`：模型使用量和配额数据；
- `manifest.json`：源路径、原 uid/gid/mode、备份相对路径、完整性结果和配置 SHA-256。

所有目录必须为 `root:root 0700`，所有文件及同级 `sensitive-state.complete` 必须为 `root:root 0600`。任一必需
数据库缺失、损坏、为 symlink、多个用户共享同一 `state.db`、源在备份期间变化或空间不足，cutover 都会失败；
失败留下的 `sensitive-state/` 没有 complete marker，不能用于恢复。该目录含聊天正文和模型密钥，不能交给普通
用户读取，也不能写入日志或普通工单。

切换开始后的错误、中断或终止信号会
恢复旧 unit、drop-in、symlink 和原 active 服务，并从带 complete marker 的 `code-before/` 以
`rsync --delete-delay` 恢复整个旧源码树；因此切换期间新增的代码也会被删除，源码内容和 metadata 回到切换前
快照。成功后的人工回滚仍没有独立的一键脚本，必须保留旧 immutable release 和对应 backup，在维护窗口中按
backup 受控执行；`code-before/` 只覆盖源码树，数据库和模型代理配置恢复必须使用已完成的
`sensitive-state/` 人工执行。自动回滚不会用快照覆盖 live 数据；唯一例外是 cutover 首次创建的 `usage.db` 会在
失败回滚时删除，使旧运行时继续使用原数据来源。
自动回滚只有在源码、symlink、unit、drop-in、model proxy 和 Hermes 服务全部恢复并验证后，才撤下维护页、
启动旧 Interface、验证真实 `/health` 并写 `rolled_back`；任何前置恢复步骤失败都会写 `rollback_failed` 并继续
展示维护页，不能把部分回滚当成成功。脚本不执行备份保留期清理；过期的整个 timestamp backup 目录由管理员
后续人工确认并删除。

#### 6.7 部署后验证

使用 cutover 输出的 backup 路径设置 `BACKUP`，然后检查：

```bash
readlink -f /opt/potato-hermes-lite/current
readlink -f /usr/local/bin/hermes
/opt/potato-hermes-lite/current/venv/bin/pip check
/opt/potato-hermes-lite/current/venv/bin/python3 -I -c \
  'import agent.codex_runtime, pathlib, potato_hermes_lite, tui_gateway.entry; \
   print(potato_hermes_lite.__version__); \
   print(pathlib.Path(agent.codex_runtime.__file__).resolve()); \
   print(pathlib.Path(tui_gateway.entry.__file__).resolve())'

systemctl is-active potato-interface.service
! systemctl is-active --quiet potato-maintenance.service
sudo /usr/local/sbin/potato-maintenancectl status
test ! -L /usr/local/libexec/potato-agent-privileged-helper
test "$(stat -c '%U:%G:%a' /usr/local/libexec/potato-agent-privileged-helper)" = root:root:755
cmp -s \
  /srv/potato_agent/packaging/libexec/potato-agent-privileged-helper \
  /usr/local/libexec/potato-agent-privileged-helper
test -z "$(find /srv/potato_agent -xdev -type d -name '__pycache__' -print -quit)"
test -z "$(find /srv/potato_agent -xdev -type f \
  \( -name '*.pyc' -o -name '*.pyo' \) -print -quit)"
systemctl show potato-interface.service --property=Environment --value |
  tr ' ' '\n' |
  grep -Fx INTERFACE_PRIVILEGED_HELPER=/usr/local/libexec/potato-agent-privileged-helper
INTERFACE_EFFECTIVE_ENV=$(systemctl show potato-interface.service --property=Environment --value)
INTERFACE_EFFECTIVE_EXEC=$(systemctl show potato-interface.service --property=ExecStart --value)
printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
  grep -Fxq INTERFACE_ARCHIVE_RETENTION_DAYS=99999
printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
  grep -Fxq INTERFACE_ARCHIVE_STORAGE_RETENTION_DAYS=30
printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
  grep -Fxq INTERFACE_CHAT_SHARE_DB=/var/lib/potato-agent/data/chat_shares.db
INTERFACE_EFFECTIVE_BIND=$(printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
  sed -n 's/^INTERFACE_BIND_HOST=//p')
test -n "$INTERFACE_EFFECTIVE_BIND"
IFS=',' read -r -a INTERFACE_EFFECTIVE_HOSTS <<<"$INTERFACE_EFFECTIVE_BIND"
for INTERFACE_EFFECTIVE_HOST in "${INTERFACE_EFFECTIVE_HOSTS[@]}"; do
  curl -fsS "http://$INTERFACE_EFFECTIVE_HOST:3000/health"
done
case "$INTERFACE_EFFECTIVE_EXEC" in
  *'-m interface.serve --port 3000'*) ;;
  *) false ;;
esac
if printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
   grep -Fxq INTERFACE_ALLOW_INSECURE_HTTP=true; then
  printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
    grep -Fxq INTERFACE_SESSION_COOKIE_SECURE=false
  test "$INTERFACE_EFFECTIVE_BIND" != 127.0.0.1
  test "$INTERFACE_EFFECTIVE_BIND" != 0.0.0.0
else
  printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
    grep -Fxq INTERFACE_ALLOW_INSECURE_HTTP=false
  printf '%s\n' "$INTERFACE_EFFECTIVE_ENV" | tr ' ' '\n' |
    grep -Fxq INTERFACE_SESSION_COOKIE_SECURE=true
  test "$INTERFACE_EFFECTIVE_BIND" = 127.0.0.1
fi
HERMES_UNIT=hermes-REPLACE_WITH_MAPPED_USER.service
systemctl status "$HERMES_UNIT" --no-pager

pgrep -af '[s]lash_worker|/opt/[h]ermes-agent|[h]ermes-agent-src'
test -f "$BACKUP/code-before.complete"
sudo /opt/potato-hermes-lite/current/venv/bin/python3 - "$BACKUP" <<'PY'
import hashlib
import json
import os
import sqlite3
import stat
import sys
from pathlib import Path

backup = Path(sys.argv[1])
sensitive = backup / "sensitive-state"
marker = backup / "sensitive-state.complete"
assert not sensitive.is_symlink() and sensitive.is_dir()
assert not marker.is_symlink() and marker.is_file()
assert marker.read_text(encoding="ascii") == "complete\n"
for path in (sensitive, *sensitive.rglob("*"), marker):
    info = os.lstat(path)
    assert info.st_uid == 0 and info.st_gid == 0
    if stat.S_ISDIR(info.st_mode):
        assert stat.S_IMODE(info.st_mode) == 0o700
    else:
        assert stat.S_ISREG(info.st_mode)
        assert stat.S_IMODE(info.st_mode) == 0o600

manifest = json.loads((sensitive / "manifest.json").read_text(encoding="ascii"))
roles = [item["role"] for item in manifest["databases"]]
assert set(roles) == {
    "interface", "archive", "chat_shares", "model_proxy_usage", "user_state"
}
assert roles.count("user_state") == manifest["totals"]["mapped_user_databases"]
for item in manifest["databases"]:
    database = sensitive / item["backup"]["path"]
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
config = manifest["files"][0]
config_bytes = (sensitive / config["backup"]["path"]).read_bytes()
assert hashlib.sha256(config_bytes).hexdigest() == config["backup"]["sha256"]
print(f"verified {len(roles)} private SQLite backups and model proxy config")
PY
cat "$BACKUP/code-sync.log"
cat "$BACKUP/result.txt"
cat "$BACKUP/state-compare.json"
```

`pgrep` 应无输出，备份校验应成功，`result.txt` 应为 `complete`，状态比较应为
`{"added": [], "changed": [], "removed": []}`。同时确认 Interface 进程中的
`INTERFACE_TUI_GATEWAY_PYTHON` 和切换前 active 的用户服务 cmdline 都来自新 release。

最后从 Web Interface 完成 create/resume、模型切换、图片、skills、interrupt、approval 和 browser 实测。
不要在同一个 mapped Linux 用户下并行手工启动 `tui_gateway.entry`；它具有单实例语义，可能替换正在运行的
gateway guard。任何带 `--delete` 的命令都不得指向 mapping、Interface data、`HERMES_HOME` 或用户 workdir。

<a id="web-browser-isolation"></a>

#### 6.8 网页任务隔离与 Chromium 截图

在 root 管理的 `/var/lib/potato-agent/config/users_mapping.yaml` 中，`hermes.web_task_isolation: true` 对所有网页账号生效，包括管理员、绑定已有 Linux 用户的账号和以后注册的账号。默认值为 `false`，灰度发布可填写 mapping 用户名列表。策略由网页任务启动器加载。通过 SSH 登录同一 Linux 账号时沿用宿主机原有权限。

**首次安装。** 在目标机安装 `apparmor`、`apparmor-utils`、`bubblewrap`、`slirp4netns` 和 `util-linux`。确认内核支持下述 AppArmor 功能，按沙盒安装说明发布客户端、两个 profile 和 systemd socket/service 模板，再启用映射。保留 `unshare --mount --propagation private` 启动器，使网络辅助进程的挂载操作局限在浏览器命名空间。浏览器以目标用户身份运行，使用私有 procfs 和 Chromium 原生沙箱。[沙盒安装步骤](packaging/web-sandbox/README.md)

浏览器使用独立的普通 Linux 账号（UID ≥ 1000），主目录应为 passwd 登记的 `/home/<linux_user>` 或 `/mnt/data/<linux_user>`，由该用户拥有。绑定非 `hmx` 账号时，在 `/etc/apparmor.d/local/potato-web-task` 写入该账号经核对的具体主目录规则，并重新加载 profile。新站点在第 12 节初始化模型目录后、开放注册前设置映射。已有站点首次启用须同步支持隔离的 Interface 和 helper 代码，按本文“仅刷新每用户 unit 模板”更新网关，在任务空闲时切换现有网关和 Interface 的 TUI bridge。用 `systemctl show "$HERMES_UNIT" -p Requires -p ExecStart` 核对相应账号的浏览器 socket 依赖和 `potato-web-task` 启动参数。

**升级已启用隔离的站点。** 以下操作只更新浏览器组件。使用经过审查且由 root 管理的同版 `packaging/web-sandbox/` 作为来源。下例假定代码已发布到 `/srv/potato_agent`。先保留原 profile、启动器、worker 和验收脚本供回退。站点自己的 `local/potato-web-task` 规则继续单独维护。以下命令使用 Bash。

```bash
(
  set -eu
  src=/srv/potato_agent/packaging/web-sandbox
  libexec=/usr/local/libexec/potato-web
  grep -qx yes /sys/kernel/security/apparmor/features/domain/disconnected.path
  apparmor_parser -Q -K "$src/potato-web-task"

  backup=$(mktemp -d /var/backups/potato-browser.XXXXXXXX)
  printf 'Browser rollback files: %s\n' "$backup"
  cp -a /etc/apparmor.d/potato-web-task "$libexec"/{browser-service.py,browser-worker.py,check_canary.py} "$backup/"
  for f in browser-service.py browser-worker.py check_canary.py; do
    install -o root -g root -m 0644 "$src/$f" "$libexec/$f.new"
    mv -Tf "$libexec/$f.new" "$libexec/$f"
  done
  install -o root -g root -m 0644 "$src/potato-web-task" /etc/apparmor.d/.potato-web-task.new
  mv -Tf /etc/apparmor.d/.potato-web-task.new /etc/apparmor.d/potato-web-task
  apparmor_parser -r -T -W /etc/apparmor.d/potato-web-task
)
systemctl list-units --state=running 'potato-web-browser@*.service'
```

待相应账号的浏览器任务结束后，逐个停止上面列出的旧浏览器实例。将 `LINUX_USER` 设为映射中的 **Linux 用户名**。网关运行时，socket 保持监听，下一次浏览器调用会创建使用新 DNS 配置的沙盒。此次修复只涉及 AppArmor 和 libexec 文件，无需重建 Lite wheel 或重启 Interface。若另行更改了 systemd 模板，安装模板后还需执行 `systemctl daemon-reload`。

```bash
: "${LINUX_USER:?set to the mapped Linux username}"
systemctl stop "potato-web-browser@${LINUX_USER}.service"
systemctl is-active "potato-web-browser@${LINUX_USER}.socket"
```

**验收。** 登录测试账号，进入**网页智能体的终端**执行下面的命令。它会冷启动或连接本账号的 Chromium，经实际导航和截图工具打开 SpudDB、解码 PNG，同时检查私有进程视图、宿主敏感目录限制和 Chromium 原生沙箱。成功时输出 `Private browser canary passed`。更换站点可替换 URL 为允许访问的公网 HTTPS 页面。省略 `--url` 仅执行离线部分。要核对用户可见结果，可再让智能体把截图保存到工作区，从 Files 打开查看。

```bash
/opt/potato-hermes-lite/current/venv/bin/python3 -I /usr/local/libexec/potato-web/check_canary.py \
  --url https://spuddb.uga.edu/index.shtml
```

| 症状 | 在目标机核对 |
| --- | --- |
| 工具返回 `Private browser service unavailable` | 先查对应 socket 是否监听，再查 `journalctl -k -g 'Failed name lookup - disconnected path'`。网页任务与 systemd 监听端处在不同挂载命名空间。当前 profile 用 `attach_disconnected.path=/potato-disconnected/` 和 `owner /potato-disconnected/run/potato-web-browser/*.sock rw,` 只放行本账号 socket。socket 权限保持 `0600`。SSH 下连接成功仍需从网页复测。 |
| Chromium 返回 `net::ERR_NAME_NOT_RESOLVED` | 核对 `browser-service.py` 对沙盒内的 `/etc/resolv.conf` 使用 `--perms 0444 --ro-bind-data`，内容为 `nameserver 10.0.2.3`。旧实例继续使用创建时的挂载，须回收后复测。宿主机 curl 返回 200 只证明宿主机可以访问。 |
| 冷启动首个页面出现 `net::ERR_NETWORK_CHANGED` | 同版 worker 仅针对这个导航错误重试一次。持续失败时查看实例日志 `journalctl -u "potato-web-browser@${LINUX_USER}.service"` 并复跑外网验收。 |

回退时从本次备份恢复上述四个文件至原位置，重新加载 `potato-web-task`，在空闲时回收受影响的浏览器实例。重新从网页检查目录限制和截图，记录仍会重现的故障。

未启用网页隔离的站点如使用 root 管理的 CDP 服务，可在 mapping 设置 `hermes.browser_cdp_url`。它只接受以字面量 loopback IP 开头、已解析的 `ws://` 或 `wss://` DevTools endpoint。启用隔离的任务使用私有浏览器，网关清空该环境配置。

<a id="model-catalog-migration"></a>

#### 6.9 模型目录部署前提

当前版本只读取 schema v2 模型目录。部署前必须已具备 `hermes.model_catalog: true`、受保护的
`model_proxy.yaml`，以及使用稳定选项 ID 的会话设置、用户启动模型和显式辅助模型配置。
cutover 在停止任何服务前执行以下只读检查：

```bash
sudo /opt/interface-env/bin/python -B "$CODE_SOURCE/configure_model_catalog.py" \
  --mapping /var/lib/potato-agent/config/users_mapping.yaml \
  --proxy-config /var/lib/potato-agent/config/model_proxy.yaml \
  --check-session-db /var/lib/potato-agent/data/interface.db --check-user-configs
```

新站点按第 12 节初始化 schema v2。仍使用旧模型目录、别名或选项 ID 的站点先做一致性备份，使用独立过渡版本完成转换，再运行上面的只读检查。验收包括 `GET /api/models`、对话选项和实际模型请求。需要回退到旧 schema 时，同时恢复与代码匹配的配置和数据。[过渡版本迁移与回退](docs/YNNU_MODEL_UPGRADE.md) · [模型目录约定](interface/MODEL_CATALOG.md)

### 7. 部署空间转录组查看器数据

空间转录组查看器代码随 `potato-agent` 仓库部署，运行数据不放入 Git checkout。默认数据根目录是
`/srv/spatial_data/current`；该路径通常是指向某个 release 目录的软链接。

数据目录需要包含 `datasets.json`，以及其中 `dataRoot` 指向的数据目录。例如当前数据集布局：

```text
/srv/spatial_data/
  current -> releases/<release-id>
  releases/
    <release-id>/
      colors.txt
      datasets.json
      data/
        expression.sqlite
        genes.json
        replicates.json
        clusters.json
        contours/
      datasets/
        s1_stem/
          expression.sqlite
          replicates.json
          clusters.json
          colors.txt
          contours/
```

从已有 `web_viewer` 数据目录部署当前数据：

```bash
install -d -o root -g potato-interface -m 0750 /srv/spatial_data/releases
release=$(mktemp -d /srv/spatial_data/releases/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX)

rsync -a --delete \
  /path/to/web_viewer/datasets.json \
  /path/to/colors.txt \
  /path/to/web_viewer/data \
  /path/to/web_viewer/datasets \
  "$release/"

chown -R root:potato-interface /srv/spatial_data
find /srv/spatial_data -type d -exec chmod 0750 {} +
find /srv/spatial_data -type f -exec chmod 0640 {} +
ln -sfn "$release" /srv/spatial_data/current
chown -h root:potato-interface /srv/spatial_data/current
```

如果不使用默认路径，在 `potato-interface.service` 中设置：

```ini
Environment=SPATIAL_VIEWER_DATA_ROOT=/srv/spatial_data/current
```

查看器入口是 `/spatial`，API 前缀是 `/api/spatial/`。这些接口不要求网页登录态，但文件系统权限仍
只允许 `potato-interface` 读取数据目录；不要把 `expression.sqlite` 放到可被普通用户直接读取的目录。

### 8. 部署 WGCNA 共表达网络查看器数据

WGCNA 共表达网络查看器代码随 `potato-agent` 仓库部署，页面入口是 `/wgcna`，API 前缀是
`/api/wgcna/`。Lite 首页导航栏中的 `WGCNA Network` 会打开这个页面。页面支持搜索基因、按网络
显示 TOM 共表达边，并通过 `Export network data` 导出当前图的 nodes/edges TSV，方便在本地
Cytoscape 中复现基本网络结构和样式映射。

WGCNA 原始结果目录通常是只读目录，例如当前数据源：

```text
/mnt/data/potato_agent/work/WGCNA/03-network
```

导出脚本不要写回原始结果目录。默认导出位置是：

```bash
$HOME/tmp/wgcna_coexpression_export
```

将导出的 TSV 快照放在 `/srv/wgcna_data`，用 `current` 指向已发布的版本目录。

```text
/srv/wgcna_data/
  current -> releases/<release-id>
  releases/
    <release-id>/
      tables/
        networks.tsv
        genes.tsv
        modules.tsv
        network_genes.tsv
        network_gene_kme.tsv
        coexpression_edges_top.tsv.gz
        module_overlaps.tsv
        shared_coexpression_edges.tsv
      logs/
```

运行时 API 不直接查询 TSV，而是查询 PostgreSQL。推荐数据库和 peer auth role：

```text
database: potato_wgcna
role:     potato-interface
url:      postgresql:///potato_wgcna?host=/var/run/postgresql
```

新机器上可以这样创建数据库。后续如果用 SQL 手写授权语句，role 名 `potato-interface` 需要双引号：

```bash
sudo -u postgres createuser --no-superuser --no-createdb --no-createrole potato-interface 2>/dev/null || true
sudo -u postgres createdb -O potato-interface potato_wgcna 2>/dev/null || true
```

从 WGCNA 原始结果导出 TSV：

```bash
cd /srv/potato_agent
export WGCNA_EXPORT_DIR="$HOME/tmp/wgcna_coexpression_export"

/opt/interface-env/bin/python wgcna_export/scripts/export_network_metadata.py
/opt/interface-env/bin/python wgcna_export/scripts/export_gene_module_tables.py
/opt/interface-env/bin/python wgcna_export/scripts/compute_module_overlaps.py
Rscript wgcna_export/scripts/export_tom_top_edges.R \
  --base-dir /mnt/data/potato_agent/work/WGCNA/03-network \
  --output-dir "$WGCNA_EXPORT_DIR" \
  --networks leaf,stem,root,reproductive,tuberization \
  --top-n 100
/opt/interface-env/bin/python wgcna_export/scripts/compute_shared_edges.py
/opt/interface-env/bin/python wgcna_export/scripts/validate_exports.py
```

发布导出快照：

```bash
install -d -o root -g potato-interface -m 0750 /srv/wgcna_data/releases
release=$(mktemp -d /srv/wgcna_data/releases/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX)
rsync -a --delete "$HOME/tmp/wgcna_coexpression_export/" "$release/"

chown -R root:potato-interface /srv/wgcna_data
find /srv/wgcna_data -type d -exec chmod 0750 {} +
find /srv/wgcna_data -type f -exec chmod 0640 {} +
ln -sfn "$release" /srv/wgcna_data/current
chown -h root:potato-interface /srv/wgcna_data/current
```

把当前快照加载到 PostgreSQL：

```bash
sudo -u potato-interface env \
  WGCNA_EXPORT_DIR=/srv/wgcna_data/current \
  WGCNA_DATABASE_URL='postgresql:///potato_wgcna?host=/var/run/postgresql' \
  /opt/interface-env/bin/python /srv/potato_agent/wgcna_export/scripts/load_to_postgresql.py --truncate
```

生产服务通过 systemd drop-in 设置数据库 URL，避免把运行时配置写进源码目录：

```bash
install -d -o root -g root -m 0755 /etc/systemd/system/potato-interface.service.d
cat >/etc/systemd/system/potato-interface.service.d/40-wgcna.conf <<'EOF'
[Service]
Environment=WGCNA_DATABASE_URL=postgresql:///potato_wgcna?host=/var/run/postgresql
EOF
chown root:root /etc/systemd/system/potato-interface.service.d/40-wgcna.conf
chmod 0644 /etc/systemd/system/potato-interface.service.d/40-wgcna.conf
systemctl daemon-reload
systemctl restart potato-interface.service
```

逐次使用 `validate_exports.py` 验证本次导出，再通过网页查询一个已知模块和基因，核对 PostgreSQL 加载结果。

### 9. 部署 Bulk RNA-Seq 表达查看器数据

Bulk RNA-Seq 表达查看器代码随 `potato-agent` 仓库部署，页面入口是 `/bulk-rnaseq`，API 前缀是
`/api/bulk-rnaseq/`。Lite 首页导航栏中的 `Bulk RNA-Seq` 会打开这个页面。用户输入一个或多个
DMv8.2 gene ID 后，页面会从只读 SQLite 查询 TPM、`log2(TPM + 1)` 或 row z-score，并在浏览器端
渲染热图。

原始整理结果目录通常是只读目录，例如当前数据源：

```text
/mnt/data/public_data/Expression_atlas/DMv8.2
```

该目录需要包含：

```text
sample_tissue_list.tsv
transcript_tpm_matrix_merged.tsv
```

构建脚本不会写回原始结果目录。运行数据库默认位置是：

```text
/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite
```

从原始 TSV 构建 SQLite：

```bash
cd /srv/potato_agent
tmp_db=$HOME/tmp/bulk_rnaseq.sqlite
mkdir -p "$(dirname "$tmp_db")"

/opt/interface-env/bin/python -m interface.build_bulk_rnaseq_db \
  --source-root /mnt/data/public_data/Expression_atlas/DMv8.2 \
  --output-db "$tmp_db"
```

构建脚本默认排除材料 `PG0003`、`PG0009` 和 `PG0019`。发布前用新库的 `metadata` 核对排除名单、数量与本次源数据。

发布 SQLite 时先安装到临时文件，再原子替换，避免服务读到半成品数据库：

```bash
install -d -o root -g potato-interface -m 0750 /srv/bulk_rnaseq/current
install -o root -g potato-interface -m 0640 "$tmp_db" \
  /srv/bulk_rnaseq/current/.bulk_rnaseq.sqlite.new
mv /srv/bulk_rnaseq/current/.bulk_rnaseq.sqlite.new \
  /srv/bulk_rnaseq/current/bulk_rnaseq.sqlite

chown -R root:potato-interface /srv/bulk_rnaseq
find /srv/bulk_rnaseq -type d -exec chmod 0750 {} +
find /srv/bulk_rnaseq -type f -exec chmod 0640 {} +
```

生产服务默认读取 `/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite`。如果需要使用其它路径，在
`potato-interface.service` 中设置：

```ini
Environment=BULK_RNASEQ_DB_PATH=/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite
```

### 10. 部署 Gene Catalog 数据

Gene Catalog 代码随仓库部署，公开页面是 `/genes`，详情 deep link 是 `/genes/<gene-id>`，API 前缀是
`/api/v1/genes/`。运行时默认只读打开
`/srv/gene_catalog/current/gene_catalog.sqlite`；数据库不是源码，也不能放进 Git checkout 或
`/srv/potato_agent`。

在受控构建目录中从经过审查的源数据生成完整数据库。基因标识和文献关联以 `--genes-json` 为唯一数据源，
不再读取由该 JSON 派生的 legacy `genes.db`。builder 内置的个人开发路径不是生产配置；生产构建必须显式传入
全部来源及 release 标识：

```bash
GENE_BUILD_ROOT=/var/tmp/potato-gene-catalog-$(date -u +%Y%m%dT%H%M%SZ)
GENE_BUILD_DB=$GENE_BUILD_ROOT/gene_catalog.sqlite
test ! -e "$GENE_BUILD_ROOT"
install -d -o root -g root -m 0700 "$GENE_BUILD_ROOT"

python3.12 /srv/potato_agent/interface/build_gene_catalog_db.py \
  --genes-json /path/to/reviewed/genes.json \
  --paper-metadata /path/to/reviewed/paper_metadata.txt \
  --transcript-map /path/to/reviewed/gene_to_transcript.txt \
  --gff /path/to/reviewed/DMv82.gff3 \
  --genome-fasta /path/to/reviewed/DMv82.fa \
  --genome-fai /path/to/reviewed/DMv82.fa.fai \
  --cds-fasta /path/to/reviewed/cds.fa \
  --protein-fasta /path/to/reviewed/pep.fa \
  --annotations /path/to/reviewed/DMv82_annotations.txt \
  --similarity-hits /path/to/reviewed/uniprot_blastp.txt \
  --predictions /path/to/reviewed/predictions.jsonl \
  --prediction-readme /path/to/reviewed/prediction-release-README.md \
  --primary-run-report /path/to/reviewed/primary-run-report.json \
  --retry-185-run-report /path/to/reviewed/retry-185-run-report.json \
  --retry-1-run-report /path/to/reviewed/retry-1-run-report.json \
  --catalog-version REPLACE_WITH_REVIEWED_CATALOG_VERSION \
  --prediction-release REPLACE_WITH_REVIEWED_PREDICTION_RELEASE \
  --output-db "$GENE_BUILD_DB"
```

整合版预测只传入最终 JSONL 和配套 README，三份 run report 仍用于校验原始预测的转录本覆盖范围。
新版构建器生成 schema 2。先发布兼容 schema 1 和 2 的 Interface 并验证旧库可用，再切换到新库。
若需回滚，先切回旧库再回退 Interface。

builder 会先写同目录临时文件并在成功后替换输出，但发布前仍须在所有连接关闭后执行完整性、schema 和 metadata
检查，并确认没有 SQLite sidecar：

```bash
python3.12 - "$GENE_BUILD_DB" <<'PY'
import json
import pathlib
import sqlite3
import sys

path = pathlib.Path(sys.argv[1]).resolve()
required = {
    "catalog_metadata", "catalog_sources", "genes", "gene_identifiers",
    "transcripts", "gene_descriptions", "papers", "paper_local_ids",
    "gene_paper_refs", "gene_annotations", "protein_similarity_hits",
    "transcript_sequences", "gene_reliability_grades",
}
with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
    if conn.execute("pragma integrity_check").fetchone()[0] != "ok":
        raise SystemExit("gene catalog integrity_check failed")
    tables = {row[0] for row in conn.execute(
        "select name from sqlite_master where type='table'"
    )}
    if not required <= tables:
        raise SystemExit(f"gene catalog tables missing: {sorted(required - tables)}")
    row = conn.execute(
        "select schema_version,catalog_version,counts_json "
        "from catalog_metadata where singleton=1"
    ).fetchone()
    if row is None or row[0] != 2 or not json.loads(row[2]):
        raise SystemExit("gene catalog metadata is invalid")
    print(f"schema={row[0]} catalog={row[1]} counts={row[2]}")
PY
test ! -e "$GENE_BUILD_DB-wal"
test ! -e "$GENE_BUILD_DB-shm"
test ! -e "$GENE_BUILD_DB-journal"
```

把已关闭、已验证的单文件数据库发布到新的 immutable 版本目录，再原子替换 `current` symlink。不要覆盖活动
SQLite，也不要删除旧版本，直到新版本完成 HTTP 验收和回滚观察：

```bash
GENE_RELEASE=$(date -u +%Y%m%dT%H%M%SZ)
GENE_ROOT=/srv/gene_catalog
GENE_RELEASE_DIR=$GENE_ROOT/releases/$GENE_RELEASE
GENE_NEXT_LINK=$GENE_ROOT/.current-$GENE_RELEASE
test ! -e "$GENE_RELEASE_DIR"
test ! -e "$GENE_NEXT_LINK"
install -d -o root -g potato-interface -m 0750 \
  "$GENE_ROOT" "$GENE_ROOT/releases" "$GENE_RELEASE_DIR"
install -o root -g potato-interface -m 0640 \
  "$GENE_BUILD_DB" "$GENE_RELEASE_DIR/gene_catalog.sqlite"
ln -s "releases/$GENE_RELEASE" "$GENE_NEXT_LINK"
mv -T "$GENE_NEXT_LINK" "$GENE_ROOT/current"

test "$(stat -c '%U:%G:%a' "$GENE_RELEASE_DIR")" = root:potato-interface:750
test "$(stat -c '%U:%G:%a' "$GENE_RELEASE_DIR/gene_catalog.sqlite")" = \
  root:potato-interface:640
sudo -u potato-interface test -r "$GENE_ROOT/current/gene_catalog.sqlite"
```

默认路径无需环境变量。若站点必须使用其它路径，在 Interface site drop-in 中显式设置
`GENE_CATALOG_DB_PATH`，并保持相同 owner/mode 和只读发布规则：

```ini
Environment=GENE_CATALOG_DB_PATH=/srv/gene_catalog/current/gene_catalog.sqlite
```

### 11. 安装 interface 运行时

`interface/requirements.txt` 只用于维护直接依赖输入，不能用于生产安装。先在 CPython 3.12/Linux x86_64
构建机上按全量 hash lock 准备一个新的 wheelhouse：

```bash
INTERFACE_SOURCE=/srv/potato_agent/interface
INTERFACE_LOCK=$INTERFACE_SOURCE/requirements-py312-linux-x86_64.lock
INTERFACE_WHEELHOUSE_MANIFEST=$INTERFACE_SOURCE/wheelhouse-py312-linux-x86_64.json
INTERFACE_WHEELHOUSE=/var/tmp/potato-interface-wheelhouse-py312-linux-x86_64
INTERFACE_DOWNLOAD_ENV=/var/tmp/potato-interface-download-env-py312

test ! -e "$INTERFACE_WHEELHOUSE"
test ! -e "$INTERFACE_DOWNLOAD_ENV"
install -d -o root -g root -m 0755 "$INTERFACE_WHEELHOUSE"
python3.12 -m venv "$INTERFACE_DOWNLOAD_ENV"
"$INTERFACE_DOWNLOAD_ENV/bin/python" -m pip download \
  --require-hashes --no-deps --only-binary=:all: \
  --dest "$INTERFACE_WHEELHOUSE" -r "$INTERFACE_LOCK"
```

在创建生产 venv 前，核对 interpreter target、lock SHA256 及 wheelhouse 的精确文件名、大小和 SHA256。这个
检查同时拒绝额外文件和 symlink：

```bash
"$INTERFACE_DOWNLOAD_ENV/bin/python" - \
  "$INTERFACE_LOCK" "$INTERFACE_WHEELHOUSE_MANIFEST" "$INTERFACE_WHEELHOUSE" <<'PY'
import hashlib
import json
import pathlib
import platform
import sys

lock_path, manifest_path, wheelhouse = map(pathlib.Path, sys.argv[1:])
target = {
    "implementation": "cp",
    "machine": "x86_64",
    "platform": "linux",
    "python_version": "3.12",
}
if (
    sys.implementation.name != "cpython"
    or sys.version_info[:2] != (3, 12)
    or sys.platform != "linux"
    or platform.machine() != "x86_64"
):
    raise SystemExit("Interface wheelhouse requires CPython 3.12 on Linux x86_64")

manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
if manifest.get("schema_version") != 1 or manifest.get("target") != target:
    raise SystemExit("Interface wheelhouse manifest target is invalid")
if manifest.get("lock") != {"path": lock_path.name, "sha256": digest(lock_path)}:
    raise SystemExit("Interface lock differs from wheelhouse manifest")

items = manifest.get("files")
if not isinstance(items, list):
    raise SystemExit("Interface wheelhouse file inventory is invalid")
expected = {str(item.get("filename") or "") for item in items}
if "" in expected or len(expected) != len(items):
    raise SystemExit("Interface wheelhouse file inventory has invalid names")
actual = {path.name for path in wheelhouse.iterdir()}
if actual != expected:
    raise SystemExit(
        f"Interface wheelhouse inventory differs: "
        f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
    )
for item in items:
    filename = str(item["filename"])
    if pathlib.Path(filename).name != filename:
        raise SystemExit(f"unsafe wheel filename: {filename}")
    path = wheelhouse / filename
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"wheel is not a regular file: {filename}")
    if path.stat().st_size != item.get("size") or digest(path) != item.get("sha256"):
        raise SystemExit(f"wheel size or SHA256 mismatch: {filename}")
print(f"verified {len(items)} Interface wheels for CPython 3.12/Linux x86_64")
PY

chown -R root:root "$INTERFACE_WHEELHOUSE"
chmod -R go-w "$INTERFACE_WHEELHOUSE"
```

全新主机随后只从已验证 wheelhouse 离线安装；使用 `python -m pip`，不要依赖可能保留旧 staging shebang 的
`pip` console script：

```bash
test ! -e /opt/interface-env
python3.12 -m venv /opt/interface-env
/opt/interface-env/bin/python -m pip install \
  --require-hashes --no-index --only-binary=:all: \
  --find-links "$INTERFACE_WHEELHOUSE" -r "$INTERFACE_LOCK"
/opt/interface-env/bin/python -m pip check
/opt/interface-env/bin/python -c \
  'import platform,sys; assert sys.implementation.name == "cpython"; assert sys.version_info[:2] == (3, 12); assert sys.platform == "linux"; assert platform.machine() == "x86_64"'
```

已有 `/opt/interface-env` 时不要在原目录 overlay 或只重跑 `venv`，也不要在临时路径创建 venv 后整体移动到
`/opt/interface-env`：console script 的 shebang 会保留创建时绝对路径。应在维护窗口记录两个主服务的原 active
状态，依次停止 Interface 和 model proxy，把旧目录改名保留为 root-only rollback，然后直接在最终路径
`/opt/interface-env` 按上述 lock/wheelhouse 步骤重建、运行 `python -m pip check`，再依次恢复原本 active 的
model proxy 和 Interface 并完成健康验收；失败时恢复旧目录和原 active 服务。如果同一维护窗口还要执行 Lite
cutover，应先让 cutover 在原服务状态下完成切换和健康验收，再单独重建 venv，不能让 cutover 把人为停服状态
记录为原始状态。生产流程任何位置都不得改回 `pip install -r interface/requirements.txt` 或在线
`pip install --upgrade`。

### 12. 配置本地模型代理

上游模型网关需要兼容 OpenAI API。真实上游 API key 只写入 root-owned
`/var/lib/potato-agent/config/model_proxy.yaml`；每个用户的 Hermes 配置只会包含
`http://127.0.0.1:8765/v1` 和独立随机生成的 `pmp_...` token。旧的可预测 token 不再兼容。

新主机直接初始化 schema v2；已有站点先满足[目录部署前提](#model-catalog-migration)。
真实地址和 key 使用无回显输入写入 root-only 临时文件，不放入命令行或环境变量。以下命令在 root shell
执行，模型与 API 模式应按实际供应商能力填写；初始化不调用供应商验证其可用性。

```bash
export POTATO_AGENT_MAPPING_PATH=/var/lib/potato-agent/config/users_mapping.yaml
export POTATO_MODEL_PROXY_CONFIG_PATH=/var/lib/potato-agent/config/model_proxy.yaml
groupadd --system potato-model-proxy 2>/dev/null || true
useradd --system --gid potato-model-proxy --groups potato-interface \
  --home-dir /nonexistent --shell /usr/sbin/nologin \
  potato-model-proxy 2>/dev/null || true
usermod -a -G potato-interface potato-model-proxy
install -d -o potato-model-proxy -g potato-model-proxy -m 0700 \
  /var/lib/potato-agent/model-proxy

CATALOG_INPUT=$(mktemp /run/potato-model-catalog.XXXXXX)
chmod 0600 "$CATALOG_INPUT"
trap 'rm -f "$CATALOG_INPUT"' EXIT
/opt/interface-env/bin/python - "$CATALOG_INPUT" <<'PYINIT'
import getpass
import os
import sys
import yaml

backend = {
    'model': getpass.getpass('Upstream model name: '),
    'base_url': getpass.getpass('Private upstream API URL: '),
    'api_key': getpass.getpass('Private upstream API key: '),
    'api_mode': getpass.getpass('API mode (codex_responses or chat_completions): '),
}
catalog = {
    'schema_version': 2, 'primary_option_id': 'deep', 'default_option_id': 'fast',
    'backends': {'main': backend},
    'options': {
        'deep': {'display_name': 'Deep', 'backend': 'main', 'reasoning_effort': 'xhigh', 'context_length': 500000},
        'fast': {'display_name': 'Fast', 'backend': 'main', 'reasoning_effort': 'medium', 'context_length': 500000},
    },
}
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
with os.fdopen(fd, 'w') as stream:
    yaml.safe_dump(catalog, stream, sort_keys=False)
PYINIT
/opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py \
  --initialize-from "$CATALOG_INPUT"
/opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py \
  --initialize-from "$CATALOG_INPUT" --apply
rm -f "$CATALOG_INPUT"
trap - EXIT
```

根据实际模型能力调整示例中的推理强度和上下文窗口。输入文件读取遵循私有配置权限检查；签名密钥由工具
生成。初始化拒绝覆盖已有目录或含用户的 mapping；已有站点只能用正常更新流程。

目录记录稳定选项 ID、显示标签、实际模型名、推理强度、上下文窗口以及私有后端引用。实际地址、API key
和目录签名密钥不复制到 mapping 或用户 home。配置完成后验证：

```bash
test "$(stat -c '%U:%G:%a' /var/lib/potato-agent/config/model_proxy.yaml)" = \
  'root:potato-model-proxy:640'
```

打包的 model proxy 和 Interface unit 通过同一个 systemd credential 验证管理员用量查询。该凭据是两个
unit 的必需启动条件，因此全新部署必须在首次启动 model proxy 前创建。它必须独立生成，不得与
任一用户 proxy token 或 Daily Updates token 复用，也不得写入 unit `Environment=`。已有文件属于长期
生产凭据；升级时只校验，不要重新生成或覆盖。

```bash
install -d -o root -g root -m 0700 /etc/potato-agent/credentials
ADMIN_USAGE_CREDENTIAL=/etc/potato-agent/credentials/admin-usage-token
test ! -e "$ADMIN_USAGE_CREDENTIAL"
python3 - "$ADMIN_USAGE_CREDENTIAL" <<'PY'
import os
import secrets
import sys

path = sys.argv[1]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
try:
    os.write(fd, secrets.token_urlsafe(48).encode("ascii"))
finally:
    os.close(fd)
PY
chown root:root "$ADMIN_USAGE_CREDENTIAL"
chmod 0400 "$ADMIN_USAGE_CREDENTIAL"
test "$(stat -c '%U:%G:%a' "$ADMIN_USAGE_CREDENTIAL")" = 'root:root:400'
test "$(stat -c '%s' "$ADMIN_USAGE_CREDENTIAL")" -ge 32
```

安装并启动本地 proxy service：

```bash
install -D -m 0644 /srv/potato_agent/packaging/systemd/potato-model-proxy.service \
  /etc/systemd/system/potato-model-proxy.service
chown root:potato-model-proxy /var/lib/potato-agent/config/model_proxy.yaml
chmod 0640 /var/lib/potato-agent/config/model_proxy.yaml
systemctl daemon-reload
systemctl enable --now potato-model-proxy.service
```

已有 mapped 用户的随机 token 与凭据隔离必须在部署当前版本前完成。安全修复工具
`cleanup_hermes_user_keys.py` 仍可移除用户文件中的意外 key，使用当前目录重建本地代理配置；
它不会转换旧格式目录，也不用于日常切换对话模型。

### 13. 安装 privileged helper

```bash
mkdir -p /usr/local/libexec
install -o root -g root -m 0755 \
  /srv/potato_agent/packaging/libexec/potato-agent-privileged-helper \
  /usr/local/libexec/potato-agent-privileged-helper

cat >/etc/sudoers.d/potato-agent-interface <<'EOF'
potato-interface ALL=(root) NOPASSWD: /usr/local/libexec/potato-agent-privileged-helper *
EOF

chown root:root /etc/sudoers.d/potato-agent-interface
chmod 0440 /etc/sudoers.d/potato-agent-interface
visudo -cf /etc/sudoers.d/potato-agent-interface
```

helper 只暴露 `interface.privileged_helper` 中实现的固定命令集，并以 `python -B` 启动，避免 root helper
在只读部署树中生成 `__pycache__`。发布的
`potato-interface.service` 固定设置
`INTERFACE_PRIVILEGED_HELPER=/usr/local/libexec/potato-agent-privileged-helper`；部署后不得删除或改成直接执行
`python -m interface.privileged_helper`，否则不会匹配上述 sudoers 白名单。

### 14. 安装 systemd service

默认生产 profile 使用 `Secure` Cookie，必须先配置 HTTPS 反向代理，将外部 HTTPS origin 转发到
`127.0.0.1:3000`，并用实际域名验证：

```bash
PUBLIC_ORIGIN=https://agent.example.com
curl -fsS "$PUBLIC_ORIGIN/health" >/dev/null
```

继续创建 Interface 使用的 root-only credential。第 12 节的 `admin-usage-token` 此时必须已存在且通过
owner/mode/长度校验，不要在这里重新生成。session secret 应长期保持稳定；全新部署只生成一次。
Resend key 使用无回显输入，不会进入 unit、argv 或导出的环境变量：

```bash
install -d -o root -g root -m 0700 /etc/potato-agent/credentials
SESSION_CREDENTIAL=/etc/potato-agent/credentials/interface-session-secret
test ! -e "$SESSION_CREDENTIAL"
python3 - "$SESSION_CREDENTIAL" <<'PY'
import os
import secrets
import sys

path = sys.argv[1]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
try:
    os.write(fd, secrets.token_urlsafe(48).encode("ascii"))
finally:
    os.close(fd)
PY

RESEND_CREDENTIAL=/etc/potato-agent/credentials/resend-api-key
test ! -e "$RESEND_CREDENTIAL"
IFS= read -r -s -p 'Resend API key: ' RESEND_KEY
printf '\n'
(umask 077; printf '%s' "$RESEND_KEY" >"$RESEND_CREDENTIAL")
unset RESEND_KEY
chown root:root "$SESSION_CREDENTIAL" "$RESEND_CREDENTIAL"
chmod 0600 "$SESSION_CREDENTIAL" "$RESEND_CREDENTIAL"
test "$(stat -c '%U:%G:%a' /etc/potato-agent/credentials/admin-usage-token)" = \
  'root:root:400'
```

安装经过审计的 unit；非敏感的站点配置放在单独 drop-in：

```bash
install -D -m 0644 /srv/potato_agent/packaging/systemd/potato-interface.service \
  /etc/systemd/system/potato-interface.service
install -d -o root -g root -m 0755 \
  /etc/systemd/system/potato-interface.service.d
cat >/etc/systemd/system/potato-interface.service.d/30-site.conf <<'EOF'
[Service]
Environment=INTERFACE_FILE_BROWSER_MODE=home_and_public_data
Environment=INTERFACE_RUNTIME_IDLE_TIMEOUT_SECONDS=1800
Environment=POTATO_AGENT_MAPPING_PATH=/var/lib/potato-agent/config/users_mapping.yaml
Environment=INTERFACE_AUTH_DB=/var/lib/potato-agent/data/interface.db
Environment=INTERFACE_ARCHIVE_DB=/var/lib/potato-agent/data/archive.db
Environment=INTERFACE_CHAT_SHARE_DB=/var/lib/potato-agent/data/chat_shares.db
Environment=INTERFACE_FEEDBACK_DB=/var/lib/potato-agent/data/feedback.db
Environment=INTERFACE_TUI_GATEWAY_PYTHON=/opt/potato-hermes-lite/current/venv/bin/python3
Environment=SPATIAL_VIEWER_DATA_ROOT=/srv/spatial_data/current
Environment=WGCNA_DATABASE_URL=postgresql:///potato_wgcna?host=/var/run/postgresql
Environment=BULK_RNASEQ_DB_PATH=/srv/bulk_rnaseq/current/bulk_rnaseq.sqlite
Environment=GENE_CATALOG_DB_PATH=/srv/gene_catalog/current/gene_catalog.sqlite
Environment=PAN_GENOME_DB_PATH=/srv/pan_genome/current/pan_genome.sqlite
Environment="INTERFACE_MAIL_FROM=Potato Agent <noreply@mail.example.com>"
Environment=INTERFACE_MAIL_REPLY_TO=support@example.com
EOF
chown root:root /etc/systemd/system/potato-interface.service.d/30-site.conf
chmod 0644 /etc/systemd/system/potato-interface.service.d/30-site.conf
systemctl daemon-reload
```

仅当无域名测试服务器已经由 owner 明确接受明文传输风险时，增加下面的高优先级站点 drop-in，并把占位值
替换为该服务器实际对外的 LAN IPv4。地址只存在于 root 管理的站点配置，不写入源码或 packaged unit；使用
`INTERFACE_BIND_HOST` 支持逗号分隔的多个明确 IPv4 地址，每个地址都应属于本站已批准的监听接口。

```bash
cat >/etc/systemd/system/potato-interface.service.d/90-site-insecure-http.conf <<'EOF'
[Service]
Environment=INTERFACE_ALLOW_INSECURE_HTTP=true
Environment=INTERFACE_BIND_HOST=REPLACE_WITH_SERVER_LAN_IPV4
Environment=INTERFACE_SESSION_COOKIE_SECURE=false
ExecStart=
ExecStart=/opt/interface-env/bin/python -m interface.serve --port 3000
EOF
chown root:root /etc/systemd/system/potato-interface.service.d/90-site-insecure-http.conf
chmod 0644 /etc/systemd/system/potato-interface.service.d/90-site-insecure-http.conf
systemctl daemon-reload
```

`ExecStart` 重置只用于覆盖旧部署可能遗留的硬编码 listener；实际地址始终由站点级
`INTERFACE_BIND_HOST` 提供。后续 cutover 会保留并验证这组高优先级配置。

HTTP profile 不得通过把 `INTERFACE_ENVIRONMENT` 改成 `development` 实现；服务必须继续加载 production 的
secret、credential、保留策略和权限检查。由于密码、session Cookie、聊天正文和上传内容都会以明文经过网络，
只能在可信隔离网络使用。部署后逐个验证批准的监听地址与来源网段，并确认其余接口不提供 `3000/tcp`。现有主机防火墙应按接口和来源限制访问。

站点已启用 UFW 时，先把两个占位值替换为现场值，再添加限定规则并复核默认入站策略；不要执行不带
interface/source 限制的 `ufw allow 3000/tcp`：

```bash
LAN_INTERFACE=REPLACE_WITH_LAN_INTERFACE
TRUSTED_CIDR=REPLACE_WITH_TRUSTED_CIDR
ufw allow in on "$LAN_INTERFACE" from "$TRUSTED_CIDR" \
  to any port 3000 proto tcp
ufw status verbose
ufw status numbered
ufw show listening
```

正式域名和 HTTPS 入口就绪后，删除 `90-site-insecure-http.conf`，重新加载 systemd 并重启 Interface，即可
恢复 packaged unit 的 loopback + Secure 默认 profile。

注册流程和公开 Feedback 都通过 Resend HTTPS API 发送邮件。`INTERFACE_MAIL_FROM` 必须使用已验证域名下的
地址；Resend credential 或发件地址无效时，发送接口会失败。Feedback 收件人固定在
`interface/mailer.py`，当前为 `jiayuxin@ynnu.edu.cn`；站点 drop-in 不再配置第二套收件人。不要把
credential 的内容复制到 drop-in。

会话归档调度仍每天 03:00 运行，但默认只处理超过 `99999` 天未活跃的会话，即默认
不开启常规自动会话归档。该阈值由 `INTERFACE_ARCHIVE_RETENTION_DAYS` 调整；未经 owner 明确要求，
不得将其降低。归档正文默认只保留 30 天，由 `INTERFACE_ARCHIVE_STORAGE_RETENTION_DAYS`
调整。生产 unit 明确固定为 `99999` 和 `30`，两个值都必须至少为 `1`，且含义不同。

启用服务：

```bash
systemctl daemon-reload
systemctl enable --now potato-interface.service
systemctl status potato-interface.service
```

Interface 首次启动会在 `INTERFACE_FEEDBACK_DB` 创建 `feedback.db`；升级旧版本时会在事务中补齐缺少的列，
不需要手工运行 SQLite DDL。该数据库保存明文反馈正文和可选联系邮箱、投递状态、Resend ID 与时间戳，默认保留
30 天；不保存客户端 IP。文件应为 `potato-interface:potato-interface 0600`，父目录保持 `0700`。

#### 聊天分享（默认启用）

聊天分享在未设置 `INTERFACE_CHAT_SHARING_ENABLED` 时默认开启。正式账号可以为已经保存且当前不在运行中的聊天
创建链接；接收者须登录正式账号后导入。链接没有未登录公开预览。需要全站临时停用时，
在 site drop-in 中显式设置 `Environment=INTERFACE_CHAT_SHARING_ENABLED=false` 并重启 Interface；停用只隐藏入口并
拒绝创建/导入 API，不删除现有记录，重新启用后尚未过期且未失效的链接会恢复可用。

生产必须显式设置
`INTERFACE_CHAT_SHARE_DB=/var/lib/potato-agent/data/chat_shares.db`。Interface 会自动创建或迁移 schema；父目录必须
保持 `potato-interface:potato-interface 0700`，数据库及 `-wal`、`-shm`、`-journal` sidecar 必须为 `0600`。
数据库包含不可变聊天快照、owner/source 标识、接收者 receipt、限流事件和 token 的 SHA-256 哈希，不能放入
公开静态目录、用户 home、源码树或部署日志，也不能授予普通 mapped 用户读取权限。

运行契约如下：

- 快照只包含页面可见且已经完成的 `user`/`assistant` 文本；分享记录还会保存经过字符清理和私有路径脱敏的
  源标题，空标题回退为首条可见用户消息。消息 ID、原时间戳、推理内容、tool call、进度、文件和附件元数据
  不会进入快照。导入会生成新的会话 ID、消息 ID 和时间戳，标题使用 `原标题 (shared)`（重名时递增编号），
  并成为接收账号自己的独立副本；分享者看不到接收者身份，也不能撤回已经导入的副本。
- 链接固定 7 天过期，每个链接最多由 100 个不同账号领取；接收者计数单调增加，删除接收账号或导入副本不会
  释放名额。正式账号每小时最多创建 10 个链接、同时最多保留 20 个有效链接；每个接收身份每小时最多导入
  20 个不同链接。上述限额是应用常量，不通过站点环境变量扩大。
- bearer token 只在创建响应中返回一次，数据库不保存明文。创建、导入和错误响应使用 `no-store`，反向代理也
  不得缓存这些 API；应用、代理、审计和故障报告均不得记录 URL fragment、token、快照正文或导入正文。
- 删除或自动归档源聊天会先撤销并清空尚未导入的分享快照，再删除 Hermes 会话；活动 lifecycle claim 会在每个
  compression lineage 删除前续租，阻止并发创建。成功后转为 1 小时 tombstone，失败只回滚本次 claim；崩溃
  遗留 claim、source/owner/recipient tombstone 和过期链接由启动清理及每小时后台任务回收。不要手工删除这些
  协调记录或绕过分享清理直接删除源会话。
- 删除已导入的目标聊天会保留已使用名额，同一账号再次打开链接不会重新创建副本。正式账号注销、系统托管用户
  deprovision 和历史临时账号清理都必须先清理该身份的分享 ownership/receipt，再删除认证记录或 Linux 用户；
  运维脚本应使用与 Interface 相同的 `INTERFACE_CHAT_SHARE_DB`。

`chat_shares.db` 必须纳入 Interface 私有状态备份。在线 WAL 数据库不能只复制主文件，应在停止写入方后备份，
或使用 SQLite backup API 生成一致性快照并执行 `PRAGMA integrity_check`。恢复归档聊天时，
`restore_archived_chats.py --apply` 默认探测该数据库并将其纳入恢复前备份；非默认路径必须显式传 `--share-db`。
该脚本要求 Interface 和受影响 Hermes services 已停止，并只在 Hermes 会话与 display transcript 都恢复成功后
清除对应 source tombstone，使恢复后的聊天可以重新创建链接。

#### Daily Updates（需单独部署）

Daily Updates 不是只需同步一个 SQLite 的静态数据集。同步源码、重建 Interface venv 或执行 Lite cutover
都不会在新主机上自动创建采集账号、安装定时任务或配置模型代理凭据；只复制数据库只能让前端读取已有内容，
不能产生后续的每日更新。

当前统一数据库及生产目标路径均为：

```text
/srv/daily_updates/data/daily_updates.sqlite
```

首次在生产主机启用时还必须完成以下站点设置：

- 创建 `potato-daily-updates` 系统用户、同名数据组和 `/srv/daily_updates` 权限结构；数据库使用
  `potato-daily-updates:potato-daily-updates 0640`。
- 创建 root-only 的 `daily-updates-model-proxy-token` systemd credential，并让 collector 与 model proxy
  加载同一个 credential；真实上游模型 key 仍只保留在 `model_proxy.yaml`。
- 配置 NCBI 要求的 `DAILY_UPDATES_PUBMED_EMAIL`；NCBI API key 可选，但只能通过独立 systemd
  credential 提供。
- 安装 `potato-daily-updates.service`、`potato-daily-updates.timer`、Interface 数据组 drop-in 和 model proxy
  credential drop-in；确认主机可访问 PubMed，collector 可访问本地模型代理。
- 依次重启 model proxy 和 Interface，手动成功运行一次 collector，再启用每天 `08:00 Asia/Shanghai`
  执行且支持宕机补跑的 timer。

完整命令、权限验收和回滚步骤见
[`interface/DAILY_UPDATES.md`](interface/DAILY_UPDATES.md)。从本服务器向另一台生产服务器同步已经生成的统一
SQLite 时，应先按该文档生成一致性快照，再传输快照；不要在线直接复制正在写入的数据库或其 journal。
目标端应先停止 collector，将快照校验后原子发布到上述路径，再恢复服务。同步统一数据库时跳过旧 Knowledge
Hub 三库迁移步骤。

对外开放前核对安全边界中的宿主进程可见性要求，并按第 6.8 节从网页检查任务和浏览器。

访问地址：

```text
https://agent.example.com/lite
http://<server-address>:3000/lite  # 仅限显式 HTTP profile
```

显式 HTTP profile 上线后，必须使用新的无痕浏览器 profile 从实际 HTTP origin 验收：完成登录后刷新页面仍保持
认证；DevTools 的 Application/Cookies 中 `potato_interface_token` 应为 `Secure=false`、`HttpOnly=true`、
`SameSite=Lax`、`Path=/`；Console 的 `document.cookie` 不得包含该名称；退出登录并刷新后必须回到未认证状态。
不要复制、截图或输出 Cookie 值及完整 `Set-Cookie` header。还要分别从允许的 LAN 客户端和非授权接口/来源
测试可达与不可达，不能只做服务器本机 curl。

### 15. 创建用户

网站提供正式账号注册和登录。Quick Start 临时账号的创建、登录和任务入口均已关闭。也可通过以下命令创建系统托管的 Linux 用户和网页账号。

```bash
/opt/interface-env/bin/python /srv/potato_agent/provision_interface_user.py \
  alice alice@example.com
```

把已有 Linux 用户绑定为网页账号：

```bash
/opt/interface-env/bin/python /srv/potato_agent/bind_existing_linux_user.py \
  alice alice@example.com --linux-user alice
```

两个脚本默认通过 `getpass` 无回显读取并再次确认网页登录密码。非交互开通只能使用 root-readable 私有普通
文件的 `--password-file`，或从受控 pipe 读取一次的 `--password-stdin`；不要把密码放在位置参数、argv、
环境变量或 shell history 中。用户本地 Hermes API key 和 model proxy token 均由脚本随机生成，不接受命令行
传入的用户级 API key；per-user API key 使用独立的 256-bit 随机值。

创建或绑定用户会写入映射、创建网页登录记录、安装该用户的 Hermes runtime 文件，并创建该用户的
systemd unit。安装 runtime 文件时会在用户 home 下创建 `public_data` 软链接，指向
`/mnt/data/public_data`；共享数据目录的读写权限由该目录自身权限控制，开通流程不会修改它。
Hermes service 默认保持 disabled，用户进入 workspace 时再按需启动。

### 16. 启用管理员监控页面

`/admin` 使用 `role=admin` 的正式 Interface 账号登录。监控视图只读，用量统计覆盖 model proxy 已完整消费的成功响应。CPU、内存和负载在进程内采样，用户 home 占用量每日写入 Interface auth DB。同一页面的公告表单允许管理员发布、修改和撤回站点公告。[公告管理](interface/ANNOUNCEMENTS.md)

安装 credential/unit、修改 sudoers、晋升首个管理员、重启两个主服务以及启用 timer 都是独立的
生产变更，必须获得 owner 批准。对旧部署升级时，应先按第 12 节创建并校验
`admin-usage-token`，然后才能运行会安装新 model proxy/Interface unit 的 cutover；cutover 不会安装或
启用 storage snapshot timer。

首次启用前，使用 SQLite backup API 分别备份
`/var/lib/potato-agent/data/interface.db` 和
`/var/lib/potato-agent/model-proxy/usage.db`，并对两个备份执行 `PRAGMA integrity_check`。备份目录必须是
root-only，不能在读取原数据库的同时用 `cp` 复制 WAL 模式下的单个主文件。同时确认 auth DB 父目录为
`potato-interface:potato-interface 0700`、数据库及 sidecar 为 `0600`，model proxy 状态目录为
`potato-model-proxy:potato-model-proxy 0700`、`usage.db` 为 `0600`。

先验证并安装每日存储快照 unit，暂不启用 timer：

```bash
systemd-analyze verify \
  /srv/potato_agent/packaging/systemd/potato-storage-snapshot.service \
  /srv/potato_agent/packaging/systemd/potato-storage-snapshot.timer
install -D -o root -g root -m 0644 \
  /srv/potato_agent/packaging/systemd/potato-storage-snapshot.service \
  /etc/systemd/system/potato-storage-snapshot.service
install -D -o root -g root -m 0644 \
  /srv/potato_agent/packaging/systemd/potato-storage-snapshot.timer \
  /etc/systemd/system/potato-storage-snapshot.timer
systemctl daemon-reload
```

从已创建的正式账号中选择管理员。`LOGIN` 替换为实际用户名或邮箱；命令会拒绝临时账号，并在
角色变更时撤销该账号的旧浏览器会话：

```bash
/opt/interface-env/bin/python /srv/potato_agent/manage_interface_users.py \
  set-role LOGIN admin
/opt/interface-env/bin/python /srv/potato_agent/manage_interface_users.py \
  show LOGIN
```

按 model proxy、Interface 的顺序重启并验收健康端点。未带管理员 credential 的内部用量请求必须被拒绝：

```bash
systemctl restart potato-model-proxy.service
curl -fsS http://127.0.0.1:8765/healthz | python3 -m json.tool >/dev/null
test "$(curl -sS -o /dev/null -w '%{http_code}' \
  'http://127.0.0.1:8765/internal/admin/usage/aggregate?start_at=0&end_at=1')" = 401
systemctl restart potato-interface.service
curl -fsS http://127.0.0.1:3000/health | python3 -m json.tool >/dev/null
```

先手动成功运行一次快照。用 `journalctl` 人工确认日志只包含 candidates/saved/errors 等聚合计数，不包含
用户名或 home 路径，然后再启用每天 `04:00 Asia/Shanghai` 执行且支持宕机补跑的 timer：

```bash
systemctl start potato-storage-snapshot.service
systemctl --no-pager --full status potato-storage-snapshot.service
journalctl -u potato-storage-snapshot.service -n 20 --no-pager
systemctl enable --now potato-storage-snapshot.timer
systemctl list-timers potato-storage-snapshot.timer --no-pager
```

使用新的无痕浏览器 profile 访问 `https://agent.example.com/admin`，验证管理员能访问，普通正式用户和未登录访客不能访问。HTTPS profile 的 `potato_admin_token` 必须为 `Secure=true`、`HttpOnly=true`、`SameSite=Strict`、
`Path=/admin`；经 owner 批准的显式 HTTP profile 只将 `Secure` 改为 `false`。不要复制、截图或输出 Cookie
值。当反向代理不在 loopback 上时，只把实际代理网段写入站点 drop-in 的
`INTERFACE_ADMIN_TRUSTED_PROXIES`；不得使用无限制的公网网段，否则登录限流的客户端 IP 边界会失效。

停用管理员监控时，先执行 `systemctl disable --now potato-storage-snapshot.timer`，再恢复上一版代码和 unit，按
model proxy、Interface 顺序重启。新增的 auth DB 表可以保留，旧版会忽略；只在完整性或迁移验收
失败时恢复数据库备份。只要任一已安装 unit 仍引用 `admin-usage-token`，就不得删除该 credential。
补充的安全边界和故障模式见 [`interface/ADMIN_OBSERVABILITY.md`](interface/ADMIN_OBSERVABILITY.md)。

### 16.1 两阶段用户文件保留

代码发布只包含清理程序、只读管理员状态页和 unit 模板。Lite cutover 不创建 history/state 目录，
不安装或启用 `potato-user-data-retention.timer`，也不修改 `/srv`、systemd 或任何用户 home。
以下操作都是 owner 单独批准的生产变更。

每个受管文件系统先创建同盘、root-only 的 history root。状态目录允许 Interface 组只穿越并读取
`status.json`；journal、manifest、授权与恢复资料不得放入可读子目录。示例路径必须替换为实际路径：

```bash
install -d -o root -g root -m 0700 /mnt/potato-users/.potato-user-history
install -d -o root -g potato-interface -m 0750 /var/lib/potato-agent/retention
install -d -o root -g potato-interface -m 0750 /run/potato-agent/user-lifecycle
install -D -o root -g root -m 0600 \
  /srv/potato_agent/packaging/user-data-retention.yaml.example \
  /etc/potato-agent/user-data-retention.yaml
```

编辑配置中的 UUID、mountpoint、允许 home 基目录和同盘 history root，保持 `mode: preview`。
首次验证和预览不会 rename、rmdir、unlink 或 purge：

```bash
/opt/interface-env/bin/python -B -m interface.user_data_retention validate
/opt/interface-env/bin/python -B -m interface.user_data_retention preview
```

直接运行 CLI 的 preview 不会继承 systemd service 的 seccomp 和文件系统沙箱，因此不能替代 unit
运行时兼容性验证。尤其不要为该 service 启用 `RestrictSUIDSGID=true`：在当前 systemd 255 环境中，
该选项会连只读的 `openat2(2)` 一并以 `ENOSYS` 拒绝，而清理程序必须使用
`openat2(RESOLVE_BENEATH|RESOLVE_NO_SYMLINKS|RESOLVE_NO_XDEV)` 做逐文件重新校验，不能降级。
表现为 timer 正常触发、service 退出码为 0，但 run 为 `partial` 且全部用户报告
`journal_error`；这不代表 SQLite journal 损坏。

安装 unit 前，必须在使用相同 systemd/kernel 的目标机或预发布机上，以装有 pytest 和 Interface
依赖的测试 Python 执行 transient systemd 集成探针。该测试读取模板中的实际 `[Service]` hardening
属性，只打开仓库内的清理模块并调用 `openat2`/`statx`，不会扫描、移动或删除用户文件：

```bash
sudo env POTATO_RUN_SYSTEMD_INTEGRATION=1 \
  /path/to/test-venv/bin/python -m pytest -q \
  interface/test_user_data_retention.py \
  -k retention_systemd_sandbox_allows_required_syscalls
```

探针必须通过；skip、`ENOSYS` 或其他失败都不得继续安装或启用 timer。常规非 root 测试默认跳过
该探针，设置了 `POTATO_RUN_SYSTEMD_INTEGRATION=1` 却不是 root 或 systemd 不可用时则明确失败。

检查状态和聚合日志不含 home 或归档路径后，只安装模板并启用 preview timer。它固定在
`05:00 Asia/Shanghai`，位于 04:00 存储快照之后：

```bash
systemd-analyze verify \
  /srv/potato_agent/packaging/systemd/potato-user-data-retention.service \
  /srv/potato_agent/packaging/systemd/potato-user-data-retention.timer
install -D -o root -g root -m 0644 \
  /srv/potato_agent/packaging/systemd/potato-user-data-retention.service \
  /etc/systemd/system/potato-user-data-retention.service
install -D -o root -g root -m 0644 \
  /srv/potato_agent/packaging/systemd/potato-user-data-retention.timer \
  /etc/systemd/system/potato-user-data-retention.timer
systemctl daemon-reload
systemctl enable --now potato-user-data-retention.timer
```

至少观察七次完整 `preview/ok` 日跑并完成用户通知后，才能把配置原子更新为 root:root 0600 的
`mode: enforce`，在 24 小时内基于相同策略的完整 preview 执行双门授权，并在维护窗口手工运行：

```bash
/opt/interface-env/bin/python -B -m interface.user_data_retention preview
/opt/interface-env/bin/python -B -m interface.user_data_retention authorize-enforce --confirm
systemctl start potato-user-data-retention.service
```

首次 enforce 后用一次性测试账号完成归档和 `restore --origin ORIGIN --run RUN [--path RELATIVE]`
演练；不得使用 `potato_agent`。同盘 stage 不释放空间，只有 30 天后的 purge 才释放空间，且没有
磁盘紧张提前删除机制。回滚时先禁用 timer、把配置切回 preview 并执行
`revoke-enforce`；history 和 journal 不随代码回滚删除。

### 16.2 公开 Dashboard

Dashboard 随 Interface 部署，无需登录；`Admin sign in` 跳转现有 `/admin`，继续使用管理员认证。
本节适用于首次发布 Dashboard，以及后续仅修改其统计或页面的增量发布。它不需要独立服务、定时任务、
前端构建、新 Python 依赖或 Dashboard 专用数据库迁移，也不需要构建或切换 Hermes Lite release。

#### 依赖与发布范围

用量链路为：浏览器请求 `/api/dashboard/usage`，Interface 使用内部 credential 查询 model proxy 的
`/internal/admin/usage/daily`，再按现有 admin 用户目录筛选并汇总。部署前确认：

- 第 12、14 节的 model proxy 和 Interface 已正常运行，两者加载同一个 `admin-usage-token` credential；
  默认内部地址为 `http://127.0.0.1:8765`，Interface 如已配置 `POTATO_ADMIN_USAGE_BASE_URL`，沿用该地址。
  复用现有 credential，无需新增或轮换密钥；内部接口不通过公网反向代理发布。
- 现有 auth DB、admin schema 和历史用户目录已初始化；保留 `user_usage_identities` 中已清理临时用户的记录。
  从尚无 admin 统计的旧版本升级时，先完成第 16 节所述基础升级，并确认 Interface 启动时的
  `principal_catalog_v1` 对账完成。公开 Dashboard 本身不要求晋升管理员或启用存储快照 timer。
- `POTATO_MODEL_PROXY_USAGE_DB` 指向现有专用用量库，由 model proxy 读取；Interface 只通过内部 API 取统计，
  不应获得该数据库的直接读取权限。统计使用固定的 `Asia/Shanghai` 时区，无需修改宿主时区。

首次发布必须包含同一审查版本的以下文件及其依赖，不能只复制 `static/dashboard/`：

| 范围 | 文件与资源 |
| --- | --- |
| Interface 后端 | `interface/app.py`、`interface/dashboard_api.py`、`interface/admin_usage_client.py` |
| Model proxy 统计 | `interface/model_proxy.py`、`interface/token_usage_store.py` |
| Dashboard 页面 | 完整 `interface/static/dashboard/`，包含 PotatoOmics 更新 JSON |
| 共用页面资源 | `interface/static/genes/styles.css`、`interface/static/background.png`、`interface/static/favicon.png`、`interface/static/shared/` 中的导航、导航图标、公告与 Feedback 资源 |
| 公共入口与 Agent 更新 | 同版公共页面的导航接入改动，以及 `interface/static/lite/update-notes.json`；以审查后的变更清单为准 |

在已批准的维护窗口内，从审查后的 staging 按文件清单发布到 `/srv/potato_agent`，保留现有 owner/mode，
备份被替换的代码并记录校验和；遵守下文“升级已有部署”的状态隔离要求。首次发布或修改两侧 Python 代码后，
先重启 model proxy 并确认健康，再重启 Interface。模型请求和正在进行的网页会话可能受到重启影响。
下面的命令在代码同步完成后执行；`INTERFACE_HTTP_ORIGIN` 使用“验证”章节从实际绑定地址推导的值：

```bash
systemctl restart potato-model-proxy.service
curl -fsS http://127.0.0.1:8765/healthz | python3 -m json.tool >/dev/null
systemctl restart potato-interface.service
curl -fsS "$INTERFACE_HTTP_ORIGIN/health" | python3 -m json.tool >/dev/null
```

后续只修改 HTML/CSS/JS 或更新 JSON 时，同步相应静态文件即可，无需重启服务；修改 CSS/JS 时同步更新
引用页面的资源版本参数。共用导航的修改须连同所有引用页面发布。回滚时恢复本次发布前的配套代码，
Python 代码回滚后按上述顺序重启；Dashboard 没有需要回滚的数据迁移，不覆盖运行中的数据库或 credential。

#### 发布验收

使用无 Cookie 的请求检查实际对外入口，不能仅凭本机端口正常就认定域名已发布。以下示例中将
`PUBLIC_ORIGIN` 替换为站点实际地址；显式 HTTP profile 使用已批准的 `http://<server-address>:3000`。
内部接口检查在服务器本机执行，预期未认证返回 `401`：

```bash
PUBLIC_ORIGIN=https://agent.example.com
curl -fsS "$PUBLIC_ORIGIN/dashboard" >/dev/null
curl -fsS "$PUBLIC_ORIGIN/static/dashboard/potato-omics-updates.json" | python3 -m json.tool >/dev/null
curl -fsS "$PUBLIC_ORIGIN/static/lite/update-notes.json" | python3 -m json.tool >/dev/null
curl -fsS "$PUBLIC_ORIGIN/api/dashboard/usage" | python3 -c '
import json, sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

data = json.load(sys.stdin)
today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
fields = {"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}
assert set(data) == {"status", "time_zone", "start_date", "through_date", "days"}
assert data["status"] == "available", "Dashboard usage is unavailable"
assert data["time_zone"] == "Asia/Shanghai"
assert data["start_date"] == (today - timedelta(days=30)).isoformat()
assert data["through_date"] == (today - timedelta(days=1)).isoformat()
assert len(data["days"]) == 30
for offset, day in enumerate(data["days"]):
    assert set(day) == fields | {"date", "total_tokens"}
    assert day["date"] == (today - timedelta(days=30-offset)).isoformat()
    assert all(type(day[key]) is int and day[key] >= 0 for key in fields | {"total_tokens"})
    assert day["total_tokens"] == sum(day[key] for key in fields)
print("Dashboard usage: available; 30 complete days; public fields verified")
'
test "$(curl -sS -o /dev/null -w '%{http_code}' \
  'http://127.0.0.1:8765/internal/admin/usage/daily?start_at=0&end_at=1')" = 401
```

再用桌面和手机浏览器确认匿名访问、7/30 天切换、图表悬停/键盘聚焦/触摸、两栏独立 `More` 和内部滚动条、
共用导航、公告与右下角 Feedback，以及 `Admin sign in` 跳转；同时按第 16 节验证 admin 权限未放宽。
代码发布前在独立测试环境、仓库根目录运行相关回归；浏览器测试需要 Playwright/Chromium，且使用模拟用量，
不能代替上面的实际数据链路验收：

```bash
python -m pytest interface/test_dashboard.py interface/test_token_usage_store.py \
  interface/test_model_proxy.py interface/test_admin_proxy_usage.py \
  interface/test_admin_api.py interface/test_admin_store.py \
  interface/test_about_feedback.py interface/test_announcement.py interface/test_lite_daily_updates.py
POTATO_DASHBOARD_BROWSER_TESTS=1 POTATO_NAVIGATION_BROWSER_TESTS=1 \
  python -m pytest interface/test_dashboard_browser.py interface/test_navigation_browser.py
```

可通过 `POTATO_PLAYWRIGHT_EXECUTABLE` 指定已有 Chromium，使用 `POTATO_DASHBOARD_SCREENSHOTS` 和
`POTATO_NAVIGATION_SCREENSHOTS` 保留验收截图。

#### 缓存与更新记录维护

- 用量按每个 Interface 进程的北京时间日期缓存，次日首个请求重新汇总截至昨日的 30 个完整自然日；
  7/30 天切换由前端对同一数据求和，不会触发不同范围的数据库查询。历史数据或用户目录修正后，已成功缓存的
  当日结果通常要等下一个北京时间自然日才刷新；重启 Interface 也会清空缓存，但应安排维护窗口。
- 数据源故障时 API 仍可能返回 HTTP `200`，但正文为 `status: unavailable`、`days: null`，页面显示
  `Unavailable`。因此健康检查必须检查正文；成功查询的空窗口才显示零。失败后服务器冷却 60 秒再接受重试，
  可见页面也每分钟刷新。排查两侧代码版本、内部地址、credential、用量库及用户目录，不将缺失库重建为空库。
- PotatoOmics 更新仅维护 `interface/static/dashboard/potato-omics-updates.json`；顶层 `updates` 为数组，
  每项包含字符串 `version`、`date`、`title`、`summary` 和字符串数组 `items`，`source_commits` 保留溯源且不在
  页面展示。沿用 `YYYY-MM-DD-NNN` 递增版本及英文日期格式（如 `September 8, 2026`）；前端按版本、日期倒序
  排列并以纯文本渲染，不读取 Git。发布前用 `python3 -m json.tool` 检查 JSON，并验证浏览器展示。
- Potato Agent 更新直接读取 `interface/static/lite/update-notes.json`，保持单一数据源；修改其版本会影响 Lite
  现有更新提示，不能为 Dashboard 另造一份。两类更新独立加载，某类失败只影响该栏；它们与 PubMed
  Daily Updates worker 无依赖关系。
- 验收用量总数时计入 API 返回的缓存写入量。

## 升级已有部署

自动 Lite cutover 只支持状态边界已经稳定的生产环境。开始前必须同时满足：

- mapping 位于 `/var/lib/potato-agent/config/users_mapping.yaml`，Interface 数据库位于
  `/var/lib/potato-agent/data/`，且 systemd 实际使用这些路径；
- 每个 mapped 用户的 `HERMES_HOME` 和 workdir 都在源码树外；
- mapping 至少包含一个用户，全部 mapped unit 已存在，`/usr/local/bin/hermes` 是 symlink；
- cutover backup 文件系统有足够空间，并接受脚本在停写后生成的、带完成标记的可恢复数据备份；不能把状态
  指纹当作备份。

`feedback.db` 会保存明文反馈正文和可选联系邮箱，`chat_shares.db` 会保存聊天分享快照和导入 receipt。cutover
的 scoped backup 包含 `chat_shares.db`，不包含本次范围外的 `feedback.db`；需要保留反馈时必须另行生成一致性
私有备份。所有备份目录只能由 root 读取；当前不做自动保留期清理，由管理员人工删除确认过期的备份，且不能
因长期遗留备份而绕过应用内的数据保留和失效规则。

如果 mapping、任一 Interface DB 或其 WAL/SHM 仍在 `/srv/potato_agent`，或者新旧位置同时存在状态，这属于
单独的旧状态迁移。应在
维护窗口记录原 active 服务、确认所有写入方已停止，使用 SQLite backup API 先生成并校验完整私有 staging，
再把 mapping 和全部数据库作为一个受控事务发布；任何失败都必须撤销新路径/drop-in 并恢复原 active 集合。
完成迁移、Web 验收和独立回滚验证后，才能继续下面的 Lite cutover。

不要对已有生产重复“全新部署”中的 `rsync --delete`，也不要直接把 dirty checkout 覆盖到
`/srv/potato_agent`。

### 1. 核对升级前提

- 在维护窗口前核对第 6.9 节模型目录、各账号随机 proxy token、两个服务身份、systemd credentials 和固定 privileged helper。旧站点尚未完成凭据隔离或 schema 迁移时，使用对应版本的迁移手册，并先备份映射、凭据、模型目录、用户配置和相关数据库。[旧站点迁移步骤](docs/YNNU_MODEL_UPGRADE.md)
- 保留现有 session secret，只有明确轮换时才更换。若旧凭据曾暴露，按该站点的凭据撤销与轮换流程处理。升级前确认站点能从独立备份恢复归档正文和分享快照，第 6.6 节列出了 cutover 备份的范围。
- 已启用网页隔离且只升级浏览器连接或 DNS 修复的站点，按第 6.8 节更新外部文件、回收浏览器实例并完成网页验收。首次启用隔离还需要更新映射、Interface 和用户网关。

#### 宿主进程可见性

普通登录用户在默认 procfs 上可以读取其它 UID 的部分进程 metadata 和 argv。每用户 systemd unit 中的
`ProtectProc=invisible`/`ProcSubset=pid` 只改变该 unit 自己看到的 mount namespace，不能保护普通用户从宿主
shell 访问 `/proc`。“安全边界”的第 12 项使用宿主 `hidepid=2` 保护跨 UID 的进程信息，这也适用于 SSH。先用 `findmnt -no OPTIONS /proc` 核对目标主机。仅在部署这项宿主策略的维护窗口执行下面的挂载变更。第 6.8 节的网页浏览器修复无需重新挂载宿主 `/proc`。

```bash
PROC_BACKUP=/var/backups/potato-agent/proc-hardening/$(date -u +%Y%m%dT%H%M%SZ)
install -d -o root -g root -m 0700 "$PROC_BACKUP"
cp -a /etc/fstab "$PROC_BACKUP/fstab"
findmnt -no SOURCE,FSTYPE,OPTIONS /proc >"$PROC_BACKUP/proc-before.txt"
test "$(findmnt -no FSTYPE /proc)" = proc
```

先盘点监控、EDR、备份和容器服务是否确实需要查看其它 UID 的进程。默认不设例外；确有兼容性要求时，创建
专用 system group `potato-proc-inspectors`，在 mount option 中使用它的数字 `gid`，并且只把经过审查的系统
服务账号加入该组。`potato-interface`、`potato-model-proxy`、所有 mapped Hermes 用户和普通登录用户都不能
加入；服务账号加组后必须重启对应服务才能获得新 supplementary group。

先做临时 remount 和兼容性验收，尚不要编辑 `/etc/fstab`。无例外时使用第一组 options；只有确需例外时才用
第二组：

```bash
PROC_MOUNT_OPTIONS=nosuid,nodev,noexec,hidepid=2

# 仅在已审查的系统服务确需跨 UID 查看进程时使用：
# groupadd --system potato-proc-inspectors 2>/dev/null || true
# PROC_INSPECT_GID=$(getent group potato-proc-inspectors | cut -d: -f3)
# test -n "$PROC_INSPECT_GID"
# PROC_MOUNT_OPTIONS=nosuid,nodev,noexec,hidepid=2,gid=$PROC_INSPECT_GID

mount -o "remount,rw,$PROC_MOUNT_OPTIONS" /proc
findmnt -no OPTIONS /proc | tr ',' '\n' | grep -Eq '^hidepid=(2|invisible)$'
systemctl is-active --quiet potato-model-proxy.service
systemctl is-active --quiet potato-interface.service
INTERFACE_BIND_HOSTS=$(systemctl show potato-interface.service --property=Environment --value |
  tr ' ' '\n' | sed -n 's/^INTERFACE_BIND_HOST=//p')
test -n "$INTERFACE_BIND_HOSTS"
IFS=',' read -r -a INTERFACE_HEALTH_HOSTS <<<"$INTERFACE_BIND_HOSTS"
for host in "${INTERFACE_HEALTH_HOSTS[@]}"; do
  curl -fsS "http://$host:3000/health" >/dev/null || exit 1
done
```

部分 util-linux 版本会把数值 `hidepid=2` 规范化显示为等价的 `hidepid=invisible`；上面的验收同时接受两种
显示形式，`/etc/fstab` 仍使用可移植的数值形式 `hidepid=2`。

同时检查站点实际使用的监控/容器服务和一次真实模型请求。任何服务因 `/proc` 可见性失败时，先判断是否真的
需要跨 UID 权限；只有必要的专用服务账号可以进入例外组，不能通过把普通用户或两个 Potato 服务身份加组来
绕过隔离。

临时验收通过后，人工审查 `/etc/fstab` 中现有 `/proc` 条目：已有条目就保留其安全选项并加入
`hidepid=2`，没有条目才新增。无例外时目标行如下；需要例外时追加数字 `gid=<PROC_INSPECT_GID>`。文件中只能
有一个有效 `/proc` 条目：

```fstab
proc /proc proc nosuid,nodev,noexec,hidepid=2 0 0
# 仅在必要时使用这一形式，并把 987 替换为已审查 group 的实际数字 GID：
# proc /proc proc nosuid,nodev,noexec,hidepid=2,gid=987 0 0
```

保存后运行 `findmnt --verify --verbose`，并在受控重启后再次确认 `/proc` options 和上述服务。若临时或重启
验收失败，保持公网维护模式，先用 `$PROC_BACKUP/fstab` 恢复 `/etc/fstab`，再按记录的原 options remount；
以 `$PROC_BACKUP/proc-before.txt` 的实测值为准，复核原有 `hidepid`、`gid` 和其他挂载选项。恢复后用 `findmnt -no SOURCE,FSTYPE,OPTIONS /proc` 比对，再复测依赖进程可见性的服务。

最后选择两个不同的普通 mapped Linux 用户，并让被测目标 service 保持运行。下面的检查不得读取或打印文件
内容；`hidepid=2` 下其它 UID 的进程目录应不可见，而用户自己的 `/proc/self` 仍可读：

```bash
ORDINARY_USER=hmx_alice
OTHER_USER_SERVICE=hermes-bob.service
test "$(id -u "$ORDINARY_USER")" -ne 0
OTHER_USER_PID=$(systemctl show "$OTHER_USER_SERVICE" --property=MainPID --value)
INTERFACE_PID=$(systemctl show potato-interface.service --property=MainPID --value)
test "$OTHER_USER_PID" -gt 1
test "$INTERFACE_PID" -gt 1
sudo -u "$ORDINARY_USER" test ! -e "/proc/$OTHER_USER_PID"
sudo -u "$ORDINARY_USER" test ! -r "/proc/$OTHER_USER_PID/cmdline"
sudo -u "$ORDINARY_USER" test ! -r "/proc/$OTHER_USER_PID/environ"
sudo -u "$ORDINARY_USER" test ! -r "/proc/$INTERFACE_PID/environ"
sudo -u "$ORDINARY_USER" sh -c 'test -r /proc/self/cmdline'
```

每用户 unit 使用私有 `TMPDIR` 和 `UMask=0077`。完成第 6.7 节的运行时核对、第 6.8 节的网页任务验收及“验证”章节的普通用户复测。

### 2. 构建、安装并切换 Lite release

按以下顺序执行，不能跳过中间的 inactive 状态：

1. 按 6.1 至 6.3 小节准备独立 build venv、clean browser assets，并完成 Lite 测试、隔离 verifier 和
   两次确定性构建。
2. 按 6.4 小节准备完整离线 wheelhouse，并用 `install_lite_release.sh` 安装一个新的 inactive release ID。
3. 按 6.6 小节生成全新的 root-owned `CODE_SOURCE`，人工核对 mapped user 数和备份文件系统空间后运行
   `cutover_lite_production.sh`；脚本在停写后生成 scoped 数据备份和 complete marker。
4. 按 6.7 小节检查 symlink、模块 origin、服务进程、`pip check`、健康状态、cutover 结果和状态指纹差异。

cutover 脚本会自行记录 active 服务、停止写入方、切换并只恢复原来 active 的服务，不要提前手工停止服务；
需要重建 `/opt/interface-env` 时，按第 11 节在 cutover 成功并完成健康验收后单独执行。
已有 mapped 用户不需要重新创建，也不应为了 runtime 升级运行 `provision-user`；该命令会改写用户配置、
skills 和 unit，范围大于 release 切换。

### 3. 仅刷新每用户 unit 模板

如果 release 和用户 runtime 文件都不变，只需要刷新 unit 模板，先只读检查渲染差异，再显式应用。下面的
数量应在每次操作时从受保护的 mapping 读取。`--require-existing-set` 会核对 unit 目录下所有 `hermes-*.service`。若同前缀还有独立基准服务，预检会报告 unmapped；这时先核对完整清单，另行按映射定向发布，保留独立服务。

```bash
MAPPING=/var/lib/potato-agent/config/users_mapping.yaml
EXPECTED_USER_COUNT=$(
  /opt/interface-env/bin/python -c \
    'import sys,yaml; print(len((yaml.safe_load(open(sys.argv[1])) or {}).get("users") or []))' \
    "$MAPPING"
)
printf 'reviewed mapped users: %s\n' "$EXPECTED_USER_COUNT"

PYTHONPATH=/srv/potato_agent \
POTATO_AGENT_MAPPING_PATH="$MAPPING" \
/opt/interface-env/bin/python /srv/potato_agent/refresh_hermes_systemd_units.py \
  --all --expect-count "$EXPECTED_USER_COUNT" --require-existing-set

PYTHONPATH=/srv/potato_agent \
POTATO_AGENT_MAPPING_PATH="$MAPPING" \
/opt/interface-env/bin/python /srv/potato_agent/refresh_hermes_systemd_units.py \
  --apply --all --expect-count "$EXPECTED_USER_COUNT" --require-existing-set
```

只读检查发现 drift 时返回 `1`，无 drift 返回 `0`；校验或安全边界失败返回 `2`。`--apply` 会验证全部候选、
备份旧 unit、执行原子逐文件替换并 reload systemd，但不会重启服务，也不会读写用户 home、Hermes config、
session、数据库或 skills。应用后只在维护窗口重启需要加载新 unit 且原本在线的服务。

默认 `TimeoutStopSec` 为 `restart_drain_timeout + 30` 秒。映射显式设置 `hermes.service.timeout_stop_sec` 时使用指定值。

## 日常运维

### 刷新托管技能

新用户初始化和 `refresh_managed_skills.py` 共用以下四个托管合集：
`plan-mode`、`potato-knowledge-bioinformatics`、`potato-wet-lab-protocols`、`writing`。
部署源码的 `skills/` 必须包含这四个目录；独立刷新脚本会在写入前检查全部合集和目标用户。
`writing` 等合集不要求提供分类级 `DESCRIPTION.md`，但必须至少包含一个 `SKILL.md`。

已有用户可单独刷新技能，无需重新运行用户初始化。以下 `alice` 是 mapping 中的 `username`：

```bash
# 预检，不写入用户目录，也不重启服务。
sudo /opt/interface-env/bin/python /srv/potato_agent/refresh_managed_skills.py --user alice

# 确认预检结果后，应用四个合集。
sudo /opt/interface-env/bin/python /srv/potato_agent/refresh_managed_skills.py --user alice --apply
```

批量刷新使用 `--all`；应用时必须同时提供 `--expect-count`，数量应从当前 mapping 读取并核对。
四个托管目录会按仓库来源完整替换，其中已移除的旧文件也会被删除；其他技能分类、用户配置、
SOUL 和会话数据保持不变。每个用户的四个合集安装完成后，仅重启刷新前已在线的服务一次，
原本离线的服务保持离线。`--apply` 必须以 root 身份从已部署的 `/srv/potato_agent` 执行。

### 查看日志

```bash
journalctl -u potato-interface.service -f
journalctl -u hermes-alice.service -f
```

### 服务控制

```bash
systemctl restart potato-interface.service
systemctl status potato-interface.service
systemctl status hermes-alice.service
```

### 空闲超时

`INTERFACE_RUNTIME_IDLE_TIMEOUT_SECONDS` 控制用户 runtime 空闲多久后被停止，并撤销网页登录态。
生产值是 `1800` 秒，也就是 30 分钟。测试时可临时改成 `300` 秒，然后重启
`potato-interface.service`。

会话轮询接口本身不会刷新活动时间；用户在 workspace 中触发的聊天、文件等操作才会刷新活动时间。

### 用户管理脚本

```bash
/opt/interface-env/bin/python /srv/potato_agent/provision_interface_user.py USER EMAIL
/opt/interface-env/bin/python /srv/potato_agent/bind_existing_linux_user.py USER EMAIL --linux-user LINUX_USER
/opt/interface-env/bin/python /srv/potato_agent/deprovision_interface_user.py USER
/opt/interface-env/bin/python /srv/potato_agent/unbind_existing_linux_user.py USER
```

创建和绑定命令默认无回显提示密码；自动化使用 `--password-file` 或 `--password-stdin`，不能传递密码位置参数。
只有在确认要删除系统托管 Linux 用户的 home 目录时，才给
`deprovision_interface_user.py` 加 `--delete-home`。

### 修改模型配置

```bash
sudo /opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py
sudo /opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py \
  --option deep --model NEW_MODEL --reasoning-effort xhigh
sudo /opt/interface-env/bin/python -B /srv/potato_agent/configure_model_catalog.py \
  --option deep --model NEW_MODEL --reasoning-effort xhigh --apply
```

先预览，将 `NEW_MODEL` 替换为上游支持的名称，再按需 `--apply`。更新保留稳定选项 ID，旧运行记录不变；
新回合使用最新目录，已接纳回合继续原快照，不需要重启用户 runtime。可用参数还有 `--display-name` 和
`--context-length`。命令不验证上游是否支持新模型，应通过实际请求参数和受保护的 usage 记录验收。

默认选项、API 模式、后端地址和凭据仍只在受保护目录中管理，发布时保留 `root:potato-model-proxy 0640`。
改变端点时必须使用新 backend ID 并保留旧 backend 供进行中的回合使用；普通模型升级不轮换目录签名密钥。
不要在命令行、环境变量、日志或文档中放入真实上游地址或 key。完整规则见
[MODEL_CATALOG.md](interface/MODEL_CATALOG.md)。未迁移旧站点先满足 [6.9 节](#model-catalog-migration) 的部署前提。

## 验证

Interface 代码变更后运行 interface 测试：

```bash
# 在开发 checkout 根目录运行，测试解释器应包含 Interface 依赖、pytest 和 pytest-asyncio。
: "${TEST_PYTHON:?set to the test environment Python}"
(
  set -eu
  test_state=$(mktemp -d)
  trap 'rm -rf -- "$test_state"' EXIT
  POTATO_AGENT_STATE_DIR="$test_state" INTERFACE_AUTH_DB="$test_state/data/interface.db" \
    POTATO_AGENT_LIFECYCLE_LOCK_DIR="$test_state/locks" "$TEST_PYTHON" -m pytest interface/test_*.py
)
```

Hermes Lite 源码、profile、manifest 或构建脚本变更后，按第 6.3 节运行 Lite 单测、packaging 测试、网关端到端测试和隔离 verifier。

```bash
PYTHONDONTWRITEBYTECODE=1 "$BUILD_PYTHON" -B -m pytest \
  -q -p no:cacheprovider -c /dev/null \
  hermes-lite/tests hermes-lite/tests_packaging
HERMES_LITE_E2E_PYTHON="$BUILD_PYTHON" "$TEST_PYTHON" -B -m pytest \
  -q -p no:cacheprovider -c /dev/null \
  hermes-lite/tests_e2e/test_mock_provider_e2e.py
PYTHONDONTWRITEBYTECODE=1 "$BUILD_PYTHON" -B \
  hermes-lite/scripts/verify_lite.py --python "$BUILD_PYTHON"
```

两个 pytest 目录应在同一调用中收集；测试支持模块不依赖裸 `conftest` 导入。release 构建仍需按 6.3 小节
完成 dry run 和两次 wheel SHA 比较。生产切换后还需完整执行 6.7 小节，不以单元测试代替 runtime origin、
服务进程和受保护状态检查。

检查网页服务：

```bash
INTERFACE_BIND_HOSTS=$(systemctl show potato-interface.service --property=Environment --value |
  tr ' ' '\n' | sed -n 's/^INTERFACE_BIND_HOST=//p')
test -n "$INTERFACE_BIND_HOSTS"
IFS=',' read -r -a INTERFACE_HEALTH_HOSTS <<<"$INTERFACE_BIND_HOSTS"
for INTERFACE_HEALTH_HOST in "${INTERFACE_HEALTH_HOSTS[@]}"; do
  curl -fsS "http://$INTERFACE_HEALTH_HOST:3000/health" |
    python3 -m json.tool >/dev/null
done
INTERFACE_HTTP_ORIGIN="http://${INTERFACE_HEALTH_HOSTS[0]}:3000"
curl -fsS "$INTERFACE_HTTP_ORIGIN/health" | python3 -m json.tool >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/lite" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/about" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/static/shared/feedback.css" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/static/shared/feedback.js" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/static/about/potato-agent-architecture.png" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/spatial" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/api/spatial/datasets" | python3 -m json.tool >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/wgcna" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/api/wgcna/status" | python3 -m json.tool >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/bulk-rnaseq" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/api/bulk-rnaseq/status" | python3 -m json.tool >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/genes" >/dev/null
curl -fsS "$INTERFACE_HTTP_ORIGIN/api/v1/gene-catalog" | python3 -m json.tool >/dev/null
curl -fsS --get --data-urlencode 'q=DM8' \
  "$INTERFACE_HTTP_ORIGIN/api/v1/genes/search" | python3 -m json.tool >/dev/null
systemctl is-active potato-interface.service
PUBLIC_ORIGIN=https://agent.example.com
# 显式 HTTP profile 使用：http://<server-address>:3000
curl -fsS "$PUBLIC_ORIGIN/health" >/dev/null
```

用不会进入限流 claim 的空白正文验证 Feedback 路由和请求校验；预期返回 `400`，不会创建数据库记录或发送邮件：

```bash
FEEDBACK_VALIDATION_STATUS=$(curl -sS -o /dev/null -w '%{http_code}' \
  -H 'Content-Type: application/json' \
  --data '{"message":" ","contact_email":"","page_path":"/about"}' \
  "$INTERFACE_HTTP_ORIGIN/api/feedback")
test "$FEEDBACK_VALIDATION_STATUS" = 400
```

服务启动后检查私有权限和自动创建/迁移的 schema，不读取或打印反馈内容：

```bash
FEEDBACK_DB=/var/lib/potato-agent/data/feedback.db
test "$(stat -c '%U:%G:%a' "$FEEDBACK_DB")" = potato-interface:potato-interface:600
/opt/interface-env/bin/python - "$FEEDBACK_DB" <<'PY'
import sqlite3
import sys

with sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True) as conn:
    columns = {str(row[1]) for row in conn.execute("pragma table_info(feedback_submissions)")}
required = {"message", "contact_email"}
if not required.issubset(columns):
    raise SystemExit(f"feedback schema missing columns: {sorted(required - columns)}")
PY
```

检查聊天分享数据库权限和 schema；探针只读 metadata，不查询 token 哈希、快照或 receipt 内容：

```bash
CHAT_SHARE_DB=/var/lib/potato-agent/data/chat_shares.db
test "$(stat -c '%U:%G:%a' "$CHAT_SHARE_DB")" = potato-interface:potato-interface:600
/opt/interface-env/bin/python - "$CHAT_SHARE_DB" <<'PY'
import sqlite3
import sys

required = {
    "chat_shares",
    "chat_share_imports",
    "chat_share_rate_events",
    "chat_share_source_lifecycle_claims",
}
with sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True) as conn:
    tables = {
        str(row[0])
        for row in conn.execute("select name from sqlite_master where type='table'")
    }
    columns = {
        str(row[1]) for row in conn.execute("pragma table_info(chat_shares)")
    }
if not required.issubset(tables):
    raise SystemExit(f"chat share schema missing tables: {sorted(required - tables)}")
if "token_sha256" not in columns or "token" in columns:
    raise SystemExit("chat share token storage schema is unsafe")
PY
```

最后用正式账号创建一条不含敏感信息的测试聊天和分享链接，再用另一个正式账号完成导入；确认
未登录访问只能进入认证流程、导入会话是独立副本、源聊天删除后尚未导入的链接失效。不要把测试 token、
完整分享 URL 或正文写入命令、日志、截图和验收报告。

真实邮件 smoke test 会产生外部邮件并占用全站每小时 20 次额度，只在 owner 批准后从浏览器提交一条可识别反馈。
随后仅核对数据库状态/Resend ID、Resend 投递事件和固定收件箱，不把正文或联系邮箱写入命令、日志或验收报告。

检查空间转录组、WGCNA、Bulk RNA-Seq 和 Gene Catalog 数据对 interface 服务可读：

```bash
sudo -u potato-interface test -r /srv/spatial_data/current/datasets.json
sudo -u potato-interface test -r /srv/spatial_data/current/data/expression.sqlite
sudo -u potato-interface test -r /srv/spatial_data/current/datasets/s1_stem/expression.sqlite
sudo -u potato-interface test -r /srv/wgcna_data/current/tables/network_genes.tsv
sudo -u potato-interface test -r /srv/wgcna_data/current/tables/coexpression_edges_top.tsv.gz
sudo -u potato-interface test -r /srv/bulk_rnaseq/current/bulk_rnaseq.sqlite
sudo -u potato-interface test -r /srv/gene_catalog/current/gene_catalog.sqlite
sudo -u potato-interface test -r /srv/pan_genome/current/pan_genome.sqlite
```

检查普通 Hermes 用户不能读取源码、Interface/proxy 状态、credentials 或另一个用户的聊天数据库。测试账号
应为实际的非特权映射账号。请将两个示例值替换为不同用户和实际存在的数据库路径，再做拒绝访问检查。

```bash
ORDINARY_USER=hmx_alice
OTHER_USER_STATE_DB=/home/hmx_bob/.hermes/state.db
test "$(id -u "$ORDINARY_USER")" -ne 0
sudo -u "$ORDINARY_USER" test ! -r /srv/potato_agent/interface/app.py
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/config/users_mapping.yaml
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/config/model_proxy.yaml
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/data/interface.db
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/data/archive.db
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/data/chat_shares.db
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/data/feedback.db
sudo -u "$ORDINARY_USER" test ! -r /var/lib/potato-agent/model-proxy/usage.db
sudo -u "$ORDINARY_USER" test ! -r /etc/potato-agent/credentials/interface-session-secret
sudo -u "$ORDINARY_USER" test ! -r /etc/potato-agent/credentials/resend-api-key
sudo -u "$ORDINARY_USER" test ! -r "$OTHER_USER_STATE_DB"
sudo -u "$ORDINARY_USER" test ! -r /srv/spatial_data/current/data/expression.sqlite
sudo -u "$ORDINARY_USER" test ! -r /srv/wgcna_data/current/tables/coexpression_edges_top.tsv.gz
sudo -u "$ORDINARY_USER" test ! -r /srv/bulk_rnaseq/current/bulk_rnaseq.sqlite
sudo -u "$ORDINARY_USER" test ! -r /srv/gene_catalog/current/gene_catalog.sqlite
sudo -u "$ORDINARY_USER" test ! -r /srv/pan_genome/current/pan_genome.sqlite
sudo -u potato-interface test ! -r /var/lib/potato-agent/config/model_proxy.yaml
sudo -u potato-model-proxy test ! -r /var/lib/potato-agent/data/interface.db
sudo -u potato-model-proxy test ! -r /var/lib/potato-agent/data/chat_shares.db
sudo -u potato-model-proxy test ! -r /var/lib/potato-agent/data/feedback.db
```

从两个普通 Web 账号分别创建一条可识别的测试会话，再确认双方的会话列表、resume、归档状态和 title 修改接口
都看不到或不能修改对方记录。Linux 文件权限检查不能替代这项应用层验收。

最后确认真实上游地址、各 backend 的 API key、目录签名密钥及 Interface 凭据没有出现在 mapping、用户配置、
unit 或进程 argv。探针使用当前 schema v2，只在内存中比较，不打印配置值或用户 home 路径：

```bash
PYTHONPATH=/srv/potato_agent /opt/interface-env/bin/python - <<'PY'
import pathlib
from interface.mapping import MappingStore
from interface.model_proxy_config import load_model_proxy_config
from interface.user_private_files import read_user_private_text

proxy_path = pathlib.Path("/var/lib/potato-agent/config/model_proxy.yaml")
try:
    proxy = load_model_proxy_config(proxy_path)
except Exception:
    raise SystemExit("cannot read protected model configuration; values omitted") from None
if proxy.get("schema_version") != 2:
    raise SystemExit("expected model catalog schema v2")
entries = list(proxy["backends"].values())
secrets = {
    str(model.get(field) or "").encode()
    for model in entries
    if isinstance(model, dict)
    for field in ("api_key", "base_url")
}
secrets.add(str(proxy.get("catalog_signing_key") or "").encode())
for path in (
    pathlib.Path("/etc/potato-agent/credentials/interface-session-secret"),
    pathlib.Path("/etc/potato-agent/credentials/resend-api-key"),
):
    secrets.add(path.read_bytes().strip())
secrets.discard(b"")

mapping_path = pathlib.Path("/var/lib/potato-agent/config/users_mapping.yaml")
candidate_values = [(mapping_path, mapping_path.read_bytes())]
for target in MappingStore(mapping_path).load_targets():
    for candidate in (
        target.hermes_home / "config.yaml",
        target.hermes_home / ".env",
    ):
        value = read_user_private_text(target, candidate)
        if value is not None:
            candidate_values.append((candidate, value.encode("utf-8")))
system_candidates = [
    pathlib.Path("/etc/systemd/system/potato-interface.service")
]
system_candidates.extend(
    pathlib.Path("/etc/systemd/system/potato-interface.service.d").glob("*.conf")
)
leaked_paths = []
for candidate in system_candidates:
    try:
        value = candidate.read_bytes()
    except FileNotFoundError:
        continue
    candidate_values.append((candidate, value))
for candidate, value in candidate_values:
    if any(secret in value for secret in secrets):
        leaked_paths.append(str(candidate))
if leaked_paths:
    raise SystemExit(f"configured private value found outside its owner in {len(leaked_paths)} file(s)")

leaked_pids = []
for cmdline in pathlib.Path("/proc").glob("[0-9]*/cmdline"):
    try:
        value = cmdline.read_bytes()
    except (FileNotFoundError, PermissionError, ProcessLookupError):
        continue
    if any(secret in value for secret in secrets):
        leaked_pids.append(cmdline.parent.name)
if leaked_pids:
    raise SystemExit("secret found in process argv for PID(s): " + ", ".join(leaked_pids))
print("no configured private value found in checked files or process argv")
PY
```

检查生成的 Hermes unit hardening：

```bash
systemctl cat hermes-alice.service
```

unit 中应包含：

- `User=<mapped-linux-user>`
- `PrivateTmp=yes`
- `NoNewPrivileges=yes`
- `InaccessiblePaths=-/srv/potato_agent`
- `InaccessiblePaths=-/var/lib/potato-agent`
- `InaccessiblePaths=-/etc/potato-agent`
- `InaccessiblePaths=-/opt/interface-env`

## 运行时状态文件

不要提交或同步这些文件到仓库：

- `/var/lib/potato-agent/config/users_mapping.yaml`
- `/var/lib/potato-agent/config/model_proxy.yaml`
- `/var/lib/potato-agent/data/interface.db`
- `/var/lib/potato-agent/data/archive.db`
- `/var/lib/potato-agent/data/chat_shares.db`
- `/var/lib/potato-agent/data/feedback.db`
- `/var/lib/potato-agent/model-proxy/usage.db`
- 上述 SQLite 对应的 `-wal`、`-shm` 和 `-journal` sidecar
- `/etc/potato-agent/credentials/interface-session-secret`
- `/etc/potato-agent/credentials/admin-usage-token`
- `/etc/potato-agent/credentials/resend-api-key`
- `/etc/potato-agent/credentials/daily-updates-model-proxy-token`
- `/etc/potato-agent/credentials/daily-updates-pubmed-api-key`（可选）
- `/srv/daily_updates/data/daily_updates.sqlite` 及其 journal sidecar
- `/srv/daily_updates/legacy/` 中的只读迁移快照

仓库内的 `users_mapping.yaml` 和 `interface/data/*.db` 只属于旧部署位置。当前安全部署应把它们
放在 `/var/lib/potato-agent` 下。
