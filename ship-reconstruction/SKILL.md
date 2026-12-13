---
name: ship-reconstruction
description: 根据船舶 DWG、DXF、原始型线与可选设计排水实体，离线重建有来源证据的研究级船体、构件和舱室。按船舶、图纸与任务选工具：型线图出整船船壳，总布置图、基本结构图出构件装配，原证据链出带证据的局部片体、安装关系和严格子集。用于图纸识别、曲面重建、静水力复算、模型导出、盲测和资料缺项登记。适合由支持命令执行的不同智能体调用。
---

# 船舶三维重建

## 先选路径：按船舶、图纸与任务

拿到任务先问三件事，三者定了，路径基本唯一。完整的决策表、几条路径怎么组合、为什么选这条不选那条，见[算法选择指南](references/tool-selection.md)；每个入口的参数和输出见[工具说明](references/tool-guide.md)。

**第一次使用，照这五句走：**

1. `python scripts/route_drawings.py <原图> --out <新目录>` 判图种；认不出就请人看图，不替人猜。
2. 要**整船船壳**，图里有型值表和三个视图：走型线图路径的三条路——A 直接建模；读法上有问题走 B（候选解释、比例，都要经工具核验）；高精度路径拼不出船壳、只要展示模型时走 C（备用路径）。覆盖不全的模型不叫完整的整船船壳。图上有明确的非对称证据时阻塞 `asymmetric_hull`：报告冲突、停止建模，智能体不自行声明对称。
3. 要**全船的甲板、舱壁、舱室、设备**：布置表路径。构件的位置要人定，不承诺自主装配。
4. 要**带逐面证据的局部片体**：原证据链的自动路径（出的是局部片体，不是整船）；带人工审核记录的重建和统一装配走它带 `--review` 的入口，审批和封存前的确认只能由人做。
5. **没有型线图就出不了整船船壳**：如实告诉用户，不拿局部片体充整船。

**不要一上来就跑默认入口。** 只给原图的自动路径（`ship-reconstruction reconstruct <原图目录> --out <新目录>`）设计上出的是**带证据的局部片体**，不是整船。一套图里有型线图时，整船船壳走型线图路径（下面“型线图整船”一节）；全船的甲板、舱壁、舱室走布置表路径（下面“读布置图”“按位置找图元”“布置表 → 装配”三节）。

### 1. 手上是什么图：先判图种

```sh
python scripts/route_drawings.py <原图（文件或目录）> --out <新目录> [--task classify、hull、arrangement 或 local]
```

只判图种、给路径，不建模。先读 `routing.json`：

- `drawings[].kind`：`lines` 型线图、`arrangement` 总布置图、`structure` 基本结构图、`framed` 带肋位刻度尺但分不清是哪一种、`section` 剖面图、`unknown` 认不出。`agreement` 是图上的结构（型值表、肋位刻度尺）和标题里的图种词对不对得上：`both` 两者都有，`structure_only`、`keyword_only` 只有一样，`none` 都没有。
- `paths[]`：按任务给的每条路径的 `command`、`scope`（出来的是整船船壳、候选布置表、局部片体还是研究级装配）、`read_first`（先读哪个文件的什么）。
- `cannot`：这套图做不了的事和原因；`weak`：读图偏弱的地方。

图种按图纸的结构认，标题里的图种词只是佐证。任务明确就用对应的 `--task`（它只决定给哪几条路径，图种怎么认不变）；只想知道每张图是什么，用缺省的 `classify`。认不出的图它说认不出：请人看图，不要替它猜；人看了图认定它是什么以后，直接按那个图种对应的路径调用（分流工具不收“人工认定的图种”，其余的图照常各走各的路径）。人也认不出时，这张图不参与建模，如实告诉用户整套图里有一张没用上的图，不拿它硬套某条路径。分流说“没有型线图、出不了整船船壳”，而任务里已经写明这是型线图、或者人看图认定是（表头的说法它没见过时，分流会认不出表）：直接跑型线图路径看它的回执，表头认不出时它有候选解释接口（见下面“型线图整船”）。图种是人说的或者人认定的，交付说明里写明它的来历和分流的结论；任务没说、人也没认定、分流又认不出的，不替人认定。退出码 10（有图认不出图种、做不了这个任务）时原因在 `cannot` 和 `weak` 里，不绕过。

### 2. 要的是什么：选路径

| 要做的事 | 需要的输入 | 路径 | 出来的范围 |
|---|---|---|---|
| 整船船壳 | 一张型线图：完整型值表＋三个视图 | 型线图路径，三条路自己选（见下面“型线图整船”）：A 直接 `scripts/lines_plan.py` 高精度建模；B 表头认不出、比例或两舷要调用方给个说法时，重跑同一条命令；C 高精度路径走不完时 `ship-reconstruction fallback`（就是 `lines_plan.py --fallback`）出研究级的降级模型 | A、B 出的是封闭的整船船壳（不含构件），按质量数字定级，可以到科学几何；C 出的是只覆盖表域的局部几何，不是完整的整船船壳，最多到视觉展示。没有型线图就做不了 |
| 全船的甲板、舱壁、舱室、舱口围板、上层建筑、设备 | 型线图路径出的 `hull.glb`＋总布置图、基本结构图 | 布置表路径（`scripts/arrangement_read.py` → `scripts/arrangement_find.py` → 布置表 → `scripts/arrangement.py`）。布置表里写了哪些构件就装哪些，可以只做一部分（例如只做货舱） | 研究级装配。构件的位置要人定，来源逐个标记 |
| 带逐面证据的局部片体、留出验收 | 原图（最好有独立的留出观测） | 原证据链的自动路径（`ship-reconstruction reconstruct <原图目录> --out <新目录>`，即 `python scripts/research_workflow.py`）；操作者已经有独立审核记录时加 `--review 请求.json`，转入下一行的走法 | 局部片体，**不是整船** |
| 局部构件的登记、安装关系 | 两幅有控制点的正交视图 | S4／S4.1（`scripts/s4_structure.py`、`scripts/s41.py` 和各自的验证） | 局部板件，带证据图 |
| 有人工审核记录以后的重建、统一装配（船体、局部结构、设备） | 按 `schemas/request.schema.json` 写的请求包，已经人审批 | 一步式：封存后 `ship-reconstruction reconstruct <原图目录> --review request.json --out <新目录>`；分步：`scripts/independent_cli.py preflight / seal / run / verify` | 原证据链 S6 的成果，按 `result.json` 的 `assets` 交付：船体、局部结构、设备各自带着准入结果和封存清单。是局部资产，不承诺整船（严格模式下缺证的内部结构保持未安装） |
| 整张图不能放行，只用批准过的图元 | 人工审批的请求包，`review.evidence_subset` 里列了准入图元 | EVID-04 严格子集：封存后同上一行的 `reconstruct … --review`（下面“仅使用批准的图元交付局部船体”） | 只用准入图元搭的局部船体 |
| 排水体积校核 | 封闭船壳 | 型线图路径的 `quality.json`（对图上写的排水量）；要分吃水的体积、浮心、水线面积时用原证据链的排水体工具（[能力与门槛](references/capabilities.md)） | 研究级的复算，不是静水力计算书 |
| 只想知道这套图能做什么 | 任何原图 | `python scripts/route_drawings.py <原图> --out <新目录> --task hull`（或 `arrangement`、`local`） | 图种、各条路径的范围、做不了的事 |

### 3. 成果给谁用：权限边界

所有输出的 `engineering_approved`、`formal_calculation_authorized` 都是 false。研究对照、评审、演示可以；**工程计算、事故定量分析、实船物理计算的权限现在不放行**，谁来要都不给，也不靠改参数、改回执绕过去。成果要用于正式的结构强度计算、事故定量时，如实拒绝，只交研究级成果并说明成立条件。拒绝的是用途，不是出模型：用户仍要研究级成果时照常出，交付时写明不能用于正式计算。

