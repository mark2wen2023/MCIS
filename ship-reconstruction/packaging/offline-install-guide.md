# 离线安装与自检：研究候选版

这是研发侧的研究候选版，不是正式发布，没有经过独立验收。它增加了型线图整船、读布置图与装配、判图种分流、按用途定级几条路径和一个自检；原证据链（S2–S6）和 EVID-04 严格子集的算法没有改动。成果都是研究级模型：不能用于正式的结构计算、事故定量或实船物理计算。

需要 macOS arm64 或 Linux x86_64 的 CPython 3.13。**不需要联网**，也不改动这台机器上已有的任何安装。

## 先核这个包是不是原包

包里的 `SHA256SUMS` 没有签名：包损坏、里面的文件被改过，它能发现；可是连清单一起换掉，它就发现不了。所以交付时会另外给一个**包指纹**（`SHA256SUMS` 文件自己的 SHA-256，从别的渠道拿，不放在包里）。拿到包先核：

```sh
python3.13 verify_package.py <解压出来的包目录> --expect-fingerprint <交付记录里的包指纹>
```

它核对包里每个文件和清单、`dist/` 里的轮包和 `PACKAGE.json` 记的名字与指纹、包指纹和外面给的。对不上就退出码 2，话说清是哪一样。没给 `--expect-fingerprint` 时只说明“包和自己带的清单一致”。

## 安装并自检（一条命令）

解压以后，在这个目录里运行：

```sh
python3.13 install.py --venv /绝对路径/一个还不存在的目录 --expect-fingerprint <包指纹>
```

它依次做（每一步不过就停，退出码是那一处的；命令、标准输出、标准错误都记在日志 `<环境目录>.install.log` 里）：

1. 核对参数——环境目录、自检的输出目录都不能已经存在；要登记的话项目必须已经存在。这时候什么都还没建；
2. 核对安装包（上面那三样）；
3. 查平台和 Python 版本；
4. 建一个全新的环境，从这个包里的 `wheelhouse/` 离线安装 Skill 和 15 个运行依赖，逐个核对指纹，再跑 `pip check` 和预检；
5. 自检：用包里自带的合成样例和现场生成的合成图，经启动命令把原证据链和新增的各条路径各走一遍（含只给船壳定级、1:25 缩着画又不写单位的图），每一步都和已知的答案比。

全过时退出码 0，最后打出一段 JSON，写着环境、启动命令、手册、自检结果和日志的位置。自检的明细在 `<环境目录>-selftest/selftest.md`（给人和智能体看的表）和 `selftest.json`。

- 装不上时：话对得上原因（参数不对、包不对、pip 报了什么、自检是哪一种没过），pip 的完整输出在日志里；已经建出来的目录和日志都保留，重试请换一个新的环境路径。
- 要同时在项目里给智能体登记入口：加 `--agent-project /项目目录 --agents codex,claude,zcode`（缺省就是这三个）。别的宿主再加 `--agent-skills-dir <相对项目的目录>`（可以给多个），例如 `--agent-skills-dir .zcode/skills`。**自检通过以后才登记**。
- hermes、qoder 只认用户目录里的技能目录（`~/.hermes/skills`、`~/.qoder/skills`）：要登记给它们得再加 `--user-scope`（这会写进用户目录）。
- 登记只写新文件：同一个位置上已经有内容不同的文件（别的安装登记过），不覆盖、报出来；用户目录里已经装着同名的技能时它优先，项目里这一份在那个宿主里不生效——安装程序会逐个宿主说清楚谁生效，这种情况退出码 3（环境已经装好）。
- 不经过安装程序、事后登记或只查谁生效：`python3.13 ship-reconstruction/packaging/register_agent.py --project /项目目录 --launcher /环境目录/bin/ship-reconstruction --client codex`（或 `claude`、`zcode`、`hermes`、`qoder`，或 `--skills-dir .zcode/skills`；`--scope user` 写进用户目录；`--check` 只查不写）。
- 装了不想立刻自检：`--no-selftest`（这时不能同时登记）。自检的输出目录想另指：`--selftest-out /绝对路径/一个还不存在的目录`。日志想另指：`--log /日志文件`。

## 卸载与升级

没有卸载程序：卸载就是删掉环境目录（和旁边的 `<环境目录>-selftest`、`<环境目录>.install.log`），再把项目里登记的目录（`.agents/skills/ship-reconstruction`、`.claude/skills/ship-reconstruction`、`.zcode/skills/ship-reconstruction`）删掉。写进用户目录的（`--user-scope`）同样删 `~/.hermes/skills/ship-reconstruction`、`~/.qoder/skills/ship-reconstruction`。
升级就是拿新的包装进**一个新的**环境路径，重新登记（旧登记内容不同不会被覆盖，要自己删旧的）；不要在旧环境上就地升级。

## 启动命令

