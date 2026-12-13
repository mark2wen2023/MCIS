# 算法选择指南：按船舶、图纸与任务选工具

先问三件事，三者定了，路径基本唯一：

1. **手上是什么图。** 一张型线图？总布置图、基本结构图？典型剖面结构图？只有局部详图？——用 `python scripts/route_drawings.py <原图> --out <新目录>` 判，看 `routing.json` 里每张图的 `kind` 和 `agreement`。
2. **要的是什么。** 整船船壳；甲板、舱壁、舱室、设备这些构件；带证据的局部片体；构件的安装关系；静水力复算。
3. **成果给谁用。** 研究对照、评审、演示可以；**工程计算、事故定量分析、实船物理计算的权限现在不放行**（所有输出 `engineering_approved=false`、`formal_calculation_authorized=false`），谁来要都不给。

## 决策表

| 要做的事 | 需要的输入 | 走这条路径 | 得到什么 | 输入不满足时 |
|---|---|---|---|---|
| 整船船壳（研究级） | 一张型线图：完整型值表＋三个视图 | 型线图路径，三条路：A `scripts/lines_plan.py` 直接高精度建模；B 提候选解释、给比例或声明以后重跑同一条命令；C `scripts/fallback.py`（`lines_plan.py --fallback`）备用几何建模路径，研究级降级。见下面“型线图出整船：三条路” | A、B：封闭的整船船壳 `hull.glb`，逐项质量数字，可以到科学几何。C：表域模型，最多到视觉展示 | 没有型值表、或视图对不上型值表：三条路一样阻塞，原因在回执里。**没有型线图就出不了整船船壳**，原证据链的自动路径只出局部片体 |
| 全船的甲板、舱壁、舱室、主要构件 | 型线图路径出的 `hull.glb`＋总布置图、基本结构图（带肋位刻度尺）；剖面图可选 | `scripts/arrangement_read.py` → `scripts/arrangement_find.py`（人定位置后换成句柄）→ 写布置表 → `scripts/arrangement.py` | 研究级装配；每个构件标明来自图纸还是假设；图元落点互核 | 没有船壳：只能读出候选。没有带肋位刻度尺的图：坐标架要人工读定，写成假设 |
| 带证据的局部船体片体 | 原图（最好有独立的留出观测） | `ship-reconstruction reconstruct <原图目录> --out <新目录>`（仓库里 `python scripts/research_workflow.py`）；操作者已有独立审核记录时加 `--review 请求.json`，转入下一行；带配置或局部曲面配准时用较早的 `python scripts/reconstruct.py` | 逐面带来源的局部片体（`unsigned_local_hull`），留出残差 | 证据不足：`needs_confirmation`／`blocked`，不出模型 |
| 有人工审核记录以后的重建、统一装配（船体、局部结构、设备） | 按 `schemas/request.schema.json` 写、已经人审批并封存的请求包＋原图 | 一步式：`ship-reconstruction reconstruct <原图目录> --review 请求.json --out <新目录>`（自己走完规划、校验、运行、校验输出，同一目录可恢复）；分步：`scripts/independent_cli.py preflight / seal / run / verify` | 原证据链 S6 的成果，按 `result.json` 的 `assets` 交付：船体、局部结构、设备各自带着准入结果和封存清单；是局部资产，不承诺整船 | 请求包没封存、封存后原件或请求变了：阻塞。审批和封存前的确认只能由人做 |
| 只用批准过的图元建模（EVID-04） | 人工审批的请求包（`review.evidence_subset` 里列准入图元）＋原图 | `seal` 封存后走上一行的任一种走法（一步式的 `reconstruct … --review`，或分步的 `run`、`verify`） | 只用准入图元搭的局部船体；原件、选择、理由、依赖的指纹绑定 | 审核记录没封存、或封存后原件变了：阻塞。智能体不得自行封存审核 |
| 局部构件的安装位置 | 两幅有控制点的正交视图（结构图） | `scripts/s4_structure.py` → `scripts/s41.py` → `scripts/s4_validate.py`、`scripts/s41_validate.py` | 局部板件的登记、验证、安装关系（带证据图） | 证据不够：保持未安装，不猜 |
| 船体、局部结构、设备的统一装配（研究） | 同一研究对象的图纸目录 | `scripts/s6.py <图纸目录> --out <新目录>`（`--mode strict` 或 `demo`） | 各自保留准入结果的装配和封存清单 | 严格模式下图纸缺证的内部结构保持未安装 |
| 排水体积校核（研究） | 封闭船壳 | 型线图路径的 `quality.json`（排水体积对图上写的数）；要分吃水体积、浮心、水线面积时用原证据链的排水体工具（[能力与门槛](capabilities.md) 里“单一闭合壳”一行） | 体积、浮心、水线面积 | 船壳不封闭：排水指标等待水密实体 |
| 只想知道这套图能做什么 | 任何原图 | `scripts/route_drawings.py --task hull|arrangement|local` | 每张图的图种、每条路径的范围、做不了的事 | 认不出就写认不出 |