有模型时，交付以前先按用途定级（视觉展示、科学几何、结构功能，各有一道门禁），按定到的那一级说；最终阻塞、没有模型时没有可定级的东西，不用定级、不造空定级，按下面“交付以前：按用途定级”里“没有交出模型（阻塞）时也写交付说明”出说明。做法、门槛和已知限制见[按用途分级交付](references/use-classes.md)。

### 按船舶看：做得了什么、哪里要留意

| 船舶情况 | 能做什么 | 要留意 |
|---|---|---|
| 有型线图的船 | 型线图路径出整船船壳（型表面，不加板厚，不含舵、桨、轴一类的附属体） | 合成套件里核过三种船形：平底、舭部圆角、直舷的内河船形；首部有折角、船底在船尾抬高的；大圆舭、首尾收窄抬起的。真实图上只核过一张内河货船的型线图，真实图上的结论只对这一张图成立 |
| 首尾两端 | 首柱头、船尾封板、船尾上部外飘、梁拱按图上画的线加假设拼 | 假设逐条写在回执的 `assumptions` 里。最靠前的依据站到首柱头之间、船尾最靠后的依据站以后，平底宽度按假设取；逐项数字和还在的限制见[型线图整船路径](references/lines-plan.md) |
| 甲板以上的部分（甲板室、驾驶室、顶棚、舱口围板、舵、桨、桅） | 布置表路径搭简化的实体：`prism`、`coaming`、`box`、`cylinder` | 外轮廓和位置要人看图定；设备是盒子和圆柱，不是真实形状 |
| 板厚、型材、肘板 | 图上的标注（`t=8`、`HP200x10`）可以按句柄引用 | 不逐个建型材：加强筋是贴着船壳的一圈板，不带折边、肘板；图上没写的板厚是假设 |
| 没有型线图的船（只有总布置图、结构图） | 只能读布置图的候选，或走原证据链的局部片体 | **没有型线图就出不了整船船壳**，也出不了装配用的船壳。如实告诉用户，不拿局部片体充整船 |
| 型值表没有甲板边线两列的型线图 | 视图配准成立时（依据在 `registration.json`），高精度路径如实停在 `no_deck_edge`，走备用路径出表域模型；配准不成立时如实停在 `no_view_registration`，不走备用路径（例如表里只有各条水线的半宽、没有任何高度值：纵剖面图的曲线没有数可对，阻塞话开头直说“当前识读结果缺少可比高度值”，是证据不足；纵剖面图的检查没有开始时，开头不下“图上没有高度值”的结论，提示先查分列、表头和站号方向——空记录说明不了图上有什么） | 备用模型只建表里格子齐全的一块，不建甲板、首尾和船底翘起的部分，层与层之间是直线，最多到视觉展示；覆盖范围和偏差在回执 `summary.domain` 和 `quality.json` 里 |
| 图上写明两舷不一样，或者另一侧画的线镜像以后对不上 | — | 有明确的非对称证据就阻塞 `asymmetric_hull`，不自动镜像；现有工具做不了非对称船体，阻塞以后没有别的路。只画一侧的图照常建模，回执里是一句对称假设。遇到没有解决的 `asymmetric_hull`：**报告冲突，停止建模**。智能体不得自行加 `--assume-symmetric` 继续，也不得改走按镜像搭的备用路径绕过。认为是误检的，要由用户提供能解决这一具体冲突的图纸证据，再按已有的人工确认流程确认；确认了以后，才可以带着人的确认用 `--assume-symmetric` 重跑，记成弱项 `symmetry_given_by_caller`（带着它科学几何过不了）。智能体自己看图觉得是误检，不算确认。 |

### 按图纸条件看

| 图纸条件 | 怎么办 |
|---|---|
| 整张图斜着画、型值表转置着画、英文表头、大字体转义（`\M+nXXXX`） | 型线图路径都支持（合成图上核过），不用预处理 |
| 典型剖面结构图 | 没有肋位刻度尺，读图工具读不出坐标架。要用它时由人读定视图的坐标架写进布置表的 `views`，标成假设，拿船壳在那一站的剖面核 |
| 布置图的刻度尺两头没有 BL 或 CL | 读不出是侧视图还是俯视图：这张图的刻度只参与肋位表决，高度线和舱室名不读 |
| 局部详图、剖面图上的小刻度尺 | 位置可能偏十几厘米（`ruler_local_mismatch`），不拿它定位置，以主视图为准 |
| 两张图之间对不上（层高、尾端位置、板厚） | 不采信哪一边：取一个，写成假设项，理由里写两张图各是多少 |
| 船壳不是型线图路径出的（别的来源的 `hull.glb`） | 装配工具只认带坐标契约（`asset.extras.coordinates`）的船壳，没有的报阻塞（退出码 4）。先让它带上坐标契约并说明来历，或者用型线图路径重出船壳 |
| 扫描件、图片 | 这个 Skill 只读 DXF／DWG，不做矢量化，先由人转成矢量图 |
| 图上有“禁止安装”一类的说明 | 走布置表路径时，被说到的构件不装（见下面“布置表 → 装配”）；不替用户改说明的字样让它不拦 |

更细的（镜像文字、块、型材规格不是舱室名、站号不是肋位……）见[船舶专业知识](references/ship-knowledge.md)。

### 原证据链的几个入口是什么关系

原证据链（S2–S6）有好几个入口，做的是同一件事的不同走法。安装后的 `ship-reconstruction` 只是下面这几个脚本的外壳（`reconstruct` 对应 `research_workflow.py`，`workflow` 对应 `agent_workflow.py`，`plan` 对应 `plan_drawings.py`，`preflight`、`seal`、`run`、`verify` 对应 `independent_cli.py`），参数相同。型线图、布置表、分流、按用途定级这几条路径从研究候选版（wheel 版本 `research.convergence`）起也在这个外壳里：`hull` 对应 `lines_plan.py`，`arrangement-read`、`arrangement-find`、`arrangement` 对应同名的三个脚本，`route` 对应 `route_drawings.py`，`grade` 对应 `grade_by_use.py`，`note` 对应 `delivery_note.py`，`fallback` 对应 `fallback.py`（型线图走备用几何建模路径，参数同 `hull`），参数相同；`ship-reconstruction selftest --out <新目录>` 是自检（只用合成图，装好以后跑一遍）。已安装的冻结版（`1.0.0rc2`）里没有这几个子命令，那里只有脚本形式。命令例子里的 `drawings`、`inputs` 是原图目录的名字，不是子命令。

| 要做的事 | 命令 | 回执 |
|---|---|---|
| 只给原图，要带证据的局部片体 | `ship-reconstruction reconstruct <原图目录> --out <新目录>`（仓库里：`python scripts/research_workflow.py <原图目录> --out <新目录>`） | `receipt.json`：`partial`（有成果，退出码 10）或 `needs_confirmation`（没有成果，退出码 4，读 `review-needed.json`），另有 `blocked`、`failed` |
| 有人工审核记录（请求包已经封存） | 一步式：`ship-reconstruction reconstruct <原图目录> --review request.json --out <新目录>`；分步：`ship-reconstruction preflight`、`seal --request request.json`、`run --request request.json --out runs/<新目录>`、`verify --out runs/<目录>` | 一步式自己走完规划 → 校验请求 → 运行 → 校验输出，同一个目录可以恢复；`receipt.json`，成果明细在 `execution/result.json`。分步的 `run` 写 `result.json`（`complete`、`partial`、`blocked`、`failed`），`verify` 校验输出的指纹和封存清单 |
| 整张图不能放行，只用批准过的图元（EVID-04） | 请求包的 `review.evidence_subset` 里列准入图元，封存以后同上一行 | 同上一行 |
| 带配置或局部曲面配准的局部重建（较早的入口） | `python scripts/reconstruct.py <图纸目录> --out <新目录> [--profile …] [--curve-profile …]` | `report.json`：`needs_evidence`、`bounded_model`、`partial_surface` |

