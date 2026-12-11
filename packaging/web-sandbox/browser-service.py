"""Root-owned systemd entry point. Only the unprivileged worker reads requests."""

import json
import os
import pwd
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIBEXEC = Path("/usr/local/libexec/potato-web")
RUNTIME = Path("/opt/potato-hermes-lite/current/browser")
SLIRP = "/usr/bin/slirp4netns"
TRUSTED_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}


def require_private_mounts():
    # slirp4netns changes its mounts during startup. Fail closed before either
    # helper starts if the systemd launcher did not privatize the mount tree.
    if os.path.samefile("/proc/self/ns/mnt", "/proc/1/ns/mnt") or any(
        " shared:" in line.partition(" - ")[0]
        for line in Path("/proc/self/mountinfo").read_text().splitlines()
    ):
        raise RuntimeError("Private launcher mount namespace required")


def run(account, listener):
    require_private_mounts()
    if (
        not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", account.pw_name)
        or account.pw_uid < 1000
        or not account.pw_gid
    ):
        raise ValueError("Invalid registered account")
    home = Path(account.pw_dir)
    if (
        home.parent not in (Path("/home"), Path("/mnt/data"))
        or home == Path("/mnt/data/public_data")
        or home.name != account.pw_name
    ):
        raise ValueError("Unexpected account home")
    # Pin the direct child of the root-managed home base before privileged mounting.
    with tempfile.TemporaryFile() as info, tempfile.TemporaryFile() as dns:
        dns.write(b"nameserver 10.0.2.3\n")
        dns.flush()
        dns.seek(0)
        homefd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if os.fstat(homefd).st_uid != account.pw_uid:
                raise ValueError("Unexpected account home owner")
            cmd = [
                "/usr/bin/setpriv",
                "--apparmor-profile",
                "potato-web-browser",
                "--",
                "/usr/bin/bwrap",
                "--unshare-pid",
                "--unshare-net",
                "--unshare-ipc",
                "--unshare-uts",
                "--new-session",
                "--die-with-parent",
                "--info-fd",
                str(info.fileno()),
                "--ro-bind",
                "/usr",
                "/usr",
            ]
            for directory in (
                "/home",
                "/mnt",
                "/mnt/data",
                "/opt",
                "/opt/potato-hermes-lite",
                "/opt/potato-hermes-lite/current",
                "/etc",
                "/etc/ssl",
                "/sys",
                "/sys/bus",
                "/sys/bus/pci",
            ):
                cmd += ["--perms", "0755", "--dir", directory]
            for name in ("bin", "lib", "lib64", "sbin"):
                if Path("/" + name).exists():
                    cmd += ["--symlink", "usr/" + name, "/" + name]
            for name in (
                "hosts",
                "passwd",
                "group",
                "nsswitch.conf",
                "ssl/certs",
                "fonts",
                "ld.so.cache",
                "localtime",
                "alternatives",
            ):
                path = "/etc/" + name
                cmd += ["--ro-bind-try", path, path]
            cmd += [
                "--perms",
                "0444",
                "--ro-bind-data",
                str(dns.fileno()),
                "/etc/resolv.conf",
                "--ro-bind",
                str(RUNTIME),
                str(RUNTIME),
                "--ro-bind-try",
                "/mnt/data/public_data",
                "/mnt/data/public_data",
                "--bind-fd",
                str(homefd),
                str(home),
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--perms",
                "01777",
                "--tmpfs",
                "/tmp",
                "--perms",
                "0755",
                "--dir",
                "/sys/bus/pci/devices",
                "--chdir",
                str(home),
                "--chmod",
                "0111",
                "/",
                "--remount-ro",
                "/",
                "--cap-add",
                "CAP_SYS_ADMIN",
                "--cap-add",
                "CAP_SETUID",
                "--cap-add",
                "CAP_SETGID",
                "--cap-add",
                "CAP_SETPCAP",
                "--clearenv",
                "--setenv",
                "HOME",
                str(home),
                "--setenv",
                "PATH",
                "/usr/bin:/bin",
                "/bin/sh",
                "-ec",
                'mount -o remount,subset=pid /proc\nexec /usr/bin/setpriv "$@"',
                "sh",
                "--reuid",
                str(account.pw_uid),
                "--regid",
                str(account.pw_gid),
                "--clear-groups",
                "--bounding-set=-all",
                "--no-new-privs",
                "--",
                "/usr/bin/python3",
                "-IS",
                str(LIBEXEC / "browser-worker.py"),
            ]
            child = subprocess.Popen(
                cmd,
                stdin=listener,
                pass_fds=(info.fileno(), dns.fileno(), homefd),
                env=TRUSTED_ENV,
                umask=0o022,
            )
        finally:
            os.close(homefd)
        network = None
        exit_read, exit_write = os.pipe()
        try:
            deadline = time.monotonic() + 10
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    pid = json.loads(os.pread(info.fileno(), 65536, 0))["child-pid"]
                    break
                except json.JSONDecodeError:
                    time.sleep(0.01)
            else:
                raise RuntimeError("Browser namespace startup failed")
            # Pin the new namespace and verify it differs from the host's before
            # attaching the outbound network helper. No CDP ports are forwarded.
            with open(f"/proc/{pid}/ns/net", "rb", buffering=0) as net:
                if os.path.samestat(
                    os.fstat(net.fileno()), os.stat("/proc/self/ns/net")
                ):
                    raise RuntimeError("Missing private browser network")
                network = subprocess.Popen(
                    [
                        SLIRP,
                        "--exit-fd",
                        str(exit_read),
                        "--configure",
                        "--disable-host-loopback",
                        "--enable-sandbox",
                        "--enable-seccomp",
                        "--netns-type=path",
                        f"/proc/self/fd/{net.fileno()}",
                        "tap0",
                    ],
                    pass_fds=(net.fileno(), exit_read),
                    stdin=subprocess.DEVNULL,
                    env=TRUSTED_ENV,
                    umask=0o022,
                )
            with select.epoll() as poll:
                fds = [os.pidfd_open(p.pid) for p in (network, child)]
                try:
                    for fd in fds:
                        poll.register(fd, select.EPOLLIN)
                    poll.poll()
                finally:
                    for fd in fds:
                        os.close(fd)
            raise RuntimeError("Private browser worker exited")
        finally:
            os.close(exit_write)
            os.close(exit_read)
            for proc in (network, child):
                if proc is not None:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    if (
        os.geteuid() != 0
        or os.getenv("LISTEN_PID") != str(os.getpid())
        or os.getenv("LISTEN_FDS") != "1"
    ):
        sys.exit("Requires systemd socket activation")
    account = pwd.getpwnam(sys.argv[1])
    with socket.socket(fileno=3) as listener:
        if listener.getsockname() != f"/run/potato-web-browser/{account.pw_name}.sock":
            sys.exit("Unexpected browser socket")
        run(account, listener)