## 型线图出整船：三条路

拿到一张型线图先走 A。A 阻塞时读回执 `blocked` 的记号，照下表决定重跑（B）还是降级（C）。**三条路读图、配准、认单位、核对图上的证据是同一套**，C 只把“拼船壳”这一步换成历史链的表域算法（`geometry.build_shell`），所以共有的阻塞原因在 C 上一样阻塞——不拿 B、C 去绕开 A 的阻塞原因。

| 路 | 做什么 | 出来的模型 |
|---|---|---|
| A 直接高精度建模 | 型值表的数和三个视图里认出的线一起拼剖面、搭网格，留一法、图线落位都量 | 封闭的整船船壳；按质量数字定级，可以到科学几何 |
| B 语义解释、替代配准以后重新建模 | 缺的是“读法”或一个只有调用方能给的数：提候选解释（`--table-interpretation`）、给比例（`--units-per-m`），重跑 A | 同 A；候选解释要经工具核验（`table_interpretation_check` 是 `verified`），调用方给的比例记一条弱项 |
| C 备用几何工具，研究级降级 | 高精度路径拼不出剖面、搭不出网格时，拿型值表里格子齐全的一块搭表域模型 | **只覆盖表域的局部几何，不是完整的整船船壳**。一律 `partial`，弱项以 `fallback_` 开头，定级最多到视觉展示；放行不只看水密，依据是核过的表域和图上的边界证据，没建的格、覆盖范围、假设都在回执里；不在格子之间加密细分去顶替缺的证据。精度、覆盖率、假设和限制见[型线图整船路径](lines-plan.md)的“备用几何建模路径” |

**先读 `blocked` 的全部条目，不以第一条决定终止。** 若 `no_view_registration` 与 `table_columns_unknown` 并存，可先按 B 查阅原图与 `table-evidence.json`，只有存在可核验的候选解释才在新目录重跑 A；不能将未配准当作允许 C 的条件。若仍未配准、解释未 `verified` 或另有未解决的硬阻断，则保持阻塞，不交付成功模型；已知非对称冲突仍按原人工确认规定处理。并存时回执里 `no_view_registration` 写在前面、`table_columns_unknown` 跟在后面，被指成根因的是后面那一条（它的话里写着“上面那条阻塞（no_view_registration）多半由此而来”）：只看第一条、照下表把它归成“都做不了”就停，会把能靠 B 恢复的图误判成终止。几条阻塞原因一起出现时先处理哪一条，见 `SKILL.md`“自动读图失败时：自己恢复的七步”的第 1 步；B 无法核验时保留失败的回执和运行目录，按 `SKILL.md`“交付以前：按用途定级”里“没有交出模型（阻塞）时也写交付说明”用工具生成阻塞说明，不试 C。