`/环境目录/bin/ship-reconstruction <子命令>`，参数和手册里 `python scripts/<脚本>` 的写法相同：

| 子命令 | 脚本 | 做什么 |
|---|---|---|
| `route` | `route_drawings.py` | 判图种、按任务给路径；认不出的图如实报 |
| `hull` | `lines_plan.py` | 型线图 → 整船船壳（研究级）。比例拿不准时阻塞 `scale_conflict`，人核对后用 `--units-per-m` 给；网格没有通过封闭核验时不出模型（`mesh_not_verified`） |
| `arrangement-read` | `arrangement_read.py` | 读布置图 → 候选布置表 |
| `arrangement-find` | `arrangement_find.py` | 按位置、按字样找图元，给出句柄 |
| `arrangement` | `arrangement.py` | 布置表 → 装配（船壳＋构件），逐个核来源 |
| `grade` | `grade_by_use.py` | 按用途定级：视觉展示、科学几何、结构功能（只给船壳时结构功能如实记成“没评”） |
| `note` | `delivery_note.py` | 交付说明：把回执和定级结果读回来，写成给评审人先看的一页（没有交出模型时照实写） |
| `reconstruct` | `research_workflow.py` | 只给原图的自动路径：带证据的局部片体，**不是整船** |
| `plan`、`workflow` | `plan_drawings.py`、`agent_workflow.py` | 原证据链：规划图纸；带审核记录的重建 |
| `preflight`、`seal`、`run`、`verify` | `independent_cli.py` | 原证据链的独立入口：预检；封存（只在人工确认以后）；运行；校验输出 |
| `selftest` | `selftest.py` | 自检：`ship-reconstruction selftest --out <新目录>` |

退出码：0 完成；10 部分（有成果，但有写明的弱项或假设——`hull` 的 10 一定有模型）；4 缺证、阻塞或待确认（没有模型：原因在回执的 `blocked` 里；图读不了——不是 DXF、截断了、DWG 转不出——也是）；1 失败（程序自己出错；另有原证据链的 `verify` 发现输出目录被改过、缺文件，这是它原有的约定，打出的 JSON 里 `error` 写明差在哪）；2 命令行参数写错（输入的路径不存在、转换器不存在、船壳的 `--opts` 不是 JSON 对象、`--units-per-m` 不是正数）。

## 手册

- `SKILL.md`：给人和智能体的手册。开头是“先选路径：按船舶、图纸与任务”，后面是各条入口的做法。
- `references/`：手册引用的说明（工具说明、算法选择指南、船舶专业知识、历史失败经验、反馈修正策略、各条路径的做法和已知限制、按用途分级交付、人工审核指引）。
- `schemas/`、`templates/README.md`：原证据链请求包的格式。
- `benchmarks/fixed-domain/`：手册里“同域曲面与跨图取证”一节链接到的说明。

先读 `SKILL.md`。最常见的错是拿到一套有完整型值表的图纸，直接跑了默认的 `reconstruct`，拿到一块局部片体——要整船船壳应该走 `hull`。

## 包里有什么

| 路径 | 内容 |
|---|---|
| `SHA256SUMS`、`PACKAGE.json` | 包里每个文件的摘要；轮包的名字、指纹、对应的源码提交 |
| `install.py`、`verify_package.py` | 安装程序；核包是不是原包（可以单独跑） |
| `dist/` | Skill 的 wheel |
| `wheelhouse/<平台>/` | 该平台的 15 个运行依赖轮包，和锁逐个对得上 |
| `SKILL.md`、`references/`、`schemas/`、`templates/`、`benchmarks/fixed-domain/` | 手册和说明（和轮包里的相同，不用进环境就能读） |
| `ship-reconstruction/packaging/`、`ship-reconstruction/references/*.lock` | 安装程序要用的脚本和各平台的依赖锁（带哈希） |

包里没有任何真实船舶的图纸、模型或调查资料。

## Linux x86_64

安装程序和依赖锁都支持 Linux x86_64（`wheelhouse/linux-amd64-cp313/`）。要做成离线容器，用 `ship-reconstruction/packaging/stage_offline.py` 和同目录的 `Dockerfile`（基础镜像要预先导入）。研发侧在 macOS arm64 上实做过安装和自检；Linux x86_64 上有没有实做、做到哪一步，以研发记录为准，不要默认它是验证过的。

## DWG 图纸

路径都读 DXF。原件是 DWG 时，用本机另外安装的 LibreDWG（`dwg2dxf`）或已获授权的 ODA File Converter 转换。`route`、`hull`、`reconstruct`、`workflow` 可以带 `--oda <转换器>`（`hull` 不给时用本机的 `dwg2dxf`）；布置图的三个工具（`arrangement-read`、`arrangement-find`、`arrangement`）只收 DXF，DWG 先转成 DXF 再给它们。转换器和它的授权不在这个包里。
