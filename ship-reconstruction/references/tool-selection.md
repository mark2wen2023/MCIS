# 算法选择指南：按船舶、图纸与任务选工具

先问三件事，三者定了，路径基本唯一：

1. **手上是什么图。** 一张型线图？总布置图、基本结构图？典型剖面结构图？只有局部详图？——用 `python scripts/route_drawings.py <原图> --out <新目录>` 判，看 `routing.json` 里每张图的 `kind` 和 `agreement`。
2. **要的是什么。** 整船船壳；甲板、舱壁、舱室、设备这些构件；带证据的局部片体；构件的安装关系；静水力复算。
3. **成果给谁用。** 研究对照、评审、演示可以；**工程计算、事故定量分析、实船物理计算的权限现在不放行**（所有输出 `engineering_approved=false`、`formal_calculation_authorized=false`），谁来要都不给。

## 决策表

| 要做的事 | 需要的输入 | 走这条路径 | 得到什么 | 输入不满足时 |
|---|---|---|---|---|
| 整船船壳（研究级） | 一张型线图：完整型值表＋三个视图 | `scripts/lines_plan.py` | 封闭的整船船壳 `hull.glb`，逐项质量数字 | 没有型值表、或视图对不上型值表：阻塞，原因在回执里。**没有型线图就出不了整船船壳**，原证据链的自动路径只出局部片体 |
| 全船的甲板、舱壁、舱室、主要构件 | 型线图路径出的 `hull.glb`＋总布置图、基本结构图（带肋位刻度尺）；剖面图可选 | `scripts/arrangement_read.py` → `scripts/arrangement_find.py`（人定位置后换成句柄）→ 写布置表 → `scripts/arrangement.py` | 研究级装配；每个构件标明来自图纸还是假设；图元落点互核 | 没有船壳：只能读出候选。没有带肋位刻度尺的图：坐标架要人工读定，写成假设 |
| 带证据的局部船体片体 | 原图（最好有独立的留出观测） | `scripts/reconstruct.py` 或 `scripts/research_workflow.py` | 逐面带来源的局部片体（`unsigned_local_hull`），留出残差 | 证据不足：`needs_confirmation`／`blocked`，不出模型 |
| 只用批准过的图元建模（EVID-04） | 人工审核记录＋原图 | `scripts/independent_cli.py preflight / seal / run / verify`（请求里写 `review.evidence_subset`） | 只用准入图元搭的局部船体；原件、选择、理由、依赖的指纹绑定 | 审核记录没封存、或封存后原件变了：阻塞。智能体不得自行封存审核 |
| 局部构件的安装位置 | 两幅有控制点的正交视图（结构图） | `scripts/s4_structure.py` → `scripts/s41.py` → `scripts/s4_validate.py`、`scripts/s41_validate.py` | 局部板件的登记、验证、安装关系（带证据图） | 证据不够：保持未安装，不猜 |
| 船体、局部结构、设备的统一装配（研究） | 同一研究对象的图纸目录 | `scripts/s6.py <图纸目录> --out <新目录>`（`--mode strict` 或 `demo`） | 各自保留准入结果的装配和封存清单 | 严格模式下图纸缺证的内部结构保持未安装 |
| 排水体积校核（研究） | 封闭船壳 | 型线图路径的 `quality.json`（排水体积对图上写的数）；要分吃水体积、浮心、水线面积时用原证据链的排水体工具（[能力与门槛](capabilities.md) 里“单一闭合壳”一行） | 体积、浮心、水线面积 | 船壳不封闭：排水指标等待水密实体 |
| 只想知道这套图能做什么 | 任何原图 | `scripts/route_drawings.py --task hull|arrangement|local` | 每张图的图种、每条路径的范围、做不了的事 | 认不出就写认不出 |

## 路径怎么组合

**整船带构件**（最常见的完整流程）：

```sh
python scripts/route_drawings.py <原图目录> --out route --task arrangement   # 1. 判图种
python scripts/lines_plan.py <型线图> --out hull                               # 2. 整船船壳 → hull/hull.glb
python scripts/arrangement_read.py <总布置图.dxf> --out read_ga --name ga --hull hull/hull.glb   # 3. 读布置图，出候选和视图坐标架
python scripts/arrangement_read.py <基本结构图.dxf> --out read_st --name structure --hull hull/hull.glb
python scripts/arrangement_find.py --candidates read_ga/candidates.json --view <视图名> --drawing <图.dxf> --vline x …   # 4. 人定位置 → 句柄 → 布置表
python scripts/arrangement.py hull/hull.glb --plan <布置表.json> --out assembly --drawing ga=<图.dxf> --drawing structure=<图.dxf>   # 5. 装配＋核来源＋互核
```

第 4 步是人的工作：构件在哪一道肋位、离中线多远，是看图、量船壳得来的；找图元的工具只把这些位置换成那个视图里线和字的句柄。图上没有的、图纸之间对不上的，写成 `assumed` 或 `assumed_fields`，带理由。

## 为什么选这条，不选那条

