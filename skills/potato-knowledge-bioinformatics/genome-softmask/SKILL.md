---
name: genome-softmask
description: 对基因组或各单倍型组装进行重复序列软屏蔽（softmask）。用 RepeatModeler 从头建库，或使用已有的匹配重复序列库，再用 RepeatMasker 生成软屏蔽 FASTA、GFF 和统计表。
version: 1.2.0
author: Potato Agent
license: MIT
metadata:
  hermes:
    tags: [genome, softmask, repeatmodeler, repeatmasker, dfam, repeats]
    related_skills: [slurm-for-long-running-tasks]
---

# 基因组软屏蔽

适用于基因结构注释前的软屏蔽。每个组装或单倍型分别处理，默认使用自身建立的重复序列库。仅当用户指定时才跨组装共用库。蛋白重复注释、EDTA 流程和转座元件年代分析应另行处理。

**沿用模板和脚本中的分析方法、过滤条件及参数。** 即使用户要求自主完成分析或选择合适的设置，也应保留未显式指定的工具默认值。仅在用户明确要求，或经核实软件版本、数据类型或分析目标与现有流程不兼容时，才调整必要的部分。记录变更原因、调整前后的设置及验证依据。未经用户明确要求，不要对内置流程的结果进行额外过滤或重新分类。

## 准备输入和资源

- 确认输入是可读且非空的 FASTA，检查序列名称、空序列和原有小写碱基。每个单元使用独立名称和全新的可写输出目录。文件名、单元名和输出路径各级目录建议仅使用英文字母、数字、下划线、点和连字符。
- 大型基因组按 `slurm-for-long-running-tasks` 技能提交。资源未明确时先展示拟提交命令，确认后提交。默认逐个处理单倍型，按用户要求及可用资源决定是否并行。
- 显式指定每任务 CPU 数。模板取 `THREADS`、Slurm 每任务配额与 12 的最小值。RepeatMasker 每个 RMBlast 搜索使用 4 核，模板自动换算 `-pa`。完整流程至少申请 4 核，若在 Slurm 中省略每任务核数，模板按 1 核处理。

## 确认共享工具

以实际任务用户在 Potato Bio 共享环境中按命令查找。将选定的 `BIO_ENV` 传给两步作业，记录版本和 Dfam 数据情况。

```bash
set -euo pipefail
BIO_ENV=$(potato-bio-run find --unique BuildDatabase RepeatModeler RepeatMasker famdb.py) || exit 1
export BIO_ENV
potato-bio-run info "$BIO_ENV" RepeatModeler RepeatMasker rmblast famdb
potato-bio-run "$BIO_ENV" famdb.py info
```

若匹配多个版本，用 `potato-bio-run find` 列出候选并比较后再选择。确认 FamDB 可读，包含人工整理的共识序列。若工具、数据或权限缺失，先报告问题。使用自建库进行软屏蔽时无需下载额外的 HMM 分区。

## 运行一个单元

将以下示例放在同一个作业脚本中，在项目目录执行。设置 `GENOME_FASTA` 和 `UNIT_NAME`，传入上一步选定的 `BIO_ENV`。Hermes 加载时会填入本技能目录。若变量未展开，用 `skill_view` 返回的 `skill_dir` 设置 `SOFTMASK_DIR`。两个模板都可通过 `skill_view` 的 `file_path` 单独读取。

```bash
set -euo pipefail
SOFTMASK_DIR="${HERMES_SKILL_DIR}"
: "${GENOME_FASTA:?set GENOME_FASTA to the assembly FASTA}"
export GENOME_FASTA
export UNIT_NAME="${UNIT_NAME:-unitA}"
export DB_NAME="${DB_NAME:-repeatdatabase}"
model_dir="01_repeatmodeler/$UNIT_NAME"
mask_dir="02_softmask/$UNIT_NAME"

library=${REPEAT_LIBRARY:-}
if [[ -z $library ]]; then
  OUTDIR="$model_dir" bash "$SOFTMASK_DIR/templates/run_repeatmodeler_template.sh"
  library="$model_dir/$DB_NAME-families.fa"
fi
REPEAT_LIBRARY="$library" OUTDIR="$mask_dir" bash "$SOFTMASK_DIR/templates/run_repeatmasker_softmask_template.sh"
```

- 从头建库时清除上个单元遗留的 `REPEAT_LIBRARY`。第一步运行 BuildDatabase、RepeatModeler 和分类程序。即使退出码为零，也要确认 `<DB_NAME>-families.fa` 有 FASTA 记录。保留 `<DB_NAME>-families.stk` 和 `<DB_NAME>-rmod.log`，需要时可用 `cmp` 对照 `RM_*/consensi.fa.classified`。
- 已有匹配的分类库时，运行前设置 `REPEAT_LIBRARY` 即可跳过建库。核对来源和单元，避免误用其他单倍型的库。第二步使用 `-lib` 指定该库，`-xsmall` 将命中区域转成小写，`-gff` 同时输出注释。
- 建库或分类失败时查看第一步目录的 `BuildDatabase.out`、`BuildDatabase.err`、`famdb.info`、`run.out` 和 `run.err`。检查 RepeatClassifier 报告的蛋白库和共识库记录数。分类库缺失时停止，先排查原因。

## 验收和报告

第二步目录中的链接指向 `masked_soft/` 下以原 FASTA 文件名开头的文件。检查四个目标均非空，并核对 `RepeatMasker.stdout` 和 `RepeatMasker.stderr`。若作业已离开队列且没有 Slurm 历史记录，用日志和实际文件判定完成情况。

| 单元输出 | 原始文件后缀 | 用途 |
|---|---|---|
| `<unit>.softmasked.fa` | `.masked` | 下游注释 |
| `<unit>.repeatmasker.out` | `.out` | 命中明细 |
| `<unit>.repeatmasker.gff` | `.out.gff` | 重复区间注释 |
| `<unit>.repeatmasker.tbl` | `.tbl` | 屏蔽比例和分类统计 |

按单元报告输入、重复序列库来源、结果路径、总长度及统计表中 `bases masked` 的碱基数和百分比。按需补充 LTR、DNA 转座元件、未分类重复、简单重复与低复杂度区域。

**报告或导出各类重复序列的覆盖长度和百分比时，直接采用本轮 RepeatMasker 原始 `.tbl` 表中的数值。** 转为 TSV 时保留原表的分类和数值。未经用户明确要求，不要自行分配重叠区域的类别归属，也不要根据 `.out` 或 GFF 重新计算分类统计。

可在同一脚本中用以下命令核对输出。

```bash
grep -E 'total length|bases masked' "$mask_dir/$UNIT_NAME.repeatmasker.tbl"
python3 - "$mask_dir/$UNIT_NAME.softmasked.fa" <<'PY'
import sys
total = lower = 0
with open(sys.argv[1]) as fasta:
    for line in fasta:
        if line.startswith(">"):
            continue
        seq = line.strip()
        total += len(seq)
        lower += sum(base.islower() for base in seq)
if not total:
    raise SystemExit("No bases in masked FASTA")
print(f"total_bp={total} lowercase_bp={lower} lowercase_pct={100 * lower / total:.2f}")
PY
```

检查屏蔽前后的序列条数和总长度是否一致。若小写比例与表中统计不符，检查原有小写、统计口径和百分比舍入，说明差异后再交付。
