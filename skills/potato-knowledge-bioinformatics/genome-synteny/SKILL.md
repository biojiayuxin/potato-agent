---
name: genome-synteny
description: 使用 Snakemake 控制基因组共线性分析；基于 Python MCScan/jcvi 和最长 CDS 代表转录本注释/序列，支持 macrosynteny 和指定基因区间 microsynteny，默认输入蛋白序列、--cscore=0.9，并输出 PDF 矢量图。
version: 1.3.1
author: Potato Agent
license: MIT
metadata:
  hermes:
    tags: [mcscan, jcvi, snakemake, macrosynteny, synteny, protein, gff3, potato]
---

# Genome Synteny（MCScan/jcvi + Snakemake）

用于两个基因组之间基于基因/蛋白序列相似性和基因顺序的共线性分析。这个技能既可做 chromosome-level 的 **macrosynteny/karyotype** 图，也可复用同一套 MCScan 输出绘制指定基因区间的 **microsynteny** 图。

## 触发条件

当用户要求：

- 用 Python 版 MCScan / jcvi 做共线性；
- 输入为代表转录本 GFF3 + 代表转录本蛋白序列（默认）或 CDS 序列；
- 需要比较两个马铃薯或植物基因组的 macrosynteny；
- 需要对某个参考基因区间绘制 microsynteny；
- 需要可重复运行的流程、配置文件或 Snakemake 工作流。

## 核心说明

1. `jcvi` 的 Python MCScan 可以做**基于基因/蛋白序列相似性的共线性分析**：先用蛋白/CDS 相似性搜索得到同源基因对，再结合 BED 中的基因顺序聚类成 synteny blocks。
2. **macrosynteny** 使用 `.anchors.simple` 绘制染色体/大片段层面的 karyotype 图；**microsynteny** 必须先完成两个基因组全部基因的比对和共线性分析，再从 `jcvi.compara.synteny mcscan` 生成的完整 blocks 文件中提取用户指定区间，绘制局部基因顺序图。
3. 这不是全基因组 assembly alignment；若研究问题是大片段结构变异，应考虑 SyRI/plotsr 等全基因组比对流程。
4. 为保证智能体重复性，优先生成并运行 Snakemake 流程，而不是临时拼接一串 shell 命令。

## 参数变更须经用户明确许可

**用户已明确指定的参数按其要求执行，其余分析和绘图参数沿用本技能及模板的默认值。未经用户明确许可，不得擅自增加、删除或修改这些参数。** 此规则同时适用于配置文件、Snakefile、实际命令和绘图输入。

- 蛋白模式默认使用 `dbtype=prot`、`align_soft=diamond_blastp`、`cscore=0.9`、`minspan=30`、`no_strip_names=true`、`no_dotplot=true`，不启用 `seqpairs` 过滤。微观共线性默认使用 `--iter=1`。不得通过改写 ID、筛选匹配或删除区块绕过这些设置。
- 可按实际数据和用户指定范围填写路径、样品名、染色体 ID、目标区间和输出文件名。可按可用资源调整线程、内存和调度设置，前提是不改变分析和绘图结果。以上适配无需另行请示。
- 如需偏离默认值，先说明当前值、拟改值、原因及对结果的影响，取得用户明确同意后再执行相关步骤。不得因报错、噪音较多、图形不够美观或结果不符合预期而自行调参。使用默认值或执行用户已明确指定的设置无需再次请求许可。
- 在工作目录保留实际生效的配置、完整执行命令和原始 JCVI PDF，便于复核。按用户要求交付结果，无需额外交付这些过程文件。

## 输入数据硬性要求：只使用最长 CDS 代表转录本

1. 默认输入**蛋白序列**；只有用户明确提供或要求使用 CDS 时，才将 `mcscan.dbtype` 设为 `nucl` 并改用 CDS FASTA。
2. 每个 gene 必须且只能保留一个代表转录本。这里的代表转录本严格定义为该 gene 下 **CDS 总长度最长**的转录本，不是任意 `.1` 转录本，也不是简单选择最长 exon/transcript span。
3. 输入 GFF3 必须是按上述规则过滤后的代表转录本注释，只保留所选 transcript/mRNA 及其对应的 exon/CDS 等子特征；不得直接使用包含全部 isoform 的全量 GFF3。
4. 输入蛋白或 CDS FASTA 必须由同一份代表转录本 GFF3 生成，只包含这些代表转录本，并与 GFF3 中的 transcript ID 一一对应；不得把代表转录本 GFF3 与全量转录本 FASTA 混用，反之亦然。
5. 如果只有全量 GFF3/FASTA，必须先按每个 gene 的 CDS 总长度筛选代表转录本，再从筛选后的 GFF3 导出蛋白/CDS。可以复用 `gffread-export-cds-pep` 完成序列导出，但必须先完成最长 CDS 代表转录本筛选。
6. 运行前必须记录代表转录本的筛选规则，并检查 GFF3 中每个 gene 只有一个 transcript、BED 第 4 列 ID 与 FASTA header 集合完全一致。无法确认时停止流程并向用户说明，不得默认把全量转录本当作代表转录本运行。