- 请求包按 `schemas/request.schema.json` 和 `templates/` 准备。两种走法都要求请求包已经封存（带着整套图纸的指纹和审批指纹）；`seal` 只在人工确认内容已经审批以后才运行，智能体不得自行封存独立审核：审批是谁、什么时候批的，由人写在请求包的 `review` 里（`reviewer`、`confirmed_at`、`confirmation_id`、`approval_sha256`），智能体不替人填这些，没得到人“已审批”的明确确认就不运行 `seal`；封存是完整性绑定，不是身份签名。封存以后请求包、原件或依赖变了，既有复核失效。
- `seal` 会改写请求文件（写进整套图纸的指纹和审批指纹）。改写以前，原来那一份另存为 `<请求文件>.before-seal-<指纹前 12 位>`，就是人确认时看的那一份；`seal` 打出的回执里记着它的文件名和指纹。请求文件已经就是封存后的样子时不另存。
- 单位复核没有单独的命令：每份原图的单位确认写在请求包的 `review.unit_confirmations` 里，封存和运行时程序逐份拿原图核对，对不上就阻塞。

## Agent 的默认操作

（“默认”指原证据链只给原图时的走法，出的是局部片体。这一节是原证据链的自动路径。先按上面“先选路径”判断该不该走这里：要整船船壳、要全船构件的，不走这条。下面的 `ship-reconstruction reconstruct drawings --out run` 里，`drawings` 是原图目录；仓库里等价的是 `python scripts/research_workflow.py <原图目录> --out <新目录>`。几个入口的关系见上面“原证据链的几个入口是什么关系”。）

用户提供原图及自然语言任务后，调用已安装的命令。使用任务目录外的新输出目录。安装位置由用户环境或 PATH 指定。

```sh
ship-reconstruction reconstruct drawings --out run
```

先读 run/receipt.json。只提供原图时，程序按原件指纹调查视图与肋位、核对单位和共同基准，搜索有三视图对应的连续站；证据充分才生成无符号局部半宽片体。有至少三层单值原水线及独立留出观测时，自动试一次保水线 PCHIP，用相同采样和投影域独立读回决定保留哪一版。partial（10）时只交付回执 assets 中的可用资产；needs_confirmation 或 blocked（4）时读取 review-needed.json 或回执原因。不得把运行目录中撤回的试验网格作为交付模型。

DWG 可传入 --oda 或使用本机 dwg2dxf；有已封存转换件可加 --retained-cad 复用，目录必须包含整套原件的 conversion.json 及按原件指纹命名的 DXF。未提供转换回执时程序从原件转换。无需设计参考 STL。只处理可辨识原件，记录各证据来源、缺项与未观测轴。

操作者已有独立审核记录时通过 --review 或 SHIP_REVIEW_REQUEST 提供。程序自动转入既有审核和重建流程，按原门禁处理构件、设备和限定共同基准装配。不得由 Agent 自行封存独立审核。恢复已有批准任务使用 workflow 和相同目录。研究局部模型只能作证据对照。算法选择、质量规则及历史模块位置见 references/engineering-capabilities.json。

## 只有原始图纸时

使用锁定环境中的解释器执行下列命令。输入可以是一份 DWG/DXF 或整套原图的目录。DWG 读取需要已有的 dwg2dxf 或显式传入 --oda。

```sh
python scripts/plan_drawings.py <原图路径> --out <新的计划目录>
```

先读取 plan.json 的图纸指纹、候选区域、受阻区域及未决冲突。用 geometry_sha256 校验同目录 geometry.json，然后按来源文件和图元句柄定位原图，检查单位、船轴、图面范围及安装依据。退出码 4 的诊断见 issues。候选区域须完成独立复核才能传给重建步骤。无充分安装证据时保留局部状态。自然语言要求描述目标，原图和审核记录提供证据。

## 独立调用入口（MVP RC2）

原证据链带人工审核记录的局部重建，优先使用 `python scripts/independent_cli.py` 作为它的统一入口；该入口不访问 MCIS 或案件数据库。（要整船船壳或全船构件的不走这里，见上面“先选路径”。）

```sh
python scripts/independent_cli.py preflight
python scripts/independent_cli.py seal --request request.json
python scripts/independent_cli.py run --request request.json --out runs/<新的运行目录>
python scripts/independent_cli.py verify --out runs/<已完成目录>
```

先读取 `schemas/request.schema.json`，按 `templates/` 准备请求并由人工完成审核。只有确认内容已经审批后才运行 `seal`；它会把审核记录绑定到整套图纸指纹（完整性封存，不是身份签名）。随后运行 `run`。请求包或确认内容在封存后改变会使既有复核失效。若坐标、单位、图纸身份或安装证据缺失，返回 `blocked` 或 `partial`，禁止猜值补齐。

运行先做依赖锁和 libigl/CGAL 几何预检，然后把原图目录交给既有 `scripts/s6.py`。不会复制 S2-S6 重建算法。输出包括 `result.json`、S6 manifest、几何质量报告、证据图、递归文件指纹及必要的合成装配索引。状态为 `complete`、`partial`、`blocked` 或 `failed`；研究状态不等于工程批准。全部输出的 `engineering_approved` 和 `formal_calculation_authorized` 均为 false。

只有输入明确登记 `mode=demo` 与共同基准假设时，S6 船体和设备结果才尝试合成装配。图纸缺证的内部结构保持未安装。严格模式只装配有安装证据的资产。关节缺少轴或枢轴证据即禁用；转动舵还必须有有效限位。不得把合成运动或本地 7388 展示模型写成实船验证。

产品安装、异常退出码和 Schema 详见同目录 `README.md`。完整 S2-S6 专项步骤仍见下文和 references。

仅需从陌生图纸提取几何时，先运行 `python scripts/s2.py run <图纸目录> --out <新目录>`。五项离线工具、坐标约定、证据与失败状态见 [S2 工具契约](references/s2.md)。将 geometry.json 交给后续曲面算法，并保留原始空格与镜像候选。

从当前 Skill 目录执行。使用新的本地输出目录保留每次运行。把案件资料和结果放在安装目录以外。

1. 清点同版图纸。优先识别型线、总布置、基本结构及典型剖面。保留原件及指纹。对照版本和图签，按需要引入公开来源或获授权的设计实体。
2. 先直接运行入口。DXF 可直接读取。DWG 需要本机 LibreDWG 的 dwg2dxf，亦可传入 ODA 转换器。转换工具、原件和转换件分别记录指纹。含关键块、样条或弧形多段线的图纸，须对照独立读取结果检查引用内容和几何。
3. 阅读 report.json。遇到 needs_evidence，依据 issues 定位单位、船轴、表头或证据缺口。可在新目录用带同版原件指纹的配置复跑。使用 schemas/profile.schema.json 与 templates/README.md。推断、计算与原图文字分别保留。图面局部坐标与实际船轴分别登记。
4. 分开登记训练和留出曲线。保持原始空格。先重建四角有支撑的半宽单元，再按证据增加横剖、水线、构件及舱室；适用范围参见 references/capabilities.md。在实测区域之外封盖时记录边界假设。partial_surface 可交付开片，排水指标须等待水密实体。
5. 读取逐面来源和资产指纹。复核法向、边长、面积、退化、自交、水密性与 GLB 回读。面积、体积及浮心须在同一基准面、吃水及单位下比较。读取 heldout.json 与独立评分，记录高残差、局部翻折和撤回的候选。
6. 按角色交付 display、contact、proxy、displacement 与 shell-candidate，并说明各自成立条件。复核缺失构件、舱室查验结果、研究假设和有限元待补参数。工程批准须由有权方另行签署。

## 安装与调用

将本目录完整复制到智能体可查找的 skills 目录。普通 Python 客户端也可直接运行。实测环境为 Python 3.13。预先准备与平台匹配的 wheel，可在内网安装依赖。

