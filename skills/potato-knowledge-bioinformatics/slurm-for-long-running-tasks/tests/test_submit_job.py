import shlex
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "submit-job.sh"


def preview(*args):
    return subprocess.run(
        ["bash", str(SCRIPT), "--print-only", "--job-name", "preview", "--time", "00:05:00", *args],
        capture_output=True, text=True,
    )


@pytest.mark.parametrize("memory", [None, "1", "128"])
def test_command_memory_request(memory):
    args = ["--mem-gb", memory] if memory else []
    result = preview("--command", "true", *args)
    result.check_returncode()
    flags = shlex.split(result.stdout.splitlines()[-1])
    assert "--cpus-per-task=1" in flags
    assert [flag for flag in flags if flag.startswith("--mem")] == ([f"--mem={memory}G"] if memory else [])


def test_script_memory_directive_is_inherited(tmp_path):
    batch = tmp_path / "batch.sh"
    batch.write_text("#!/bin/bash\n#SBATCH --mem-per-cpu=2G\n#SBATCH --cpus-per-task=8\ntrue\n")
    result = preview("--script", str(batch))
    result.check_returncode()
    flags = shlex.split(result.stdout.splitlines()[-1])
    assert not any(flag.startswith("--cpus-per-task") for flag in flags)
    assert flags[-1] == str(batch)
    assert not any(flag.startswith("--mem") for flag in flags)


@pytest.mark.parametrize("value", ["", "0", "-1", "8G"])
def test_invalid_memory_is_rejected(value):
    result = preview("--command", "true", "--mem-gb", value)
    assert result.returncode != 0
    assert "--mem-gb must be a positive integer" in result.stderr
