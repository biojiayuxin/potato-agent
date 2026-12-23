---
name: transcriptome_analysis
description: "植物 bulk RNA-seq 转录组分析。对 FASTQ、已比对 BAM 或原始基因计数进行质控、表达定量、样本一致性评估和差异表达分析。使用内置 Snakemake 流程，支持不等重复、多组比较、配对及批次调整。"
version: 3.0.0
platforms: [linux]
metadata:
  hermes:
    tags: [bioinformatics, RNA-seq, transcriptomics, Snakemake, StringTie, DESeq2]
    related_skills: [slurm-for-long-running-tasks, ena-fastq-download, scientific-data-visualization]
---

# 转录组分析

对常规有参考基因组和注释的 bulk RNA-seq，直接在任务目录使用内置流程。由智能体判断实验设计、比较方向、质控参数和交付形式。

**默认执行 fastp → HISAT2 / samtools → StringTie → 原版 prepDE.py3 → DESeq2。** 从已有的合格中间数据接续。使用技能提供的 Snakefile 和辅助脚本，不要只运行到 BAM 就另装 featureCounts、手写计数或另建一套定量流程。增加组别、重复、图表、交集或特定文件格式都可以保留定量步骤。

用户指定了其他方法，或核实数据类型、分析目标与模板不兼容时，按需要调整相关步骤。记录理由、受影响的步骤和验证依据。工具路径、配置或交付格式出错时先修复对应问题。特殊统计模型只需在任务副本中扩展统计环节。不要修改安装目录。

## 1. 先判断分析起点和实验单位

- 读取样本表、元数据和用户要求。核对生物学样本、文库、技术 run、处理、对照、配对及批次。多条 lane 或重复测序不能充当独立重复。保留原始编号到分析 ID 的映射。
- 每行一个分析样本。组数和每组重复数均由实际数据决定，允许不等重复。按用户问题确定方向，不从字母顺序、编号或表格顺序猜对照。仅在无法从已有信息确定关键设计时询问。
- 只要求定量或没有足够独立重复时可配置 `quantify_only: true`。对已有计数矩阵核实来源和单位，TPM、FPKM、归一化值不能直接用于原始计数模型。
- 明确要求自主完成时直接在授权范围内执行。用户要求先审阅时，展示核心参数和运行计划，等确认后再提交。平台权限审批仍按实际要求处理。

## 2. 复制模板，填写任务配置

用 `skill_view` 返回的 `skill_dir` 定位技能。设置 `WORK` 为本次任务目录，执行一次初始化。

```bash
python3 "${HERMES_SKILL_DIR}/scripts/rnaseq.py" "$WORK"
cd "$WORK"
```

该命令复制 `scripts/` 下的 `Snakefile`、`rnaseq.py`、`config.yaml`、`prepDE.py3`、`run_deseq2.R`，遇到同名文件会停止。恢复任务时复用原目录。需要查看源文件可调用 `skill_view(name="transcriptome_analysis", file_path="scripts/Snakefile")`，附件列表未列出某种扩展名时仍可按相对路径读取。

填写 `config.yaml`，将 `sample_sheet` 指向有表头的 TSV。已有表格满足约定即可直接使用，缺少必要列时在任务目录整理一份。常规任务只需改配置和样本表。

| 数据起点 | 需要准备的列和配置 |
|---|---|
| 原始读段 | 表中提供 `sample, group, R1, R2`，读段路径相对样本表。单端写明 `layout=SE` 并留空 R2。填写 `genome_fasta` 或完整索引前缀、`gff_file` 和实际 `read_length`。 |
| 已排序 BAM | 表中提供 `sample, group, bam`，路径相对样本表。核对参考版本、排序及链特异性后配置 `gff_file`。 |
| 原始基因计数 | 表中提供 `sample, group`，另设 `count_matrix` 为 CSV 或 TSV。首列是基因 ID，其余列名与样本 ID 一一对应。 |
| 仅定量 | FASTQ 或 BAM 起点下可省略 `group`。已有计数且只要求描述性统计时直接基于计数作图汇总。 |

