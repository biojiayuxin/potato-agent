# 从 GTF 生成计数矩阵

`gtf_list` 为本次纳入的样本生成无表头的 `02-stringtie/samples.tsv`。每行是样本 ID 与对应的 GTF 相对路径。使用清单可以避免工作目录中残留的其他样本进入定量，也能保留 ID 中的 `_stringtie` 字样。

`prep_count_matrix` 调用技能附带的原版 `prepDE.py3`。它利用转录本覆盖度、外显子总长度和平均 read 长度估计整数计数，并按基因汇总。向用户说明单位为 StringTie 覆盖度推算的计数，不能称为逐对分配的片段数。

- 配置 `read_length` 为单条 read 的平均长度。按实际读段和质控报告判断，不要使用双端长度之和。显著不同的读长可分批生成矩阵，再按同一参考、共同的 ID 定义和独立样本合并。
- 输出 `02-stringtie/gene_count_matrix.csv`、`02-stringtie/transcript_count_matrix.csv`。首列是 ID，余列是样本。脚本按样本名排序，后续按 ID 匹配。
- 当 GTF 同时带 `gene_id` 与 `gene_name` 时，原版脚本可能输出 `gene_id|gene_name`。若要求原始 ID，按注释核实一对一映射，检查是否有重名、缺失、未注释条目或多个转录本。不要未经验证就截断 ID 或把未匹配记录改成零。
- 对交付要求覆盖全部注释基因的任务，核验矩阵和结果表的 ID 集合。模板中完整结果表覆盖输入计数矩阵的所有基因。若计数本身未覆盖注释，先查明原因并如实区分无法定量与零表达。