全量转录本会让同一 gene 的多个 isoform 作为独立条目进入相似性搜索和基因排序，产生重复匹配、虚假的多拷贝信号或额外 anchors，并改变 synteny block 的数量、边界和连线。因此这项要求会直接影响共线性分析结果，不能作为可选的数据清理步骤。

## 绘图和交付硬性要求

1. macrosynteny 必须使用 JCVI 官方 `python -m jcvi.graphics.karyotype` 绘图；microsynteny 必须使用 JCVI 官方 `python -m jcvi.graphics.synteny` 绘图。
2. 宏观主图沿用模板的 `--notex --chrstyle=rect` 和 `plot.layout`，`plot.line_pdf` 默认开启。微观图沿用下文的 `blocks.layout` 和 `--notex --glyphstyle=arrow --glyphcolor=orthogroup`。不得擅自改变画布尺寸、布局、配色、字体或连线样式。
3. 用户明确要求标注基因、区分区块方向等时，使用 JCVI 原生参数或输入格式完成所需的最小调整，保留原始 ID 和匹配关系。此类要求不授权其他样式变更或 PDF 后处理。可以用脚本整理输入文件。
4. **默认直接交付 JCVI 生成的原始 PDF，只可原样复制或重命名。** 未经用户明确许可，不得用自写代码替代 JCVI 绘图，也不得在调用 JCVI 后用 Matplotlib、pypdf、R 等工具叠加标题、图例、标注，或裁剪、重排、重绘、重新导出 PDF。交付前核对原图与交付文件的 SHA-256 一致。
5. 若 JCVI 原生功能无法满足要求，先说明限制和拟采用的定制方式。仅在用户明确要求或同意该方式后才可执行，另存定制图并保留原始 JCVI PDF。
6. 默认只生成并向用户交付 **PDF 矢量图**，不生成 PNG 或 JPEG。除非用户明确要求其他格式，否则不得添加栅格图输出。


## 运行前软件环境检查

用 `potato-bio-run find jcvi diamond lastdb lastal` 查找服务器共享的生物信息软件环境。核对依赖后，将选中的名称导出为 `BIO_ENV`，预检与作业沿用同一选择。

先定位系统 Snakemake，并检查共享环境中的 JCVI 和比对工具：

```bash
command -v snakemake
potato-bio-run "$BIO_ENV" python -c "from jcvi.compara import catalog, synteny; from jcvi.graphics import karyotype"
potato-bio-run "$BIO_ENV" which diamond lastdb lastal
```

## 运行前必须确认 `--cscore`

运行前先告知用户计划使用的 `--cscore` 参数。

默认值：

```text
--cscore=0.9
```

需要向用户说明：

- `0.7` 更宽松，保留更多同源/旁系同源基因对，但近缘基因组中可能产生较多跨染色体噪音；
- `0.9` 是本技能默认值，较适合近缘马铃薯基因组，通常图更干净；
- `0.99` 更接近 RBH/1:1，可能丢失弱但真实的共线性信号。

若用户未指定，告知后直接使用 `0.9`。仅当用户明确指定或同意其他值时，才调整 `config.yaml` 中的 `mcscan.cscore`。

## 项目结构

在工作目录中生成：

```text
config.yaml
Snakefile
logs/
results/
work/
```

推荐从模板复制：

```bash
SKILL_DIR="${SKILL_DIR:?set SKILL_DIR to the genome-synteny skill directory}"
WORK="${WORK:-$HOME/work/mcscan_speciesA_speciesB}"
mkdir -p "$WORK"
cp "$SKILL_DIR/templates/config.yaml" "$WORK/config.yaml"
cp "$SKILL_DIR/templates/Snakefile" "$WORK/Snakefile"
```

然后编辑 `config.yaml`。

## 配置文件要点

`config.yaml` 控制所有关键参数：

- `env_prefix`：默认留空，仅在用户指定其他环境时填写路径；
- `species.a` / `species.b`：前缀、标签、GFF3、蛋白/CDS FASTA；
- `mcscan.dbtype`：`prot` 或 `nucl`；
- `mcscan.align_soft`：蛋白模式默认 `diamond_blastp`；
- `mcscan.cscore`：默认 `0.9`；
- `mcscan.minspan`：默认 `30`；
- `plot.seqids_a` / `plot.seqids_b`：展示的染色体；
- `plot.layout`：PDF 图中的轨道位置、标签和颜色；
- `plot.line_pdf`：是否额外输出 JCVI line-style PDF，默认开启。

