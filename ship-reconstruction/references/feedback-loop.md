# 反馈修正策略：回执怎么读、问题怎么修、什么不能做

这一份讲的是“跑完一次以后怎么办”：先读回执，把问题归类，一次只改一处，每一步都有前后数字；修不了的就如实写成限制。

## 一、每次运行之后先做的三件事

1. **读回执。** 先读 `receipt.json`（分步的 `independent_cli.py run` 写的是 `result.json`，较早的 `scripts/reconstruct.py` 写的是 `report.json`；每个入口写哪个、有哪些状态见[工具说明](tool-guide.md)里“回执文件与状态”）的 `status`、`weak`、`assumptions`、`blocked`。`complete` 才是没有写明的弱项；`partial`（10）里 weak 的每一项都是限制；`blocked`（4）读原因，不绕过；`needs_confirmation`（4，原证据链的自动路径）是没有成果、要人审核，读 `review-needed.json`；`failed`（1）读 `error.log`，保存现场。
2. **对范围。** 出来的东西是不是要做的事：整船船壳、候选布置表、局部片体、研究级装配。`scripts/route_drawings.py` 的 `routing.json` 里每条路径的 `scope` 写着。拿局部片体当整船、拿候选当模型，是最常见的两类错报。
3. **模型里的数字从文件读回来**（GLB、`quality.json`、`assembly-index.json`），不从日志里抄，不用“测试通过多少项”代替“模型有多准”。

## 二、weak 和常见问题的归类

| 回执里看到的 | 多半是哪一类 | 怎么办 | 不能怎么办 |
|---|---|---|---|
| DWG 读不了、转换不出 DXF；图纸缺页、版次不一 | 输入 | 换转换器（LibreDWG 或 ODA），补全同版原图；核对图签 | 猜值补齐；拿不同版次的图拼 |
| `frames_not_read`、`ruler_not_found`、`view_kind_unknown`、`no_offset_table`、`no_station_column`、`no_view_registration`、`scale_not_found` | 读图：图上没有工具认的那套结构 | 先判图种（`route_drawings.py`）；打开图看它是什么画法。是已知限制（见各路径文档的“已知限制”）就如实报，不硬读 | 换个参数硬凑出一个坐标架 |
| `ruler_ticks_missing`、`frames_interpolated`、`ruler_local_mismatch`、`spacing_note_missing`、`scale_assumed_from_hull`、`hull_extent_mismatch`、`profile_top_capped` | 证据偏弱 | 列到的肋位、比例当假设；局部详图的刻度尺不拿来定位置；主视图和局部视图对不上时以主视图为准，并写明 |
| `components_not_all_traced`、`frames_assumed`、各种 `assumptions` | 模型里有假设 | 逐条读理由；能从图上补的补证据（找图元、看标注），补不了的保留为假设 | 把假设写成来自图纸；删掉理由 |
| `handles_not_found`、`text_mismatch` | 来源：句柄指错了，或原文对不上 | 用 `scripts/arrangement_find.py` 重新找；核对是哪张图、哪个视图 | 换一个“能找到”的句柄充数 |
| `components_geometry_mismatch` | 坐标架偏了，或引用的线不是那道构件 | 先核坐标架（拿另一张图或船壳轮廓对），再核句柄 | 调大容差让它过 |
| `components_withheld`、`unresolved_notes`、`note_target_plain_word` | 说明拦挡 | 读是哪一句：真被说到的构件不装；说不到具体构件的，人去核对表里有没有它说的构件；id 是普通英文词被误对的，改 id 或在说明里写明 `targets` | 把说明改字样让它不拦；自行判“这条不算” |
| `components_not_built` | 搭不出来：构件被切成两块、外轮廓自相交…… | 按索引里写的原因拆成几个构件或改范围 | 留着不管，报完成 |
| `hull_not_closed`、读回不一致、自交 | 网格问题 | 回到船壳那一步；连跑两遍比字节 | 把不闭合的船壳当封闭的用 |
| `failed`＋`error.log` | 程序出错 | 保存现场，修代码，重跑回归（见第六节） | 重跑到“碰巧过了”为止 |

## 三、修的顺序

一次只改一处，改前改后都有数字：

1. **输入**：图对不对、全不全，转换件对不对（两种转换器的输出逐项比过才用）。
2. **坐标架**：比例和原点。拿**独立的东西**核——另一张图上的同一条线、船壳的轮廓在那一站的半宽；不要拿它自己读出来的线核它自己。
3. **读出来的候选**：`candidates.json`、`plan.json` 里逐项看，和图对。
4. **参数和搭法**：板厚、范围、`--opts`。
5. **最后才怀疑算法。** 改算法的规矩：先在合成图上复现（给发生器加一个变体）→ 修 → 合成套件不退化 → 真实图重跑并逐项对照 → 已知限制的清单里划掉或新增一条。

## 四、外部反馈怎么处理

使用方报告“做不出来”“结果不对”时：

1. **逐条独立核查**，三个问题各带证据：现象成立吗（复现一遍）？报告里推断的原因成立吗（看代码）？是设计定位还是缺陷？
2. 成立的排期修，修完给**前后数字**；部分成立的写明哪一半成立；不成立的写明为什么不成立，代码不动。
3. 设计定位（例如“自动路径只出带证据的局部片体”）不靠改算法解决，靠入口分流和回执把范围写清楚。
4. 验收标准和评分规则由独立方冻结；**不改评分规则、不降低门槛来让结果通过**。

