---
name: ship-reconstruction
description: 根据船舶 DWG、DXF、原始型线与可选设计排水实体，离线重建有来源证据的研究级船体、构件和舱室。用于图纸识别、曲面重建、静水力复算、模型导出、盲测和资料缺项登记。适合由支持命令执行的不同智能体调用。
---

# 船舶三维重建

## Agent 的默认操作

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

优先使用 `python scripts/independent_cli.py` 作为独立 Skill 的统一入口；该入口不访问 MCIS 或案件数据库。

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

一张图里同时有完整型值表和三个视图（型线图）时，运行 `python scripts/lines_plan.py <型线图.dxf|.dwg> --out <新目录>`，直接得到研究级整船船壳和逐项证据文件。先读 receipt.json 的 status、weak、assumptions；partial（10）时只把回执里列明的假设当作假设，blocked（4）时读原因，failed（1）时读 error.log。这条路径独立于 S2–S6，没有并入 s6.py，也不改变它们的任何行为。读图的依据、质量数字的口径、已核实的范围和已知限制见[型线图整船路径](references/lines-plan.md)；已知限制里列的情形不要凭结果推断，改动读图或拼船壳的代码后必须重跑 `benchmarks/lines-plan/run_suite.py` 并与基线逐项比。

### 读布置图（研究级，候选）

拿到总布置图、基本结构图这一类图纸（DXF）时，运行 `python scripts/arrangement_read.py <图纸.dxf> --out <新目录> [--name 图名] [--hull 船壳.glb] [--bulkhead-thickness 米]`，读出肋位表、各视图的坐标架、高度线、横向边界线、舱室名（每项带着图元句柄），并出一张候选布置表（横舱壁、舱室）。先读 receipt.json 的 status、weak，再看 candidates.json。读出来的都是候选，要人看过再并入布置表（`--plan`）。partial（10）时，weak 里列着的肋位（图上没有刻度线、位置是推的）和拿俯视图对船壳取的比例（`scale_assumed_from_hull`）都要当假设处理；没读到肋位表（`frames_not_read`）时，这张图上的东西不能换算成船体坐标；blocked（4）时读原因，failed（1）时读 error.log。这条路径独立于 S2–S6，没有并入 s6.py，也不改变它们的任何行为。做法、weak 各项的意思、已核实的范围和已知限制见[布置表 → 装配](references/arrangement.md)里“读布置图”一节。没有肋位刻度尺、刻度尺两头没有 BL 或 CL 的图（典型剖面结构图一类）读不出坐标架，不要凭结果推断；要用它时，由人读定视图的坐标架写进布置表的 `views`，`source` 里写明是人工读的。

### 按位置找图元（写布置表用）

构件的位置是看图、量船体或者从整船配方里得来的，要写进布置表的 `source` 时，运行 `python scripts/arrangement_find.py --candidates <读图目录>/candidates.json --view <视图名> --drawing <图.dxf> --vline x …` 或 `--hline y …`（可以带 `--range 起 止`、`--text 字样 …`、`--handles 句柄 …`），得到那个位置上的线、含那个字样的字的句柄，和它们在船体坐标里的位置、长度、图层（`cites` 可以直接抄进 `source`）。没有读图结果的图（典型剖面结构图）用 `--hand-view`、`--origin`、`--units-per-m`、`--axes`（横剖面再给 `--at`）人工读定坐标架，这个坐标架是假设，拿什么核过要写明。找出来的都是那个位置上的候选：要看位置、长度、图层判断是不是要找的那条，不凭头一条就用；没找到的（退出码 10，`empty` 里列着）不能编一个句柄，那个构件或那一项就写 `assumed` 或 `assumed_fields`。退出码 4 是参数矛盾或视图名不对。做法见[布置表 → 装配](references/arrangement.md)里“按位置找图元”一节。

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
