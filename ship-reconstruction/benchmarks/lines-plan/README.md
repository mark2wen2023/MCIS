# 合成型线图：发生器、独立评分器、变体套件

检验型线图整船路径（`scripts/lines_plan.py`）在没见过的船型、画法、单位、比例、旋转、镜像下对不对。全部是合成数据：三种船型的参数都是随意取的圆整数，不含任何真实船舶的尺度、图纸或模型。

| 文件 | 做什么 |
|---|---|
| `synth_lines_plan.py` | 发生器：参数化船型 → 型值表＋三个视图的 DXF，外加解析真值（船型参数、排水体积、型值表每格的值、画了哪些站的剖面） |
| `score.py` | 独立评分：只读网格（`hull.glb`，按文件里的坐标契约换回船体坐标）和真值，不看流程自己写的质量报告 |
| `selfcheck_score.py` | 评分器自检：拿真值自己织一张网格去评，应当几乎零误差；再把网格故意弄歪，看量不量得出来 |
| `run_suite.py` | 一组“船型 × 画法”的变体，各跑一遍 生成 → 流程 → 评分，汇总成 `REPORT.md` |
| `baseline/` | 上一次正式记录的套件结果（`REPORT.md` 与 `suite.json`） |
| `../../tests/test_lines_plan_synth.py` | 发生器和评分器的自检测试 |

## 用法

```sh
SKILL=.                                   # ship-reconstruction 目录
OUT=/path/to/synthetic-runs               # 放在安装目录以外

# 一张图：生成 → 流程 → 评分
python -I $SKILL/benchmarks/lines-plan/synth_lines_plan.py --case boxy --out $OUT/one
python -I $SKILL/scripts/lines_plan.py $OUT/one/boxy.dxf --out $OUT/one/run
python -I $SKILL/benchmarks/lines-plan/score.py $OUT/one/run $OUT/one/boxy.truth.json --dxf $OUT/one/boxy.dxf

# 全套（47 个变体，单独跑约 1.5 小时；--out 必须是不存在的新目录）；只跑几个用 --only a,b；改了评分器可以只重新评分
python -I $SKILL/benchmarks/lines-plan/run_suite.py --out $OUT/suite
python -I $SKILL/benchmarks/lines-plan/run_suite.py --out $OUT/suite --skip-run

# 评分器自检
python -I $SKILL/benchmarks/lines-plan/selfcheck_score.py --out $OUT/selfcheck

# 测试
python -I -m unittest discover -s $SKILL/tests -p "test_lines_plan*.py"
```

`--case` 有三种船型：`boxy`（方尾、尖首、长平行中体的内河驳船形）、`knuckle`（船底在船尾抬高、首部有折角、首柱头处甲板还有宽度）、`round`（大舭部半径、首尾都收窄抬升）。`--style '<JSON>'` 覆盖画法，可改的项见 `synth_lines_plan.py` 里的 `DEFAULT_STYLE`。

## 怎么读结果

- `REPORT.md` 每行一个变体。前几列是评分器对真值量的（各圈剖面、半宽、曲面、主尺度、排水体积），后几列是流程自己的自检数字，两者分开看。
- “回执状态”是流程的结论：`complete` / `partial` / `blocked` / `failed`。`failed` 和 `blocked` 的变体没有网格可评。
- “图自身的误差”是真值到图上最近的线的距离：读图读得再好也只能做到这一步。纵剖线在刚离开船底的地方有几十毫米，是样条贴不上竖直切线的缘故，真实图纸也有。
- 评分器的底噪见 `selfcheck_score.py` 的结果：真值自己织的网格上，各圈剖面误差 0.3 毫米量级。
- 变体里有两类专门考“图上写得少”的画法：`blank="above"`（型值表留空＝与上一行相同）、`slash=False`（没有的格留空，不画斜线，是一种含糊的画法）；`deck_center=True` 在纵剖面图里画甲板中线，考梁拱的分布能不能从图上取。
- 考表的画法的四个变体：`boxy_rot37`（整张图斜着画 37 度，扫描件常见）、`boxy_transposed`（型值表转置着画：站号沿一行、项目沿一列）、`boxy_en`（表头和说明文字用英文）、`boxy_borderless`（型值表不画行线、列线）。
- 考型值表语义的三个变体（T26，Issue #109）：`boxy_table_x`（型值表多一列“纵向位置(m)”：站号和纵向坐标并存，纵向坐标不当站号，逐站核它和站号成不成等距）、`boxy_wl_compound`（水线表头把编号和带单位的高度写在一起：“WL1 0.500m”）、`boxy_tr_x_compound`（表转置着画，再叠上前两样）。三个的读出的线、剖面、质量数字和 `hull.glb` 都要与 `boxy` 相同。
- 考文字写法的五个变体（T15）：`boxy_text_small`、`boxy_text_big`（字高只有平常的一半多、大七成：字和站距、线长的比例都变了）、`boxy_text_narrow`（窄体加 20 度倾斜的字样）、`boxy_mtext`（说明文字和表格里都用多行文字写）、`boxy_cell_left`（表格里的文字左下对齐，平常是居中）。读出来的线、剖面、质量数字都要与平常写法的同一张图相同；`boxy_mtext` 查出过一处读不了的（尺度单位只数单行文字的字高），已修。
- 考“图上给的依据少”的三个变体：`boxy_no_bilge`（没有舭部半径的标注和圆弧，半径只能从画了的剖面量）、`boxy_body_few`（只画 5 个站的剖面：0、4、10、16、20）、`boxy_noise` / `round_noise`（曲线上带随机画图误差）。

## 规矩

- 改了读图或拼船壳的代码，必须重跑套件并与 `baseline/` 逐项比；变好的、变坏的都记下来，再用新的结果替换 `baseline/`。
- 真值是解析的，不经过被检验的流程；评分器不读流程的质量报告。不要为了“通过”去改真值或评分口径。
- 套件结果只能说明“在这些合成画法下对不对”，不能代替真实图纸上的核验，更不是人工验收。
- `grid`（格子线都画出来并标注：站号、水线、纵剖线、中线、基线，甲板边线上贴一条标注）、`deck_same`（甲板边线的半宽、高度两列同名）、`stop_at_knuckle`（有折角的站剖面画到折角线为止）：真实型线图常见的画法。`boxy_labelled`、`knuckle_labelled` 两个变体用它们；原证据链（S2）的读图测试也用这种画法（`tests/test_s21_lines_drawings.py`）。
