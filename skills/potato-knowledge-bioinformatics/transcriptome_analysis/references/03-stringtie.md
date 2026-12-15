# 参考注释定量

对有配套注释的基因水平分析，保留 `stringtie_quant` 规则。它使用坐标排序的 BAM、`-G` 指向的 GFF/GTF、`-e` 只定量参考转录本、`-B` 输出 Ballgown 辅助表、`-A` 输出基因丰度。每个样本在 `02-stringtie/{sample}_stringtie/` 有独立输出。通过 `stringtie_extra` 传递与数据相符的附加参数，如已验证的链方向。

- `{sample}.gtf` 中的转录本覆盖度和外显子长度用于生成计数矩阵。核对注释中的转录本、所属基因和输出 ID 映射。
- `{sample}_gene_abundance.txt` 提供基因丰度。以实际表头读取。当前环境的列依次为 Gene ID、Gene Name、Reference、Strand、Start、End、Coverage、FPKM、TPM。不要按固定列号把 Coverage 当作 FPKM。
- `*.ctab` 是 Ballgown 辅助文件。内置 prepDE 从 GTF 读取数据，无需从这些文件手工还原计数。
- 无输出或检出率异常时核对 `logs/stringtie/`、注释层级、序列名、参考方向、BAM 完整性。不要直接换计数方法掩盖输入错误。

如果问题是发现新转录本或进行无参考组装，`-e` 限定的已知转录本无法覆盖该目标。说明分析范围，保留可复用步骤，按问题单独扩展。
