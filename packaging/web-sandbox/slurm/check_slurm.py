"""Run from an isolated web terminal in a shared, writable work directory."""

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time


PROFILE = "potato-web-task (enforce)"
RESOURCES = ("--time=00:02:00", "--cpus-per-task=2", "--mem=256M", "--ntasks=1")


def check_task():
    if os.getuid() == 0 or Path("/proc/self/attr/current").read_text().strip() != PROFILE:
        raise RuntimeError("Expected a confined user task")
    if "NoNewPrivs:\t1" not in Path("/proc/self/status").read_text().splitlines():
        raise RuntimeError("Expected no_new_privs")
    for directory in ("/", "/proc", "/sys/kernel/debug"):
        try:
            os.listdir(directory)
        except PermissionError:
            continue
        raise RuntimeError(f"Unexpected directory access to {directory}")
    subprocess.run(
        [sys.executable, "-I", "-B", Path(__file__).with_name("check_multiprocessing.py")],
        check=True,
    )
    print(PROFILE, flush=True)


def command(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def submit(*args):
    result = command("sbatch", "--parsable", "--job-name=potato-web-check", *RESOURCES, *args)
    job = result.partition(";")[0]
    if not job.isdecimal():
        raise RuntimeError("Unexpected Slurm job ID")
    return job


def check_slurm():
    check_task()
    held = submit("--hold", "--output=/dev/null", "--wrap=/bin/true")
    try:
        if command("squeue", "--me", "-h", "-j", held, "-o", "%T") != "PENDING":
            raise RuntimeError("Held job missing from the user's queue")
    finally:
        command("scancel", held)
    print(f"Cancelled held job {held}", flush=True)

    worker = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker"]
    srun = ["srun", "--cpu-bind=none"]
    subprocess.run([*srun, *RESOURCES, *worker], timeout=120, check=True)
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        log = Path(tmp) / "output"
        script = shlex.join(worker) + " && " + shlex.join([*srun, "--ntasks=1", *worker])
        job = submit("--export=PATH", f"--output={log}", f"--wrap={script}")
        print(f"Checking batch job {job}", flush=True)
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            state = command("scontrol", "show", "job", "-o", job).split()
            if "JobState=COMPLETED" in state:
                if log.read_text().splitlines().count(PROFILE) != 2:
                    raise RuntimeError("Missing batch or nested step confirmation")
                print("Slurm web isolation checks passed")
                return
            if not any(f"JobState={s}" in state for s in ("PENDING", "RUNNING", "COMPLETING")):
                raise RuntimeError(f"Slurm job {job} failed")
            time.sleep(1)
        command("scancel", job)
        raise TimeoutError(f"Slurm job {job} timed out")


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        check_task()
    elif not sys.argv[1:]:
        check_slurm()
    else:
        sys.exit("Run without arguments in an isolated Potato web terminal")
