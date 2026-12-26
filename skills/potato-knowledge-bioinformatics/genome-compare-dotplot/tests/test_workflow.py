"""Run the dot plot templates on synthetic alignments at the filter boundaries."""
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


@unittest.skipUnless(shutil.which("potato-bio-run"), "requires the syri-plotsr environment")
class DotplotTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        (self.work / "scripts").mkdir()
        (self.work / "config").mkdir()
        shutil.copy(TEMPLATES / "Snakefile", self.work)
        shutil.copy(TEMPLATES / "fasta_to_order.py", self.work / "scripts")
        self.config = yaml.safe_load((TEMPLATES / "config.yaml").read_text())
        self.config["inputs"] = {"ref": "ref.fa", "qry": "query.fa"}
        self.results = self.work / "results"
        self.raw = self.results / "nucmer/ref_vs_qry.delta"
        self.filtered = self.results / "nucmer/ref_vs_qry.filtered.delta"
        self.coords = self.results / "qc/ref_vs_qry.coords.tsv"
        self.plot = self.results / "plots/ref_vs_qry.dotplot.png"

        ref = "".join(random.Random(8).choices("ACGT", k=6000))
        (self.work / "ref.fa").write_text(f">ref\n{ref}\n")

        def substitutions(count):
            bases = list(ref[3000:5000])
            for i in range(500, 500 + 5 * count, 5):
                bases[i] = bases[i].translate(str.maketrans("ACGT", "CGTA"))
            return "".join(bases)

        self.queries = {
            "short": ref[:999],
            "boundary": ref[:1000],
            "reverse": ref[:1500].translate(str.maketrans("ACGT", "TGCA"))[::-1],
            "equal": substitutions(200),  # 90.00%
            "below": substitutions(201),  # 89.95%
        }
        (self.work / "query.fa").write_text(
            "".join(f">{name}\n{seq}\n" for name, seq in self.queries.items())
        )

    def run_workflow(self, success=True):
        (self.work / "config/config.yaml").write_text(yaml.safe_dump(self.config))
        result = subprocess.run(
            ["potato-bio-run", "syri-plotsr", "snakemake", "all", "--cores", "2"],
            cwd=self.work, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout)

    def test_filter_feeds_both_outputs(self):
        self.run_workflow()
        kept = ["boundary", "reverse", "equal"]
        for delta, expected in ((self.raw, self.queries), (self.filtered, kept)):
            headers = [line.split()[1] for line in delta.read_text().splitlines() if line.startswith(">")]
            self.assertCountEqual(headers, expected)
        rows = [line.split("\t") for line in self.coords.read_text().splitlines()]
        self.assertCountEqual([row[-1] for row in rows], kept)
        self.assertTrue(self.plot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        for suffix, hits in ((".fplot", 2), (".rplot", 1)):
            lines = self.plot.with_suffix(suffix).read_text().splitlines()
            endpoints = [line for line in lines if line and not line.startswith(("#", "0 "))]
            self.assertEqual(len(endpoints), 2 * hits)

    def test_old_config_still_filters_and_reports_no_hits(self):
        del self.config["delta_filter"]
        (self.work / "query.fa").write_text(f">short\n{self.queries['short']}\n")
        self.run_workflow(success=False)
        self.assertIn(">ref short", self.raw.read_text())
        log = (self.work / "logs/delta-filter.log").read_text()
        self.assertIn("No alignments remain after delta-filter -i 90 -l 1000", log)
        self.assertFalse(self.plot.exists())

    def test_configured_thresholds(self):
        self.config["delta_filter"] = {"min_identity": 89.5, "min_length": 999}
        self.run_workflow()
        self.assertCountEqual([line.split()[-1] for line in self.coords.read_text().splitlines()],
                              self.queries)
