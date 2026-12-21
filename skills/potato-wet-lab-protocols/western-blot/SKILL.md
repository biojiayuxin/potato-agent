---
name: western-blot
description: 蛋白免疫印迹（WB）参考步骤：电泳、PVDF 湿转、抗体孵育、化学发光检测与试剂配制。
version: 1.0.5
author: Potato Agent
metadata:
  hermes:
    tags: [western-blot, protein, sds-page, pvdf, wet-lab, protocol]
---

# 蛋白免疫印迹（Western blot）

本技能提供蛋白免疫印迹（Western blot，WB）的参考步骤。实际操作应根据用户实验室的设备、试剂、样品特性及目标蛋白，结合经验证的实验条件进行调整。

## 适用范围与输入

用户咨询 WB 实验流程、配套试剂配制、实验准备或周期估算时使用。参考流程采用 SDS-PAGE 分离蛋白、PVDF 膜湿法转移、一抗与 HRP 标记二抗依次孵育，以及 Millipore WBKLS0500 底物化学发光检测。尚未确定的条件以“＿＿＿＿”留空，未补充前不推定具体参数。

按任务需要明确样品来源与处理状态、样本数、蛋白浓度、目标蛋白分子量、凝胶孔数及厚度、实际使用的电泳与转膜设备、抗体及检测体系。默认使用 PVDF 膜。上样体积以所用胶孔的最大容量为上限，结合最终上样液的蛋白浓度确定蛋白量，不规定统一的每孔蛋白质量。已明确的信息直接采用；调整电泳、转膜或孵育条件后，相应更新试剂需求和周期估算。

## 流程衔接与按需读取

给出完整操作步骤或核算周期前，读取 [references/protocol.md](references/protocol.md) 和 [references/equipment.md](references/equipment.md)。仅查询上样体积上限、设备或转膜装配时，读取设备文件；仅查询配方时，读取 [references/reagents.md](references/reagents.md)。Hermes 按需调用示例：`skill_view(name="western-blot", file_path="references/protocol.md")`；其他参考文件同理。

| 前置环节 | 衔接要求 | 相关技能 |
| --- | --- | --- |
| 植物蛋白提取与定量 | 根据样品状态确定是否仍需加入上样缓冲液及热处理；采用现有变性提取方案获得的样品，不再追加浓缩 SDS 上样液，也不默认重复热处理 | [植物蛋白提取](../plant-protein-extraction/SKILL.md)；按需调用 `skill_view(name="plant-protein-extraction")` |
| SDS-PAGE 凝胶制备 | 根据目标蛋白及实验条件选择凝胶浓度和规格，完成制胶后衔接上样、电泳 | [PAGE 胶配制](../page-gel-preparation/SKILL.md)；按需调用 `skill_view(name="page-gel-preparation")` |

本技能不重复制胶和蛋白提取过程。非变性提取样品仅取用于 WB 的分样进行上样前处理。电泳及转膜采用用户实验室实际配置的设备；Bio-Rad Mini-PROTEAN Tetra、Mini Trans-Blot 及 Trans-Blot Turbo 仅作为设备参考。其中，本流程的转膜装配、冷却及 100 V、1 h 条件以 Mini Trans-Blot 湿转装置为例，使用其他设备时按相应说明书调整。

## 实验前准备

提供完整流程或排期前，先提醒用户备齐材料、设备和试剂，并核对以下就绪条件。仅回答局部问题时，列出与该问题相关的准备事项。

| 类别 | 准备要求 |
| --- | --- |
| 样品与凝胶 | 已提取的蛋白样品、相应浓度信息和 SDS-PAGE 凝胶；记录样本数、分组、上样顺序及样品是否已完成变性处理。按孔数、胶厚及梳子规格核对最大上样体积，计入上样缓冲液和染料体积；容量表及计算方法见 [references/equipment.md](references/equipment.md) |
| 仪器 | 实验室现有的垂直电泳装置、转膜装置及匹配电源、移液器、计时器；封闭、抗体孵育和洗膜建议使用水平振荡仪轻微振荡。需要制样时准备可达 100 °C 的加热设备。使用 Mini Trans-Blot 时，另备预先冻实的配套冷却芯、磁力搅拌器和搅拌子，单批最多处理 2 块小型凝胶；其他设备按实际容量及冷却要求准备。显影使用实验室现有的适用于 HRP 化学发光检测的设备，具体操作依据实际设备及其说明书确定 |
| 耗材 | 与凝胶尺寸匹配的 PVDF 膜、转膜滤纸及配套夹具和海绵垫、膜孵育容器、样品管和吸头；排气泡所需玻璃管或转膜滚轮。另备洁净的底物配液容器和膜托盘，检测所需配套耗材按实际设备要求准备。每块胶对应 1 张膜，其余耗材按实际装配和分样数准备 |
| 试剂 | 1× SDS-PAGE 电泳缓冲液、1× 转膜液、甲醇、PBST、5%（w/v）脱脂奶粉封闭液、一抗、HRP 标记二抗，以及 Millipore Immobilon Western 化学发光 HRP 底物（WBKLS0500）；需要制样时另备上样缓冲液。PBST 采用 Solarbio P1003 粉末配制，每袋溶于 2 L 水后加入 1 mL Tween-20 原液，浓度约为 0.05%（v/v）。抗体名称、厂家及货号根据实际实验确定，稀释比例依据该货号对应的 WB 使用说明及已验证的实验条件确定。配方见 [references/reagents.md](references/reagents.md) |
| 就绪条件 | 完成样品编号、泳道安排及设备预约；核对电泳和转膜装置的容量与工作状态。转膜液临用配制并预留冷却至 4 °C 的时间；Mini Trans-Blot 配套冷却芯按说明书加水后提前置于 −20 °C 冻实。含脱脂奶粉的溶液临用配制；预先安排凝胶平衡、膜处理和信号检测条件。显影前按膜面积配制底物工作液，预留约 10 min 回温至室温，可安排于末次洗膜期间。需要热处理时，提前将加热设备设至 100 °C |

