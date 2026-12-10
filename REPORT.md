# W10.2 案件包网页交接 · 浏览器复验报告（固定产品 94d5e38）

结论：**待复核**。6/6 步浏览器通过，界面检查 30/30 通过（其中 S0 复用核对 3 项），运行后对两个 SQLite 只读（mode=ro）核查 4/4 通过；退出码 **0**。没有遇到缺产品 UI 的断点。
只覆盖同一合成案「航迹＋报告→案件包→空库重开」的网页交接，**不是整包通过**。

## 版本与环境
- 固定产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（只读，未改产品代码、锁文件或阈值）。
- 工装候选：`candidate/w102-package-handoff-94d5e38` @ `c04d2ce08add8c392fe1712007f2676be89b71df`，相对 94d5e38 只新增 `tests_acceptance/w102-package-handoff-browser/run.py`、`server.py`；其余树与 94d5e38 相同。
- 浏览器：Google Chrome 157.0.8103.78（本机已装，未安装或升级），`chromium_sandbox=True`，无 `--no-sandbox`，headless，1440×1000。
- 服务：两套 FastAPI/uvicorn + Vite dev server，只监听 127.0.0.1；`seed_demo=False`。复用 service/.venv、web/node_modules 软链；无安装、无联网、无模型调用。
- 没有 `page.route` / `context.route`，没有拦截、替身或 mock；没有用 API 或写库代替网页操作。外部请求 0，页面错误 0。
- 命令：`HO_OUT=<新空目录> HO_SOURCE_SEED=<W10.2 正式运行数据目录> HO_SERVICE_PYTHON=<工作树>/service/.venv/bin/python timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w102-package-handoff-browser/run.py` → 0。2026-12-10 21:57:02 → 21:57:24（上海时间），150 s 足够。
- 退出语义：0 全部步骤完成且检查（含运行后只读核查）全真；1 有检查失败；2 停在某步/无 UI。

## 查重与复用
- #106 在 7584401983 之后只有 Dot 的本任务评论，没有这条交接路径的网页回执。仓库中最接近的 `tests_acceptance/TRACKHISTORY/browser_real.py` 使用 `--no-sandbox`、直接 `goto #/track?case=...`、并用 `page.route`，不能代替。
- **复用原作业，不是新 run**：W10.2 正式运行（脚本 2990d29，证据 9bb0557）的数据目录还在。它只由网页操作产生，状态是 1 案、1 船、3 点、EV-001/EV-002、1 条本地导入回执、0 份报告、5 条审计。工装把整个目录（mcis.db、-wal、-shm、两个原件文件，共 5 个文件）逐字节复制到新的临时目录作为源库，复制件与原件哈希一致。**原目录没有被任何服务打开**，运行后再次哈希，结果不变。
- 目标库是全新空目录。

## 分项（全部为真实浏览器 UI 操作）
| 步骤 | 结果 | 内容 |
|---|---|---|
| S0 | 3/3（只读） | 复制件逐字节等于原目录；只读核对：3 点、1 条本地回执、0 份报告；原 CSV 与导入说明 JSON 文件的 SHA-256 等于登记值 |
| S1 | 浏览器通过 2/2 | 源库从首页进大厅，本案只列 1 次→进入→「航迹设定」：3 点 UTC、SOG/COG 和逐行来源 `CSV:EV-001:row:1..3` 都与 W10.2 一致 |
| S2 | 浏览器通过 1/1 | 「国际格式报告」→「＋ 生成报告草稿」→ `IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989` |
| S3 | 浏览器通过 2/2 | 「PDF 中文」下载 39261 字节，SHA-256 `921c401927cca5f396d63ec0fd9a1d47b4da6d3aca7aaff7b5636d11518f2f7d`，是 PDF；页面审计 report.export 的 sha 与下载字节一致。PDF 另存为 accept-out/source-report-zh.pdf |
| S4 | 浏览器通过 3/3 | 大厅「导出案件包」下载 14349 字节，SHA-256 `dca3539b43d4613983a08356e2132f13ce800cf6292e4110ab581c1fa769f2b8`；本地解包后 manifest `packageVersion=1.3.0`，`working-records/backup.v1.json` 的 `version=2`；包内含原 CSV 字节（`ff2bee0a…acfc`）和导入说明 JSON 字节（`611174c9…15a7`） |
| S5 | 浏览器通过 5/5 | 目标库大厅「暂无案件」→「选择基础资料包」→「上传并预览基础资料」：同案号、同包 SHA；「1.3.0 受限工作记录归档」；「航迹历史回执数（不激活）1」；「已存报告版本数 1」→勾选→「确认首次导入」→「已核验服务端导入回执」 |
| S6 | 浏览器通过 14/14 | 目标库从首页重开，本案只列 1 次→证据中心：EV-001 原 CSV（同 SHA-256）与 EV-002 都在→「航迹设定」：3 点与源库逐列相同（UTC、SOG/COG、逐行来源），点 1 SOG 0 kn，点 2 HDG 仍「未提供」→导入面板「读取本船导入回执（只读）」**没有恢复出本地保存回执**，界面显示「这是只读归档历史，不是当前保存回执…」，网络记录该请求 HTTP 409→「独立读取本船归档历史」：同摘要 `7c887b22…519f`、3 个原导入点→「记录访问并下载历史CSV」SHA 等于原 CSV；「记录访问并下载历史说明」与源库 EV-002 逐字节相同→「国际格式报告」：同报告号、同版本标签，审计保留 report.export 且 sha 与源库 PDF 一致，刷新后不变 |