```sh
python -m pip install --no-index --find-links /path/to/wheels -r requirements.txt
python scripts/reconstruct.py /path/to/drawings --out /path/to/new-run
python scripts/reconstruct.py /path/to/drawings --profile /path/to/profile.json --out /path/to/new-review
python benchmarks/check.py --out /path/to/new-benchmark
python -m unittest discover -s tests
```

入口退出 4 表示待补证。对已生成的结果还须区分 bounded_model 和 partial_surface。基准程序遇到任何一项几何超限也退出 4，并保存全部评分。每项测试的失败须随交付保存。检查 references/lessons.md 中的失败判别方法后再修改算法。

### 型线图整船（研究级，独立路径）

一张图里同时有完整型值表和三个视图（型线图）时，运行 `python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录> [--units-per-m 每米图纸单位]`，直接得到研究级整船船壳和逐项证据文件。先读 receipt.json 的 status、weak、assumptions；partial（10）时只把回执里列明的假设当作假设，blocked（4）时读原因——图按比例缩着画、说明文字里又不写单位时是 `scale_conflict`（不猜比例：话里写两头的数各是多少，人核对图纸以后用 `--units-per-m` 给），搭出来的网格没有通过封闭核验时是 `mesh_not_verified`（不出模型，哪一项没过、多少写在话里）——failed（1）时读 error.log。这条路径独立于 S2–S6，没有并入 s6.py，也不改变它们的任何行为。读图的依据、质量数字的口径、已核实的范围和已知限制见[型线图整船路径](references/lines-plan.md)；已知限制里列的情形不要凭结果推断，改动读图或拼船壳的代码后必须重跑 `benchmarks/lines-plan/run_suite.py` 并与基线逐项比。

#### 三条路怎么选、卡住了往哪走

拿到一张型线图先走 A。A 阻塞、或者出的模型带着弱项时，读回执里的原因，照下表决定重跑（B）还是降级（C）。**原因话里没说可以重跑的，不重跑；没说高精度路径做不了的，不降级。** 不拿 C 去绕开 A 的阻塞原因：三条路读图、配准、认单位、核对图上的证据是同一套，C 只把“拼船壳”这一步换成历史链的表域算法，所以读法、比例、证据上的问题在 C 上一样阻塞。这些问题只有 B 能解决——照回执的话给候选解释、给比例、给声明，给了以后工具照样核，核不住还是阻塞。

| 路 | 什么时候走 | 命令 | 出来的模型 |
|---|---|---|---|
| A 直接高精度建模 | 型值表完整（有甲板边线两列）、三个视图都对得上型值表 | `python scripts/lines_plan.py <型线图> --out <新目录>`（安装后 `ship-reconstruction hull …`） | 封闭的整船船壳，按质量数字定级，可以到科学几何 |
| B 语义解释、替代配准以后重新建模 | 回执指明缺的是“读法”或者一个只有调用方能给的数：表头的含义没认出（`table_columns_unknown`）、候选解释套不上（`table_interpretation_rejected`）、定不了站号列（`no_station_column`）、重复的表头以哪列为准（`table_fields_conflict`）、纵向位置不成等距（`station_positions_nonuniform`）、站号文字错位到多数（`station_labels_conflict`）、图纸比例（`scale_conflict`、`no_unit_evidence`、带单位的文字互相矛盾 `labelled_dimensions_conflict`） | 同 A，加 `--table-interpretation <候选解释.json>`、`--units-per-m 每米图纸单位` | 同 A。候选解释要经工具核验，回执 `table_interpretation_check` 是 `verified` 才算核住；调用方给的比例记一条弱项，带着它科学几何过不了。没核住就是没核住 |
| C 备用几何工具，研究级降级 | 型值表没有甲板边线两列（A 停在 `no_deck_edge`，配准已经成立；表里其实有这两列、只是图上没认出甲板边线时也是 `no_deck_edge`——现在没有指定“哪条线是甲板边线”的接口，是已知局限）；或者 A 在拼剖面、搭网格这一步走不完（`station_without_section`、`ring_without_section`、`mesh_not_verified`、`mesh_failed`），而要的是一个研究级的展示模型 | `ship-reconstruction fallback <型线图> --out <新目录>`（仓库里 `python scripts/fallback.py <型线图> --out <新目录>`） | 表域模型：只建格子齐全、覆盖体积最大的一块，不建甲板、首尾和船底翘起的部分——是局部几何，不是完整的整船船壳（网格封闭只说明这一块是水密的）。一律 `partial`，弱项都以 `fallback_` 开头，定级最多到视觉展示。要科学几何的船壳或者完整的整船，不能拿它交 |

**`asymmetric_hull` 不在 B 里。** 遇到没有解决的 `asymmetric_hull`：**报告冲突，停止建模**。智能体不得自行加 `--assume-symmetric` 继续，也不得改走按镜像搭的备用路径绕过。认为是误检的，要由用户提供能解决这一具体冲突的图纸证据，再按已有的人工确认流程确认；确认了以后，才可以带着人的确认用 `--assume-symmetric` 重跑，记成弱项 `symmetry_given_by_caller`（带着它科学几何过不了）。智能体自己看图觉得是误检，不算确认。

**`blocked` 的全部条目都要读，不以第一条决定终止。** 两条一起来时——回执里 `no_view_registration` 写在前面、后面跟着 `table_columns_unknown`——后面那条的话里写着“上面那条阻塞（no_view_registration）多半由此而来”，被指成根因的是它：可先按 B 查阅原图与 `table-evidence.json`，只有存在可核验的候选解释才在新目录重跑 A；未配准不是允许 C 的条件。若仍未配准、解释没核住（`verified`）或另有没解决的硬阻断，就保持阻塞、不交出模型：保留失败的回执，按下面“交付以前：按用途定级”里“没有交出模型（阻塞）时也写交付说明”用工具写说明。已知非对称冲突仍按上面 `asymmetric_hull` 那一段处理。几条阻塞原因一起出现时先处理哪一条，见下面“自动读图失败时：自己恢复的七步”第 1 步；完整的对照见[算法选择指南](references/tool-selection.md)里阻塞原因表前面的那一段。

三条路的精度、覆盖率、假设和限制并排写在[型线图整船路径](references/lines-plan.md)的“备用几何建模路径”一节。每条阻塞原因该走哪条，完整的对照表见[算法选择指南](references/tool-selection.md)。

型值表的表头写法没见过、站号文字不是数字时，这条路径**如实阻塞**，不猜各列的含义——也不要靠往关键词表里加词、或凭结果反推去“修”。这时用候选解释接口：先看运行目录里的 `table-evidence.json`（随时可以用 `--table-evidence-only` 只导出它），里面有表格文字、每列的数字、自动认出的含义和一份照着填的模板。

**`table-evidence.json` 先看导航，不读整份。** 它的顶层是按表排列的数组，每一项是一张表的一种读法：`表序号` 是第几张表（不是数组下标——正着读不像型值表的表，后面紧跟着一条同一 `表序号`、`转置` 为真的转置读法）；`图纸坐标范围` 是这张表在图纸上的位置；`各列` 是每一列的列号、表头文字、数字格数、数字自上而下、自动认出的含义、参数；`候选解释模板` 是照着填的模板。整份文件里还有数字矩阵和每格的图元句柄，有几十 KB。先用下面这条只读命令把它压成一张索引（只用标准库，哪个 Python 3 都行，不依赖本 Skill 的虚拟环境；`python` 写的是你执行其它命令用的那个解释器，本机只有 `python3` 时就写 `python3`；`RUN` 换成那次运行的输出目录）：

