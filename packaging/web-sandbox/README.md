# 网页登录账号的任务和浏览器隔离

面向 Ubuntu 24.04、systemd 系统服务和本机 Chrome for Testing。账号选择由受保护的用户映射控制。普通任务在宿主 PID 空间继续运行，终端、Python、文件工具和子任务继承 `potato-web-task` AppArmor 策略。个人工作区可写，共享数据和生信软件可读。策略允许路径遍历和少量本账号的进程状态读取，阻止枚举宿主根目录、浏览宿主 procfs 和打开 debugfs。网页 Files 面板的范围由个人目录、已配置的公共数据目录和原有的敏感文件过滤规则决定。

每个入选的 Linux 账号有一个权限为 0600 的 Unix socket。systemd 按需启动浏览器服务。启动器先创建挂载传播为 private 的独立命名空间，使网络辅助进程的挂载操作仅在该空间内生效。Bubblewrap 创建独立的挂载、PID 和网络命名空间，使用 `subset=pid` 挂载 procfs。浏览器看到该账号自己的工作区和只读公共数据。服务在处理请求前降为目标 UID 并清空宿主权限。Chromium 自己的 namespace 和 Seccomp-BPF 沙箱继续工作。slirp4netns 提供 IPv4 出站网络，DevTools 端口只在私有网络内监听。网页浏览器访问的 localhost 也属于这个私有网络。

## 安装与按账号启用

从已发布的代码目录以 root 运行下列命令。Ubuntu 软件包需要 `apparmor`、`apparmor-utils`、`bubblewrap`、`slirp4netns` 和 `util-linux`。Python 运行环境及 Chrome 取自现有 Potato 部署。根目录和资料路径按本仓库的生产布局配置。

```bash
cd packaging/web-sandbox
install -d -m 0755 /usr/local/libexec/potato-web/client
install -m 0644 browser-service.py browser-worker.py browser.json check_canary.py /usr/local/libexec/potato-web/
install -m 0755 agent-browser /usr/local/libexec/potato-web/client/
install -m 0644 potato-web-task potato-web-browser /etc/apparmor.d/
apparmor_parser -r /etc/apparmor.d/potato-web-task /etc/apparmor.d/potato-web-browser
install -m 0644 potato-web-browser@.socket potato-web-browser@.service /etc/systemd/system/
systemctl daemon-reload
```

在 root 管理的映射文件中，将以下字段合并到已有的 `hermes` 配置。列表填写网页账号的 mapping username。默认值为 `false`。值为 `true` 时覆盖所有网页账号，包括管理员、绑定已有 Linux 用户的账号和新注册账号。浏览器服务使用普通 Linux 用户（UID ≥ 1000），并以 `/home/<linux_user>` 或 `/mnt/data/<linux_user>` 为主目录。

平台注册的 `hmx` 主目录由基础规则覆盖。对于绑定其他 Linux 用户的账号，在 root 管理的 `/etc/apparmor.d/local/potato-web-task` 中为其实际主目录加入一条规则，例如 `owner /mnt/data/alice/{,**} mrwixk,`。仅填写经 passwd 和目录所有者核对的具体路径。重新加载 `potato-web-task` 后该账号可以读写自己的工作区。

```yaml
hermes:
  web_task_isolation: [canary]
```

安排在测试账号空闲时切换，关闭旧的 Interface TUI bridge 和该账号原有的网关进程。部署更新后的 Interface 代码，用仓库的 `refresh_hermes_systemd_units.py --user canary --expect-count N --require-existing-set --apply` 刷新该账号的 unit（N 为映射中的账号总数，该命令会核对现有 unit 集合），并在维护窗口重启 Interface 使旧 bridge 退出。新网关会拉起对应的浏览器 socket。最后用该账号重新登录并启动工作区。在其他账号上启用时也需刷新相应 unit 并切换已运行的进程。

## 可选的 Slurm 支持

