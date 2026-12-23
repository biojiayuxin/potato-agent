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


@pytest.fixture
def publications(tmp_path):
    root = tmp_path / "shared"
    current = root / "current"
    current.mkdir(parents=True)
    runner = tmp_path / "potato-bio-run"
    runner.write_text(
        (SANDBOX.parent / "libexec/potato-bio-run").read_text().replace(
            "/opt/potato-bio", str(root)
        )
    )
    runner.chmod(0o755)

    def publish(name, *commands):
        prefix = root / "releases" / name / "1"
        (prefix / "bin").mkdir(parents=True)
        (current / name).symlink_to(prefix)
        for command in commands:
            tool = prefix / "bin" / command
            tool.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            tool.chmod(0o755)
        return prefix

    def call(*args, status=0):
        result = subprocess.run(
            [runner, *args],
            env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path), "LC_ALL": "C"},
            text=True,
            capture_output=True,
        )
        assert result.returncode == status, result
        return result.stdout.splitlines()

    return current, publish, call


def test_discover_same_release_and_distinguish_aliases(publications):
    current, publish, call = publications
    first = publish("one", "alpha", "beta.py")
    (current / "alias").symlink_to(first)
    second = publish("two", "alpha", "beta.py")
    (second / "bin/beta.py").chmod(0o644)
    assert call("list") == ["alias", "one", "two"]
    assert call("find", "alpha", "beta.py") == ["alias", "one"]
    assert call("find", "--unique", "alpha", "beta.py") == ["alias"]
    assert call("find", "--unique", "alpha", status=3) == []
    assert call("find", "alpha", "bash", status=1) == []
    (current / "alias").unlink()
    (current / "one").rename(current / "renamed")
    assert call("find", "beta.py") == ["renamed"]
    assert call("renamed", "alpha", "two words", "*.tsv") == ["two words", "*.tsv"]


def test_info_uses_metadata_without_running_commands(publications):
    _, publish, call = publications
    prefix = publish("info", "program", "untracked")
    (prefix / "conda-meta").mkdir()
    (prefix / "conda-meta/package.json").write_text(
        '{"name":"bundle","version":"1.2","files":["bin/program"]}'
    )
    info = call("info", "info", "program")
    assert f"release\t{prefix}" in info
    assert "package\tbundle\t1.2" in info
    assert "command\tprogram" in info
    assert "command\tuntracked" not in info
    assert "command\tuntracked" in call("info", "info")
    assert call("--", "info", "program", "ok") == ["ok"]
    call("info", "info", "absent", status=1)


def test_invalid_publications_and_scheduler_shadow_are_excluded(publications):
    current, publish, call = publications
    publish("good", "tool")
    publish("shadow", "tool", "sbatch")
    (current / "broken").symlink_to(current / "none")
    (current / "outside").symlink_to("/usr")
    assert call("list") == ["good"]
    assert call("find", "tool") == ["good"]
    for name in ("broken", "outside", "shadow"):
        call("info", name, status=126)
        call(name, "tool", status=126)
    for args in [(), ("list", "x"), ("info",), ("find",), ("find", "--unique"),
                 ("find", "../bin/x"), ("find", "*"), ("info", "../outside")]:
        call(*args, status=2)


def test_managed_skills_use_discovery_instead_of_release_names():
    import re

    repo = SANDBOX.parents[1]
    collection = repo / "skills" / "potato-knowledge-bioinformatics"
    for path in collection.rglob("*"):
        if path.suffix not in {".md", ".sh", ".yaml", ".py"} and path.name != "Snakefile":
            continue
        source = path.read_text()
        assert "/opt/potato-bio/" not in source, path
        for name in re.findall(r"potato-bio-run\s+([a-z][a-z0-9._-]*)", source):
            assert name in {"list", "find", "info"}, path
    soul = (repo / "soul_settings/SOUL.md").read_text()
    for command in ("list", "find", "info"):
        assert f"potato-bio-run {command}" in soul


def test_softmask_templates_check_products_and_cpu_limits(publications, tmp_path):
    _, publish, _ = publications
    tools = publish("renamed", "BuildDatabase", "RepeatModeler", "RepeatMasker", "famdb.py") / "bin"
    scripts = SANDBOX.parents[1] / "skills/potato-knowledge-bioinformatics/genome-softmask/references"
    (tmp_path / "unit.fa").write_text(">fixture\nACGT\n")

    def run(step, outdir, **options):
        return subprocess.run(
            ["bash", scripts / f"run_{step}_template.sh"],
            cwd=tmp_path, text=True, capture_output=True,
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path),
                "GENOME_FASTA": "unit.fa", "OUTDIR": outdir, "THREADS": "32",
                "SLURM_CPUS_PER_TASK": "8", "REPEAT_LIBRARY": "model/repeatdatabase-families.fa",
                **options,
            },
        )

    # The default stub exits successfully without producing a classified library.
    missing = run("repeatmodeler", "missing")
    assert missing.returncode != 0 and "Missing classified library" in missing.stderr
    (tools / "RepeatModeler").write_text(
        '#!/bin/sh\nset -e\ntest "$*" = "-threads 8 -database repeatdatabase"\n'
        'cp inputs/genome.fa repeatdatabase-families.fa\n'
    )
    assert run("repeatmodeler", "model").returncode == 0
    assert "-engine" not in (tmp_path / "model/BuildDatabase.out").read_text()
    too_small = run("repeatmasker_softmask", "small", SLURM_CPUS_PER_TASK="2")
    assert too_small.returncode != 0 and "at least 4 CPUs" in too_small.stderr
    assert run("repeatmasker_softmask", "empty").returncode != 0
    assert not (tmp_path / "empty/unit.softmasked.fa").is_symlink()
    (tools / "RepeatMasker").write_text(
        '#!/bin/sh\nset -e\ntest "$*" = "-engine rmblast -xsmall -gff -pa 2 '
        '-dir masked_soft -lib repeat_library.fa inputs/unit.fa"\n'
        'for ext in masked out out.gff tbl; do cp repeat_library.fa "masked_soft/unit.fa.$ext"; done\n'
    )
    assert run("repeatmasker_softmask", "masked", BIO_ENV="renamed").returncode == 0
    for suffix in ("softmasked.fa", "repeatmasker.out", "repeatmasker.gff", "repeatmasker.tbl"):
        path = tmp_path / "masked" / f"unit.{suffix}"
        assert path.is_symlink() and path.is_file()
