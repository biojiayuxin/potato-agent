# 在 AppArmor 网页隔离下使用 Slurm

本方案在 Ubuntu 24.04、Slurm 23.11.4、MUNGE、单节点环境验证过。站点须使用
`potato-web-task` 强制模式、宿主机 `hidepid=2` 和可信的系统账号数据库。示例采用
`/etc/slurm/plugstack.conf`、`SlurmdSpoolDir=/var/spool/slurmd` 和共享用户工作目录。
多节点部署需逐节点核对 Slurm 版本、路径、UID、账号名和 AppArmor 支持。

## 作用范围

Slurm 在计算节点为每个任务调用 `slurm_spank_task_init`。插件核对作业 UID 和进程 UID，
通过系统账号库识别 `hmx_` 开头的 Linux 用户，并接受管理员在插件行后追加的其他 Linux 用户名。
它设置 `no_new_privs`，切换到 `potato-web-task`，再确认标签和强制模式。
插件必须标记为 `required`，身份检查失败或无法加载强制策略时任务会终止。

同一账号从网页和 SSH 提交的 Slurm 任务适用同一策略。SSH 登录 shell 保持原状。
用户提交的环境变量不决定隔离范围。新增非 `hmx_` 绑定账号时，先在**所有**计算节点的
插件行追加该 Linux 用户名，并按上级说明配置其 home 权限，再开放网页访问。
作业查看与取消仍由 Slurm 授权。队列信息的可见范围取决于集群的 `PrivateData` 设置。

## 安装顺序

先备份现有插件栈、AppArmor 策略和站点规则。以下示例由管理员在已审查、root 管理的
`packaging/web-sandbox` 目录执行。先核对实际的 `PlugStackConfig` 和 `SlurmdSpoolDir`。
在**每个计算节点**先安装基础策略和插件。使用匹配本机 Slurm 版本的开发头文件和
`libapparmor-dev` 构建，每次升级 Slurm 后重新构建和验证。

```bash
set -eu
test ! -e /etc/apparmor.d/local/potato-web-task-slurm
apparmor_parser -Q -K potato-web-task
install -m 0644 potato-web-task /etc/apparmor.d/
apparmor_parser -r -T -W /etc/apparmor.d/potato-web-task
build=$(mktemp -d)
cc -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared -Wl,-z,relro,-z,now \
  slurm/potato_spank.c -lapparmor -o "$build/potato_spank.so"
install -d -m 0755 /usr/local/lib/slurm
install -m 0644 "$build/potato_spank.so" /usr/local/lib/slurm/potato_spank.so.new
mv -T /usr/local/lib/slurm/potato_spank.so.new /usr/local/lib/slurm/potato_spank.so
```

将 [plugstack.conf](plugstack.conf) 的 `required` 行合并进站点插件栈，保留其他插件。
仅当默认文件不存在且所有网页用户的 Linux 账号均以 `hmx_` 开头时可直接执行
`install -m 0644 slurm/plugstack.conf /etc/slurm/plugstack.conf`。使用相同插件栈的
提交机也需要安装共享库。插件、插件栈和上级目录必须由 root 管理，普通账号不可写。

先用受管普通账号在 SSH 终端对每个节点执行
`srun -w <节点名> -n1 /usr/bin/cat /proc/self/attr/current`，
确认输出为 `potato-web-task (enforce)`。有任何节点未通过时，保持网页提交关闭。
全部通过后，在计算节点和网页服务器安装以下规则及验收脚本。

```bash
install -m 0644 slurm/apparmor.rules /etc/apparmor.d/local/potato-web-task-slurm
apparmor_parser -r -T -W /etc/apparmor.d/potato-web-task
install -d -m 0755 /usr/local/libexec/potato-web
install -m 0644 check_multiprocessing.py slurm/check_slurm.py /usr/local/libexec/potato-web/
```

规则仅增加 Slurm 配置读取、MUNGE 套接字通信和当前用户的批处理脚本读取及继承执行权限。
网页服务有独立挂载命名空间，所以还要允许 `/potato-disconnected/` 前缀下的同一套接字。
MUNGE 密钥、其他用户的脚本目录和整个 spool 都无需开放。

## 验收与回滚

从普通账号的网页终端，在计算节点可见的可写工作目录执行
`python3 -I -B /usr/local/libexec/potato-web/check_slurm.py`。脚本查询并取消自己创建的
挂起作业，运行一次独立 `srun` 和一次包含嵌套 `srun` 的批处理任务。
各阶段核对强制标签、提权限制、目录隔离、Python 多进程和无关硬链接限制。
另用第二个普通账号确认无法取消第一个账号的测试作业。验收需要空闲资源和可用的控制器。

回滚时先移走站点的 `local/potato-web-task-slurm` 并重载 AppArmor，确认网页提交关闭。
等已提交的受管任务全部结束后，再恢复原插件栈、共享库及基础策略并重载。
删除插件栈会使后续任务失去隔离，不能在网页仍能提交时移除插件。