- **整船船壳：型线图路径，不是原证据链的自动路径。** 原证据链的自动路径（S2 → 局部片体）设计上就是“带证据的局部船体”，在一张完整的型线图上也只出得了有横剖支持的几站；型线图路径用整张型值表和三个视图搭整船。在一张真实型线图上：型线图路径出封闭整船（逐站留一法平均 2.4 毫米、最大 27 毫米），自动路径出一块局部片体。要局部片体的逐面证据和留出验收时才走自动路径。
- **全船构件：布置表路径，不是 S4／S4.1／S6。** S4、S4.1 从两幅有控制点的正交视图登记局部结构轮廓、定安装位置，强在逐面证据和证据图，弱在只管局部；布置表路径一次搭全船的甲板、舱壁、舱室，但构件的位置要人定。要“有据的局部构件和它的安装关系”走 S4／S4.1；要“全船的舱室划分和主要构件”走布置表路径。
- **候选不是模型。** `arrangement_read.py` 出的候选布置表、`plan_drawings.py` 出的调查，都要人看过才能往下走。把候选直接交给装配工具，互核过也只说明换算一致，不说明候选就是实船的东西。
- **严格子集只有一条路。** 整张图不能放行、只能用批准过的图元时，只能走 EVID-04（封存审核 → `run`）。别的路径不知道哪些图元被批准过。

## 按图纸条件要注意的

| 图纸条件 | 影响 |
|---|---|
| 没有型线图 | 出不了整船船壳，也出不了装配用的船壳；只能读候选、走原证据链的局部路径。如实告诉用户，不要拿局部片体充整船 |
| 典型剖面结构图 | 没有肋位刻度尺，读图工具读不出坐标架。要用它时，人工读定视图的坐标架（原点取中线和基线的交点、每米多少图纸单位），在布置表里标成假设，拿船壳在那一站的剖面核 |
| 型线图整张斜着画、转置的型值表、英文表头、大字体转义 | 型线图路径都支持（合成图上核过） |
| 布置图的刻度尺两头没有 BL 或 CL | 读不出是侧视图还是俯视图，这张图的刻度只参与肋位表决，高度线和舱室名不读 |
| 局部详图、剖面图上的小刻度尺 | 位置可能偏十几厘米，读图工具按弱项报（`ruler_local_mismatch`），不要拿它定位置 |
| 两张图之间对不上（层高、尾端、板厚） | 不采信哪一边；取一个并写成假设项，理由里写两张图各是多少 |
| 图纸是扫描件或图片 | 这个 Skill 只读 DXF／DWG，不做矢量化；先由人转成矢量图 |
| 文字是镜像的、块里的图元 | 两条读图路径都会把镜像文字的位置订正；块里炸出来的图元没有句柄，引用不了，不参与 |

## 常见的选错（都是真实发生过的）

- **以为自动路径出的是整船。** 用户只给了原图，跑了默认入口，拿到一块局部片体，以为 Skill 只能做局部——其实那张图里有完整型值表，该走型线图路径。（使用反馈第一条。）
- **图种只看标题里的几个词。** 一张典型剖面结构图，因为标题里没有判法认的那几个词，被判成“不认识的图”。现在判图种先看结构（型值表、肋位刻度尺），文字只是佐证。
- **把候选布置表当成模型交出去。**
- **没读 weak 就报“完成”。** 回执是 partial（10）时，weak 里的每一项都是限制。
- **把合成套件通过当成通用。** 合成图只覆盖已核实的那几种画法；真实图上的结论都标“单船”。

## 选对了以后怎么确认

1. 回执的 `status`：`complete` 才是没有写明的弱项；`partial` 逐条读 `weak`、`assumptions`；`blocked` 读原因，不绕过。
2. 路径的范围对得上要做的事：`routing.json` 的 `paths[].scope` 写着“整船船壳”“候选布置表”“局部片体”“研究级装配”。
3. 该有的独立核对做了：型线图路径看 `quality.json` 的留一法和图线落位；布置表路径看 `assembly-report.json` 里每类构件“来自图纸／假设”的数字和 `geometry_checked`。
4. 模型的数字从文件里读回来，不从日志里抄。

## 改了代码之后

| 改了什么 | 必须重跑 |
|---|---|
| 型线图路径的读图或拼船壳代码 | 合成套件 `benchmarks/lines-plan/run_suite.py`（39 个变体，与基线逐项比）；再对真实型线图重跑一遍 |
| 布置表路径（读图、找图元、搭构件、核来源） | `python -m unittest discover -s tests -p 'test_arrangement*.py'` |
| 分流工具 | `python -m unittest discover -s tests -p 'test_route_drawings.py'` |
| 任何脚本 | 全部单测 `python -m unittest discover -s tests`；冻结基准 `python benchmarks/check.py --out <安装目录以外的新目录>` |
| SKILL.md 和说明文档 | 让一个没参与写的智能体按说明选一遍路径（见 [给审查者的说明](feedback-loop.md) 末尾） |
