---
name: potato-gene-search
description: 查询 Potato Knowledge Hub 基因 API，用于马铃薯 DMv8.2 基因模糊检索与详情获取；支持 Gene ID、symbol、reported ID、转录本、domain、UniProt 相似性、参考文献、基因组坐标和序列。脚本返回本技能职责范围内的 API JSON，由 AI 判断和整理结果。
version: 1.2.3
author: Potato Agent
license: MIT
metadata:
  hermes:
    tags: [potato, DMv8, gene-search, Potato-Knowledge-Hub, bioinformatics]
    related_skills: [potato-gene-function-prediction, potato-knowledge-search, gffread-export-cds-pep]
prerequisites:
  commands: [python3]
---

# Potato Gene Search

使用 Potato Knowledge Hub 的基因 API 查询马铃薯 DMv8.2 基因。适用于根据基因符号、reported ID、历史注释 ID、局部 ID 或 DMv8.2 gene ID 检索候选基因，并进一步获取基因详情。

## 何时使用

- 用户询问马铃薯 / potato / *Solanum tuberosum* 基因信息。
- 用户给出基因符号，如 `PYL8`、`StCDF1`、`NAC`，希望找到对应 DMv8.2 基因。
- 用户给出 reported ID / 历史 ID，如 `LOC102580526`、`PGSC0003DMG...`、`Soltu.DM...`、`St_E4-63...`。
- 用户给出明确 DMv8.2 gene ID，如 `DM8.2_chr06G09000`，希望查看坐标、domain、转录本、UniProt 相似性、参考文献或序列。

## API 选择规则

1. **输入是明确 DMv8.2 gene ID**（例如 `DM8.2_chr06G09000`）且用户要详情：直接调用 `details`。
2. **输入是 symbol、reported ID、历史 ID、partial ID 或不确定关键词**：先调用 `search`。
3. 用户要求“查详情”但只给 symbol / reported ID：先 `search`，再根据候选选择 `gene_id` 后调用 `details`。
4. 候选选择优先级：
   - `gene_id` 与查询精确匹配；
   - `symbol` 中逗号分隔 token 与查询精确匹配（不区分大小写）；
   - `ID_reported` 中 token 与查询精确匹配；
   - 否则使用 API 返回顺序的第一条 / 最高分结果。
5. 如果多个候选都合理，默认展示前 3 条候选及分数，并说明当前详情基于 top hit；只有当选择会明显改变结论时再询问用户。

## 推荐脚本调用

Hermes 加载技能时会将 `${HERMES_SKILL_DIR}` 展开为当前技能的绝对目录。不要写死部署账号下的技能安装路径。

### 模糊检索 / symbol 检索

```bash
python3 "${HERMES_SKILL_DIR}/scripts/query_potato_gene.py" search "PYL8"
```

省略子命令时默认按 `search` 处理：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/query_potato_gene.py" "PYL8"
```

### 详情查询

```bash
python3 "${HERMES_SKILL_DIR}/scripts/query_potato_gene.py" details DM8.2_chr06G09000
```

脚本只负责发送请求并返回本技能职责范围内的 API JSON，不判断响应中的基因、文献或序列字段是否有效，也不添加或改写返回字段。AI 必须结合完整响应判断查询是否成功，并按用户需求整理结果。

## 输出规则

### 面向用户的 search 结果

默认展示：

- `gene_id`
- `symbol`
- `ID_reported`
- `score`

通常展示 top 3 即可，除非用户要求完整列表。

### 面向用户的 details 结果

默认摘要以下字段：

- `ID` / `gene_id`
- `symbols`
- `ID_reported`
- `transID_repre`
- `transID_alt`
- `domain`
- `coordinates`
- `ls_uniprot` 简要数量或前几条
- `ref_info` 中的文献标题、DOI 或年份摘要；该字段可能是 JSON 字符串，由 AI 解析
- `cds`、`pep`、`genomic`、`promoter` 是否存在及序列长度

**强制规则：** 用户没有明确要求时，不要在回答中回显 `cds`、`pep`、`genomic`、`promoter` 的完整内容。

## API 参考

Gene search:

```text
GET https://www.potato-ai.top/api/gene_search?q=<query>
```

Gene details:

```text
GET https://www.potato-ai.top/api/gene_details?id=<DMv8.2_gene_id>
```

`ref_info` 可能由 API 返回为 JSON 字符串。脚本不解析或改写它，由 AI 根据实际响应处理。

## 脚本参数

```text
--base-url URL       默认 https://www.potato-ai.top，也可用 POTATO_GENE_BASE_URL 覆盖
--timeout SECONDS    HTTP 超时时间，默认 60
search QUERY         按关键词检索候选基因
details GENE_ID      查询 DMv8.2 基因详情
```

## 验证命令

```bash
python3 "${HERMES_SKILL_DIR}/scripts/query_potato_gene.py" search "PYL8"
python3 "${HERMES_SKILL_DIR}/scripts/query_potato_gene.py" details DM8.2_chr06G09000
```

API 有时会把“找不到数据”的说明放在普通字段中而不是顶层 `error`，必须由 AI 阅读完整响应后判断，脚本不做语义推断。

## 注意事项

- 当前环境可能没有 `python` 命令，示例统一使用 `python3`。
- API 返回的序列和参考文献信息可能很长；不要无条件塞进最终回答。
- `ID_reported` 经常包含多个历史版本 ID，向用户展示时可适当截断，但保留关键匹配项。
- 主 API 超时或返回 5xx 时，可用 Potato Agent Gene Catalog 查询 `https://potato-agent.ynnu.edu.cn/api/v1/genes/search?q=<query>`，取 `genes[].geneId` 后访问同站的 `/api/v1/genes/<geneId>`。基因坐标取 `gene.location`，代表转录本坐标取 `transcripts[]` 中 `isRepresentative=true` 的 `location`。
