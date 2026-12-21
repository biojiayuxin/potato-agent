---
name: go-enrichment
description: 针对马铃薯 DMv8.2、DMv8.1、DMv6.1 和 E4-63 基因组执行 GO 富集分析；智能体读取输入前 10 个非空 ID 判断基因组版本，并调用 scripts/GO_enrichment.py 完成 ID 转代表转录本、GO 富集和图表输出。
version: 1.2.2
author: Potato Agent
license: MIT
metadata:
  hermes:
    tags: [potato, GO, enrichment, DMv8.2, DMv8.1, DMv6.1, E4-63, representative-transcript]
    related_skills: [gffread-export-cds-pep, transcriptome_analysis]
---

# GO 富集分析（DMv8.2 / DMv8.1 / DMv6.1 / E4-63）

**沿用模板和脚本中的分析方法、过滤条件及参数。** 即使用户要求自主完成分析或选择合适的设置，也应保留未显式指定的工具默认值。仅在用户明确要求，或经核实软件版本、数据类型或分析目标与现有流程不兼容时，才调整必要的部分。记录变更原因、调整前后的设置及验证依据。未经用户明确要求，不要对内置流程的结果进行额外过滤或重新分类。

## Overview

本技能用于对一组马铃薯 gene ID、代表转录本 ID 或 alternative transcript ID 执行 GO enrichment。GO 背景以**代表转录本 ID**为键，脚本会在内部把输入 ID 转换为代表转录本 ID 后再富集。

核心脚本：

```text
scripts/GO_enrichment.py
```

固定公共数据根目录：

```text
/mnt/data/public_data/GO_KEGG_data
```

输入文件和输出文件路径均由运行命令传入，不在技能中写死。

## When to Use

使用本技能当用户请求：

- GO 富集分析、GO enrichment、GO term enrichment；
- 输入是马铃薯 gene ID、代表转录本 ID 或 alternative transcript ID；
- 目标基因组为 DMv8.2、DMv8.1、DMv6.1 或 E4-63。

不要用于 KEGG 富集；KEGG 使用 `kegg-enrichment`。

## 基因组版本判断

脚本不自动判断基因组版本。智能体在调用脚本前只读取输入文件**前 10 个非空 ID**，按前缀判断，并通过 `--genome` 显式传入。

| 基因组 | ID 前缀 | `--genome` | 数据子目录 |
|---|---|---|---|
| DMv8.2 | `DM8.2_` | `DMv8.2` | `DMv82` |
| DMv8.1 | `DM8C` | `DMv8.1` | `DMv81` |
| DMv6.1 | `Soltu.DM` | `DMv6.1` | `DMv61`、`DMv6.1`、`DMv6_1` |
| E4-63 | `St_E4-63` | `E4-63` | `E4-63`、`E4_63`、`St_E4-63` |

处理规则：

- 只匹配到一个基因组版本：继续运行；
- 匹配到多个版本：停止，提示用户拆分输入文件；
- 无法识别：停止，要求用户确认基因组版本或 ID 格式；
- 不要为了判断版本扫描完整输入文件。

## 必需数据文件

在公共数据根目录下需要：

```text
<genome_dir>/GO.txt                    # representative_transcript_id<TAB>GO_ID
<genome_dir>/GeneID_RepreID_AltID.tsv  # GeneID<TAB>Repre TransID<TAB>Alt TransID
shared_data/go-basic.obo
```

若缺失必需文件，停止并报告缺失路径。

## 运行流程

1. 准备一行一个 ID 的输入文件。
2. 根据前 10 个非空 ID 判断 `GENOME`。
3. 在本技能目录下运行脚本，或将 `scripts/GO_enrichment.py` 替换为本机解析到的脚本路径：

```bash
python3 scripts/GO_enrichment.py \
  --genome "$GENOME" \
  --input "$INPUT_IDS" \
  --output "$OUTPUT_TSV"
```

脚本会检查并在必要时尝试安装 Python 依赖：`pandas`、`matplotlib`、`numpy`、`goatools`、`scipy`、`statsmodels`。若自动安装失败，向用户报告缺失包和安装命令。

## 输出

若 `OUTPUT_TSV=results/input.GO_enrichment.tsv`，则输出：

```text
results/input.GO_enrichment.tsv
results/input.GO_enrichment.pdf
results/input.GO_enrichment.repreTransID.txt
```

TSV 主要列：`GO_ID`、`Description`、`Namespace`、`FDR`、`p_value`、`Enrichment_Ratio`、`query_count (k)`、`query_total (n)`、`background_count (K)`、`background_total (N)`、`genes`。

## 结果汇报

完成后检查 TSV、PDF 和 `.repreTransID.txt` 是否生成，并向用户汇报：

- 判断出的基因组版本；
- 输入 ID 数；
- 输出代表转录本 ID 数；
- GO 背景中有注释的 query ID 数；
- GO 结果行数；
- `FDR < 0.05` 的显著 GO term 数；
- 输出文件路径。

## Common Pitfalls

1. **把基因组判断交给脚本。** 必须由智能体先判断并传入 `--genome`。
2. **混合多个基因组版本。** 不同基因组的 GO 背景和 ID 映射不能混用。
3. **跳过 ID 转换。** GO 背景以代表转录本为键，gene ID 不能直接用于富集。
4. **误用 KEGG 文件。** GO 使用 `GO.txt` 和 `go-basic.obo`，不要使用 `term2gene.txt` / `term2name.txt`。
5. **假设代表转录本总是 `.1`。** 代表转录本以 `GeneID_RepreID_AltID.tsv` 为准。

## Verification Checklist

- [ ] 只读取前 10 个非空 ID 判断基因组版本。
- [ ] 脚本调用显式传入 `--genome`。
- [ ] 只调用 `scripts/GO_enrichment.py`。
- [ ] 必需公共数据文件存在。
- [ ] GO 富集 TSV、PDF、`.repreTransID.txt` 均生成。
- [ ] 汇报显著 GO term 数和输出路径。