```sh
RUN=<运行目录>
python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding="utf-8")); keys=("列","表头文字","数字格数","自动认出的含义","参数"); print(json.dumps([dict(table=x["表序号"],transposed=x["转置"],window=x["图纸坐标范围"],columns=[{k:c[k] for k in keys} for c in x["各列"]],template=x["候选解释模板"]) for x in e if 1<=x["表序号"]<=4],ensure_ascii=False,separators=(",",":")))' "$RUN/table-evidence.json"
```

索引每条带着 `table`（表序号）、`transposed`（是不是转置读法）、`window`（图纸坐标范围）、`columns`（各列的原表头和自动认出的含义，`unknown` 是没认出来）和 `template`（照着填的模板）。候选解释接口只收第 1—4 张表，索引也只列这四张。表头占两行时，`表头文字` 只是写着主要文字的那一行；上面那一行里零散的单字（例如单独一个“宽”“高”）不在这里，核验记录里同一列的 `header` 会把它接在后面（“水位2000 宽”），两处是同一列。要判断某一列是半宽还是高度、数大概是什么单位，按表号和方向读取各列自上而下的数，按列号取需要的值（打出的是这一读法全部的列，以列号为键；没有那一条记录就退出 1）：

```sh
python -c 'import json,sys; e=json.load(open(sys.argv[1],encoding="utf-8")); t=int(sys.argv[2]); tr=sys.argv[3].lower()=="true"; xs=[x for x in e if x["表序号"]==t and x["转置"]==tr]; sys.exit("没有表序号 %s、转置 %s 的记录" % (t, tr)) if not xs else print(json.dumps({str(c["列"]):c["数字自上而下"] for c in xs[0]["各列"]},ensure_ascii=False))' "$RUN/table-evidence.json" <表序号> <true|false>
```

然后照原样走三步，一步不省：

1. **看原始的东西。** 上两条命令给出的是原表头和数；拿不准时按 `window` 用 `preview --window` 放大看图。
2. **只填一个模板对象。** 挑一条记录，把它的 `template` 原样抄出来（`table`、`transposed` 不动），`columns` 里把 `unknown` 换成你从图纸证据认定的含义（写法见这一项的 `候选解释怎么写`），站号列不对就改 `station_column`。自动读法认不出站号列时（站号格子里是文字，不是数字），模板里换成了 `stations`：填好它，再自己加上 `station_column`（那一列的列号），两个一起给——`stations` 只定每一行的站号值，不定站号列，而定不下来站号列时 `columns` 不能非空。图上没有可核验的站号列，就不支持逐行站号值和列解释并用。不猜列号，不为通过而指定虚假的站号列，也不为通过删掉必要的列解释；做不了就如实向人报告。存成一个 JSON 文件。**不要把索引本身交给接口，也不要自动填表。**
3. **重跑，读核验结果。** 原图和失败现场不动；用和失败那次一样的 `hull` 参数，加上 `--table-interpretation <解释.json>` 和新的 `--out` 重跑，读 `receipt.json` 的 `table_interpretation_check.status`：只有 `verified` 算候选解释核住了；`not_verified`、`table_interpretation_rejected` 都不算。索引里没有可解释的记录（例如 `columns` 是空的）就如实阻塞，向人要表头的含义。

由**你**提出候选解释——每列是什么（`bl`、`wl 300`、`buttock 500`、`bottom`、`deck half`、`deck height`）、站号是哪列哪行、数字的倍数——用 `--table-interpretation` 交给流程。每一条候选解释都由流程拿图纸曲线、剖面、尺寸、单位证据核验，记录在回执的 `table_interpretation_check` 里：核住了（`verified`）模型照常定级，假设里照记“含义来自调用方，要人看图确认”；没核住（`not_verified`）记弱项 `table_interpretation_unverified`，带着没过的数字——读 `table-vs-model.csv` 看哪几格差得多，提出修正后的候选再试；几种都核不住就如实向人报告卡在哪几列，提出最少的人工确认需求。不替人确认表头的意思，不把没核住的说成核住了。

读表有两条路径：自动读得出就直接建模；读不出或读得可疑时走候选解释接口。自动读法认得这些（表头文字只在一处解释，历史链 S2 读表也从这里取）：站号和纵向位置并存时纵向位置不当站号，逐站核它和站号成不成等距（不成等距阻塞 `station_positions_nonuniform`），并当比例的一条带单位的证据（和图上站线格对不上记弱项 `station_positions_mismatch`）；水线表头把编号和带单位的高度写在一起（`WL1 0.750m`）时读成高度；重复的表头数一致就合并、数矛盾就不取数（弱项 `table_fields_conflict`）。核过的型值表导出成标准化数据 `offset-observations.json`（米、逐格带原文和图元句柄；`waterlines` 是历史链 `reconstruct`／`geometry.build_shell` 用的行格式）。认不出的写法、读法的实测和已知限制见[型线图整船路径](references/lines-plan.md)的“自动读法认得什么、不认得什么”。

### 读布置图（研究级，候选）

拿到总布置图、基本结构图这一类图纸（DXF）时，运行 `python scripts/arrangement_read.py <图纸.dxf> --out <新目录> [--name 图名] [--hull 船壳.glb] [--bulkhead-thickness 米]`，读出肋位表、各视图的坐标架、高度线、横向边界线、舱室名（每项带着图元句柄），并出一张候选布置表（横舱壁、舱室）。先读 receipt.json 的 status、weak，再看 candidates.json。读出来的都是候选，要人看过再并入布置表（`--plan`）。partial（10）时，weak 里列着的肋位（图上没有刻度线、位置是推的）和拿俯视图对船壳取的比例（`scale_assumed_from_hull`）都要当假设处理；没读到肋位表（`frames_not_read`）时，这张图上的东西不能换算成船体坐标；blocked（4）时读原因，failed（1）时读 error.log。这条路径独立于 S2–S6，没有并入 s6.py，也不改变它们的任何行为。做法、weak 各项的意思、已核实的范围和已知限制见[布置表 → 装配](references/arrangement.md)里“读布置图”一节。没有肋位刻度尺、刻度尺两头没有 BL 或 CL 的图（典型剖面结构图一类）读不出坐标架，不要凭结果推断；要用它时，由人读定视图的坐标架写进布置表的 `views`，`source` 里写明是人工读的。

### 按位置找图元（写布置表用）

构件的位置是看图、量船体或者从整船配方里得来的，要写进布置表的 `source` 时，运行 `python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf> --vline x …` 或 `--hline y …`（可以带 `--range 起 止`、`--text 字样 …`、`--handles 句柄 …`），得到那个位置上的线、含那个字样的字的句柄，和它们在船体坐标里的位置、长度、图层（`cites` 可以直接抄进 `source`）。没有读图结果的图（典型剖面结构图）用 `--hand-view`、`--origin`、`--units-per-m`、`--axes`（横剖面再给 `--at`）人工读定坐标架，这个坐标架是假设，拿什么核过要写明。找出来的都是那个位置上的候选：要看位置、长度、图层判断是不是要找的那条，不凭头一条就用；没找到的（退出码 10，`empty` 里列着）不能编一个句柄，那个构件或那一项就写 `assumed` 或 `assumed_fields`。退出码 4 是参数矛盾或视图名不对。这个命令要先用 `--candidates` 给读图结果、或者用 `--hand-view` 给人工读定的坐标架：`--anywhere` 只是把搜索范围放宽到整张图，这两样仍然要给一样，没有视图时取不到句柄。还没有视图、只想先知道图上有哪些文字和句柄时，先出预览：`python scripts/preview.py <图> --out <新目录> [--window x0 y0 x1 y1]`，`preview.json` 的 `image.texts` 里逐条列着文字、句柄（没有绑定句柄的块属性是空的）和在图上的位置。**只当原始线索**：不拿像素位置换算船体坐标，句柄是空的不算数，字太小的不列（`image.texts_too_small`）、超过 6000 条的不列，放大到小窗里看时窗外的不列；装配的位置、坐标架和审批照旧要人和原有的门禁。预览的做法见[工具说明](references/tool-guide.md)里 `preview.py` 一行；按位置找图元的做法见[布置表 → 装配](references/arrangement.md)里“按位置找图元”一节。

