# 工具说明：每个入口做什么、出来的是什么

这个 Skill 的工具分三层：**路径入口**（智能体直接调用的命令）、**库模块**（路径入口用的，不直接调用）、**环境与自检**。
所有路径入口都是确定性的：同一份输入连跑两遍，输出逐字节相同（原证据链分步运行的 `result.json` 里的起止时间、耗时，和记着它的 `SHA256SUMS`，是运行记录，每次不同）；都不联网、不改原图、不猜值；所有输出里的 `engineering_approved` 和 `formal_calculation_authorized` 都是 false——出来的是研究级成果，不是工程批准。

## 通用约定

| 项 | 约定 |
|---|---|
| 输出目录 | 必须是输入以外的目录，而且**还不存在**（已经建好的空目录也会被拒绝，退出码 2）：由工具自己建，父目录先建好；每次运行用新目录，旧的不覆盖 |
| 退出码 | 0 完成；10 部分（有成果，但有写明的假设或弱项）；4 阻塞（没有成果，原因在回执里）；1 失败（程序异常，现场在 `error.log`）；2 命令行参数写错 |
| 读不了的输入 | 图读不进来（不是 DXF、截断了、DWG 转不出）在判图种、船壳、读布置图、装配里都是 4，原因在回执里；输入的路径不存在、`--oda` 指向不存在的文件、船壳的 `--opts` 不是 JSON 对象是 2。这几条路径里 1 只留给程序自己出错（原证据链的 `verify` 发现输出目录被改过、缺文件时也退出 1，是它原有的约定，打出的 JSON 里 `error` 写明差在哪） |
| 先读什么 | 先读回执（哪个入口写哪个文件见下面“回执文件与状态”）：status、weak、assumptions 或 blocked，再读别的输出 |
| partial（10） | 成果可以用，但 weak 里列的每一项都要当假设或限制处理，不能写成“已核实” |
| 坐标 | 船体坐标：x 向首、y 向左舷、z 自基线向上，单位米。GLB 按 glTF 的 Y 向上存，`asset.extras.coordinates` 里记着换算关系（`coordinate_contract.py`） |
| 从哪运行 | Skill 目录里的说明和脚本：从 Skill 目录运行（`python scripts/…`），用安装时锁定的解释器。用轮包装好的环境：`ship-reconstruction <子命令>`，子命令和脚本的对应见 SKILL.md“原证据链的几个入口是什么关系” |

### 回执文件与状态

| 入口 | 回执文件 | 状态 |
|---|---|---|
| `route_drawings.py`、`lines_plan.py`、`fallback.py`、`arrangement_read.py`、`arrangement.py` | `receipt.json`（在 `--out` 目录里） | `complete`（0）、`partial`（10）、`blocked`（4）、`failed`（1） |
| `grade_by_use.py` | `grading.json`（在 `--out` 目录里；另有 `grading.md`、`assumptions.json`、`SHA256SUMS`） | `complete`（0：`--require` 要的那一类过了）、`partial`（10：没过）、`blocked`（4：读不了；文件、证据和回执对不上号；`hull.glb` 独立重测和自报的对不上；JSON 里有 NaN/Infinity）、`failed`（1） |
| `preview.py` | `preview.png`、`preview.json`（在 `--out` 目录里） | `complete`（0）、`blocked`（4：图读不了）、`failed`（1） |
| `delivery_note.py` | `交付说明.md`（在 `--out` 目录里；另有 `说明依据.json`、`SHA256SUMS`） | `complete`（0）、`blocked`（4：要读的文件缺了或读不了、不是合法的 JSON，或定级结果和交付的文件对不上号） |
| `selftest.py`（安装后 `ship-reconstruction selftest`） | `selftest.json`、`selftest.md`（在 `--out` 目录里） | `complete`（0：每一步都和已知答案一致）、`partial`（10：有不一致的）、`blocked`（4：预检没过）、`failed`（1） |
| `arrangement_find.py` | 不写文件：JSON 打印在标准输出里（`status`、`exit`、`view`、`lines`、`texts`、`cites`、`empty`） | `complete`（0）、`partial`（10：有的项没找到，看 `empty`）、`blocked`（4）、`failed`（1） |
| 安装后的 `ship-reconstruction reconstruct …`（仓库里 `research_workflow.py`；`ship-reconstruction workflow` 即 `agent_workflow.py`） | `receipt.json` | 不带 `--review` 的自动路径：`partial`（10）、`needs_confirmation`（4：没有成果、要人审核，读 `review-needed.json`）、`blocked`（4）、`failed`（1）。带 `--review`：`complete`、`partial`、`blocked`、`failed`，成果明细在 `execution/result.json` |
| 分步的 `independent_cli.py run` | `result.json`（在 `--out` 目录里） | `complete`、`partial`、`blocked`、`failed` |
| 较早的 `scripts/reconstruct.py` | `report.json` | `needs_evidence`（退出码 4）、`bounded_model`（0）、`partial_surface`（0） |

