"""Run in a confined web terminal after updating the shared command paths."""

import shutil
import subprocess
import tempfile
from pathlib import Path

BIO = Path("/opt/potato-bio")
CURRENT = BIO / "current"
TOOLS = {"snakemake": "workflow-runner", "mfeprimer": "primer-tools"}


def check_slurm_clients(environment=None):
    for name in ("sbatch", "srun"):
        if environment:
            selected = subprocess.check_output(
                ["potato-bio-run", environment, "which", name],
                text=True,
                timeout=10,
            ).strip()
        else:
            selected = shutil.which(name)
        if not selected or not (Path("/usr/bin") / name).samefile(selected):
            raise RuntimeError(f"Expected system {name} in {environment or 'web shell'}")


def check_entrypoints():
    commands = {"micromamba": BIO / "bin/micromamba"}
    for command, environment in TOOLS.items():
        release = (CURRENT / environment).resolve(strict=True)
        if not release.is_relative_to(BIO / "releases" / environment):
            raise RuntimeError(f"Unexpected release directory for {environment}")
        commands[command] = release / "bin" / command
    for command, expected in commands.items():
        selected = shutil.which(command)
        if not selected or not expected.samefile(selected):
            raise RuntimeError(f"Unexpected default for {command}")
        if not expected.samefile(Path("/usr/local/bin") / command):
            raise RuntimeError(f"Unexpected system link for {command}")
    check_slurm_clients()


def check():
    if (
        Path("/proc/self/attr/current").read_text().strip()
        != "potato-web-task (enforce)"
    ):
        raise RuntimeError("Run from a confined web task")
    check_entrypoints()
    with tempfile.TemporaryDirectory() as work:
        for argv in (
            ["micromamba", "--version"],
            ["mfeprimer", "version"],
            ["snakemake", "--version"],
            ["potato-bio-run", "workflow-runner", "snakemake", "--version"],
        ):
            subprocess.run(argv, check=True, timeout=30, cwd=work)
        for environment in TOOLS.values():
            check_slurm_clients(environment)
        root = Path(work)
        (root / "data.txt").write_text("blue\namber\n")
        (root / "Snakefile").write_text(
            'rule sort_text:\n    input: "data.txt"\n    output: "sorted.txt"\n'
            '    shell: "sort {input:q} > {output:q}"\n'
        )
        for args in (["--dry-run"], [], []):
            subprocess.run(
                ["snakemake", "--cores", "1", *args],
                cwd=work,
                check=True,
                capture_output=True,
                timeout=45,
            )
        if (root / "sorted.txt").read_text() != "amber\nblue\n":
            raise RuntimeError("Unexpected text workflow result")
    print("Web tool checks passed")


if __name__ == "__main__":
    check()