在开放网页任务访问 MUNGE 前，先按 [Slurm 部署和验收步骤](slurm/README.md) 在所有计算节点安装强制执行的 SPANK 插件。调度器在节点上创建新进程，提交端的 AppArmor 标签不会自动传过去。

## 验收与撤回

进入已启用隔离的测试账号，在网页智能体的终端中运行下面的检查。网页服务和 systemd 的浏览器监听套接字处于不同的挂载命名空间，从此入口可以验证 AppArmor 对实际连接的授权。`--url` 会调用智能体的导航和截图工具，验证外部域名解析并读取生成的 PNG。省略该参数可执行离线检查。

```bash
/opt/potato-hermes-lite/current/venv/bin/python3 -I /usr/local/libexec/potato-web/check_canary.py --url https://spuddb.uga.edu/index.shtml
```

1. 通过网页 Files 打开个人目录，上传 FASTA，并下载任务生成的索引。尝试从 Files 和任务终端列出 `/`、`/proc`，以及通过个人目录中的符号链接读取 `/proc/cpuinfo`，应收到拒绝。
2. 使用浏览器工具访问普通网页，执行 JavaScript 并截图。访问 `chrome://sandbox`，确认 PID namespace、network namespace 和 Seccomp-BPF 均显示 Yes。浏览器内访问 `file:///proc/` 时应只见私有进程，不能看到宿主选定的 PID 或 `cpuinfo`。
3. 启动后台任务，关闭网页，再登录查看任务结果。停止用户网关后，检查该用户的浏览器 service、socket 和 Chromium 子进程都已退出。
4. 撤回时从映射列表移除该账号，趁空闲停止旧网关和浏览器 service/socket，刷新对应的 unit，并重启 Interface 以回收旧 bridge。最后重新登录验证。

## 网页任务共享命令

网页终端的默认工具目录只发布 Snakemake 和 MFEprimer 两个命令，跟随 `/opt/potato-bio/current` 的版本切换。保留系统的 Python、pip、R 和 OpenSSL。通过 `potato-bio-run` 显式选择环境时，优先使用该环境的工具，Slurm 使用系统客户端。网页任务可执行 micromamba，默认环境根目录为各自的 `$HOME/.micromamba`。

`micromamba` 统一安装到 `/opt/potato-bio/bin/micromamba`。共享环境通过 `current` 链接发布，由 `potato-web-task` 的共享软件规则提供读取和执行权限。新增环境应由 root 管理，禁止把可由其他账号写入的目录添加到公共命令搜索路径。

从部署源根目录安装。更新前备份已有文件，核对目标命令归 root 管理，并确认普通账号不能改写其内容或替换上级目录。

```bash
set -eu
web=/usr/local/libexec/potato-web
install -d -o root -g root -m 0755 "$web/bin"
for pair in workflow-runner/snakemake primer-tools/mfeprimer; do
    target="/opt/potato-bio/current/${pair%/*}/bin/${pair#*/}"
    test -x "$target"
    test "$(stat -Lc %U "$target")" = root
    ln -sfn "$target" "$web/bin/${pair#*/}"
    ln -sfn "$target" "/usr/local/bin/${pair#*/}"
done
bash -n packaging/libexec/potato-bio-run
install -m 0755 packaging/libexec/potato-bio-run /usr/local/bin/potato-bio-run.new
mv -Tf /usr/local/bin/potato-bio-run.new /usr/local/bin/potato-bio-run
install -m 0644 packaging/web-sandbox/check_tools.py "$web/"
install -m 0644 packaging/web-sandbox/potato-web-tools.sh /etc/profile.d/
```

切换版本后，在新网页终端运行 `python3 -IS /usr/local/libexec/potato-web/check_tools.py`。该检查核对共享工具实际路径，确认网页终端及两个共享环境中的 `sbatch` 和 `srun` 都指向系统客户端，并运行文本排序流程。Slurm 作业隔离另按 [Slurm 验收步骤](slurm/README.md#验收与回滚)验证。
