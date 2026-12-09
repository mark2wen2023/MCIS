# 工具说明：每个入口做什么、出来的是什么

这个 Skill 的工具分三层：**路径入口**（智能体直接调用的命令）、**库模块**（路径入口用的，不直接调用）、**环境与自检**。
所有路径入口都是确定性的：同一份输入连跑两遍，输出逐字节相同；都不联网、不改原图、不猜值；所有输出里的 `engineering_approved` 和 `formal_calculation_authorized` 都是 false——出来的是研究级成果，不是工程批准。

## 通用约定

| 项 | 约定 |
|---|---|
| 输出目录 | 必须是输入以外的新目录；每次运行用新目录，旧的不覆盖 |
| 退出码 | 0 完成；10 部分（有成果，但有写明的假设或弱项）；4 阻塞（没有成果，原因在回执里）；1 失败（程序异常，现场在 `error.log`）；2 命令行参数写错 |
| 先读什么 | 每次都先读 `receipt.json`（原证据链有的入口叫 `result.json`）的 status、weak、assumptions 或 blocked，再读别的输出 |
| partial（10） | 成果可以用，但 weak 里列的每一项都要当假设或限制处理，不能写成“已核实” |
| 坐标 | 船体坐标：x 向首、y 向左舷、z 自基线向上，单位米。GLB 按 glTF 的 Y 向上存，`asset.extras.coordinates` 里记着换算关系（`coordinate_contract.py`） |
| 从哪运行 | 从 Skill 目录运行（`python scripts/…`），用安装时锁定的解释器 |

## 路径入口

### 1. 判图种、选路径：`scripts/route_drawings.py`

```sh
python scripts/route_drawings.py <原图（文件或目录）> --out <新目录> [--task classify|hull|arrangement|local] [--oda <转换器>]
```

一套原图里每张图是哪一类（型线图、总布置图、基本结构图、带肋位刻度尺但分不清是哪一种的图、剖面图、认不出），凭什么认出来的（型值表、肋位刻度尺、图种词各自的证据和句柄），
以及按用户要做的事该走哪条路径、那条路径出来的是什么范围、这套图做不了什么。只判图种、给路径，不建模。

- 图种按图纸的结构认，文字里的图种词只是佐证：有“行线＋列线”围出来、认得出站号列和表头含义的型值表是型线图；有两头标着 BL 或 CL 的肋位刻度尺是总布置图、基本结构图这一类；两者都没有、文字里有剖面一类的词是剖面图。
- `--task hull` 要整船船壳；`arrangement` 要甲板、舱壁、舱室、设备这些构件；`local` 要带证据的局部片体；缺省 `classify` 只判图种。`arrangement` 时这套图里有型线图的，`paths` 的第一条就是型线图路径（装配要先有船壳，它写明“先有封闭船壳”），其后是读布置图，最后是装配，照这个顺序做。
- 先读 `routing.json`：每张图的 `kind`、`agreement`（结构和文字对不对得上）、`paths[].scope`（出来的是整船、候选还是局部）、`cannot`（做不了的事）、`weak`。
- 一张大图（上万个图元）几秒到几十秒，一套四五张图半分钟左右。认不出图种的图、做不了的任务都是退出码 10，原因在 `weak` 和 `cannot` 里。
- 已核实：合成型线图（有线条的、没有画线的、转置的、斜着画的、英文表头的、大字体转义的）、合成布置图、临时画的剖面图和“什么都不是”的图；四张真实图各认对一次。认不出时它说认不出，不猜。

### 2. 型线图 → 整船船壳：`scripts/lines_plan.py`

```sh
python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> [--opts '<JSON>'] [--dx 0.1] [--oda <转换器>] [--bigfont <编码>]
```

一张图里同时有完整型值表和三个视图时，自动找型值表、定三个视图的坐标架、给曲线认身份、搭出封闭的整船船壳，并量质量。出来的是 `hull.glb`、`receipt.json`、`identification.json`、`quality.json`、`table-vs-model.csv` 等。
**范围：整船船壳，不含构件、舱室。** 做法、质量数字的口径、已知限制见 [型线图整船路径](lines-plan.md)。独立于 S2–S6。

### 3. 布置图 → 候选 → 布置表 → 装配：`scripts/arrangement_read.py`、`scripts/arrangement_find.py`、`scripts/arrangement.py`