运行后只读核查（服务停止后用 `mode=ro` 打开，不写库）：
- 原 W10.2 数据目录在运行后不变。
- 目标库 `track_local_receipts` = 0：旧关联没有变成本地保存回执。
- 目标库 3 个点的文档与源库完全相同。
- 目标库恰 1 份报告。

## 网络摘要（Playwright 请求/响应记录，非原始 NetLog）
- 共 791 条请求。写请求只有 3 条，都由界面按钮触发：源库 `POST /reports` 201；目标库 `POST /packages/intakes:preview` 200、`POST /packages/intakes:commit` 200。
- 非 2xx 响应：演示案 404 共 6 条（见下）；目标库 `GET /track-imports?vesselId=SYN-V1` 409 共 1 条，是预期的只读历史拒绝。
- 没有响应的请求共 29 条（源 14、目标 15），都是 `net::ERR_ABORTED`，即开发模式下页面切换或会话重建时中断的读取，没有影响结果。
- 外部请求 0。

## 演示案 404（单独记载，不能算中立大厅通过）
94d5e38 每次从首页进大厅都发 2 次 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` → 404：源库 S1 2 次，目标库 S5 2 次、S6 2 次，共 **6 次**。与 9cf3f89 修的是同一问题，94d5e38 不含该修复。

## 与 Dot 后端实跑的关系
- 本次案件包 SHA-256 `dca3539b…f2b8` **与 Dot 的 `e49bba14c6f08c2ee57d00d6490d00042a80618dbf85d9cc1c77de74f0714c9c` 不同**。这是预期的：Dot 用的是全新的另一个合成案，本次复用 W10.2 的案件，并新生成了报告和审计，内容与时间都不同。两者不能互相作为字节对照。
- Dot 的 HTTP 实跑没有重跑。

## 观察
1. 目标库审计会带入源库原有的审计行（case.create … package.export），之后接 package.import 和两次 custody.access（S6 下载历史原件时由界面追加）。下载历史原件会写访问审计，这是产品设计。
2. 目标库证据中心列表只显示 EV-002 的缩写 SHA；导入说明 JSON 的完整摘要是通过「下载历史说明」逐字节比对的。
3. 正式运行前有 1 次未提交的开发运行（同一脚本，结果也是 0），用来核对检查项是否落空；之后没有改检查。

## 未验
- 整包不因此通过。
- 目标库再导出 .mcase、英文/中英 PDF、DOCX、可追溯下载包：未验。
- 1.3.0 包的拒绝路径（篡改、缺依赖、超预算、重复导入同案号）：未验。
- 同船换版、实时重算、三维联动、W12：不在范围，未验。C# 核心本路径未调用，未验。
- 生产构建、重复运行稳定性：未验（单次正式运行）。
- 没有碰 main、C0、MCIS-3D、Skill、4A、e8d86bb、真实案件；没有合并、部署、远程 CI、模型调用。

## 文件
- accept-out/：exit.txt、start/end.txt、stdout/stderr、receipt.json、network.json、services.log、截图 01–11、源库下载的中文 PDF 及其文本、导出的 .mcase、目标库下载的历史 CSV 与历史说明 JSON。
- source-export/：run.py、server.py、name-status.txt、identity-checks.txt。
- 全部是合成数据；home 路径已替换为 `~`。
