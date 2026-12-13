from pathlib import Path
import runpy
from unittest.mock import patch

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gmap_cds_to_genome.py"
prepare = runpy.run_path(str(SCRIPT))["prepare_database"]


def test_index_provenance_and_incomplete_build(tmp_path):
    genome = tmp_path / "genome.fa"
    genome.write_text(">a\nACGT\n")
    db = tmp_path / "db"
    db.mkdir()
    args = (db, "ref", genome, 1, True, tmp_path / "build.log")

    def build(command, **kwargs):
        path = Path(command[2]) / command[4]
        path.mkdir()
        for suffix in ("version", "chromosome.iit", "genomecomp", "ref153positions"):
            (path / f"ref.{suffix}").write_bytes(b"x")

    with patch.dict(prepare.__globals__, run=build):
        prepare(*args)
    with patch.dict(prepare.__globals__, run=lambda *a, **kw: pytest.fail("unexpected rebuild")):
        prepare(*args)
        genome.write_text(">a\nGGGG\n")
        with pytest.raises(ValueError, match="reference or index"):
            prepare(*args)
        genome.write_text(">a\nACGT\n")
        (db / "ref/ref.genomecomp").unlink()
        with pytest.raises(ValueError, match="Incomplete"):
            prepare(*args)
        (db / "ref/reference.json").unlink()
        with pytest.raises(ValueError, match="new --db-name"):
            prepare(*args)

    with patch.dict(prepare.__globals__, run=lambda *a, **kw: None):
        with pytest.raises(ValueError, match="Incomplete"):
            prepare(db, "failed", *args[2:])
    assert not (db / "failed").exists()