| 命令 | 做什么 | 出来的范围 |
|---|---|---|
| `python scripts/arrangement_read.py <图纸.dxf> --out <新目录> [--name 图名] [--hull 船壳.glb] [--bulkhead-thickness 米] [--plan 已有的布置表.json]` | 从总布置图、基本结构图这一类自然图纸读出肋位表、各视图的坐标架、高度线、横向边界线、舱室名（带句柄），出候选布置表（横舱壁、舱室） | **候选**，不是模型。要人看过 `candidates.json` 和 `weak` 再往下走 |
| `python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf> --vline x …` 或 `--hline y …`（可带 `--range`、`--text`、`--handles`）；没有读图结果的图用 `--hand-view --origin --units-per-m --axes [--at]` 人工读定坐标架 | 按位置找线和字，给出句柄、位置、长度、图层，给布置表的 `source` 用 | 那个位置上的**候选图元**，是不是要找的那条要人看 |
| `python scripts/arrangement.py <船壳.glb> --plan <布置表.json> --out <新目录> [--drawing 图名=文件.dxf …]` | 把布置表里的构件搭成网格装到封闭船壳上，逐个核来源（句柄、原文），做图元的落点互核，出 `assembly.glb`、`assembly-index.json`、`assembly-report.json`、`receipt.json` | **研究级装配**：船壳＋布置表里的构件。构件的位置要人定，来源逐个标记（来自图纸／假设） |

**范围：半自动。** 读图自动出的只有肋位表、坐标架、横舱壁、舱室；甲板、舱口围板、上层建筑、设备的位置要人看图、量船壳后来定，再用找图元的工具换成句柄。
做法、来源怎么核、互核、拦挡规则、已知限制见 [布置表 → 装配](arrangement.md)。独立于 S2–S6。

### 4. 原证据链（S2–S6，冻结算法，没有改动）：局部片体、局部构件、安装关系、严格子集

| 命令 | 做什么 | 出来的范围 |
|---|---|---|
| `ship-reconstruction reconstruct drawings --out run`（`scripts/reconstruct.py`） | 只给原图时的自动路径：按原件指纹调查视图与肋位、核对单位和共同基准，找有三视图对应的连续站，生成无符号局部半宽片体；有三层以上单值原水线和独立留出观测时自动试一次保水线 PCHIP | **带证据的局部船体片体，不是整船**。`status=partial` 时交付 `receipt.assets` 里的可用资产 |
| `python scripts/research_workflow.py <原图目录> --out <新目录> [--retained-cad 目录] [--review 请求.json]` | 从整套原图跑既有流程：规划图纸、量图解比例尺和肋位、投影调查、逐片局部建模、一次研究修正 | 同上，逐片出 `unsigned_local_hull`；跨图共同基准等要复核的项列在 `review-needed.json` |
| `python scripts/plan_drawings.py <原图路径> --out <新目录>` | 从只读原图提取区域、视图和配准证据，登记建模准入 | `plan.json`、`geometry.json`、`view-evidence.json`：调查结果，不是模型 |
| `python scripts/s2.py run <图纸目录> --out <新目录>`（另有 `view_candidates` 和五项离线工具） | 由离线 CAD 直接生成几何观测（曲线、尺寸、候选视图） | `geometry.json` 等，给后续曲面和配准用 |
| `python scripts/s4_structure.py <输入> --out <新目录> [--mode model|observe] [--hull-glb 船壳.glb]`；`scripts/s4_validate.py <输出>`；`scripts/s4_hull.py <船壳> <构件> --out <新目录>` | 从两幅有控制点的正交视图登记并验证有标注的结构轮廓；读回复验；在共同船轴里核对闭合船体和结构实体的相交、接触与裁切 | 局部构件候选和验证结果 |
| `python scripts/s41.py …`；`python scripts/s41_validate.py <目录> [--source 原图] [--hull-glb 船壳]` | 从原始图纸重建结构证据图，定构件的安装位置；读回复验 | 局部板件的安装关系（船轴投影、定位），带证据 |
| `python scripts/s6.py [图纸目录] --out <新目录> [--local-reference …] [--synthetic-common-datum] [--mode strict|demo] [--curve-profile …] [--recover-from …]`；`--verify --out <运行目录>` | 统一图纸入口：船体、局部结构和设备各自保留准入结果；校验已封存的运行 | 严格模式只装配有安装证据的资产；`demo` 只对登记了共同基准假设的合成输入 |
| `python scripts/independent_cli.py preflight / seal --request 请求.json / run --request 请求.json --out runs/<新目录> / verify --out runs/<目录>` | 独立 Skill 的统一入口：校验请求包，把人工审核记录封存绑定到整套图纸指纹，再调用冻结的 S6 入口，最后校验输出指纹和封存清单 | 同 S6；每一步有回执。封存是完整性绑定，不是身份签名 |
| EVID-04 严格子集（`scripts/evidence_subset.py`，经 `independent_cli.py seal` + `reconstruct inputs --review 请求.json`）：`review.evidence_subset` 里按输入 DXF 分列 `admit`、`disputed`、`dependencies` | 整张图不能放行时，只用批准的图元建模；没有列入准入集的实体默认排除 | **只用批准的图元交付的局部船体**；partial 只交付局部模型，blocked 的 assets 为空 |