## 运行流程

本技能使用模板化 Snakemake 流程。运行前必须确认模板文件存在，并确认系统 Snakemake 可用。

```bash
test -s "$SKILL_DIR/templates/config.yaml"
test -s "$SKILL_DIR/templates/Snakefile"
```

若当前技能目录缺少 `templates/Snakefile`（某些本地安装只带 `templates/config.yaml`），不要盲目复制不存在的模板；应先在项目目录生成一个自包含 Snakefile，明确实现 GFF3→BED、FASTA 链接、ID 检查、`jcvi.compara.catalog ortholog`、`jcvi.compara.synteny screen --simple` 和结果统计/绘图步骤，再执行 `snakemake -n` 干跑验证。

在任务目录执行。若配置了自定义 `env_prefix`，规则优先使用该目录中的分析工具。

```bash
cd "$WORK"
SNAKEMAKE_BIN="$(command -v snakemake)"
potato-bio-run "$BIO_ENV" "$SNAKEMAKE_BIN" -n --cores 1
potato-bio-run "$BIO_ENV" "$SNAKEMAKE_BIN" --cores 16 --printshellcmds --rerun-incomplete
```

大基因组任务优先提交 Slurm，加载 `slurm-for-long-running-tasks`，用其 `scripts/submit-job.sh` 提交 Snakemake 运行脚本。

## Macrosynteny Snakemake 流程步骤

1. GFF3 转 BED。
2. FASTA 标准化或软链接为 `prefix.pep` / `prefix.cds`。
3. 检查每个 gene 只有一个最长 CDS 代表转录本，并确认 BED 第 4 列 ID 与 FASTA header 集合完全一致。
4. 运行 `jcvi.compara.catalog ortholog`，使用 `config.yaml` 中的 `mcscan.cscore`。
5. 生成 `.anchors.simple`。
6. 写出 `seqids` 与 `layout`，使用 `jcvi.graphics.karyotype` 绘制 PDF 矢量图和可选的 line-style PDF。

## 特定区间 microsynteny 绘图

当用户要求绘制某个基因区间的 microsynteny 时，必须遵循：**全基因比对 → 全基因共线性 anchors → 完整 blocks → 提取用户指定区间 → 绘图**。

- “全部基因”指两个待比较基因组所有染色体/contig 上的基因，每个基因仍只保留一个最长 CDS 代表转录本，遵守前述输入要求；不表示使用全部 isoform。
- 用户区间只用于最后的 blocks 筛选和绘图。不得先按目标区间、固定窗口或单条染色体裁剪 GFF3、BED、蛋白/CDS FASTA，再运行相似性搜索、`jcvi.compara.catalog ortholog` 或 `jcvi.compara.synteny mcscan`。提前裁剪会改变同源匹配候选、基因顺序上下文和共线性 block 判定。
- 优先复用已经完成的全基因 pairwise MCScan 结果，尤其是 `*.lifted.anchors` 和两个物种的完整 `.bed` 文件。复用前须确认比对输入覆盖全部基因，且基因组/注释版本、代表转录本筛选规则及分析参数与本次任务一致；仅有局部区间结果或无法确认来源时，不能将其作为全基因结果使用。
- 若没有可复用的全基因结果，先使用两个基因组的完整代表转录本 GFF3 和对应蛋白/CDS FASTA，按上述 Snakemake 流程运行 `jcvi.compara.catalog ortholog`，生成全基因 `.anchors` 和 `.lifted.anchors`，再进入下面的区间绘图步骤。可将 `results/<pair>.lifted.anchors` 作为 Snakemake 目标，无需先生成 macrosynteny 图；若缺少完整输入，应先向用户索取，不得用区间比对替代。

智能体执行时应收集/确认：

- 参考物种 prefix 与 BED，例如 `dmv82.bed`；
- 查询物种 prefix 与 BED，例如 `e463.bed`；
- pairwise lifted anchors，例如 `dmv82.e463.lifted.anchors`；
- 参考基因区间起止 ID，例如 `START_GENE` 到 `END_GENE`；
- `--iter`，默认 `1`。

官方流程要点：

1. 先基于完整参考 BED 和全基因 lifted anchors 生成完整 block 表，此步骤不按绘图区间裁剪输入：

```bash
python -m jcvi.compara.synteny mcscan ref.bed ref.query.lifted.anchors \
  --iter=1 \
  -o ref.query.i1.blocks
```

`--iter=1` 表示为每个参考区域选取一个最佳匹配区域。若需展示多个匹配区域，须经用户明确指定或同意后才可提高 `--iter`。

