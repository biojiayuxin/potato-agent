from dataclasses import replace
import importlib.util
from pathlib import Path

import pytest
import yaml

import refresh_hermes_systemd_units as refresh
from interface import app as web
from interface.hermes_service import build_systemd_unit
from interface.file_browser_policy import effective_browser_mode
from interface.privileged_client import build_direct_tui_gateway_command
from interface.privileged_helper import _tui_gateway_command
from interface.test_file_upload import _build_client_and_user
from interface.test_hermes_service_config import _target
from interface.web_task_policy import BROWSER_CLIENT_DIR, TASK_PREFIX, isolation_enabled


@pytest.mark.parametrize(
    ("setting", "username", "enabled"),
    [
        (False, "alice", False),
        (True, "alice", True),
        (["alice"], "alice", True),
        (["other"], "alice", False),
        (True, "externally_bound", True),
    ],
)
def test_mapping_scope(setting, username, enabled):
    assert isolation_enabled(setting, username) is enabled
    with pytest.raises(ValueError):
        isolation_enabled("false", username)


def test_confined_launchers_use_private_browser():
    target = replace(
        _target(), web_task_isolation=True, browser_cdp_url="ws://127.0.0.1:9222"
    )
    for command in (
        build_direct_tui_gateway_command(target),
        _tui_gateway_command(target),
    ):
        assert tuple(command[4 : 4 + len(TASK_PREFIX)]) == TASK_PREFIX
        assert "BROWSER_CDP_URL=" in command
        assert f"HERMES_AGENT_BROWSER_BIN_DIR={BROWSER_CLIENT_DIR}" in command
    unit = build_systemd_unit({}, target)
    assert "Requires=potato-web-browser@hmx_alice.socket" in unit
    refresh._validate_rendered_unit(unit.encode(), target)
    with pytest.raises(refresh.UnitRefreshError):
        refresh._validate_rendered_unit(
            unit.replace(" ".join(TASK_PREFIX), "").encode(), target
        )


def test_web_file_endpoints_enforce_canary_mapping(monkeypatch):
    client, home = _build_client_and_user(monkeypatch)
    path = web.mapping_store.path
    config = yaml.safe_load(path.read_text())
    config["hermes"]["web_task_isolation"] = ["alice"]
    path.write_text(yaml.safe_dump(config))
    monkeypatch.setattr(web, "FILE_BROWSER_MODE", "user_readable")
    (home / "system").symlink_to("/proc", target_is_directory=True)
    try:
        assert client.get("/api/files/config").json()["mode"] == "home_and_public_data"
        for root in ("/", "/proc", "/sys/kernel/debug", str(home / "system")):
            assert (
                client.get("/api/files/open", params={"path": root}).status_code == 403
            )
            assert (
                client.get("/api/files/tree", params={"root": root}).status_code == 403
            )
        for endpoint in ("preview/text", "download"):
            assert (
                client.get(
                    f"/api/files/{endpoint}", params={"path": "system/cpuinfo"}
                ).status_code
                == 403
            )
        assert effective_browser_mode("home_only", True) == "home_only"
    finally:
        client.close()


def test_worker_pins_browser_launch_options():
    source = (
        Path(__file__).resolve().parents[1] / "packaging/web-sandbox/browser-worker.py"
    )
    spec = importlib.util.spec_from_file_location("web_browser_worker", source)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    worker.check_arguments(
        ["--session", "example", "--engine", "chrome", "--json", "snapshot", "-c"]
    )
    for args in (
        ["open", "--no-sandbox"],
        ["--cdp", "remote", "open", "about:blank"],
        ["eval", "--config=config.json"],
        ["--session", "../bad", "close"],
    ):
        with pytest.raises(ValueError):
            worker.check_arguments(args)


@pytest.mark.parametrize(
    ("command", "error", "attempts"),
    [
        ("open", "Navigation failed: net::ERR_NETWORK_CHANGED", 2),
        ("open", "Navigation failed: net::ERR_NAME_NOT_RESOLVED", 1),
        ("click", "Navigation failed: net::ERR_NETWORK_CHANGED", 1),
    ],
)
@pytest.mark.asyncio
async def test_private_browser_retries_only_transient_navigation(tmp_path, monkeypatch, command, error, attempts):
    import asyncio
    import json

    source = Path(__file__).resolve().parents[1] / "packaging/web-sandbox/browser-worker.py"
    spec = importlib.util.spec_from_file_location("web_browser_worker", source)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.setattr(worker, "Path", lambda _: tmp_path)
    calls = []

    async def run_cli(reader, args, env, cwd, out, err):
        calls.append(args)
        reply = {"success": False, "error": error} if len(calls) == 1 else {"success": True}
        out.write(json.dumps(reply).encode())
        out.flush()
        return 0 if reply["success"] else 1

    monkeypatch.setattr(worker, "run_cli", run_cli)
    path = tmp_path / "browser.sock"
    server = await asyncio.start_unix_server(worker.serve_command, path)
    async with server:
        reader, writer = await asyncio.open_unix_connection(path)
        args = ["--session", "test", "--json", command, "example"]
        writer.write(json.dumps({"args": args, "cwd": str(tmp_path), "session_dir": "test"}).encode() + b"\n")
        await writer.drain()
        replies = [json.loads(line) for line in (await reader.read()).splitlines()]
        writer.close()
        await writer.wait_closed()
    assert calls == [args] * attempts
    assert replies[-1] == ["exit", 0 if attempts == 2 else 1]


def test_ensure_runtime_rejects_stale_unit_before_starting(monkeypatch):
    from contextlib import nullcontext
    from interface import hermes_service as service

    target = replace(_target(), web_task_isolation=True)
    monkeypatch.setattr(service, "service_operation_lock", lambda _: nullcontext())
    monkeypatch.setattr(service, "repair_session_db_permissions", lambda _: None)
    monkeypatch.setattr(
        service,
        "_run_command",
        lambda _: "ExecStart={ argv[]=/usr/bin/hermes gateway run }",
    )
    monkeypatch.setattr(
        service, "start_service", lambda _: pytest.fail("stale unit was started")
    )
    with pytest.raises(RuntimeError, match="Refresh"):
        service.ensure_service_ready(target)



def test_browser_launcher_requires_private_mount_tree(monkeypatch):
    package = Path(__file__).resolve().parents[1] / "packaging/web-sandbox"
    unit = (package / "potato-web-browser@.service").read_text()
    assert "ExecStart=/usr/bin/unshare --mount --propagation private -- " in unit
    spec = importlib.util.spec_from_file_location("web_browser_service", package / "browser-service.py")
    service = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    monkeypatch.setattr(service.os.path, "samefile", lambda *_: True)
    with pytest.raises(RuntimeError, match="Private launcher"):
        service.run(None, None)
    monkeypatch.setattr(service.os.path, "samefile", lambda *_: False)
    monkeypatch.setattr(Path, "read_text", lambda _: "28 33 0:25 / /sys rw shared:7 - sysfs sysfs rw")
    with pytest.raises(RuntimeError, match="Private launcher"):
        service.run(None, None)
    monkeypatch.setattr(Path, "read_text", lambda _: "28 33 0:25 / /sys rw - sysfs sysfs rw")
    service.require_private_mounts()
