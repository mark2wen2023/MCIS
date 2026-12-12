# W11 生产构建正常换案（Dot #106 7643789137）— RECORD

结论：**没有已有等价回执，已实跑。** 固定候选 `ab9cf9ff46feea88fee5e441035320c5900355d2`，生产构建（vite build + vite preview）。
在生产页面进入合成 A（CASE-2026-DEMO-LILY-MARY）→ 侧栏「案件大厅」返回大厅 → 正常进入合成 B（CASE-2026-SYNTH-LILY-MARY-B）。
- 返回大厅完成后、进入 B 之前，大厅只发起 1 次 `GET /api/v1/cases`（列表，200），**新的案件详情请求 0**。
- 进入 B 后 URL、头部、侧栏横幅都显示 B；页面文字中只有 B 的案号，**没有 A 的案号**；B 阶段 8 个案级请求全部指向 B，全部 200。
- 正式运行检查 23/23，退出码 0。
只覆盖这一段正常流程，不是整包通过。候选未改，未合并、未部署、未推送、未触发远程 CI。

## 1. 是否已有等价回执
没有。依据见 `search/prior-receipts.txt`：
- #106 全部 347 条评论中，ab9cf9f 的浏览器回执只有三条：7640347434（Vite 开发模式，首开大厅与选案）、7640758028（Vite 开发模式，纯合成首开大厅 → 选 B）、7641643057（生产构建 19/19，首开大厅 → 选 B）。三者都没有「返回大厅、再进入另一案」这一段。
- 远程 evidence 分支中名字含 ab9cf9f 的只有 202432bf、b637d733、5762e53c，内容只有大厅和进入后的截图。
- 本地 /workspace/mcis-w11-* 材料：nodefault 证据把「通过侧栏返回大厅」列为未验；casectx 的 A↔B 切换是 URL 直链，且不是 ab9cf9f。
- 相近但不算等价的：5762e53c 是生产构建，但只做首开大厅和选 B；b637d733 与 202432bf 是 Vite 开发服务器；W15 切案诊断是别的底版。

## 2. 固定 SHA 与环境
- 产品：独立 detached worktree `/workspace/mcis-w11-switch-ab9cf9f-wt` @ `ab9cf9ff46feea88fee5e441035320c5900355d2`（从 /workspace/maritime-sim-design 新建）。构建与运行前后 HEAD 相同，已跟踪文件无改动。
- 远程（结束时 ls-remote）：候选 `candidate/w11-lobby-no-default-case-20261212` = ab9cf9ff…；main = 94d5e38c…。
- web/node_modules、service/.venv 以符号链接复用既有目录（与既往 W11 工装相同），没有安装，除 git 只读外没有联网。
- Linux 6.12.115+ x86_64；Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless 1440×1000；Playwright 1.65.2；Node v24.22.3；Vite 8.3.8；服务 Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0。
- 生产构建证据：页面 index 引用 `/assets/index-CwmIL_Ij.js`；未加载 /@vite/client、/src/、react-refresh；该 bundle sha256 `917dd39b63bc7a9db38383d5271d875dd984caeb53317b42fa2dc075c8e059c8`，与 dist 一致，也与 5762e53c 的 dist 哈希一致。服务方式为 `vite preview`。
- 前端 127.0.0.1:40721、后端 127.0.0.1:57039（正式运行），只监听 127.0.0.1。
- 夹具：沿用 19/19 的 server.py（逐字节复制，sha256 3ca3b3dd…）。新建临时库，`seed_demo=False`、`MCIS_SEED_DEMO=0`；库内恰好 `CASE-2026-DEMO-LILY-MARY` 与 `CASE-2026-SYNTH-LILY-MARY-B`，均 `isFictionalDemo: true`（formal/fixture-manifest.json）。数据库在 /tmp 临时目录，不在证据目录。
- A/B 的对应：夹具里的两个纯合成案，A 取 CASE-2026-DEMO-LILY-MARY（虚构 Lily/Mary 演示案），B 取 CASE-2026-SYNTH-LILY-MARY-B。

## 3. 命令与退出码（北京时间）
```
# 新建 worktree
git -C /workspace/maritime-sim-design worktree add --detach /workspace/mcis-w11-switch-ab9cf9f-wt ab9cf9ff46feea88fee5e441035320c5900355d2
ln -s /workspace/mcis-w11-lobby-edit-cand/web/node_modules /workspace/mcis-w11-switch-ab9cf9f-wt/web/node_modules
ln -s /workspace/mcis-w11-lobby-edit-cand/service/.venv /workspace/mcis-w11-switch-ab9cf9f-wt/service/.venv

# 构建（/workspace/mcis-w11-switch-ab9cf9f-wt/web，11:53:23–11:53:25）
timeout --signal=TERM --kill-after=10s 150s npm run build < /dev/null      # exit 0（tsc -b && vite build，766 modules，仅体积告警）

# 试跑 1 次（11:54:10 起）
W11SW_ROOT=/workspace/mcis-w11-switch-ab9cf9f-wt W11SW_LABEL=trial W11SW_OUT=/workspace/mcis-w11-switch-ab9cf9f-job/trial timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-switch-ab9cf9f-job/harness/run.py < /dev/null      # exit 0，23/23

# 正式运行 1 次（11:54:37–11:54:52）
W11SW_ROOT=/workspace/mcis-w11-switch-ab9cf9f-wt W11SW_LABEL=formal-production-switch W11SW_OUT=/workspace/mcis-w11-switch-ab9cf9f-job/formal timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-switch-ab9cf9f-job/harness/run.py < /dev/null      # exit 0，23/23
```
试跑与正式运行之间工装没有改动。

