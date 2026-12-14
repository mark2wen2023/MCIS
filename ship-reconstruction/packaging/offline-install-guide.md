# 离线安装与自检：研究候选版

这是研发侧的研究候选版，不是正式发布，没有经过独立验收。它增加了型线图整船、读布置图与装配、判图种分流、按用途定级几条路径和一个自检；原证据链（S2–S6）和 EVID-04 严格子集的算法没有改动。成果都是研究级模型：不能用于正式的结构计算、事故定量或实船物理计算。

需要 macOS arm64 或 Linux x86_64 的 CPython 3.13。**不需要联网**，也不改动这台机器上已有的任何安装。

## 先核这个包是不是原包

包里的 `SHA256SUMS` 没有签名：包损坏、里面的文件被改过，它能发现；可是连清单一起换掉，它就发现不了。所以交付时会另外给一个**包指纹**（`SHA256SUMS` 文件自己的 SHA-256，从别的渠道拿，不放在包里）。拿到包先核：

```sh
python3.13 verify_package.py <解压出来的包目录> --expect-fingerprint <交付记录里的包指纹>
```

它核对包里每个文件和清单、清单有没有盖住包里的每一个文件（多出来的文件——连缓存文件也算——都算包不对）、`dist/` 里的轮包和 `PACKAGE.json` 记的名字与指纹、包指纹和外面给的。对不上就退出码 2，话说清是哪一样。没给 `--expect-fingerprint` 时只说明“包和自己带的清单一致”。

核的是刚解压、没有改动过的那一份：解压到一个新目录；安装的环境目录和日志放在包目录外面，不要往包目录里放东西。多出来了文件就重新解压一份再核——在包目录里装过以后，那个目录里多了环境文件，已经不是原包。

## 安装并自检（一条命令）

解压以后，在这个目录里运行：

```sh
python3.13 install.py --venv /绝对路径/一个还不存在的目录 --expect-fingerprint <包指纹>
```

它依次做（每一步不过就停，退出码是那一处的；命令、标准输出、标准错误都记在日志 `<环境目录>.install.log` 里）：

1. 核对参数——环境目录、自检的输出目录都不能已经存在；要登记的话项目必须已经存在。这时候什么都还没建；
2. 核对安装包（上面说的那几样）；安装程序自己不在包目录里留文件，日志也是这一步过了以后才建；
3. 查平台和 Python 版本；
4. 建一个全新的环境，从这个包里的 `wheelhouse/` 离线安装 Skill 和 15 个运行依赖，逐个核对指纹，再跑 `pip check` 和预检；
5. 自检：用包里自带的合成样例和现场生成的合成图，经启动命令把原证据链和新增的各条路径各走一遍（含只给船壳定级、1:25 缩着画又不写单位的图），每一步都和已知的答案比。

全过时退出码 0，最后打出一段 JSON，写着环境、启动命令、手册、自检结果和日志的位置。自检的明细在 `<环境目录>-selftest/selftest.md`（给人和智能体看的表）和 `selftest.json`。