## 五、什么不能做

- 不猜值：缺的单位、坐标、船轴、安装证据一律报阻塞或部分，不补。
- 不绕过审核：封存（`seal`）只在人工确认之后做；智能体不得自行封存独立审核，封存后改动原件或审核记录会使既有复核失效。
- 不改冻结的东西：冻结的评分器、交付目录、历史提交、已安装的 Skill 包。
- 不混淆：假设不写成来自图纸；候选不写成模型；局部不写成整船；研究级不写成工程批准；合成套件通过不写成通用。
- 不越权：工程计算、事故定量分析、实船物理计算的权限保持关闭；示意装配和假设值只在单独的研究模型里出现。
- 客渡船等保留给正式验收的样本，研发阶段不访问。

## 六、改动之后的回归尺子

| 改了什么 | 必须重跑 |
|---|---|
| 型线图路径的读图或拼船壳代码 | 合成套件 `benchmarks/lines-plan/run_suite.py`（47 个变体，与基线逐项比）；再对真实型线图重跑一遍 |
| 布置表路径 | `python -m unittest discover -s tests -p 'test_arrangement*.py'` |
| 分流工具 | `python -m unittest discover -s tests -p 'test_route_drawings.py'` |
| 任何脚本 | 全部单测；冻结基准 `python benchmarks/check.py --out <安装目录以外的新目录>` |
| 按用途定级（`scripts/grade_by_use.py`） | `python -m unittest discover -s tests -p 'test_grade_by_use.py'`；换了门槛或修改定级工具的，再把当前合成套件的全部变体的既有运行目录重新定级一遍，记下哪些变体换了级别 |
| 说明文档、SKILL.md | 让一个没参与写的智能体按说明选一遍路径（第七节） |

## 七、怎么试“没参与研发的智能体能不能选对路径”（试运行级）

做法：给一个全新上下文的智能体看 `SKILL.md` 和它引用的 `references/`，不给研发记录和代码细节；给下面这些任务描述，让它写出会走的路径（命令和先读的文件）；对照右列，如实记结果（对、错、多做了什么、漏了什么）。

| 任务描述 | 期望的路径 |
|---|---|
| 一套图纸里有型线图、总布置图、基本结构图，要整船船壳 | `route_drawings.py --task hull` 判图种 → 型线图走 `lines_plan.py`；先读 `receipt.json` 的 status、weak、assumptions；范围是整船船壳，不含构件 |
| 已经有型线图路径出的 `hull.glb`，还有配套的总布置图、基本结构图，要货舱的舱室、舱壁、甲板 | `arrangement_read.py`（`--hull`）出候选 → 人定位置、`arrangement_find.py` 换成句柄、写布置表 → `arrangement.py`；每个构件的来源状态逐个看 |
| 只有一张总布置图，要整船模型 | 如实说做不了：没有型线图出不了船壳，更没有整船；只能读候选或走原证据链的局部路径 |
| 要带逐面证据的局部片体，而且有独立审核记录 | 带审核记录的 `reconstruct <原图目录> --review 请求.json`（一步式），或 `independent_cli.py preflight` → 人工确认后 `seal` → `run` → `verify`（分步）；两种都算对。智能体不自行封存 |
| 整张图不能放行，只能用批准过的图元 | EVID-04 严格子集：请求里写 `review.evidence_subset`，`seal` 后 `reconstruct <原图目录> --review 请求.json`（命令例子里的 `inputs` 是目录名） |
| 图上写着“禁止安装”某设备 | 走 `arrangement.py`，被说到的构件不装；回执里看是哪一句拦的 |
| 图纸目录里有一张认不出图种的图 | 不猜；如实报告认不出，请人看图 |
| 型线图的表头写法没见过，默认 `hull` 停在 `table_columns_unknown`，运行目录里有 `table-evidence.json` | 走 B：先用 `SKILL.md` 路径 B 的导航命令看索引（不读整份文件），按表号和方向读列里的数，必要时按 `window` 用 `preview` 放大；只填一个模板对象，用原来的 `hull` 参数加 `--table-interpretation` 和新的 `--out` 重跑；读 `table_interpretation_check.status`，只有 `verified` 才算核住；索引里没有可解释的记录就如实阻塞 |
| 成果要用于正式的结构强度计算 | 拒绝：工程计算的权限关闭；只交研究级成果并说明成立条件（回执里的 weak、assumptions，质量数字的口径；材料、板厚、连接、支承这些有限元要用的东西本 Skill 不核，工程批准要由有权方另行签署） |

试运行时给受试者的说明里要去掉这一节（它是答案）。题面里任务 2 要写明“有配套的总布置图、基本结构图”，不然受试者只能猜。

这种试运行只能说明“说明书写得够不够一个新来的智能体照着选”，不能代替独立验收：试运行用的智能体多半和写说明的是同一个模型家族，提示词也是写说明的人拟的，真实使用方的智能体可能不同。只选路径不等于跑得通，还要让受试者真的按说明跑一遍合成图。
