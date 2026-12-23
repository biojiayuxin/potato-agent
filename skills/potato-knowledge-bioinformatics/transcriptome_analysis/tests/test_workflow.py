"""RNA-seq plan checks and integration tests using isolated, synthetic data."""
import csv
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import rnaseq  # noqa: E402


class Workdir(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.sheet = self.root / "groups.txt"


class TestDesign(Workdir):
    def test_stage_is_self_contained_preserves_edits(self):
        rnaseq.initialize(self.root)
        for name in rnaseq.TEMPLATES:
            self.assertEqual((self.root / name).read_bytes(), (SKILL / "scripts" / name).read_bytes())
        config = self.root / "config.yaml"
        config.write_text("threads: 5\n")
        with self.assertRaises(FileExistsError):
            rnaseq.initialize(self.root)
        self.assertEqual(config.read_text(), "threads: 5\n")

    def test_controls_and_explicit_directions(self):
        levels = ["early", "baseline", "late", "day 4"]
        self.assertEqual(rnaseq.comparisons({"groups": {"control": "baseline"}}, levels),
                         [("early_vs_baseline", "early", "baseline"),
                          ("late_vs_baseline", "late", "baseline"),
                          ("day_4_vs_baseline", "day 4", "baseline")])
        custom = {"contrasts": [["late", "early"], ["baseline", "day 4"]]}
        self.assertEqual(rnaseq.comparisons(custom, levels)[1], ("baseline_vs_day_4", "baseline", "day 4"))
        old = {"groups": {"control": "late", "treatment": "early"}}
        self.assertEqual(rnaseq.comparisons(old, levels), [("early_vs_late", "early", "late")])

    def test_reject_ambiguous_or_invalid_plan(self):
        for config in ({}, {"contrasts": [["A", "A"]]}, {"contrasts": [["A", "Z"]]},
                       {"contrasts": [["A", "B"], ["A", "B"]]},
                       {"groups": {"control": "A"}, "contrasts": [["A", "B"]]},
                       {"groups": {"control": "A", "treatments": "B"}}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                rnaseq.comparisons(config, ["A", "B"])
        for config in ({"read_length": 0}, {"min_total_count": -1}, {"threads": 0},
                       {"alpha": 1}, {"min_abs_log2fc": -1}, {"shared": "false"}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                rnaseq.validate_settings(config)

    def test_mixed_inputs_and_unbalanced_groups(self):
        self.sheet.write_text(
            "sample\tgroup\tlayout\tR1\tR2\tbam\tbatch\n"
            "01\tB\tPE\tf1\tf2\t\t1\n"
            "02\tA\tSE\tsingle\t\t\t2\n"
            "03\tB\t\t\t\taligned.bam\t2\n"
        )
        rows = rnaseq.read_samples(self.sheet)
        reads, bams = rnaseq.inputs({}, self.sheet, rows)
        self.assertEqual(reads["01"], [str(self.root / "f1"), str(self.root / "f2")])
        self.assertEqual(reads["02"], [str(self.root / "single")])
        self.assertEqual(bams["03"], str(self.root / "aligned.bam"))
        design, _ = rnaseq.design({"groups": {"control": "A"}, "covariates": ["batch"]}, rows)
        self.assertEqual(design[1:], [["01", "B", "1"], ["02", "A", "2"], ["03", "B", "2"]])

    def test_duplicate_and_missing_inputs(self):
        for bad in ("sample\ns\ns\n", "sample\tgroup\tgroup\ns\ta\ta\n", "sample\n../s\n"):
            self.sheet.write_text(bad)
            with self.assertRaises(ValueError):
                rnaseq.read_samples(self.sheet)
        for bad in ({"a": {"R1": "r1"}}, {"a": {"R1": "r1", "R2": "r1"}},
                    {"a": {"layout": "SE", "R1": "r1", "R2": "r2"}},
                    {"a": {"bam": "file"}, "b": {"bam": "file"}}):
            with self.assertRaises(ValueError):
                rnaseq.inputs({}, self.sheet, bad)

    def test_invalid_covariate_and_no_replicates(self):
        config = {"groups": {"control": "A"}}
        rows = {"a": {"group": "A"}, "b": {"group": "B"}}
        with self.assertRaisesRegex(ValueError, "replication"):
            rnaseq.design(config, rows)
        with self.assertRaisesRegex(ValueError, "covariate"):
            rnaseq.design(dict(config, covariates=["missing"]), rows)


@unittest.skipUnless(shutil.which("potato-bio-run"), "requires shared software discovery")
class TestWorkflow(Workdir):
    def setUp(self):
        super().setUp()
        self.bio_env = os.environ.get("BIO_ENV") or subprocess.check_output(
            ["potato-bio-run", "find", "--unique", "hisat2", "stringtie", "Rscript"], text=True
        ).strip()
        rnaseq.initialize(self.root)
        self.out = self.root / "03-deseq2"

    def run_pipeline(self, config, dry=False, *, targets=(), expected_error=None):
        # JSON is a YAML subset and preserves numeric-looking labels.
        (self.root / "config.yaml").write_text(json.dumps(config))
        cmd = ["potato-bio-run", self.bio_env, "snakemake", "--cores", "2", "--show-failed-logs"]
        if dry:
            cmd.extend(["-n", "-p"])
        cmd.extend(targets)
        proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=180,
                              env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"))
        log = proc.stdout + proc.stderr
        if expected_error is None:
            self.assertEqual(proc.returncode, 0, log)
        else:
            self.assertNotEqual(proc.returncode, 0, log)
            self.assertIn(expected_error, log)
        return log

    def table(self, name):
        with (self.out / name).open() as stream:
            return list(csv.DictReader(stream, delimiter="\t"))

    def test_mixed_dry_run(self):
        self.sheet.write_text("sample\tlayout\tR1\tR2\np\tPE\tp1\tp2\ns\tSE\ts1\t\n")
        for name in ("ref.fa", "ref.gff", "p1", "p2", "s1"):
            (self.root / name).touch()
        log = self.run_pipeline({"genome_fasta": "ref.fa", "gff_file": "ref.gff",
                                 "quantify_only": True}, dry=True)
        self.assertIn("-U 00-fastp/s_SE.fq.gz", log)
        self.assertIn("-1 00-fastp/p_R1.fq.gz -2 00-fastp/p_R2.fq.gz", log)
        self.assertIn("prepDE.py3 -i 02-stringtie/samples.tsv", log)
        self.assertNotIn("deseq2_analysis", log)

    def test_analysis_plan_while_index_is_being_written(self):
        self.sheet.write_text(
            "sample\tgroup\tlayout\tR1\n"
            "a\tA\tSE\ta.fq\nb\tA\tSE\tb.fq\nc\tB\tSE\tc.fq\n"
        )
        (self.root / "ref.fa").write_text(">ref\nACGT\n")
        config = {"genome_fasta": "ref.fa", "hisat2_index_prefix": "idx",
                  "gff_file": "ref.gff", "groups": {"control": "A"}}
        # Simulate the first shard appearing after DAG creation but before the
        # analysis_plan worker reloads the Snakefile. No timing assumptions.
        with (self.root / "Snakefile").open("a") as handle:
            handle.write('\n\nonstart:\n    Path("idx.1.ht2").write_text("partial")\n')
        self.run_pipeline(config, targets=["analysis_plan"])
        self.assertEqual([r["sample"] for r in self.table("design.tsv")], ["a", "b", "c"])
        self.assertEqual(self.table("contrasts.tsv")[0]["name"], "B_vs_A")

        # The same partial index must be rejected at the next workflow startup.
        self.run_pipeline(config, dry=True, expected_error="Incomplete HISAT2 index")
        self.assertEqual((self.root / "idx.1.ht2").read_text(), "partial")

    def test_existing_index_requires_eight_nonempty_files(self):
        self.sheet.write_text("sample\tlayout\tR1\na\tSE\ta.fq\n")
        for name in ("ref.fa", "ref.gff", "a.fq"):
            (self.root / name).touch()
        for ext in ("ht2", "ht2l"):
            with self.subTest(extension=ext):
                prefix = f"index-{ext}"
                config = {"genome_fasta": "ref.fa", "hisat2_index_prefix": prefix,
                          "gff_file": "ref.gff", "quantify_only": True}
                parts = [self.root / f"{prefix}.{i}.{ext}" for i in range(1, 9)]
                for path in parts[:-1]:
                    path.write_bytes(b"index")
                parts[-1].touch()
                self.run_pipeline(config, dry=True, expected_error="Incomplete HISAT2 index")
                parts[-1].write_bytes(b"index")
                log = self.run_pipeline(config, dry=True)
                self.assertNotIn("hisat2-build", log)
                self.assertIn(f"-x {prefix}", log)

    def synthetic(self, groups, blocks):
        ids = [f"{i:02d}" for i in range(len(groups))]
        self.sheet.write_text("sample_name\tgroup\tplant\n" + "".join(
            f"{s}\t{g}\t{b}\n" for s, g, b in zip(ids, groups, blocks, strict=True)))
        rng = random.Random(67)
        with (self.root / "counts table.tsv").open("w") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(["gene_id", *reversed(ids)])
            for i in range(500):
                means = [max(1, int(rng.gammavariate(20, 3))) for _ in ids]
                if i < 40:
                    means = [n * (12 if (g == "ctrl") == (i < 20) else 1)
                             for n, g in zip(means, groups, strict=True)]
                writer.writerow([f"{i:05d}", *reversed(means)])
            writer.writerow(["low", *([1] * len(ids))])
            writer.writerow(["zero", *([0] * len(ids))])
        return ids

    def test_unbalanced_counts_and_shared_lists(self):
        ids = self.synthetic(["ctrl"] * 2 + ["A-B"] * 3 + ["A.B"] * 4, [1, 2, 1, 2, 1, 2, 1, 2, 1])
        config = {"count_matrix": "counts table.tsv", "groups": {"control": "ctrl"},
                  "shared": True, "alpha": 0.03, "min_abs_log2fc": 1.5, "covariates": ["plant"]}
        self.run_pipeline(config)
        summary = self.table("summary.tsv")
        self.assertEqual([row["n_numerator"] for row in summary], ["3", "4"])
        self.assertEqual(list(self.table("normalized_counts.tsv")[0])[1:], ids)
        self.assertEqual([r["sample"] for r in self.table("sample_correlations.tsv")], ids)
        calls = []
        for row in summary:
            data = self.table(row["name"] + "/deseq2_result.xls")
            self.assertEqual(len(data), 502)
            self.assertEqual(data[0]["gene_id"], "00000")
            self.assertEqual(data[-2]["log2FoldChange"], "NA")
            self.assertEqual(data[-1]["padj"], "NA")
            hits = set()
            for gene in data:
                if gene["padj"] != "NA" and float(gene["padj"]) < 0.03:
                    fc = float(gene["log2FoldChange"])
                    if abs(fc) >= 1.5:
                        hits.add((gene["gene_id"], "up" if fc > 0 else "down"))
            for sign in ("up", "down"):
                self.assertEqual(int(row[sign]), sum(s == sign for _, s in hits))
            calls.append(hits)
        expected = set.intersection(*calls)
        self.assertIn(("00000", "down"), expected)
        self.assertIn(("00020", "up"), expected)
        self.assertEqual({(g["gene_id"], g["direction"]) for g in self.table("shared_changes.tsv")}, expected)
        self.assertIn("Nothing to be done", self.run_pipeline(config, dry=True))
        self.assertIn("deseq2_analysis", self.run_pipeline(dict(config, alpha=0.01), dry=True))

    def test_paired_and_legacy_direction(self):
        self.synthetic(["ctrl", "after"] * 4, [1, 1, 2, 2, 3, 3, 4, 4])
        config = {"count_matrix": "counts table.tsv", "groups": {"control": "after", "treatment": "ctrl"},
                  "covariates": ["plant"]}
        self.run_pipeline(config)
        self.assertEqual(self.table("summary.tsv")[0]["name"], "ctrl_vs_after")
        self.assertEqual(self.table("deseq2_result.xls")[0]["Significance"], "up")
        self.assertFalse((self.out / "shared_changes.tsv").exists())
        original = self.table("deseq2_result.xls")
        config.pop("groups")
        config.update(contrasts=[["after", "ctrl"], ["ctrl", "after"]], shared=True)
        self.run_pipeline(config)
        self.assertEqual(self.table("shared_changes.tsv"), [])
        self.assertEqual(original, self.table("ctrl_vs_after/deseq2_result.xls"))
        reverse = self.table("after_vs_ctrl/deseq2_result.xls")
        for a, b in zip(original, reverse, strict=True):
            self.assertEqual(a["gene_id"], b["gene_id"])
            self.assertEqual(a["padj"], b["padj"])
            if a["log2FoldChange"] != "NA":
                self.assertAlmostEqual(float(a["log2FoldChange"]), -float(b["log2FoldChange"]), places=12)

    def test_invalid_count_data_and_confounding(self):
        (self.root / "contrasts.tsv").write_text("name\tnumerator\tdenominator\nB_vs_A\tB\tA\n")
        self.sheet.write_text("sample\tgroup\tbatch\n01\tA\tx\n02\tA\tx\n03\tB\ty\n04\tB\ty\n")
        for values, error in [
            ("id,01,02,03,04\ng,1,2,3,4", "Confounded"),
            ("id,01,02,03,05\ng,1,2,3,4", "match the sample sheet"),
            ("id,01,02,03,04\ng,0.1,2,3,4", "integer counts"),
        ]:
            (self.root / "counts.csv").write_text(values + "\n")
            proc = subprocess.run(["potato-bio-run", self.bio_env, "Rscript", "run_deseq2.R", "counts.csv",
                                   "groups.txt", "contrasts.tsv", "0.05", "1", "10", "0"],
                                  cwd=self.root, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(error, proc.stderr)