- 装不上时：话对得上原因（参数不对、包不对、pip 报了什么、自检是哪一种没过），pip 的完整输出在日志里；已经建出来的目录和日志都保留，重试请换一个新的环境路径。
- 要同时在项目里给智能体登记入口：加 `--agent-project /项目目录 --agents codex,claude,zcode`（缺省就是这三个；认识的是 `codex`、`claude`、`zcode`、`hermes`、`qoder-ide`、`qoder-cli`，`qoder` 是 `qoder-cli` 的别名）。别的目录再加 `--agent-skills-dir <相对项目的目录>`（可以给多个），例如 `--agent-skills-dir .zcode/skills`。**自检通过以后才登记**。缺省都写在项目里；要写进用户目录再加 `--user-scope`。
- 登记写在文件系统上，不等于宿主加载了它。安装程序逐个宿主说的只是“按文件系统上的登记，同名的技能谁排在前面”（依据见下面“宿主读哪里、依据什么”），每一行都写明宿主实际加载了没有这里核不了。登记只写新文件：同一个位置上已经有内容不同的文件（别的安装登记过），不覆盖、报出来。
- 没有登记完、或者排在前面的不是这一次的登记（包括文档没写明先后的宿主两处各有一份、说不清的），退出码 3（环境已经装好）。要在宿主里核“实际加载的是哪一份”：确认它加载的入口路径以后，用 `register_agent.py --check --loaded 宿主=路径` 比内容和指纹，再用 `/环境目录/bin/ship-reconstruction identity` 对工具和安装候选的身份。
- 不经过安装程序、事后登记或只查：`python3.13 ship-reconstruction/packaging/register_agent.py --project /项目目录 --launcher /环境目录/bin/ship-reconstruction --client codex`（或 `claude`、`zcode`、`hermes`、`qoder-ide`、`qoder-cli`，或 `--skills-dir .zcode/skills`；`--scope user` 写进用户目录；`--check` 只查不写；`--host-version 宿主=版本[:配置文件]` 记下宿主版本；`--json` 结果写成 JSON）。
- 装了不想立刻自检：`--no-selftest`（这时不能同时登记）。自检的输出目录想另指：`--selftest-out /绝对路径/一个还不存在的目录`。日志想另指：`--log /日志文件`（不能指到包里已有的文件上，比如安装程序自己，也不能是环境旁边那份身份记录的路径：指到了就停，退出码 2，原件不动、什么都没有建）。
- 宿主不在认识的几个里（例如 OpenCode）：只能指定目录登记（安装时 `--agent-skills-dir`，事后 `register_agent.py … --skills-dir`）。`--check` 的清点里没有这个目录，`--loaded 宿主=路径`、`--host-version 宿主=版本` 也只收认识的宿主名——给它写这个宿主的名字会被拒。登记会照做，并打出入口的实际路径；这个宿主实际加载的是哪一份，照下面“不在名单里的宿主怎么核入口”做。

## 宿主读哪里、依据什么

各宿主找技能的目录和同名的技能谁排在前面，2026-12-11 按各家文档核对（文档会变，以当时各家文档为准）：