| 阻塞原因（`blocked` 的记号） | 走哪条 | 怎么做 |
|---|---|---|
| `table_columns_unknown`、`table_interpretation_rejected`、`no_station_column`、`table_fields_conflict`、`station_positions_nonuniform`、`station_labels_conflict` | B | 用 `SKILL.md` 路径 B 给的导航命令看 `table-evidence.json` 的索引（不读整份），提候选解释，用 `--table-interpretation` 重跑；核住了才用 |
| `scale_conflict`、`no_unit_evidence`、`labelled_dimensions_conflict` | B | 核对图纸上的比例，用 `--units-per-m` 给；带单位的文字互相矛盾时，给的要和其中一条一致 |
| `asymmetric_hull` | **都不走：报告冲突，停止建模** | 遇到没有解决的 `asymmetric_hull`：**报告冲突，停止建模**。智能体不得自行加 `--assume-symmetric` 继续，也不得改走按镜像搭的备用路径绕过。认为是误检的，要由用户提供能解决这一具体冲突的图纸证据，再按已有的人工确认流程确认；确认了以后，才可以带着人的确认用 `--assume-symmetric` 重跑，记成弱项 `symmetry_given_by_caller`（带着它科学几何过不了）。智能体自己看图觉得是误检，不算确认。 现有工具做不了非对称船体，阻塞以后没有别的路 |
| `no_deck_edge`（型值表没有甲板边线两列，配准已经成立） | C | `fallback`；要科学几何的船壳就没有，如实告诉用户。表里其实有这两列、只是图上没认出甲板边线时也是 `no_deck_edge`：现在没有指定“哪条线是甲板边线”的接口（已知局限），要展示模型同样走 C，否则如实报告 |
| `station_without_section`、`ring_without_section`、`mesh_not_verified`、`mesh_failed` | 先 B，再 C | 看是不是读法的问题（哪一站、缺什么）：是，提候选解释重跑；不是（图上认不出甲板边线、这种船型搭不了），要展示模型时走 C |
| `no_offset_table`、`no_view_registration`、`too_few_stations`、`fallback_no_complete_domain`、`fallback_mesh_not_verified`、`drawing_unreadable` | 都做不了 | 图上没有可用的型值表、三个视图对不上（阻塞话和 `registration.json` 的 `failure` 里写着查到了哪一步：站线格、长横线、收进来的线、两个视图各自的候选和被拒绝的原因；只有表、没画视图的图也停在这里；型值表只有各条水线的半宽、没有任何高度值时，纵剖面图没有数可对，也停在这里，开头直说“当前识读结果缺少可比高度值”，是证据不足，不走 C；纵剖面图的检查没有开始时，开头不下“图上没有高度值”的结论，提示先查分列、表头和站号方向）、备用路径自己也搭不出封闭模型、图读不进来。如实报告，不拿别的路径充整船 |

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
- **一步式和分步是同一件事。** 带审核记录的重建有两种走法：`ship-reconstruction reconstruct … --review 请求.json` 一步走完（规划 → 校验请求 → 运行 → 校验输出），`independent_cli.py` 的 preflight／seal／run／verify 把它拆开做。两种都要求请求包已经封存；`seal` 只在人工确认以后才运行。只给原图、不要审核记录时，`reconstruct <原图目录>` 走的是自动路径，出的是局部片体。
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
| 船壳不是型线图路径出的 | 装配工具只认带坐标契约（`asset.extras.coordinates`）的船壳，没有的报阻塞。先让它带上坐标契约并说明来历，或者用型线图路径重出船壳 |
| 一张图认不出图种，人看了图能认定 | 分流工具不收“人工认定的图种”；人认定后直接调用那个图种对应的路径，其余的图照常 |
| 图纸是扫描件或图片 | 这个 Skill 只读 DXF／DWG，不做矢量化；先由人转成矢量图 |
| 文字是镜像的、块里的图元 | 两条读图路径都会把镜像文字的位置订正；块里炸出来的图元没有句柄，引用不了，不参与 |

