"""Check shared command paths without installing tools or running jobs."""

import runpy
import shutil
import subprocess
from pathlib import Path

import pytest

SANDBOX = Path(__file__).resolve().parents[1] / "packaging/web-sandbox"


@pytest.mark.parametrize("environment", [None, "workflow-runner"])
@pytest.mark.parametrize("shadowed", [None, "sbatch", "srun"])
def test_web_tools_require_native_slurm_clients(monkeypatch, environment, shadowed):
    check_clients = runpy.run_path(str(SANDBOX / "check_tools.py"))["check_slurm_clients"]

    def selected(name):
        directory = "/opt/other/bin" if name == shadowed else "/usr/bin"
        return f"{directory}/{name}"

    def which_in_environment(argv, **kwargs):
        assert argv[:3] == ["potato-bio-run", environment, "which"]
        return selected(argv[3]) + "\n"

    monkeypatch.setattr(shutil, "which", selected)
    monkeypatch.setattr(subprocess, "check_output", which_in_environment)
    monkeypatch.setattr(Path, "samefile", lambda expected, path: expected == Path(path))
    if shadowed:
        with pytest.raises(RuntimeError, match=shadowed):
            check_clients(environment)
    else:
        check_clients(environment)


def test_shared_tool_path_is_web_only():
    profile = SANDBOX / "potato-web-tools.sh"
    for web in (True, False):
        env = {"PATH": "/usr/bin:/bin"}
        if web:
            env["HERMES_AGENT_BROWSER_BIN_DIR"] = "/usr/local/libexec/potato-web/client"
        path = subprocess.check_output(
            ["/bin/sh", "-c", '. "$1" && . "$1" && echo "$PATH"', "test", str(profile)],
            env=env,
            text=True,
        ).strip()
        expected = "/usr/local/libexec/potato-web/bin:" if web else ""
        assert path == expected + env["PATH"]


@pytest.mark.parametrize("confined", [True, False])
def test_bio_runner_path_and_private_root(tmp_path, confined):
    # Use a real shell with temporary releases and a simulated kernel label.
    label = tmp_path / "label"
    label.write_text("potato-web-task (enforce)\n" if confined else "unconfined\n")
    bio = tmp_path / "bio"
    (bio / "current").mkdir(parents=True)
    release = bio / "releases/test/1"
    (release / "bin").mkdir(parents=True)
    (bio / "current/test").symlink_to(release)
    source = (SANDBOX.parent / "libexec/potato-bio-run").read_text()
    wrapper = tmp_path / "runner"
    wrapper.write_text(
        source.replace("/opt/potato-bio", str(bio)).replace(
            "/proc/self/attr/current", str(label)
        )
    )
    result = subprocess.check_output(
        ["/bin/bash", wrapper, "test", "/usr/bin/env"],
        env={
            "HOME": str(tmp_path),
            "TMPDIR": str(tmp_path),
            "PATH": "/bad:/usr/bin:/bin",
        },
        text=True,
    )
    env = dict(line.split("=", 1) for line in result.splitlines())
    paths = env["PATH"].split(":")
    assert "/bad" not in paths
    assert "/usr/local/libexec/potato-web/slurm/bin" not in paths
    if confined:
        assert paths[:3] == [
            str(release / "bin"),
            "/usr/local/libexec/potato-web/bin",
            str(bio / "bin"),
        ]
        assert env["MAMBA_ROOT_PREFIX"] == str(tmp_path / ".micromamba")
    else:
        assert paths[:2] == [str(release / "bin"), str(bio / "bin")]
        assert "potato-web" not in env["PATH"]
        assert "MAMBA_ROOT_PREFIX" not in env


def test_managed_tools_use_the_shared_installation():
    policy = (SANDBOX / "potato-web-task").read_text()
    assert "/opt/{potato-hermes-lite,potato-bio}/{,**} mrix," in policy
    assert "/opt/**" not in policy
    repo = SANDBOX.parents[1]
    obsolete = str(Path("/opt") / "micromamba") + "/"
    managed = [
        SANDBOX / "potato-web-task",
        SANDBOX / "check_tools.py",
        SANDBOX.parent / "libexec/potato-bio-run",
        repo / "HPC_DEPLOYMENT.md",
        *(repo / "skills").rglob("SKILL.md"),
    ]
    for path in managed:
        assert obsolete not in path.read_text(), path