### 布置表 → 装配（研究级，独立路径）

已有封闭船壳（型线图路径出的 `hull.glb`）和一张布置表时，运行 `python scripts/arrangement.py <hull.glb> --plan <布置表.json> --out <新目录> [--drawing 图名=文件.dxf …]`，得到研究级装配（船壳加上甲板、舱壁、加强筋、舱口围板、上层建筑、设备）和逐个构件的来源索引。先读 receipt.json 的 status、weak、assumptions，再看 assembly-report.json 里每类构件“来自图纸／假设”的数字；partial（10）时只有 `traced` 的构件算完全来自图纸，`partial` 的构件来自图纸、但 `assumed_fields` 里写明的几项是假设，其余按回执写明的假设处理；被否定安装文字拦住的构件不在装配文件里，blocked（4）时读原因，failed（1）时读 error.log。不带“安装”这类动作词的否定句（“敞舱内不得增设横舱壁”）也按禁止安装处理，说不到具体构件的列在 `unresolved_notes` 里，要人核对表里有没有它说的构件；`weak` 里有 `note_target_plain_word` 的，是构件的 id 恰好是个普通英文词、被说明里的同一个词对上了，核对这个构件是不是真的被说到了。布置表里有视图的坐标架（`views`）、构件写了 `source.view`（几张视图里都有证据时用 `source.views` 分开写）、又用 `--drawing` 打开了图纸时，还会做图元的落点互核：`weak` 里有 `components_geometry_mismatch` 的，那些构件引用的图元和搭出来的构件对不上，不能算来自图纸；互核记着“没核”（图纸没打开、量不了）的，不算核过。布置表可以由读图工具出候选、人来补和改；这条路径自己不从图上读几何，独立于 S2–S6，没有并入 s6.py，也不改变它们的任何行为。做法、来源核对、互核、拦挡规则、已核实的范围和已知限制见[布置表 → 装配](references/arrangement.md)；已知限制里列的情形不要凭结果推断，改动读图、搭构件或核来源的代码后必须重跑 `python -m unittest discover -s tests -p 'test_arrangement*.py'`。

### S2.1 图纸配准与 S4 构件预研

先运行 scripts/preflight.py 查看当前环境；离线安装使用 scripts/install_env.py --venv NEW --wheelhouse WHEELS。锁与已测平台见 references 下的 cp313.lock。DXF 提取仍可独立调用。涉及闭合、自交、点到网格误差的验收依赖 libigl/CGAL，无法执行时登记环境阻塞。

读取 schemas/geometry.schema.json 与 references/geometry-2.1.md，执行 geometry_data_validate 后读取 modeling_admission 及受阻区域。可参照 examples/s21 的三个完整接口样例。有争议的站位和舷别保留候选，保留甲板侧视与横剖端点各自证据。S3 消费方使用固定契约。S4 的二维构件试验入口与已支持的注记范围见 references/s4-preview.md。

独立复验口径、工作范围与环境失败处理见 references/s21-acceptance.md。陌生样本交给提取端时只传图纸目录；独立评分端保管真值。

### S4 自然结构图

真实图纸从 scripts/s4_structure.py 开始。先按 observations 原图实例核对引线、型材词、单位和肋位，再查看 local_models 的局部候选及 components 的独立投影验证。用 scripts/s4_validate.py 读回交付文件。取得共同船轴与经验证的闭合船体后，可调用 scripts/s4_hull.py 对研究构件作裁切和闭合检查。命令、数据契约和未放行的定位条件见 references/s4-structure.md。

### S4.1 结构安装关系

需要确定构件的安装位置时，运行 scripts/s41.py；用 scripts/s41_validate.py 的 --source 选项重读原图。局部板件、船轴投影及完整定位分别记录。读取 references/s41.md 后再向下游传递安装关系。

### S6 统一执行

使用 scripts/s6.py 运行船体、局部结构及设备入口。输入为一个包含同一研究对象图纸的目录，输出使用新目录。落地数据、坐标恢复、关节、拒绝状态和复验命令见 references/s6.md。

V1.0 研究候选交付前执行 `python scripts/s6.py --verify --out <运行目录>`，按封存清单中的角色交付。失败现场和恢复后的运行分别保留，恢复命令及四类文件定义见 [S6 清单与恢复约定](references/s6.md)。

缺少完整型值表时，可用已复核的水线、独立横剖或纵剖运行 `python scripts/reconstruct.py 图纸目录 --curve-profile 区域配准.json --out 新目录`。见[局部曲面配准、留出和模型交付](references/curve-patches.md)。保留每条原图曲线的指纹、实体句柄、配准依据及采用范围。局部片体通过读回检查后仍须单独评价留出误差。

需要从未配准的 CAD 识别船舶视图时，先运行 S2 的 view_candidates，核对视图、单位、刻线及跨图证据，再决定可交给曲面阶段的输入。见 references/automatic-view-registration.md。

RC2 使用行主序 4×4 矩阵。单位换算由单位声明单独描述。单图仅接受恒等配准；不同图的合法刚体配准不一致时，仅可交付已有局部成果。外部矩阵应用状态见 input-review.json。单位确认须引用本图明确标注的句柄。封存摘要包含 mode、synthetic_common_datum、assumptions 及 curve_profile、local_reference 的路径和文件摘要，RC1 复核需重新封存。

### 跨视图控制点

从只读图纸运行 `python scripts/plan_drawings.py 图纸目录 --out 新目录`。按区域发现、视图分类、纸面几何核对、米制坐标确认四步查看 `plan.json`。在 `view-evidence.json` 中查看纸面投影对应、控制点和逐项冲突。先核对来源句柄及图纸集合，再决定哪些点可交给研究级局部曲面实验。正投影控制点的输入条件、留出验证及模型生成入口见 [跨视图证据](references/cross-view-evidence.md)。

### 复核图解比例尺、肋位及局部曲面

已取得 S2 规划输出后，可以用 scripts/evidence_axes.py 读取同一批留存 DXF，继而用 scripts/evidence_graph.py 检查英制比例尺的实际刻线、纵向肋位和仍未观测的坐标。对于多个详图混排，同一张图也须核对各详图自己的零肋位和基线。完整命令、局部装配限制和同域曲面评价方法见 [同域曲面与跨图取证](benchmarks/fixed-domain/README.md)。

### 仅使用批准的图元交付局部船体（EVID-04）

保留原图和转换回执。如果整张图不能放行，可以复用严格研究请求，在 `review.evidence_subset` 按输入 DXF 分列 `file`、`admit`（原句柄）、`disputed`（句柄及原因）和 `dependencies`（每项含 `handle`、`requires`）。没有列入准入集的实体默认排除。把单位、视图和坐标依据作为 review.evidence_refs 关联到准入句柄。引用 POLYLINE 时同时登记全部 VERTEX、SEQEND。对块内实体、关联尺寸、引线、未支持的间接依赖保持阻塞。

复核整份原图中的单位冲突后用 `seal --request request.json` 封存子集，再运行 `reconstruct inputs --review request.json --out new-run`。原件、选择、理由或依赖变化后须重新审核。可省略 curve_profile，程序会在派生子图上重新调查。使用既有局部配准时，将 profile 的摘要绑定至同名 confirmed_parameters 项 `curve_profile_sha256`，附刻度、站位和原点的原图证据。可查 `execution/subset-index.json` 反向定位逐面来源，按 `execution/result.json` 中的 assets 交付。partial 只交付局部模型；blocked 的 assets 应为空。

严格模式仍为研究用途。人工审核记录输入资格；示意装配和假设值应在单独研究模型、报告和输出目录标记。禁止依据示意构件授予安装、工程认证、事故定量或实船物理计算权限。

## 跑完以后：先读回执