| 宿主（`--agents`、`--client` 的写法） | 读哪几个目录（前面的排在前面） | 依据 |
|---|---|---|
| `codex` | 项目的 `.agents/skills`（从当前目录往上每一层，到仓库根）；用户的 `~/.agents/skills`。同名的两个不合并、都可能列出来，哪一个被调用文档没有写明 | [Codex 文档 · Skills](https://developers.openai.com/codex/skills) |
| `claude` | 企业管理策略 > 用户的 `~/.claude/skills` > 项目的 `.claude/skills` | [Claude Code 文档 · Skills](https://code.claude.com/docs/en/skills) |
| `zcode` | 用户的 `~/.zcode/skills`、`~/.agents/skills` > 项目的 `.zcode/skills`、`.agents/skills`（同一级里 `.zcode` 在前；从当前目录往上每一层，深的优先）；显式配置的技能根排在最前，插件自带的技能排在最后 | [ZCode 文档 · Skill](https://zcode.z.ai/en/docs/skill) 只说同名的只加载一个、没说是哪一个；先后取自 ZCode 自带的配置指南（`zcode-guide` 的 `zcode-configuration-guide`、`diagnosing-skills`） |
| `hermes` | 项目的 `.hermes/skills`、`.agents/skills` > 用户的 `~/.hermes/skills` > `external_dirs`。项目级的只在项目被信任过（`hermes skills trust`）以后才读；项目根是有 `.git` 的最近一层目录 | [Hermes Agent 文档 · Skills](https://hermesagent.com/docs/user-guide/features/skills) |
| `qoder-ide` | 项目的 `.qoder/skills` > 用户的 `~/.qoder/skills`；改了要重启 IDE | [Qoder IDE 文档 · Skills](https://docs.qoder.com/extensions/skills) |
| `qoder-cli`（`qoder` 是别名） | 用户的 `~/.qoder/skills` > 项目的 `.qoder/skills`（“built-in < plugins < project-level < user-level”）；运行中要 `/skills reload` | [Qoder CLI 文档 · Skills](https://docs.qoder.com/cli/Skills)、[加载不上时怎么查](https://docs.qoder.com/cli/troubleshoot-loading) |

登记脚本和安装程序查的只是文件系统上这几个位置（项目目录这一层和用户目录；往上各层、策略目录、显式配置的技能根、插件、别的配置文件都不查）。宿主运行时实际加载了哪一份，取决于信任、策略、配置文件、启用状态，这里核不了——回执里 `runtime_verified` 一律是 `false`，不要把“登记上了”记成“宿主加载了”。文档没写明先后的宿主（codex）两处各有一份、只有一部分是这次安装的，只说“说不清”（`ours` 是 `null`）。

## 不在名单里的宿主怎么核入口

登记脚本只认识上面表里的宿主。别的宿主（例如 OpenCode）用 `--skills-dir` 把入口登记到它读的目录里（目录按该宿主当时的文档，这里不替它写）。这时 `--check` 的清点里没有这个目录，`--loaded`、`--host-version` 也只收表里的宿主名——**登记做完、退出码 0，只说明文件写进去了，不说明这个宿主加载了它。**按下面几步人工核，每一步的输出都留着：

1. **EXPECTED**：登记命令打出来的入口路径，原样保存（`<登记目录>/ship-reconstruction/SKILL.md`）。
2. **LOADED**：在宿主的一次真实会话里让它原生调用这个 Skill，取回执里报告的 Base directory，拼上 `SKILL.md`。不从登记路径推。
3. 两个文件是不是同一份：

   ```sh
   cmp -s "$EXPECTED" "$LOADED"; echo "cmp exit=$?"
   shasum -a 256 "$EXPECTED" "$LOADED"
   ```

   `cmp -s` **只有退出 0 才算入口相同**（相同 0、内容不同 1、出错——例如文件不在——2）。两行指纹抄进验收记录。本机没有 `shasum` 时（例如 Linux 的 `python:3.13-slim` 镜像只有 `sha256sum`），第二行写成 `sha256sum "$EXPECTED" "$LOADED"`，打出的两行格式相同。
4. 宿主会话实际调用的是哪条启动命令：入口正文里写着它。对那条**绝对路径的**启动命令运行 `identity`，它报的源码提交、包指纹要和最终包对得上；手册（安装里的 `SKILL.md`）、脚本、启动器的指纹一并记下。
5. 同名的旧登记：这个宿主的项目级、用户级技能目录里是不是各有一份同名的技能，各记一条指纹；两处都有时，以第 2 步的 Base directory 说加载的是哪一份。旧的登记不自动删，也不覆盖（登记脚本遇到同一位置上内容不同的文件本来就不写）。

文件逐字节相同，只说明宿主读到的是这一份。**原生加载和端到端交付是两回事**，验收记录里分开写：

- **原生加载**：宿主列出了这个 Skill，原生调用返回的 Base directory、入口正文、指纹和这次安装一致（上面 1—5 步）。
- **端到端交付**：在同一版本的真实宿主里，只给图纸和任务，从默认运行、失败恢复，到交出模型、定级和交付说明走完；交付目录按下面“交付成果怎么整理、怎么核”核过。要另外的会话记录（宿主版本、配置、调用的命令）。

原生加载过了，不等于端到端交付过了。某一台宿主没走完端到端时，先看会话记录停在哪一步，不要据此说登记或工具有问题。

## 卸载与升级

没有卸载程序：卸载就是删掉环境目录（和旁边的 `<环境目录>-selftest`、`<环境目录>.install.log`、`<环境目录>.install-identity.json`），再把项目里登记的目录（`.agents/skills/ship-reconstruction`、`.claude/skills/ship-reconstruction`、`.zcode/skills/ship-reconstruction`、`.hermes/skills/ship-reconstruction`、`.qoder/skills/ship-reconstruction`）删掉。写进用户目录的（`--user-scope`）同样删 `~/.agents/skills/ship-reconstruction`、`~/.claude/skills/ship-reconstruction`、`~/.zcode/skills/ship-reconstruction`、`~/.hermes/skills/ship-reconstruction`、`~/.qoder/skills/ship-reconstruction`。
升级就是拿新的包装进**一个新的**环境路径，重新登记（旧登记内容不同不会被覆盖，要自己删旧的）；不要在旧环境上就地升级。

## 启动命令

`/环境目录/bin/ship-reconstruction <子命令>`，参数和手册里 `python scripts/<脚本>` 的写法相同：

| 子命令 | 脚本 | 做什么 |
|---|---|---|
| `route` | `route_drawings.py` | 判图种、按任务给路径；认不出的图如实报 |
| `hull` | `lines_plan.py` | 型线图 → 整船船壳（研究级）。比例拿不准时阻塞 `scale_conflict`，人核对后用 `--units-per-m` 给；网格没有通过封闭核验时不出模型（`mesh_not_verified`） |
| `fallback` | `fallback.py` | 备用几何建模路径：高精度路径走不完时（例如型值表没有甲板边线两列，`hull` 停在 `no_deck_edge`）用历史链现成的船壳算法搭表域模型，最多定到视觉展示；参数同 `hull` |
| `arrangement-read` | `arrangement_read.py` | 读布置图 → 候选布置表 |
| `arrangement-find` | `arrangement_find.py` | 按位置、按字样找图元，给出句柄 |
| `arrangement` | `arrangement.py` | 布置表 → 装配（船壳＋构件），逐个核来源 |
| `grade` | `grade_by_use.py` | 按用途定级：视觉展示、科学几何、结构功能（只给船壳时结构功能如实记成“没评”） |
| `note` | `delivery_note.py` | 交付说明：把回执和定级结果读回来，写成给评审人先看的一页（没有交出模型时照实写） |
| `preview` | `preview.py` | 图纸预览：把图（或图上的一块）画成图片，给读图的人和智能体看 |
| `identity` | `identity.py` | 报出这次安装的身份：版本、源码提交、包指纹、轮包指纹（安装程序记在 `<环境目录>.install-identity.json` 里的）、手册和脚本的指纹；没有记录的如实写没有 |
| `reconstruct` | `research_workflow.py` | 只给原图的自动路径：带证据的局部片体，**不是整船** |
| `plan`、`workflow` | `plan_drawings.py`、`agent_workflow.py` | 原证据链：规划图纸；带审核记录的重建 |
| `preflight`、`seal`、`run`、`verify` | `independent_cli.py` | 原证据链的独立入口：预检；封存（只在人工确认以后）；运行；校验输出 |
| `selftest` | `selftest.py` | 自检：`ship-reconstruction selftest --out <新目录>` |

退出码：0 完成；10 部分（有成果，但有写明的弱项或假设——`hull` 的 10 一定有模型）；4 缺证、阻塞或待确认（没有模型：原因在回执的 `blocked` 里；图读不了——不是 DXF、截断了、DWG 转不出——也是）；1 失败（程序自己出错；另有原证据链的 `verify` 发现输出目录被改过、缺文件，这是它原有的约定，打出的 JSON 里 `error` 写明差在哪）；2 命令行参数写错（输入的路径不存在、转换器不存在、船壳的 `--opts` 不是 JSON 对象、`--units-per-m` 不是正数）。

## 交付成果怎么整理、怎么核

一次交付放在一个交付根目录里。各次运行的目录原样放进去，不铺平、不改名、不覆盖：

| 交付根下 | 是什么 | 分项清单里的路径相对于 |
|---|---|---|
| `hull/`（定级时 `--hull` 给的运行目录；重试过的见下面）、`assembly/`（有装配时）、`read_1/`、`read_2/`…（和 `--read` 的顺序一致） | 各条路径的运行目录 | 交付根 |
| `grade/` | 定级目录：`grading.json`、`assumptions.json`、`grading.md`、`SHA256SUMS` | 定级目录 |
| `note/` | 交付说明目录：`交付说明.md`、`说明依据.json`、`SHA256SUMS` | 说明目录 |
| `SHA256SUMS` | 总清单：交付根下的每一个文件（上面两份分项清单也在内；总清单自己除外） | 交付根 |

- 定级清单 `grade/SHA256SUMS` 里的 `hull/…`、`assembly/…`、`read_N/…` 是**逻辑角色**，指的是定级时 `--hull`、`--assembly`、`--read` 实际给的目录，不是目录的名字。所以只在 `grade/` 里核对不了输入文件，要从交付根按下面的办法对路径。
- 两份分项清单是工具写的，原样留在交付里，不要只留在临时运行目录。总清单在目录摆好以后、准备交付时，在交付副本里生成，路径相对交付根、不写绝对路径。生成以前先确认两件事：本机有摘要命令（`command -v shasum || command -v sha256sum`，哪个有就用哪个，见下面“没有 `shasum` 的机器”）；现在的目录就是交付根（里面是各次运行的目录）。

```sh
cd <交付根>
set -o pipefail
manifest=$(find . -type f ! -path ./SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256) && [ -n "$manifest" ] && printf '%s\n' "$manifest" > SHA256SUMS
```

   这条命令先把结果放进变量 `manifest`，算成了、而且不是空的，才写文件。摘要命令中途出错、或者本机根本没有 `shasum`，它退出非 0，原来的总清单原样留着，不会留下一个空的或者半截的清单。所以**生成这一步看退出码，不能凭“文件在”就当成功**。别人交来的交付里已有的总清单不要重算覆盖（重算会把漏列、改动的痕迹盖掉）；要核它，用下面的核对命令。原件和原来的两份分项清单都保留。
- **没有 `shasum` 的机器**（例如 Linux 的 `python:3.13-slim` 镜像只有 `sha256sum`，照抄会退出 127）：把这一节命令里所有的 `shasum -a 256` 换成 `sha256sum`，其余不变；其中**从管道读清单**的那一处校验（核对命令里接着 awk 的那一行）写成 `sha256sum -c -`——末尾多一个 `-`，表示清单从标准输入读（Linux 的 `sha256sum` 两种写法都行；有的实现不带 `-` 时只打出用法、退出 1）。带 `-c` 读清单文件的照旧是 `-c 文件`。两种命令打出的清单行格式相同（64 位摘要、两个空格、路径），生成的清单一样，互相核对得了。
- 第一次运行失败（例如阻塞）的目录原样留着：那是证据，不覆盖、不删。交付说明里说清首次为什么停、后来是怎么恢复的。

**核以前先分清是哪一种结果**——两种结果的核法不一样，走错了会把能交付的说成不能，或者把没有模型的说成有：

- **有模型，或者重试成功过**（哪怕第一次的回执是 `blocked`）：有可定级的模型。按**实际成功的那个运行目录**核对下面全部三步和完整覆盖检查。不能因为 `grade/` 缺了、或者第一次的回执是 `blocked`，就改走下面“最终阻塞、没有模型”那一条——没有 `grade/` 说明还没定级：先定级（`grade`）、再出说明（`note`），然后照常核。
- **只有最终回执是 `blocked`、没有模型、也从来没有成功过**：没有可定级的模型，**不用造一个空的 `grade/`**（这时定级必然退出 4，只留下一份 `blocked` 的定级结果）。各次回执和原始证据都保留：第一次失败的目录、每次重试的目录原样留着。按 `SKILL.md`“交付以前：按用途定级”里“没有交出模型（阻塞）时也写交付说明”出 `note`：`--hull` 给**本次要报告的那次失败运行**的目录——重试过就取最后一次失败的那次，按实际调用记录定位，不按时间戳或目录名猜；`--route` 给同一张图的分流目录。这种交付照下面“最终阻塞、没有模型的交付怎么核”核；**核过只说明阻塞的证据完整，不算交付了模型。**

拿到交付的人从交付根核对（bash）。**三步用 `&&` 连着，任何一步不过，整个脚本就不过**——不要拆开只看最后一步的退出码。

**目录名就是角色名时**（船壳在 `hull/`，定级时给的也是它）：

```sh
set -o pipefail
awk '{if ($2=="grading.json" || $2=="assumptions.json" || $2=="grading.md") sub(/  /,"  grade/"); print}' grade/SHA256SUMS | shasum -a 256 -c \
  && (cd note && shasum -a 256 -c SHA256SUMS) \
  && shasum -a 256 -c SHA256SUMS
```

**重试过、成功的目录不叫 `hull/` 时**（例如第一次 `hull/` 阻塞，带候选解释换目录重跑成功在 `hull2/`，定级时 `--hull` 给的是 `hull2`）：`HULL` 取**实际用于定级的那个相对目录**——从定级命令的 `--hull` 或当时的记录里查，不按目录名猜；成果铺平在交付根下时写 `HULL=.`：

```sh
set -o pipefail
HULL=hull2 awk '{p=substr($0,67); if (p ~ /^hull\//) p=ENVIRON["HULL"] substr(p,5); else if (p=="grading.json" || p=="assumptions.json" || p=="grading.md") p="grade/" p; else {bad=1; next} print substr($0,1,66) p} END {if (bad || NR==0) exit 2}' grade/SHA256SUMS | shasum -a 256 -c \
  && (cd note && shasum -a 256 -c SHA256SUMS) \
  && shasum -a 256 -c SHA256SUMS
```

这一条只适用于**只有船壳**的交付：定级清单里有 `assembly/`、`read_N/` 的行时 awk 那一步就退出 2，整条不过。有装配或多份读图时，按实际的 `--assembly`、`--read` 顺序把各个角色对到各自的目录再核，不套用这一条。也可以在另外整理的一份交付副本里把成功的运行放进 `hull/`、失败的另放一个目录单列，这样上一条命令就能用；原件不动。原件还在时，整理前后可以用 `cmp -s "<原件目录>/SHA256SUMS" "<交付根>/grade/SHA256SUMS"` 核分项清单是原样拷来的（相同退出 0，不同退出 1，缺文件退出 2；`note/SHA256SUMS` 同理）；原件不在就不做这一比，分项清单也不要自己重写。有装配或多份读图、目录名又不是角色名的，同样可以在另外整理的一份交付副本里按实际角色摆成 `hull/`、`assembly/`、`read_1/`、`read_2/`…（读图目录和 `--read` 的顺序一致），这样第一条常规命令就能用，不需要新的映射工具；原件和原来的两份分项清单保留。

上面三步都退出 0 才算这一半核过。指错了目录（例如指到首次失败的那个）、任何一个字节被改过、缺文件，都会退出非 0。可是第三步只核清单上列了的文件，总清单自己漏没漏、多没多，还要另查：把交付根下每个文件重算一遍、和清单逐行比。**只比行数不够**——重复一条真实的摘要、顶掉漏列的那一行，行数不变：

```sh
set -o pipefail
actual=$(find . -type f ! -path ./SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | LC_ALL=C sort) && recorded=$(LC_ALL=C sort SHA256SUMS) && [ "$actual" = "$recorded" ] && echo "总清单覆盖齐全"
```

多出来没列进清单的文件、漏列的文件、内容改过的文件，这一查都退出非 0；清单里的行换了顺序照样过。它只重算来比，不写任何文件、不动原清单。上面三步和这一查都退出 0，才算核过。

**最终阻塞、没有模型的交付怎么核。** 说明的依据里引着它读过的每一份回执（`note/说明依据.json` 的 `files[]`）。先核它引的船壳回执就是要报告的那一次：在交付根运行，`LAST_FAIL` 换成按实际调用记录确认的那个相对目录（`python` 写的是你执行其它命令用的那个解释器）：

```sh
LAST_FAIL=<最后一次失败运行的相对目录>
python -c 'import hashlib,json,sys; from pathlib import Path; p=Path(sys.argv[1]); b=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")); a=[x.get("sha256") for x in b["files"] if x.get("role")=="船壳" and x.get("file")=="receipt.json"]; sys.exit(0 if a==[hashlib.sha256(p.read_bytes()).hexdigest()] else 1)' "$LAST_FAIL/receipt.json" 'note/说明依据.json'
```

退出 0 才是说明引的就是这一次的回执；指到另一次失败的运行、说明的依据里没有这一项、这一项引了两遍、回执改过一个字节，都退出 1。它只比这一份回执，**不代替**分项清单、总清单和覆盖核验，也证明不了几次运行的先后——先后以实际调用记录为准。分流回执同理：把命令里的 `船壳` 换成 `分流`、两处 `receipt.json` 换成 `routing.json`，`LAST_FAIL` 换成分流的目录。再执行上面三步的后两步（说明目录的分项清单、总清单）：

```sh
(cd note && shasum -a 256 -c SHA256SUMS) && shasum -a 256 -c SHA256SUMS
```

然后跑上面的覆盖检查。这几样都退出 0，才算这一份阻塞证据完整。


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