安装后的 `ship-reconstruction` 是几个脚本的外壳：`reconstruct` 对应 `research_workflow.py`，`workflow` 对应 `agent_workflow.py`，`plan` 对应 `plan_drawings.py`，`preflight`、`seal`、`run`、`verify` 对应 `independent_cli.py`，参数相同。说明里命令例子中的 `drawings`、`inputs` 是原图目录的名字，不是子命令。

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
python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> [--opts '<JSON>'] [--dx 0.1] [--oda <转换器>] [--bigfont <编码>] [--units-per-m 每米图纸单位]
python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> --table-interpretation <候选解释.json>     # 表头的含义认不出时：候选解释交给流程核验
python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> --assume-symmetric                   # 只带着人的确认用（见下）
```

三条路怎么选（A 直接建模、B 给候选解释／比例以后重跑、C 备用几何建模路径）和每条阻塞原因该走哪条，见[算法选择指南](tool-selection.md)“型线图出整船：三条路”；`blocked` 的每一句都写着下一步。只有调用方核过图纸才能用的参数：`--table-interpretation`、`--units-per-m`（记弱项 `scale_given_by_caller`，带着它科学几何过不了）。图上有明确的非对称证据（写明两舷不一样的注记、另一侧的线镜像以后对不上）时阻塞 `asymmetric_hull`，不自动镜像：遇到没有解决的 `asymmetric_hull`：**报告冲突，停止建模**。智能体不得自行加 `--assume-symmetric` 继续，也不得改走按镜像搭的备用路径绕过。认为是误检的，要由用户提供能解决这一具体冲突的图纸证据，再按已有的人工确认流程确认；确认了以后，才可以带着人的确认用 `--assume-symmetric` 重跑，记成弱项 `symmetry_given_by_caller`（带着它科学几何过不了）。智能体自己看图觉得是误检，不算确认。

一张图里同时有完整型值表和三个视图时，自动找型值表、定三个视图的坐标架、给曲线认身份、搭出封闭的整船船壳，并量质量。出来的是 `hull.glb`、`receipt.json`、`identification.json`、`quality.json`、`table-vs-model.csv` 等。图按比例缩着画、说明文字里又不写单位时它不猜比例：阻塞（退出码 4，`scale_conflict`），话里写两头的数各是多少，由人核对以后用 `--units-per-m` 给；网格没有通过封闭核验时不出模型（`mesh_not_verified`，退出码 4），不报成“部分”。型值表的表头认不出、站号不是数字时如实阻塞，并把中间识别结果写进 `table-evidence.json`（`--table-evidence-only` 可随时只导出它）；调用方（智能体）可以用 `--table-interpretation` 提候选解释（每列是什么、站号是哪列哪行），每一条都由流程拿图纸曲线、剖面、尺寸、单位证据核验（回执的 `table_interpretation_check`），核不住的记弱项 `table_interpretation_unverified`。表头文字只在一处解释（`core/table_semantics.py`，历史链 S2 读表也从这里取）：站号和纵向位置并存时纵向位置不当站号（逐站核它和站号成不成等距，并当比例的证据），水线表头把编号和带单位的高度写在一起（`WL1 0.750m`）时读成高度，重复的表头不让后一列盖住前一列；认不出的写法照旧走候选解释。运行目录里的 `offset-observations.json` 是核过的型值表换成的标准化数据（米、逐格带原文和图元句柄），其中 `waterlines` 是历史链 `reconstruct`／`geometry.build_shell` 用的行格式——两条路径共用这一份。
**范围：整船船壳，不含构件、舱室。** 做法、质量数字的口径、已知限制见 [型线图整船路径](lines-plan.md)。独立于 S2–S6。

高精度路径走不完时（例如型值表没有甲板边线两列，停在 `no_deck_edge`），用备用几何建模路径：

```sh
python scripts/fallback.py <型线图.dxf|.dwg> --out <新目录>          # 就是 lines_plan.py 加 --fallback；安装后 ship-reconstruction fallback，参数同 hull
```

读图、配准、单位同上；然后拿历史链现成的 `geometry.read_curves`、`build_shell`、`quality` 和坐标契约搭一个**表域模型**（型值表印着数的格点，格点之间是直线，两头封平）：封闭、无自交，但甲板边线、梁拱、舷弧、首尾、表里没有数的部分都没有建，**最多定到视觉展示**。缺多少、离图上的线多远都写在回执和 `quality.json` 里。三条路径怎么选、各自的精度和覆盖率见 [型线图整船路径](lines-plan.md)“备用几何建模路径”。

### 3. 布置图 → 候选 → 布置表 → 装配：`scripts/arrangement_read.py`、`scripts/arrangement_find.py`、`scripts/arrangement.py`

| 命令 | 做什么 | 出来的范围 |
|---|---|---|
| `python scripts/arrangement_read.py <图纸.dxf> --out <新目录> [--name 图名] [--hull 船壳.glb] [--bulkhead-thickness 米] [--plan 已有的布置表.json]`（板厚是调用方给的数，0 到 0.2 米；候选里一律记成假设，要它算来自图纸得人在布置表里写上标注的句柄） | 从总布置图、基本结构图这一类自然图纸读出肋位表、各视图的坐标架、高度线、横向边界线、舱室名（带句柄），出候选布置表（横舱壁、舱室） | **候选**，不是模型。要人看过 `candidates.json` 和 `weak` 再往下走 |
| `python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf> --vline x …` 或 `--hline y …`（可带 `--range`、`--text`、`--handles`）；没有读图结果的图用 `--hand-view --origin --units-per-m --axes [--at]` 人工读定坐标架 | 按位置找线和字，给出句柄、位置、长度、图层，给布置表的 `source` 用 | 那个位置上的**候选图元**，是不是要找的那条要人看 |
| `python scripts/arrangement.py <船壳.glb> --plan <布置表.json> --out <新目录> [--drawing 图名=文件.dxf …]`（船壳要带坐标契约，型线图路径出的 `hull.glb` 就有；别的来源的船壳没有坐标契约时报阻塞） | 把布置表里的构件搭成网格装到封闭船壳上（布置表里写了哪些构件就装哪些，可以只做一部分），逐个核来源（句柄、原文），做图元的落点互核，出 `assembly.glb`、`assembly-index.json`、`assembly-report.json`、`receipt.json` | **研究级装配**：船壳＋布置表里的构件。构件的位置要人定，来源逐个标记（来自图纸／假设） |

**范围：半自动。** 读图自动出的只有肋位表、坐标架、横舱壁、舱室；甲板、舱口围板、上层建筑、设备的位置要人看图、量船壳后来定，再用找图元的工具换成句柄。
做法、来源怎么核、互核、拦挡规则、已知限制见 [布置表 → 装配](arrangement.md)。独立于 S2–S6。

### 4. 原证据链（S2–S6，冻结算法，没有改动）：局部片体、局部构件、安装关系、严格子集

| 命令 | 做什么 | 出来的范围 |
|---|---|---|
| `ship-reconstruction reconstruct <原图目录> --out <新目录> [--retained-cad 目录] [--oda …]`（仓库里：`python scripts/research_workflow.py <原图目录> --out <新目录>`；安装后的命令是它的外壳） | 只给原图时的自动路径：规划图纸、按原件指纹调查视图与肋位、核对单位和共同基准、投影调查，找有横剖支持的连续站，逐片出无符号局部半宽片体并做一次研究修正；有三层以上单值原水线和独立留出观测时自动试一次保水线 PCHIP | **带证据的局部船体片体，不是整船**（`unsigned_local_hull`）。`receipt.json` 里 `status=partial` 时交付 `assets` 里的可用资产；`needs_confirmation` 时没有成果，读 `review-needed.json` |
| 同上，加 `--review 请求.json`（请求包已经封存）；或 `ship-reconstruction workflow <原图目录> --review 请求.json --out <新目录>`（仓库里 `python scripts/agent_workflow.py`） | 有人工审核记录时的**一步式**走法：程序自己走完规划 → 校验请求 → 运行 → 校验输出，同一个目录可以恢复；请求包里写了 `review.evidence_subset` 时走严格子集 | 原证据链 S6 的成果（船体、局部结构、设备各自保留准入结果），明细在 `execution/result.json` |
| `python scripts/reconstruct.py <图纸目录> --out <新目录> [--profile 配置.json] [--curve-profile 配准.json] [--oda …]` | 较早的入口：带配置或局部曲面配准的局部重建 | `report.json`；状态 `needs_evidence`（退出码 4）、`bounded_model`、`partial_surface`（退出码 0） |
| `python scripts/plan_drawings.py <原图路径> --out <新目录>` | 从只读原图提取区域、视图和配准证据，登记建模准入 | `plan.json`、`geometry.json`、`view-evidence.json`：调查结果，不是模型 |
| `python scripts/s2.py run <图纸目录> --out <新目录>`（另有 `view_candidates` 和五项离线工具） | 由离线 CAD 直接生成几何观测（曲线、尺寸、候选视图） | `geometry.json` 等，给后续曲面和配准用 |
| `python scripts/s4_structure.py <输入> --out <新目录> [--mode model|observe] [--hull-glb 船壳.glb]`；`scripts/s4_validate.py <输出>`；`scripts/s4_hull.py <船壳> <构件> --out <新目录>` | 从两幅有控制点的正交视图登记并验证有标注的结构轮廓；读回复验；在共同船轴里核对闭合船体和结构实体的相交、接触与裁切 | 局部构件候选和验证结果 |
| `python scripts/s41.py …`；`python scripts/s41_validate.py <目录> [--source 原图] [--hull-glb 船壳]` | 从原始图纸重建结构证据图，定构件的安装位置；读回复验 | 局部板件的安装关系（船轴投影、定位），带证据 |
| `python scripts/s6.py [图纸目录] --out <新目录> [--local-reference …] [--synthetic-common-datum] [--mode strict|demo] [--curve-profile …] [--recover-from …]`；`--verify --out <运行目录>` | 统一图纸入口：船体、局部结构和设备各自保留准入结果；校验已封存的运行 | 严格模式只装配有安装证据的资产；`demo` 只对登记了共同基准假设的合成输入 |
| `python scripts/independent_cli.py preflight / seal --request 请求.json / run --request 请求.json --out runs/<新目录> / verify --out runs/<目录>` | 独立 Skill 的统一入口，**分步**做上面一步式的那件事：校验请求包；`seal` 把人工审核记录封存绑定到整套图纸指纹（只在人工确认以后运行）；`run` 调用冻结的 S6 入口，写 `result.json`；`verify` 校验输出指纹和封存清单 | 同 S6；每一步有回执。封存是完整性绑定，不是身份签名。`seal` 改写请求文件以前，把原来那一份另存为 `<请求文件>.before-seal-<指纹前 12 位>`，回执里记着它的文件名和指纹 |
| EVID-04 严格子集（`scripts/evidence_subset.py`；请求包封存后 `ship-reconstruction reconstruct <原图目录> --review 请求.json --out <新目录>`，或分步的 `run`、`verify`）：`review.evidence_subset` 里按输入 DXF 分列 `admit`、`disputed`、`dependencies` | 整张图不能放行时，只用批准的图元建模；没有列入准入集的实体默认排除 | **只用批准的图元交付的局部船体**；partial 只交付局部模型，blocked 的 assets 为空。派生的 DXF 每次写出同一串字节（`scripts/stable_dxf.py`），记着它指纹的 `subset-index.json`、回执、逐面证据两次运行逐字节相同 |

各步的契约、退出码和失败状态见 [S2 工具契约](s2.md)、[S4](s4-structure.md)、[S4.1](s41.md)、[S6](s6.md)、[跨视图证据](cross-view-evidence.md)、[局部曲面配准](curve-patches.md)、[能力与门槛](capabilities.md)。

### 5. 交付以前：按用途定级、写交付说明：`scripts/grade_by_use.py`、`scripts/delivery_note.py`

| 命令 | 做什么 | 出来的范围 |
|---|---|---|
| `python scripts/grade_by_use.py --hull <型线图路径的运行目录> [--assembly <布置表路径的运行目录>] [--read <读布置图的运行目录> …] --out <新目录> [--require display\|scientific\|structure\|none]` | 只读各条路径已经写出的文件：视觉展示、科学几何、结构功能三类各过一道门禁，核装配和船壳是不是同一个船壳、同一套坐标，把研究模型的假设逐条列成清单；船壳、装配各报各级，整套取最低的那级。证据先对得上号才定级：回执把 `quality.json`／装配证据绑到这一次运行（`evidence` 里的指纹）、船壳的网格拓扑从 `hull.glb` 字节独立重测（自报和重测对不上是阻塞）、JSON 里不收 NaN/Infinity、误差得是非负的有限数、计数得是真整数 | **定级，不是模型**：`grading.json`、`grading.md`（三类各过没过、每一项的实测和门槛、能交付到哪一级）、`assumptions.json`、`SHA256SUMS` |
| `python scripts/delivery_note.py --out <新目录> [--route <分流目录>] [--hull <型线图路径的运行目录>] [--read <读布置图的运行目录> …] [--assembly <布置表路径的运行目录>] [--grade <定级目录>] [--run <原证据链分步运行的输出目录>]` | 把各条路径的回执和定级结果读回来，写成给评审人先看的一页：出了什么、依据是什么、哪里弱、哪里要人看；每一类假设、弱项最多列 8 条，其余的指出在哪个文件里。给了定级目录时先核身份：定级结果记的证据指纹逐份对上交付的这些文件，对不上不写（退出码 4） | **交付说明**：`交付说明.md`、`说明依据.json`（读了哪些文件、各自的指纹；`identity` 记核对过的证据指纹）、`SHA256SUMS`。没有给定级目录时，这一页不说能交付到哪一级；只给阻塞的船壳回执（可附分流）时，结论一栏写“本次提供的船壳运行未交出可定级模型，不作模型定级”，不叫人去定级（重试成功过的要拿实际成功的目录定级） |

**范围：确定性。** 科学几何的数字是流程自量的，不是独立验收；网格的封闭、干净、一整块由定级工具从模型文件字节独立重测；结构功能那一道现在过不了（缺独立验收记录和工程批准）。门槛是研发侧的交付分级门槛。做法和已知限制见 [按用途分级交付](use-classes.md)。要人看图、判断、确认的事见 [人工审核指引](review-guide.md)。

## 库模块（不直接调用）

| 模块 | 作用 |
|---|---|
| `linesplan/`（`dxfio`、`table`、`lines`、`hull`、`metrics`、`report`、`fallback`） | 型线图路径：读 DXF、找表读表、认视图和曲线、拼剖面和船壳、量质量、写报告；`fallback` 是备用几何建模路径（把配准的结果写成历史链船壳算法要的规格，对图上的线和尺寸） |
| `core/table_semantics.py` | 图纸语义中间层：表头文字、站号、格子里的数各是什么意思，只在这一个地方解释；整船路径和历史链 S2 都从这里取。隔着空白的两个数字不拼成一个数，站号和纵向位置分开，读不出的写明原因 |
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
| `python scripts/preview.py <图纸.dxf\|.dwg> --out <新目录> [--width 2400] [--window x0 y0 x1 y1]`（安装后 `ship-reconstruction preview …`） | 图纸预览：把模型空间画成 `preview.png`，给智能体和人“看图”用——读表认不出来、要判断哪个视图是哪个、表在图的什么位置时先看这个。线、曲线、块引用里的内容、尺寸标注的线都画；英文和数字按点阵字画出来，中文是蓝框加编号，内容在 `preview.json` 的 `image.texts` 里（逐条的键是 `id`、`text`、`handle`、`px`、`box_px`：编号、文字、句柄、插入点的像素坐标、包围盒，原点在预览图的左上角、y 向下；没有绑定句柄的块属性句柄是空的；字太小的不列，数目在 `image.texts_too_small`）；`--window x0 y0 x1 y1` 按图纸坐标放大看一块（先看全图，再按表或视图的范围放大）。不依赖绘图库，只读图。**还没有视图坐标架、要先知道图上有哪些文字和句柄时，先用它**（比如布置图上只做全图的文字发现）：结果只当原始线索，不拿像素位置换算船体坐标，句柄是空的不算数，小窗里、被截断的标注可能缺；`arrangement_find.py --anywhere` 也要先有候选或人工坐标架 | `preview.png`、`preview.json`（画的是哪张图、哪个窗口、每个文字的编号和位置）。只用来看，不用来量尺寸，不是成果 |
| `python scripts/selftest.py --out <新目录>`（安装后 `ship-reconstruction selftest --out <新目录>`） | 自检：预检，用包里自带的合成样例走一遍原证据链，再用现场生成的合成图把判图种、整船船壳、读布置图、找图元、装配、按用途定级各走一遍，每一步和已知的答案比。装好以后跑一遍；约 10 秒 |
| DWG 转换（各入口的 `--oda`，或本机 `dwg2dxf`） | 转换器打到标准输出、标准错误里的话，各自末尾 2000 个字符记在转换记录的 `converter_output` 里（一步式的 `cad/conversion.json`、型线图路径回执的 `dxf.conversion`）；转换失败时错误信息带着它的末尾。转换器、原件、转换件分别记指纹；本机的临时目录路径不外带 |
| `python scripts/run_assertion_tests.py <文件>` | 跑一个“零参数断言”的测试文件，不加运行时依赖 |
| `python -m unittest discover -s tests` | 全部单测（只用现场生成的合成图和合成船壳） |
| `python benchmarks/check.py --out <安装目录以外的新目录>` | 先核冻结基准的指纹（`benchmarks/frozen.sha256.json`），再对两张冻结的合成图纸重跑一遍、按八项几何测量评分，结果写在输出目录的 `operational-metrics.json`。**它的退出码 4 在冻结基线上就有**（B 图的型宽相对误差 0.00925 超过门槛 0.0075，其余 15 项测量和两张图的型值表对照都过）：回归时看的是这 16 项测量和型值表对照的数字与基线逐数相同，不是退出码 0；门槛和评分程序不动 |
| `python benchmarks/lines-plan/run_suite.py` | 型线图合成套件（47 个变体），与 `benchmarks/lines-plan/baseline/` 逐项比；改过读图或拼船壳的代码必须重跑 |
| `python -m unittest discover -s tests -p 'test_arrangement*.py'`、`-p 'test_route_drawings.py'` | 改过布置表路径、分流工具后必须重跑 |