每条路径跑完都先做这三件事，再读别的输出、再往下走：

1. **读回执。** 先读 `receipt.json` 的 `status`、`weak`、`assumptions`、`blocked`（哪个入口写哪个文件、有哪些状态，见上面“原证据链的几个入口是什么关系”）。`complete` 才是没有写明的弱项；`partial`（10）里 `weak` 的每一项都是限制，不能写成“已核实”；`blocked`（4）读原因（图读不进来——不是 DXF、截断了、DWG 转不出——也是阻塞），不绕过、不换参数硬凑；输入的路径不存在、输出目录已经存在（`--out` 的目录要还不存在，由工具自己建；父目录先建好）、`--oda` 给的转换器不存在、`--opts` 不是 JSON 对象是参数写错（2），照提示改命令；`needs_confirmation`（4，原证据链的自动路径）是没有成果、要人审核，读 `review-needed.json`；`failed`（1）是程序自己出错：读 `error.log`，保存现场；原证据链的 `verify` 发现输出目录被改过、缺文件时也退出 1（它原有的约定），它打出的 JSON 里 `error` 写明差在哪。
2. **对范围。** 出来的东西是不是要做的事：整船船壳、候选布置表、局部片体、研究级装配。拿局部片体当整船、拿候选当模型，是最常见的两类错报。
3. **数字从文件里读回来**（`quality.json`、`assembly-report.json`、GLB），不从日志里抄，不用“测试通过多少项”代替“模型有多准”。

出了问题怎么归类、按什么顺序修、一次只改一处、什么不能做，见[反馈修正策略](references/feedback-loop.md)。外部反馈说“做不出来”“结果不对”时逐条独立核查，成立的后给前后数字；验收标准和评分规则由独立方冻结，不改评分规则、不降低门槛来让结果通过。

## 自动读图失败时：自己恢复的七步

阻塞（退出码 4）时不要停下来等人，也不要换一条路绕过去，按下面七步自己走一遍。每一步都落在文件上，走通了就接着建模、定级、交付；走不通就如实报告。

1. **拿到具体的失败原因和中间结果。** 读 `receipt.json` 的 `blocked`（每一句写着是哪一项、差多少）和 `weak`。型值表读不通时运行目录里有 `table-evidence.json`：表格文字（行号自上而下、列号自左向右）、每列的数字、自动认出的含义、一份照着填的候选解释模板、这张表在图纸坐标里的位置。阻塞原因里带着 `table_columns_unknown`，说明表里有数字的含义没定下来、模型没用这些列——那多半是根因；`table_fields_conflict` 是重复的表头数互相矛盾，`station_positions_nonuniform` 是纵向位置和站号不成等距。几条阻塞原因一起出现时（例如 `no_view_registration` 和 `table_columns_unknown` 一起来），先处理被指成根因的那一条：别条的话里写着“上面那条阻塞多半由此而来”，指的就是它（这里是 `table_columns_unknown`，走 B）；它解决以后别条还在，再按剩下的话处理，别拿 C 去绕开还在的那一条。文件里还有每列表头的读法（`表头读法`：编号、带单位的数、否决了的读法）、没当站号列用的候选和原因（`没当站号列用的`）、各站的纵向位置（`纵向坐标`）、重复而矛盾的格、每格的图元句柄（`每格句柄`）。**不要读整份**（几十 KB）：用上面“读型线图出整船”里路径 B 给的两条只读命令先看索引、再按列读数。没有这个文件时用 `--table-evidence-only` 只导出它。
2. **看原始的东西，不看结论。** `table-evidence.json` 里的数字矩阵和表头原文；`identification.json` 里认出身份的线（带图元句柄）。需要看图时出预览：`python scripts/preview.py <图> --out <新目录> [--window x0 y0 x1 y1]`（安装后 `ship-reconstruction preview …`）出 `preview.png` 和 `preview.json`——先看全图，再按表格的图纸坐标范围放大看表头。预览里英文、数字直接画出来，中文是蓝框加编号，内容在 `preview.json` 的 `image.texts` 里（每条的键是 `id`、`text`、`handle`、`px`、`box_px`：编号、文字、图元句柄、插入点、包围盒；坐标都是预览图上的像素，原点在图的左上角，y 向下）。预览只用来看，不用来量尺寸。
3. **提出替代的语义解释。** 根据表头文字的意思、每列数字的变化规律（平底边线、各条水线的半宽由下往上变大、甲板边线、船底高度、纵剖高度）和图上看到的位置，判断每一列是什么、站号是哪列哪行、方向朝哪、数字是不是别的单位。分清四样：站号是没有量纲的编号，纵向位置是带单位的坐标（候选解释里写 `x m`，不当站号）；水线编号和水线高度（`WL1 0.750m` 是编号 1、高度 0.75 米，`wl 750`）；隔着空白的几个数字是不是一个数；重复的表头以哪一列为准（另一列写 `unknown`）。拿不准的可以先按最像的来，多提几个候选。
4. **让确定性工具核验。** 把候选解释写成 `offset-interpretation/1`，用 `--table-interpretation` 重跑（新的输出目录）。读回执的 `table_interpretation_check`：`verified` 是核住了；`not_verified` 带着没过的数字（型值表对网格、画了的剖面对模型、留一法、带单位的尺寸文字）；`table_interpretation_rejected` 是解释套不上表（哪一项不对写在话里）。工具说没核住就是没核住，不要绕过它。
5. **用核验通过的读法重新建模。** 核住了的那次运行的 `hull.glb` 才是要交付的模型。没核住的模型只在这种读法下成立，不能当作和图纸一致。
6. **检查质量并修正。** 定级（`grade_by_use.py`），读 `table-vs-model.csv`（逐格列着表里的数和模型上的数）和 `quality.json`。差得多的格子集中在哪一列、哪几个站号，是判断哪一项给错的线索。一次改一处，回到第 4 步重跑。
7. **实在解决不了，就如实阻塞。** 几个候选都核不住、或者缺的东西工具拿不到时停下来，向人报告：卡在哪一步（引用 `blocked` 的原话）、试过哪些候选、各自的核验数字（从回执里抄，不凭印象）、需要人确认的最少的几件事（例如“第 6 列‘甲板半宽’是不是甲板边线的半宽”）。不替人确认，不把没核住的说成核住了，不编造证据、审核记录或工程批准。

写法、核验的各项、合成图上的实测和已知限制见[型线图整船路径](references/lines-plan.md)的“表头认不出时：候选解释接口”；出问题了怎么归类、按什么顺序修，见[反馈修正策略](references/feedback-loop.md)。

### 高精度路径拼不出船壳时：降级到备用路径

上面七步管的是“读法”（表头的含义、站号、比例、两舷的声明）。高精度路径不是读法的问题，是拼剖面、搭网格这一步走不完——回执停在 `no_deck_edge`（型值表没有甲板边线两列，配准已经成立）、`station_without_section`、`ring_without_section`、`mesh_not_verified`、`mesh_failed`——而要的是研究级的展示模型时，不走这七步，走备用路径（C）：`ship-reconstruction fallback <型线图> --out <新目录>`（见上面“三条路怎么选”）。这不算绕过阻塞原因：备用路径读图、配准、核对图上的证据和高精度路径是同一套，共有的阻塞原因它一样阻塞；它出的模型是只覆盖表域的局部几何，**不是完整的整船船壳**，最多到视觉展示，交付时照实说，写明覆盖范围和没有建的部分。它也过不了，如实报告。`asymmetric_hull` 不在其中：那是读图时查到的证据冲突，不是拼不出船壳，不得改走备用路径绕过它（见上面“三条路怎么选”后面的话）。

## 交付以前：按用途定级

模型要交出去以前，用 `python scripts/grade_by_use.py --hull <型线图路径的运行目录> [--assembly <布置表路径的运行目录>] [--read <读布置图的运行目录> …] --out <新目录>` 定级。它只读各条路径已经写出的文件，给出三类各过没过、船壳和装配各能到哪一级（整套取最低的那级）、没过的卡在哪几项，并把研究模型的假设逐条列成 `assumptions.json`。

