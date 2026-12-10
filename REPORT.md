# 恢复后中文 DOCX 交付 · 浏览器复验报告（固定产品 94d5e38）

结论：**待复核**。4 步（S0 只读 + S1–S3 浏览器）全部通过，检查 20/20，运行后只读核查 3/3，退出码 **0**。没有遇到缺 UI 的断点，产品也没有拒绝。
这次只做一个现有交付动作：在恢复后的 DB2 副本里打开原报告 v1，在「当次可追溯下载包」里生成一次中文 DOCX ZIP，确认下载原件落盘。**不是整包通过**；没有重跑之前的交接，没有重新生成报告草稿，没有测故障注入或权限绕过。

## 查重
- 产品自带 `tests_acceptance/REPORTOUTPUT/browser_real.py` 第 25 行用 `--no-sandbox` 启动，场景也不是恢复后的同案。本机和远端分支都没找到同 SHA、真沙箱 Chrome、恢复后同案的 REPORTOUTPUT 回执。所以不是重复，照常执行。

## 版本与环境
- 固定产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（只读，未改）。
- 工装：`candidate/report-docx-delivery-94d5e38` @ `88b4b84ddcf4e86f1d73980562cf0578554de308`，只新增 `tests_acceptance/restored-docx-delivery-browser/run.py`、`server.py`；其他文件与 94d5e38 的 diff 为 0 行（source-export/identity-checks.txt）。
- 浏览器：Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless，1440×1000。FastAPI + Vite 只监听 127.0.0.1，`seed_demo=False`；无安装、无联网、无模型调用。
- 没有 `page.route` / `context.route`，没有拦截、替身，也没有用 API 或写库代替界面；请求/响应只用监听器记录。步骤之间和运行后只以 `mode=ro` 打开 SQLite 计数。外部请求 0，页面错误 0。
- 命令：`RD_OUT=<新空目录> RD_SOURCE_DB2=<27a518b 正式运行的 db2 目录> RD_SERVICE_PYTHON=<工作树>/service/.venv/bin/python timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/restored-docx-delivery-browser/run.py` → **0**。时间 2026-12-10 23:22:42 → 23:22:50（上海时间）。
- 退出语义：0 表示全部完成且所有检查（含运行后只读核查）为真；1 表示有检查失败；2 表示停在某步或缺 UI。

## DB2 来源（复用，不是重建）
- 27a518b 正式运行留下的 DB2 目录（运行临时根下的 db2）仍在。工装把它逐字节复制后使用，复制件与原件哈希一致；原目录没有被任何服务打开，运行后再次哈希仍不变。
- DB2 副本留存的导入原包 `_package_intake/source.mcase` 的 SHA-256 = `fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6`，也就是 b634a0d 里的 `accept-out/db1-reexport.mcase`。
- 运行前只读核对：报告 1 份（`RPT-fed4483300944b529989` v1），报告审计行 2 条，全局审计最大 seq 15。

## 分项
| 步骤 | 结果 | 内容 |
|---|---|---|
| S0 | 3/3（只读） | 副本等于原目录；留存原包 = fc410abf；1 份报告 v1，报告审计 2 条 |
| S1 | 浏览器通过 4/4 | 首页→大厅（本案 1 次）→进入案件→「国际格式报告」→ 报告版本只有 1 个：`IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989`；「当次可追溯下载包」面板存在；打开报告没有新审计 |
| S2 | 浏览器通过 4/4 | 选「DOCX」+「中文」→「读取当前已保存快照（不生成）」→ 界面显示 `报告 RPT-fed4483300944b529989 · v1 · Draft · 原存语言 bilingual` 和摘要 `00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f`；只有 1 次 `GET …/output-bundle:preview` 200；**预览后审计和报告审计都不变** |
| S3 | 浏览器通过 9/9 | 勾选「我已核对已保存快照…」→「生成可追溯下载包（仅一次）」→ 浏览器下载 `report-output.zip` 并落盘；本地字节检查见下 |

### 下载原件（S3）
- `report-output.zip`：**59995 字节**，SHA-256 **`a438e6789569b32c9ab0ad48125c589d2a9c5e437018671356bcac4fca7f02f3`**。它与响应头 `X-Sha256` 一致，也与界面提示「ZIP结构、成员摘要和本次请求绑定已校验；…整体 SHA-256：a438e678…02f3。不是真实性或完整审计链证明。」一致。
- 4 个成员，顺序和名字固定，都是 STORED，CRC 正确：
  | 成员 | 字节 | SHA-256 |
  |---|---|---|
  | report.docx | 39270 | `50c72c9f70adb3de1a2b4896533a54ea3c56c2a9441e42931987e2d9b0956111` |
  | report.json | 17696 | `00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f` |
  | audit.json | 1771 | `f0dee9d3331f2089441e26ea4f8a810118fb7279cdd1a5fac7821b1bf0264268` |
  | manifest.json | 842 | `7b528622326994cbef437446efadd480e306d8e33e79e79f60658174bbb1314b` |
