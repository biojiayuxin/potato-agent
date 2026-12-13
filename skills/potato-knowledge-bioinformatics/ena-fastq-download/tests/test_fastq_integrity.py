import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("corrupt", [b"x", b"baad"])
def test_download_and_strict_verification(tmp_path, corrupt):
    run_dir = tmp_path / "fastq" / "ERR1"
    run_dir.mkdir(parents=True)
    fastq = run_dir / "ERR1.fastq.gz"
    fastq.write_bytes(corrupt)
    manifest = tmp_path / "manifest.tsv"
    with manifest.open("w") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["run_accession", "filename", "aspera_source", "bytes", "md5"])
        writer.writerow(["ERR1", fastq.name, "source", 4, hashlib.md5(b"good").hexdigest()])
    verify = [sys.executable, SCRIPTS / "verify_ena_fastq_download.py",
              manifest, run_dir.parent, "--strict", "--json"]
    result = subprocess.run(verify, capture_output=True, text=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)["invalid"] == [str(fastq)]

    ascp = tmp_path / "ascp"
    ascp.write_text('#!/bin/bash\nprintf %s "$TRANSFER" > "${@: -1}/ERR1.fastq.gz"\n')
    ascp.chmod(0o700)
    env = {**os.environ, "ASCP_BIN": str(ascp), "ASCP_KEY": str(manifest),
           "MAX_RETRIES": "2", "RETRY_SLEEP": "0", "TRANSFER": "baad"}
    download = ["bash", SCRIPTS / "download_ena_fastq_aspera.sh", "unused",
                run_dir.parent, tmp_path / "logs", manifest]
    result = subprocess.run(download, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "attempt=2/2" in result.stdout
    env["TRANSFER"] = "good"
    subprocess.run(download, env=env, check=True, capture_output=True)
    subprocess.run(verify, check=True, capture_output=True)
    env["TRANSFER"] = "baad"
    result = subprocess.run(download, env=env, check=True, capture_output=True, text=True)
    assert "[SKIP]" in result.stdout
    assert fastq.read_bytes() == b"good"
