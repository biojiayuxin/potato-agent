import csv
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "plantpan4_promoter_submit_parse.py"


@pytest.mark.parametrize("anchored", [False, True])
def test_parse_download_coordinates(tmp_path, anchored):
    fasta = tmp_path / "input.fa"
    fasta.write_text(">test\nACGTACGT\n")
    table = tmp_path / "hits.tsv"
    table.write_text("Matrix ID\tTF Family\tTF ID or Motif Name\tPosition\tHit Sequence\tStrand\tSimilar Score\n"
                     "m1\tMYB\tTF1\t2\taCG\t+\t0.99\n")
    command = [sys.executable, SCRIPT, "--fasta", fasta, "--parse-only-download", table,
               "--outdir", tmp_path, "--priority-pattern", "MYB"]
    if anchored:
        command.append("--atg-upstream")
    subprocess.run(command, check=True, capture_output=True)
    for name, field, expected in [
        ("tfbs_hits", "relative_full_start_to_ATG", "-7"),
        ("priority_tfbs_hits", "relative_core_start_to_ATG", "-6"),
        ("priority_tfbs_collapsed_loci", "relative_core_end_to_ATG", "-5"),
        ("priority_300bp_windows", "relative_window", "-8..-1"),
    ]:
        with (tmp_path / f"plantpan4_{name}.tsv").open() as handle:
            row = next(csv.DictReader(handle, delimiter="\t"))
        assert row.get(field) == (expected if anchored else None)
    fasta.write_text(">first\nACGT\n>second\nACGT\n")
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0 and "second header" in result.stderr
