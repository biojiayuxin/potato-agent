"""Stage a task-local copy and validate the RNA-seq plan for Snakemake."""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
import re
import shutil
from typing import Any

TEMPLATES = ("Snakefile", "config.yaml", "rnaseq.py", "prepDE.py3", "run_deseq2.R")


def initialize(workdir: Path) -> None:
    source = Path(__file__).resolve().parent
    workdir.mkdir(parents=True, exist_ok=True)
    for name in TEMPLATES:
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
        if (workdir / name).exists() or (workdir / name).is_symlink():
            raise FileExistsError(f"Will not overwrite {workdir / name}. Reuse it or choose a new directory.")
    for name in TEMPLATES:
        shutil.copyfile(source / name, workdir / name)
    print(f"Edit {workdir / 'config.yaml'} and supply a sample_sheet before the dry run.")


def read_samples(sheet: Path) -> dict[str, dict[str, str]]:
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fields = reader.fieldnames or []
        if not all(fields) or len(set(fields)) != len(fields):
            raise ValueError("Empty or duplicate sample sheet column")
        id_field = next((k for k in ("sample", "sample_name", "sample_id") if k in fields), None)
        if not id_field:
            raise ValueError("Expected a sample column in the tab-separated sample sheet")
        rows = {}
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Wrong number of fields on sample sheet line {reader.line_num}")
            sample = row[id_field]
            if not re.fullmatch(r"[\w][\w.-]*", sample) or sample in {"gene_id", "transcript_id"}:
                raise ValueError(f"Unsafe or reserved sample ID: {sample!r}")
            if sample in rows:
                raise ValueError(f"Duplicate sample: {sample}. Resolve technical runs before analysis.")
            rows[sample] = row
    if not rows:
        raise ValueError("Empty sample sheet")
    return rows


def inputs(config: dict, sheet: Path, rows: dict) -> tuple[dict, dict]:
    """Explicit paths are relative to the sheet. Legacy input_dir is relative to the job."""
    reads, bams, seen = {}, {}, set()
    for sample, row in rows.items():
        if row.get("bam"):
            if row.get("R1") or row.get("R2"):
                raise ValueError(f"{sample}: specify BAM or FASTQ, not both")
            bams[sample] = str(sheet.parent / row["bam"])
            files = [bams[sample]]
        else:
            layout = (row.get("layout") or "PE").upper()
            if layout not in {"PE", "SE"} or (layout == "SE" and row.get("R2")):
                raise ValueError(f"{sample}: check layout (PE/SE) and R2")
            mates = ["R1", "R2"] if layout == "PE" else ["R1"]
            if "R1" in row or "R2" in row:
                if not all(row.get(m) for m in mates):
                    raise ValueError(f"{sample}: missing mate. Use layout=SE only for a verified single-end library.")
                files = [str(sheet.parent / row[m]) for m in mates]
            else:
                if not config.get("input_dir"):
                    raise ValueError(f"{sample}: supply R1/R2, bam or input_dir")
                files = [str(Path(config["input_dir"]) / f"{sample}_{m}.fq.gz") for m in mates]
            reads[sample] = files
        for path in files:
            key = Path(path).resolve()
            if key in seen:
                raise ValueError(f"Repeated input file for {sample}: {path}")
            seen.add(key)
    return reads, bams


def comparisons(config: dict, levels: list[str]) -> list[tuple[str, str, str]]:
    """Resolve only requested directions. Never infer a control from sample order."""
    groups = config.get("groups") or {}
    if not isinstance(groups, dict):
        raise ValueError("groups must provide control and optionally treatments")
    control = groups.get("control", "")
    treatments = groups.get("treatments", [])
    if groups.get("treatment"):  # accept prior single-contrast configs
        if treatments:
            raise ValueError("Choose treatment or treatments")
        treatments = [groups["treatment"]]
    pairs = config.get("contrasts", [])
    if not isinstance(treatments, list) or not isinstance(pairs, list):
        raise ValueError("treatments and contrasts must be lists")
    if pairs and (control or treatments):
        raise ValueError("Use contrasts or groups, not both")
    if not pairs:
        if not control:
            raise ValueError("Specify a control, explicit contrasts, or quantify_only")
        pairs = [[g, control] for g in (treatments or [g for g in levels if g != control])]
    if not pairs:
        raise ValueError("No comparison is possible with one group. Use quantify_only if appropriate.")
    result = []
    names = set()
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Expected [numerator, denominator] per contrast")
        num, den = pair
        if num not in levels or den not in levels or num == den:
            raise ValueError(f"Unknown or identical groups in {pair}. Available: {levels}")
        name = re.sub(r"[^\w.-]+", "_", f"{num}_vs_{den}")
        if name in names:
            raise ValueError(f"Duplicate or colliding contrast name: {name}")
        names.add(name)
        result.append((name, num, den))
    return result


def design(config: dict[str, Any], rows: dict) -> tuple[list, list]:
    covariates = config.get("covariates", [])
    if not isinstance(covariates, list) or not all(isinstance(x, str) for x in covariates):
        raise ValueError("covariates must be a list of sample sheet columns")
    fields = ["sample", "group", *covariates]
    if len(set(fields)) != len(fields) or any(not re.fullmatch(r"\w+", c) for c in covariates):
        raise ValueError("Use unique covariate names distinct from sample and group")
    metadata = [fields]
    for sample, row in rows.items():
        values = [row.get(k, "") for k in fields[1:]]
        if any(not v or v != v.strip() or re.search(r'[\t\r\n"]', v) for v in values):
            raise ValueError(f"{sample}: check nonempty group and covariate columns {fields[1:]}")
        metadata.append([sample, *values])
    levels = list(dict.fromkeys(row["group"] for row in rows.values()))
    pairs = comparisons(config, levels)
    if config.get("shared") and len(pairs) < 2:
        raise ValueError("shared requires at least two contrasts")
    if len(levels) == len(rows):
        raise ValueError("No biological replication. Use quantify_only for descriptive analysis.")
    return metadata, [("name", "numerator", "denominator"), *pairs]


def validate_settings(config: dict) -> None:
    for key in ("quantify_only", "shared"):
        if type(config.get(key, False)) is not bool:
            raise ValueError(f"{key} must be a boolean")
    for key in ("threads", "read_length", "min_total_count"):
        value = config.get(key, 1)
        if type(value) is not int or value < (0 if key == "min_total_count" else 1):
            raise ValueError(f"Invalid {key}: {value}")
    for key, default in (("alpha", 0.05), ("min_abs_log2fc", 1)):
        value = config.get(key, default)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Invalid {key}: {value}")
    if not 0 < config.get("alpha", 0.05) < 1:
        raise ValueError("alpha must be between zero and one")
    if config.get("count_matrix") and config.get("quantify_only"):
        raise ValueError("count_matrix already contains counts. Specify a differential comparison.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy the complete RNA-seq workflow without overwriting files.")
    parser.add_argument("workdir", type=Path)
    initialize(parser.parse_args().workdir)