各配置路径相对任务目录。原有 `groups.txt` 的 `sample_name` 列和 `input_dir` 命名方式仍可使用。样本 ID 含空格或路径符号时先建立安全别名。

按实际研究问题选一种比较方式。以下名称仅演示方向。

```yaml
# 共同对照。省略 treatments 时比较其余所有组与对照。
groups:
  control: "baseline"
  treatments: ["early", "late"]
```

```yaml
# 自定义比较。groups 保持模板空值。每一对按 [分子, 分母] 解释。
contrasts: [["early", "baseline"], ["late", "early"]]
```

- 对同一实验单位的前后配对，在表中增加个体列并配置 `covariates: [plant]`。要控制可分离的批次效应，可用 `covariates: [batch]`。独立重复编号通常不作配对或批次变量。
- 仅在需要所有所选比较的同向交集时设置 `shared: true`。复杂交互、连续时间、部分比较的交集等见 `references/05-deseq2.md`。
- 按问题选择过滤与显著性参数。默认总计数至少 10、`padj < 0.05`、`|log2FC| ≥ 1`。不要把参数默认值当作用户要求。

## 3. 运行和验收

用 `potato-bio-run find hisat2 stringtie Rscript` 查找服务器共享的生物信息软件环境。核对依赖后，将选中的名称导出为 `BIO_ENV`，预检与作业沿用同一选择。

按实际起点检查依赖。以下命令适用于完整分析，已有计数时只需 Snakemake、R 和相应 R 包，可用 `potato-bio-run find Rscript` 筛选。

```bash
potato-bio-run "$BIO_ENV" which fastp hisat2 hisat2-build samtools stringtie snakemake python3 Rscript
potato-bio-run "$BIO_ENV" Rscript -e 'stopifnot(requireNamespace("DESeq2"),requireNamespace("ggplot2"))'
potato-bio-run "$BIO_ENV" snakemake --cores 1 -np
```

核对计划中的样本、输入、方向和规则。原始数据全流程应包含各样本的 `stringtie_quant`、一次 `prep_count_matrix` 和一次联合拟合。已完成步骤可以由 Snakemake 跳过。修复干跑错误后，通过 `slurm-for-long-running-tasks` 将长任务提交到工作目录。按数据量和资源选择线程和内存，配置中的 `threads` 限制单个规则的线程数。批处理脚本可用以下命令。

```bash
set -euo pipefail
exec potato-bio-run "$BIO_ENV" snakemake --cores "$SLURM_CPUS_PER_TASK" --rerun-incomplete --printshellcmds >pipeline.log 2>&1
```

- 监测主日志和 `logs/` 下的步骤日志。队列离队后核实最终状态、文件和数据。需要重跑时复用同一配置和目录。只有确认同目录无活跃流程时才处理残留锁。
- 核对样本、基因 ID、行数、单位、比较方向与阈值。计数矩阵在 `02-stringtie/`。差异结果见 `03-deseq2/summary.tsv`、`contrasts.tsv` 和对应差异表。重复一致性以实际数值表和同一变换下的图为据。
- 按用户要求增加下游汇总、改列或导出文件。保留全部应交基因，统计量不可用时用 `NA`。核对最终回复中的数量、路径和名单与交付文件一致。在任务目录记录样本处理、分析设计、参数、版本、命令、日志和任何方法变更。

## 按需查阅

使用 `skill_view(name="transcriptome_analysis", file_path="references/05-deseq2.md")` 这样的调用读取相关文档。

| 问题 | 文件 |
|---|---|
| 技术重复、混合文库、FASTQ 完整性和超时 | `references/01-fastp.md` |
| 索引、比对、链特异性 | `references/02-hisat2.md` |
| 参考注释与定量输出 | `references/03-stringtie.md` |
| 样本清单、读长和原始计数 | `references/04-prepDE.md` |
| 比较设计、模型限制、过滤、图表和交集 | `references/05-deseq2.md` |