各步的契约、退出码和失败状态见 [S2 工具契约](s2.md)、[S4](s4-structure.md)、[S4.1](s41.md)、[S6](s6.md)、[跨视图证据](cross-view-evidence.md)、[局部曲面配准](curve-patches.md)、[能力与门槛](capabilities.md)。

## 库模块（不直接调用）

| 模块 | 作用 |
|---|---|
| `linesplan/`（`dxfio`、`table`、`lines`、`hull`、`metrics`、`report`） | 型线图路径：读 DXF、找表读表、认视图和曲线、拼剖面和船壳、量质量、写报告 |
| `arrangelib/`（`extract`、`find`、`hullq`、`build`、`evidence`、`crosscheck`） | 布置表路径：读布置图、按位置找图元、问船壳（顶面高度、半宽、甲板边缘线、剖面）、搭构件、核来源和拦挡、图元落点互核 |
| `core/`、`s2lib/`、`geometry.py`、`surface_core.py`、`waterline_grid.py`、`curve_patch.py`、`design_shell.py` | 原证据链：图纸解析、曲线配准、半宽曲面、水密性检查、局部片体、设计排水实体分层网格 |
| `parts.py`、`mda.py`、`installation_constraints.py`、`local_controls.py`、`projection_survey.py`、`evidence_axes.py`、`evidence_graph.py`、`agent_workflow.py` | 原证据链：构件与舱室、合成装配准入、安装文字判法、局部配准、投影调查、图解比例尺和肋位证据、可恢复的研究任务 |
| `accuracy_gate.py`、`holdout_quality.py` | 独立留出样本的精度评估（不通过就不放行）、对导出网格按留出曲线读回 |
| `coordinate_contract.py` | 船轴与交换轴的换算，所有 GLB 的 `asset.extras.coordinates` |

## 环境与自检

| 命令 | 用途 |
|---|---|
| `python scripts/preflight.py` | 校验 CAD 读取、空间查询、网格拓扑、CGAL 自交和点到曲面距离在本机能不能真的执行；缺依赖时登记环境阻塞 |
| `python scripts/install_env.py --venv <新目录> --wheelhouse <wheel 仓> [--lock 平台锁文件]` | 全新目录建独立环境，默认从本地 wheel 仓离线安装 |
| `python scripts/run_assertion_tests.py <文件>` | 跑一个“零参数断言”的测试文件，不加运行时依赖 |
| `python -m unittest discover -s tests` | 全部单测（只用现场生成的合成图和合成船壳） |
| `python benchmarks/check.py --out <安装目录以外的新目录>` | 先核冻结基准的指纹（`benchmarks/frozen.sha256.json`），再对两张冻结的合成图纸重跑一遍、按八项几何测量评分 |
| `python benchmarks/lines-plan/run_suite.py` | 型线图合成套件（39 个变体），与 `benchmarks/lines-plan/baseline/` 逐项比；改过读图或拼船壳的代码必须重跑 |
| `python -m unittest discover -s tests -p 'test_arrangement*.py'`、`-p 'test_route_drawings.py'` | 改过布置表路径、分流工具后必须重跑 |
