"""Web runtime policy selected by the root-managed user mapping."""

from pathlib import Path

BROWSER_CLIENT_DIR = Path("/usr/local/libexec/potato-web/client")
TASK_PREFIX = (
    "/usr/bin/setpriv",
    "--no-new-privs",
    "--apparmor-profile",
    "potato-web-task",
    "--",
)


def isolation_enabled(setting: object, username: str) -> bool:
    if isinstance(setting, bool):
        enabled = setting
    elif isinstance(setting, list) and all(isinstance(name, str) for name in setting):
        enabled = username in setting
    else:
        raise ValueError(
            "hermes.web_task_isolation must be a boolean or list of mapping usernames"
        )
    return enabled


def task_prefix(enabled: bool) -> tuple[str, ...]:
    return TASK_PREFIX if enabled else ()