## 4. 分阶段导航（正式运行，UTC；北京时间 = UTC+8）
| 阶段 | 动作时间 | 导航事件 | URL |
|---|---|---|---|
| P0 首开大厅 | 03:54:39.893 goto '/' | 03:54:39.902 /、03:54:40.044 | /#/lobby |
| P1 进入 A | 03:54:42.818 点 A 的「进入案件 →」 | 03:54:42.843 | /#/evidence?case=CASE-2026-DEMO-LILY-MARY |
| P2 返回大厅 | 03:54:45.576 点侧栏「案件大厅」（href #/lobby） | 03:54:45.625 | /#/lobby |
| P2 大厅完成 | 快照 03:54:48.157 | | /#/lobby，头部「案件大厅 尚未选择」 |
| P3 进入 B | 03:54:48.297 点 B 的「进入案件 →」 | 03:54:48.322 | /#/evidence?case=CASE-2026-SYNTH-LILY-MARY-B |
| P3 B 完成 | 快照 03:54:50.850 | | 同上 |

## 5. 分阶段请求（正式运行，共 23 条，全部 GET，全部 200）
- P0 首开大厅：文档 /、bundle、css、`GET /api/v1/cases`（列表 1 次）；案级 0。
- P1 在 A：10 个案级请求，全部是 A：access-policy、案件详情 ×2、evidence、custody:verify-chain、timeline、conflicts、tracks、cpa?stepSec=15、evidence/EV-001/custody。
- P2 返回大厅（返回点击 03:54:45.576 之后、进入 B 点击 03:54:48.297 之前）：只有 `#15 GET /api/v1/cases` 03:54:45.637 → 200。**大厅发起的案件详情请求 0。**
- P3 在 B：8 个案级请求，全部是 B：access-policy、案件详情 ×2、evidence、custody:verify-chain、timeline、conflicts、tracks，全部 200。
- 返回前发出、返回后才完成的请求：正式运行 **无**（A 的 cpa 在 03:54:43.358 完成，早于返回点击）。
- 试跑中出现过一次：`#13 GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY/cpa?stepSec=15` 于 03:54:16.896 在 P1（A 阶段）发起，03:54:20.984 在 P2（返回大厅后）完成，200。按发起时刻归属 **A 阶段**，不算大厅发起。试跑的大厅窗口同样只有 1 次列表请求，案级 0；试跑 23/23，exit 0。
- 无 4xx/5xx，无非虚构案请求，无页面错误，无外部请求，无非 GET 的 API 请求。
- 逐条原件：`formal/phases.txt`、`formal/staged-requests.json`、`formal/receipt.json`；试跑同名文件在 `trial/`。网络记录来自 Playwright 请求/响应/完成事件，未采集原始 NetLog。

## 6. 页面读回
- 返回大厅后：`/#/lobby`，头部「案件大厅 尚未选择」，侧栏「请选择案件 / 案件大厅」，列出两个虚构案（截图 formal/3-returned-lobby.png）。
- 进入 B 后：头部「当前案件 CASE-2026-SYNTH-LILY-MARY-B 合成对照案 B…」，侧栏「示例数据（虚构）…合成对照案 B」，页面文字中的案号只有 `CASE-2026-SYNTH-LILY-MARY-B`（formal/4-in-B.png）。B 只有案件记录，证据清单等为空，这是夹具本身的情况。
- 截图：formal/1-initial-lobby.png、2-in-A.png、3-returned-lobby.png、4-in-B.png。

## 7. 未验项
- 反向换案（B → 大厅 → A）；从「基本档案 / 文字编辑 →」入口进案后返回大厅。
- A 的慢请求在 B 页面期间才完成的情况：试跑只观察到它在大厅期间完成；没有人为延迟请求（派工不允许）。
- 返回大厅的其他入口（浏览器后退键）；`/#/lobby/` 尾斜杠。
- 权限或越权（不在范围）；其他浏览器；重复稳定性（正式 1 次 + 试跑 1 次）；整包。

## 8. 文件
- harness/run.py、harness/server.py（server.py 与 5762e53c 逐字节相同）
- build/：build.log、build.exit、dist-sha256.txt、head-before.txt、起止时间
- formal/、trial/：receipt.json、phases.txt、staged-requests.json、fixture-manifest.json、exit.txt、services.log、4 张截图
- search/：#106 评论原件、ls-remote、prior-receipts.txt
- 证据中没有 SQLite，没有密钥或令牌。