## 常见的选错（都是真实发生过的）

- **以为自动路径出的是整船。** 用户只给了原图，跑了默认入口，拿到一块局部片体，以为 Skill 只能做局部——其实那张图里有完整型值表，该走型线图路径。（使用反馈第一条。）
- **图种只看标题里的几个词。** 一张典型剖面结构图，因为标题里没有判法认的那几个词，被判成“不认识的图”。现在判图种先看结构（型值表、肋位刻度尺），文字只是佐证。
- **把候选布置表当成模型交出去。**
- **没读 weak 就报“完成”。** 回执是 partial（10）时，weak 里的每一项都是限制。
- **把合成套件通过当成通用。** 合成图只覆盖已核实的那几种画法；真实图上的结论都标“单船”。
- **拿备用路径（C）绕开主路径的阻塞原因。** 图上带单位的文字互相矛盾、站号文字错位到多数、有明确的非对称证据，这些三条路一样阻塞；先按 B 核对、给说法，解决不了就如实报告。
- **把备用路径的模型说成科学几何，或者把它说成完整的整船。** C 出的表域模型只覆盖型值表里格子齐全的一块，不建甲板、首尾和船底翘起的部分，层与层之间是直线；网格封闭只说明这一块是水密的。最多到视觉展示，是局部几何。
- **遇到 `asymmetric_hull` 自己想办法让模型出来。** 加 `--assume-symmetric`、或者改走按镜像搭的备用路径，都是把没有解决的证据冲突说成了没有冲突。`--assume-symmetric` 只带着人的确认用：用户提供了能解决这一具体冲突的图纸证据、按已有流程确认了，智能体才转达这个声明（记成弱项 `symmetry_given_by_caller`）。智能体自己看图觉得是误检，不算确认。

## 选对了以后怎么确认

1. 回执的 `status`：`complete` 才是没有写明的弱项；`partial` 逐条读 `weak`、`assumptions`；`blocked` 读原因，不绕过。
2. 路径的范围对得上要做的事：`routing.json` 的 `paths[].scope` 写着“整船船壳”“候选布置表”“局部片体”“研究级装配”。
3. 该有的独立核对做了：型线图路径看 `quality.json` 的留一法和图线落位；布置表路径看 `assembly-report.json` 里每类构件“来自图纸／假设”的数字和 `geometry_checked`。
4. 模型的数字从文件里读回来，不从日志里抄。
5. 要交出去以前，按用途定级（`scripts/grade_by_use.py`），按定到的那一级说（见[按用途分级交付](use-classes.md)）。

## 改了代码之后

| 改了什么 | 必须重跑 |
|---|---|
| 型线图路径的读图或拼船壳代码、备用路径 | 合成套件 `benchmarks/lines-plan/run_suite.py`（47 个变体，与基线逐项比）；再对真实型线图重跑一遍 |
| 布置表路径（读图、找图元、搭构件、核来源） | `python -m unittest discover -s tests -p 'test_arrangement*.py'` |
| 分流工具 | `python -m unittest discover -s tests -p 'test_route_drawings.py'` |
| 任何脚本 | 全部单测 `python -m unittest discover -s tests`；冻结基准 `python benchmarks/check.py --out <安装目录以外的新目录>` |
| 按用途定级（`scripts/grade_by_use.py`） | `python -m unittest discover -s tests -p 'test_grade_by_use.py'`；换了门槛或修改定级工具的，再把当前合成套件的全部变体的既有运行目录重新定级一遍，记下哪些变体换了级别 |
| SKILL.md 和说明文档 | 让一个没参与写的智能体按说明选一遍路径（见 [反馈修正策略](feedback-loop.md) 末尾）；改了哪个入口的命令行或回执，先对照工具说明里“回执文件与状态”那张表 |