2. 全部比对和完整 blocks 生成完成后，按用户给定的参考基因起止区间，从 `ref.query.i1.blocks` 中截取目标 rows。下面的 `START_GENE` / `END_GENE` 必须替换为用户指定区间在 BED 第 4 列中对应的代表转录本 ID；若未提供区间，先向用户确认，不得自行套用固定区间。例如：

```python
from pathlib import Path
start = 'START_GENE'
end = 'END_GENE'
order = [line.rstrip('\n').split('\t')[3] for line in open('ref.bed') if line.strip()]
pos = {g: i for i, g in enumerate(order)}
lo, hi = sorted([pos[start], pos[end]])
allowed = set(order[lo:hi + 1])
selected = []
with open('ref.query.i1.blocks') as f:
    for line in f:
        if line.strip() and line.rstrip('\n').split('\t')[0] in allowed:
            selected.append(line)
Path('blocks').write_text(''.join(selected))
```

3. 准备 `blocks.layout`，列顺序要和 `blocks` 文件列顺序一致：

```text
# x,   y, rotation,     ha,     va,   color, ratio, label
0.5, 0.6,        0, center,    top, #4C78A8,     1, Reference region
0.5, 0.4,        0, center, bottom, #F58518,     1, Matched region
# edges
e, 0, 1
```

4. 为 microsynteny 绘图创建带样品名前缀的 BED 副本，然后合并 BED 并绘图。只修改 BED 第 1 列染色体名，保持第 4 列基因 ID 不变，避免 anchors/blocks 中的基因 ID 失配：

```bash
python - <<'PY'
from pathlib import Path
pairs = [
    ('ref.bed', 'ref.plot.bed', 'REF_PREFIX'),
    ('query.bed', 'query.plot.bed', 'QUERY_PREFIX'),
]
for src, dst, prefix in pairs:
    out = []
    with open(src) as f:
        for line in f:
            if not line.strip() or line.startswith('#'):
                out.append(line)
                continue
            p = line.rstrip('\n').split('\t')
            p[0] = f'{prefix}__{p[0]}'
            out.append('\t'.join(p) + '\n')
    Path(dst).write_text(''.join(out))
PY

python -m jcvi.formats.bed merge ref.plot.bed query.plot.bed -o ref_query.plot.bed
python -m jcvi.graphics.synteny blocks ref_query.plot.bed blocks.layout \
  --notex \
  --glyphstyle=arrow \
  --glyphcolor=orthogroup \
  --outputprefix target_region.microsynteny
```

若用户要求标记基因，使用对应的 BED 第 4 列 ID 传给 `--genelabels`。以标记起止基因为例：

```bash
--genelabelsize=5 --genelabels=START_GENE,END_GENE
```

5. 验证输出：

```bash
file target_region.microsynteny.pdf
wc -l blocks
```

并报告：

- 目标区间参考基因数，即 `blocks` 行数；
- 匹配 rows 数与未匹配 rows 数，`blocks` 第二列为 `.` 的行视为未匹配；
- 匹配物种的首尾基因；
- 图中是否有两条基因轨道和同源连接线。

注意：`jcvi.formats.bed merge` 会给合并 BED 的 seqid 加上前缀；这是正常现象，`jcvi.graphics.synteny` 会据此显示轨道范围。

## Macrosynteny 输出验证

完成 macrosynteny 后检查：

```text
results/<pair>.last.filtered
results/<pair>.anchors
results/<pair>.lifted.anchors
results/<pair>.anchors.simple
results/<pair>.macrosynteny.pdf
results/<pair>.macrosynteny.line.pdf
```

必须用 `file` 或等价方式确认 PDF 不是空文件，并建议用视觉检查确认图中有两条染色体轨道、染色体编号和共线性连线。向用户返回 PDF 矢量图，不要另外生成或返回 PNG/JPEG 预览图。

同时统计并报告：

- BED 基因数与蛋白/CDS FASTA 条数；
- `last.filtered` 同源基因对数量；
- `.anchors` 与 `.lifted.anchors` 行数；
- `.anchors.simple` block 数；
- 同编号/跨编号染色体 block 是否符合预期；
- 若生成了 `seqpairs` 过滤版，同时报告过滤前后 block 数。

## 近缘马铃薯基因组的解释注意事项

若 `--cscore` 太低，蛋白模式可能保留旁系同源/重复基因家族信号，导致 macrosynteny 图中出现很多小的跨染色体连接。不要直接解释为大规模染色体重排。

先核对实际使用的 `--cscore` 和区块分布。可向用户建议将 `--cscore` 提高到 `0.99`、提高 `mcscan.minspan`，或在染色体已知一一对应时使用 `mcscan.seqpairs` 限定染色体对。说明可能丢失的信号，**未经用户明确许可不得执行这些调整**。若研究目标是结构变异，建议另用全基因组比对流程。