- manifest：`MCIS-REPORT-OUTPUT-BUNDLE` v1，`SYN-W102-UI-001` / `RPT-fed4483300944b529989`，`outputFormat=docx`，`language=zh`；前 3 个成员的名字、长度、SHA-256 在本地重算后全部一致，DOCX 媒体类型正确。
- report.json：`RPT-fed4483300944b529989`，`version=1`，SHA-256 等于 S2 预览摘要。
- audit.json：一条 `report.export`，seq 16，role `LeadInvestigator`；行哈希正确；reason 中 `documentSha256` = report.docx 的 SHA，`reportDocumentSha256` = report.json 的 SHA，format=docx、lang=zh；快照 `afterValue.sha256` 也是 report.docx 的 SHA。
- DOCX：是合法的 OOXML ZIP（19 个部件，CRC 正确），`word/document.xml` 能被 XML 解析，正文 1664 字符，其中中文 334 字，包含案号与报告号（开头：「IMO 事故调查规则格式 / IMO Casualty Investigation Code … 1. 概要 …」）；python-docx 能打开（37 段、1 表）。副本见 accept-out/report.docx。

## 审计增量（mode=ro）
- 打开报告（S1）：0 条新增。
- 预览（S2）：0 条新增；报告审计仍为 2 条。
- 一次生成（S3）：全局审计只新增 1 条 `seq 16 · 2026-12-10T15:22:49Z · report.export · RPT-fed4483300944b529989`，与 audit.json 的 seq 一致；报告审计 **2 → 3**。
- 报告没有重新生成：仍然只有 1 份报告 v1，存储的报告文档哈希前后一致。
- 服务停止后再次只读核查，结果相同（3/3）。
- 观察（不判定为缺陷）：生成成功后，同一页面上的「报告审计」列表仍只显示 #6 report.generate、#7 report.export 两条，没有自动刷新出第 16 条（见截图 03）。库里已经是 3 条报告审计；刷新页面后列表是否显示第 3 条未验。

## 网络摘要（共 210 条）
- POST 只有 1 条：S3 `POST …/reports/RPT-fed4483300944b529989/output-bundle` 200，`application/zip`，`attachment; filename="report-output.zip"`，`no-store`，Content-Length 59995。
- `GET …/output-bundle:preview` 1 条，200，`no-store`。
- GET 200 共 199 条（含上面的预览）。
- 演示案 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` 404 共 2 次（S1 首页），单独记载，不算中立大厅通过。
- 无响应 8 条，都在 S1，是开发模式页面切换时的 `ERR_ABORTED`。外部请求 0。

## 与 Dot 的 HTTP 结果对照（不比整包 SHA）
- Dot：ZIP 59992 字节 `d07e7189…`，DOCX 39270 字节 `6024e8eb…`。本次：ZIP 59995 字节 `a438e678…`，DOCX 39270 字节 `50c72c9f…`。两者不同，这在意料之中。
- DOCX：同长度、不同 SHA。我在本机对照了开发试跑和正式运行的两份 DOCX，19 个部件内容逐字节相同，只有容器内的 ZIP 条目时间戳不同（23:22:26 和 23:22:48）。所以 DOCX 的 SHA 每次生成都会变。和 Dot 那份的差异推断也是这个原因，但我手上没有他的 DOCX 字节，**这一点未验**。
- ZIP：audit.json 里有生成时间、seq、操作者/角色和前一条哈希，这些都会随库和时间变化，DOCX 的 SHA 也会传到 manifest 和 audit。差 3 字节的具体成员没有对照（**未验**）。按清单只看内部一致性：成员长度和 SHA、报告摘要、审计绑定在本次 ZIP 里都相互吻合。

## 开发试跑（如实披露）
- 正式运行前，同一工装（88b4b84）在另一个**独立的 DB2 副本**上试跑过一次，退出 0，20/20 检查通过；那次也生成过一次 DOCX ZIP（59995 字节 `1a6c3136…`，DOCX `a110aad6…`）。它写的是自己的临时副本，原 DB2 目录没变，不算正式结果。文件列表和输出见 dev-run-scratch/。

## 未验
- 整包不因此通过。
- 人眼看版式、在 Word 实机打开：未验（只做了 ZIP/XML 解析和 python-docx 打开）。
- PDF、英文和双语 DOCX、普通导出、拒绝/故障/权限路径、迟到响应、存储异常分支：未验（不在本次范围）。
- 从 b634a0d 新包经 UI 恢复空库：没有做，因为 DB2 仍在，按任务复用副本。
- C# 核心、生产构建、重复运行稳定性：未验。
- Dot 的 ZIP 与本次 ZIP 的逐成员差异：未验（没有他的字节）。

## 文件
- accept-out/：receipt.json、network.json、截图 01–03、report-output.zip、report.docx、stdout/stderr、services.log、start/end/exit。
- source-export/：run.py、server.py、name-status.txt、identity-checks.txt。
- dev-run-scratch/：试跑的 stdout、exit、文件列表。
- 不含任何 SQLite 文件；原始 NetLog 不入库（本工装也没有开 NetLog）。