- **视觉展示**：网格封闭、没有坏面；给了装配时，船壳和装配是同一个船壳、同一套坐标。
- **科学几何**：在视觉展示之上，船壳自量的数字都在门槛以内，弱项里只有允许带着假设的那几种；装配里装上的构件个个来自图纸、个个和图纸互核过。它说明的是“和图纸上的证据一致”，不是“和真船一致”。
- 船壳和装配各报各级，整套取最低的那级：船壳到了科学几何，装配里的构件没到，就不把整套说成科学几何。
- **结构功能**：在科学几何之上，结构件个个来自图纸、板厚不是假设、个个互核过，另外要有独立验收记录和工程批准。后两样这个 Skill 现在不出，所以这一道现在过不了。
- 定级以后用 `python scripts/delivery_note.py --out <新目录> --grade <定级目录> [--route …] [--hull …] [--read …] [--assembly …] [--run …]`（安装后 `ship-reconstruction note …`）写一页 `交付说明.md` 给评审人先看：出了什么、依据是什么、哪里弱、哪里要人看。它只把回执和定级结果读回来重述，不重新量几何；读了哪些文件、各自的指纹记在 `说明依据.json`。
- 没有交出模型（阻塞）时也写交付说明：`python scripts/delivery_note.py --route … --hull <阻塞的那次运行目录> --out <新目录>`，它照实写没有模型和原因。这时没有可定级的模型，不用定级，也不造空的定级目录；说明的结论一栏写的就是“未交出可定级模型，不作模型定级”。同一张图重试后仍阻塞、从未出模型时，`--hull` 给本次要报告的最后一次失败运行的目录（按实际调用记录定位，不按时间戳或目录名猜），首次失败的目录和回执原样保留；说明依据里引的回执要和那一次的对上（怎么核见[按用途分级交付](references/use-classes.md)的“交付目录怎么摆、怎么核”）。重试成功过的不在这里：按实际成功的目录定级、出说明。
- 交付目录怎么摆：各次运行的目录原样放进交付根（不铺平、不改名），定级和说明的两份 `SHA256SUMS` 原样保留，另在交付根生成总清单；重试成功的，写明实际用于定级的目录。交出去以前按[按用途分级交付](references/use-classes.md)的“交付目录怎么摆、怎么核”核一遍。
- 按定到的那一级说，不改门槛来让结果通过；`assumptions.json` 随模型一起交。退出码：0 是 `--require` 要的那一类过了（缺省要求科学几何），10 是没过，4 是输入读不了。

## 人和智能体各做什么

- **智能体可以做的**：判图种；跑确定性的工具；型值表的表头认不出时提出候选解释（每一条都要经工具核验，核住了才用）；量船壳和图上的位置；起草布置表（构件的位置、`source` 里的句柄）；起草审核请求包和候选句柄清单；读回执、如实汇报范围和假设；遇到 `asymmetric_hull` 时报告冲突、停下，不自行声明两舷对称。
- **只能由人做的**：审批审核记录；封存以前的确认（`seal` 只在这以后运行）；认定“这条线就是那道构件”、位置定得对不对——工具核的是句柄在不在、原文对不对、图元落点对不对，核不了选得对不对；认定认不出图种的图是什么；判定 `asymmetric_hull` 的证据是不是误检、确认两舷对称（要提供能解决这一具体冲突的图纸证据）；确认型值表表头文字的意思——候选解释核住了也只说明几何上和图纸一致（见“自动读图失败时：自己恢复的七步”）。
- **智能体起草的都是草稿**：位置、请求包没有被人的依据支撑的项，写成 `assumed` 或 `assumed_fields`，不写成来自图纸。装配回执里的 `traced` 只说明引用的图元在图上、原文对得上，不说明有人看过这个位置对不对；智能体自己定的位置，交付时要写明是智能体读定的、没有人确认过。

## 知识文件

| 文件 | 什么时候读 |
|---|---|
| [工具说明](references/tool-guide.md) | 每个入口做什么、参数、出来的是什么；库模块；环境与自检 |
| [算法选择指南](references/tool-selection.md) | 完整的决策表、几条路径怎么组合、为什么选这条不选那条、常见的选错 |
| [船舶专业知识](references/ship-knowledge.md) | 坐标和基准、四种主要图纸、结构构件、读图的陷阱、证据的强弱 |
| [历史失败经验](references/lessons.md) | 实际踩过的坑（按环节）和改法；改算法之前先看 |
| [反馈修正策略](references/feedback-loop.md) | 回执怎么读、问题怎么归类、修的顺序、什么不能做 |
| [型线图整船路径](references/lines-plan.md)、[布置表 → 装配](references/arrangement.md) | 这两条路径的做法、质量数字的口径、已核实的范围、已知限制 |
| [按用途分级交付](references/use-classes.md) | 交付以前：三类模型各自的门禁、门槛是怎么标的、交付时怎么说、已知限制 |
| [人工审核指引](references/review-guide.md) | 要人看图、判断、确认的事：每一步看什么、在哪看、判断完写回哪里；工具核不了的事 |
| [能力与门槛](references/capabilities.md)、`references/engineering-capabilities.json` | 原证据链各模块的算法选择、质量规则和模块位置 |

## 改了代码以后必须重跑什么

| 改了什么 | 必须重跑 |
|---|---|
| 型线图路径的读图或拼船壳代码 | 合成套件 `python benchmarks/lines-plan/run_suite.py --out <新目录>`（47 个变体，与 `benchmarks/lines-plan/baseline/` 逐项比）；再对真实型线图重跑一遍逐项对照。两个都不过就不提交 |
| 备用路径（`scripts/linesplan/fallback.py`）；左右舷的证据、图上证据互相矛盾的核对（`scripts/linesplan/lines.py` 里的 `asymmetry_evidence`、`label_conflicts`、`station_labels`、`wl_header_lines`、`wl_labels`）；型值表没有甲板边线两列时的配准 | `python -m unittest discover -s tests -p 'test_lines_plan_fallback.py'`、`-p 'test_lines_plan_asymmetry.py'`、`-p 'test_lines_plan_conflicts.py'`、`-p 'test_lines_plan_nodeck.py'`；这几处和读图共用代码，合成套件照跑 |
| 布置表路径（读图、找图元、搭构件、核来源） | `python -m unittest discover -s tests -p 'test_arrangement*.py'` |
| 判图种、分流 | `python -m unittest discover -s tests -p 'test_route_drawings.py'` |
| 合成套件用 `python -I` 起子进程，隔离模式不看 `PYTHONDONTWRITEBYTECODE`：跑过以后源码树里会多出 `__pycache__`（不进仓库）。其余入口设了 `PYTHONDONTWRITEBYTECODE=1` 就不写 |
| 任何脚本 | 全部单测 `python -m unittest discover -s tests`；冻结基准 `python benchmarks/check.py --out <安装目录以外的新目录>`（它退出码 4 在冻结基线上就有，回归时看 `operational-metrics.json` 的数字与基线是否逐数相同） |
| 按用途定级（`scripts/grade_by_use.py`） | `python -m unittest discover -s tests -p 'test_grade_by_use.py'`；换了门槛或修改定级工具的，再把当前合成套件的全部变体的既有运行目录重新定级一遍，记下哪些变体换了级别（`--hull` 给既有运行目录，`--out` 给它以外的新目录；不重新生成图、不重建模型） |
| 这份说明和 `references/` | 先跑 `python -m unittest discover -s tests -p 'test_docs.py'`（紧挨着的重复行、没有表头的表格行、断掉的相对链接）；再让一个没参与写的智能体只看说明选一遍路径，如实记结果（做法见[反馈修正策略](references/feedback-loop.md)末尾） |