电泳液和转膜液用量按设备工作容量确定。每张膜的封闭液、一抗工作液和二抗工作液通常各约 10 mL，具体体积按膜尺寸及所用容器调整，以轻微振荡时液体能够充分淹没 PVDF 膜为宜；洗膜液用量同样按容器及浸没情况确定。封闭液为以 PBST 配制的 5%（w/v）脱脂奶粉溶液。各项净需求与移液、转移损耗余量分别列出，余量注明计算依据。配液、设备准备及前置提取、制胶时间另计。

## 周期估算

以样品和凝胶已备妥、单批 1 块胶及 1 张膜、采用 Mini Trans-Blot 湿转为基准，完整周期从上样前处理开始，至信号检测完成结束。各定时步骤串行安排时，已具备上样条件的样品约需 **550.5–595.5 min（约 9.2–9.9 h）**；另需热处理时为 **555.5–600.5 min（约 9.3–10.0 h）**。上述小计包括凝胶平衡、膜预处理、底物工作液回温及底物孵育，不含人工操作、冷却、设备等待及图像采集时间。

| 阶段或安排 | 已知定时时长 |
| --- | --- |
| 电泳至底物孵育的主体步骤 | 约 515 min：电泳 90 min＋转膜 60 min＋封闭 120 min＋一抗孵育 120 min＋洗膜 30 min＋二抗孵育 60 min＋洗膜 30 min＋底物孵育 5 min |
| 凝胶平衡 | 电泳后在转膜液中平衡 15–60 min，按胶厚及实际设备说明书确定 |
| PVDF 膜预处理 | 甲醇浸润 0.5 min＋转膜液平衡 10 min，共 10.5 min |
| 底物工作液回温 | 混合后回温至室温，约 10 min；可安排于末次洗膜期间 |
| 需制样分支的热处理 | 100 °C，5 min；冷却至室温所需时间另计 |
| 各定时步骤串行进行，样品已具备上样条件 | `515 + (15–60) + 10.5 + 10 = 550.5–595.5 min` |
| 各定时步骤串行进行，另需样品热处理 | `515 + (15–60) + 10.5 + 10 + 5 = 555.5–600.5 min` |

上述小计均不等于完整实验周期。详细核算见 [references/protocol.md](references/protocol.md)。流程未设置过夜步骤；是否可在当日完成，取决于实际开始时间、操作安排及成像所需时间。凝胶平衡须在电泳后进行；人员、设备及操作衔接允许时，膜预处理可与凝胶平衡重叠，底物工作液回温可与末次洗膜重叠，并按实际重叠时长扣除重复计时。冷却芯冻结、工作液预冷和设备预约所需提前量另列。

多块胶或多张膜按电泳、转膜和孵育装置的有效容量分批。可同时运行的设备时间不直接乘以样本数，逐孔上样和逐膜处理等人工操作时间另计。不自行增设跨日暂停点或过夜孵育条件。

## 检测与保存

采用 Millipore WBKLS0500 进行 HRP 化学发光检测。鲁米诺试剂与过氧化物溶液按 1∶1（v/v）混合，按约 0.1 mL/cm² 膜面积配制工作液，回温至室温后与膜孵育 5 min。膜的放置方式、曝光条件及图像采集操作根据用户实验室实际使用的显影设备及其说明书确定。底物配制与保存见 [references/reagents.md](references/reagents.md)。

剩余蛋白样品的保存按相应提取方案执行。

## 方法来源文献

上样容量、转膜操作及化学发光检测参考以下厂家技术资料；设备展示页和规格依据见 [references/equipment.md](references/equipment.md)。

1. Bio-Rad Laboratories. *Mini-PROTEAN Tetra Cell Instruction Manual*. 10007296 Rev B，§1.3，印刷页码 3：每孔最大上样体积。[说明书公开副本](https://www.shuomingshuzhijia.com/135701.html)。
2. Bio-Rad Laboratories. *Mini Trans-Blot Electrophoretic Transfer Cell Instruction Manual*. M1703930 Rev E，§2.2、§3.1–3.2，印刷页码 5–9：转膜准备、装配、冷却及运行条件。[说明书公开副本](https://www.shuomingshuzhijia.com/135949.html)。
3. Millipore Corporation. 2005. *User Guide for Immobilon Western Chemiluminescent HRP Substrate*. P36599, Rev. A, 10/05，“Kit Contents”“Usage Guidelines”及“Chemiluminescent Detection”：WBKLS0500 组分、保存及化学发光检测条件。[原厂说明书公开副本](https://img65.chem17.com/1/20151228/635869316101549918625.pdf)；[副本下载页](http://www.qx147.com/Down-195775.html)。实际产品标签或随附说明书有更新时，以对应版本为准。
