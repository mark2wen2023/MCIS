# 报告审计读回 · 浏览器复验报告（固定产品 94d5e38）

对应派工：#106 评论 7591724914「只补一次审计读回」。

结论：**待复核**。S0–S2 全部通过，检查 13/13，运行后只读核查 4/4，退出码 **0**。从首页重开同一报告后，现有「报告审计」列表显示 **3 条：#6 report.generate、#7 report.export、#16 report.export**；第 3 条 #16 展开后可见 DOCX 摘要 `50c72c9f…6111` 和报告文档摘要 `00f9f73e…cf1f`。浏览器请求全部是 GET，**POST/PUT/PATCH/DELETE 为 0**。没有遇到缺 UI 的断点。**这只是这一处审计读回通过，不是整包通过。**

## 查重
- #106 在 7591724914 之后没有新留言，也没有本项的既有回执。

## 版本与环境
- 固定产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（只读，未改）。
- 工装：`candidate/report-audit-readback-94d5e38` @ `aa1a6b9ec3abfa2e38a1feccd79d8709c952b548`，只新增 `tests_acceptance/report-audit-readback-browser/run.py`、`server.py`；其他文件与 94d5e38 的 diff 为 0 行（source-export/identity-checks.txt）。
- 浏览器：Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless，1440×1000。FastAPI + Vite 只监听 127.0.0.1，`seed_demo=False`；无安装、无联网、无模型调用。
- 没有 `page.route` / `context.route`，没有拦截、替身，也没有用 API 或写库代替界面；请求/响应只用监听器记录（审计 GET 的响应体由监听器读取）。只读：不生成 ZIP、不导入、不重新生成报告。步骤之间和运行后只以 `mode=ro` 打开副本 SQLite 计数。外部请求 0，页面错误 0。
- 命令：`AR_OUT=<新空目录> AR_SOURCE_DB=/tmp/rdocx-ay4zczeu/db AR_SERVICE_PYTHON=<工作树>/service/.venv/bin/python timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/report-audit-readback-browser/run.py` → **0**。时间 2026-12-11 02:43:49 → 02:43:57（上海时间）。
- 退出语义：0 全部完成且所有检查（含运行后只读核查）为真；1 有检查失败（含界面未显示第 3 条）；2 停在某步、缺 UI 或正式库不存在。

## 正式库来源（复用，不是重建）
- 88b4b84 正式恢复后 DOCX 导出运行留下的工作库目录 `/tmp/rdocx-ay4zczeu/db` 仍在。工装把它逐字节复制后使用；原目录没有被任何服务或 SQLite 连接打开。
- 原目录全部文件（含 `mcis.db-wal`、`mcis.db-shm`）运行前后 SHA-256 一致：
  - `mcis.db` `352a9bb23c329c5a9bf235baf56917358b5b64b03f1a11d261fadae9c3cdb721`
  - `mcis.db-wal` `48431fa978357b4413ebb53a819ea167d7ffda710da3bca854850b7b407e10c8`
  - `mcis.db-shm` `f8771f9726e60b415d2a50583f034dc98c45285df8825a403568db4a2fcccef0`
- 运行后副本目录的这三个文件也与原目录逐字节一致（服务启动和浏览都没有写入）。
- 运行前只读核对：报告 1 份（`RPT-fed4483300944b529989` v1）；报告审计快照 3 条，对应审计 seq 6、7、16；全局审计最大 seq 16。

## 分项
| 步骤 | 结果 | 内容 |
|---|---|---|
| S0 | 3/3（只读） | 副本等于正式库目录；1 份报告 v1；报告审计快照 seq 6/7/16；seq 16 = report.export，审计行 SHA-256 `98758b0aa4227fbbf27b81dc38ff10b8b2f15d172f4920750a6d6594da4016bf`，绑定 DOCX `50c72c9f…` |
| S1 | 浏览器通过 2/2 | 首页→大厅（本案 1 次）→进入案件→「国际格式报告」→ 报告版本只有 1 个：`IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989` |
| S2 | 浏览器通过 8/8 | 「报告审计」面板存在 1 个；列表 3 条：`#6 · 2026-12-10T13:57:09Z 首席调查官 · report.generate · 报告`、`#7 · 2026-12-10T13:57:11Z 首席调查官 · report.export · 报告`、`#16 · 2026-12-10T15:22:49Z 首席调查官 · report.export · 报告`；逐条点开；审计 GET 200；读回前后审计不变 |

### 「报告审计」列表（界面原文）
- **#6、#7 仍在。**
- **第 3 条 #16**：`report.export · RPT-fed4483300944b529989`。
  - 理由全文：`{"bundleFormat":"MCIS-REPORT-OUTPUT-BUNDLE","bundleVersion":1,"documentSha256":"50c72c9f70adb3de1a2b4896533a54ea3c56c2a9441e42931987e2d9b0956111","format":"docx","lang":"zh","reportDocumentSha256":"00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f"}`
  - 原值 `{"status":"Draft"}`；新值 `{"format":"docx","lang":"zh","sha256":"50c72c9f70adb3de1a2b4896533a54ea3c56c2a9441e42931987e2d9b0956111"}`。
  - DOCX 摘要 `50c72c9f…6111` 与 1661d7d 证据中落盘 `report.docx` 的 SHA-256 一致；报告文档摘要 `00f9f73e…cf1f` 与上次预览摘要一致。
- 上次（88b4b84）生成后同一页面列表停在 2 条；这次从首页重新打开后，列表显示 3 条。界面没有显示审计行哈希（line SHA-256），行哈希只在只读库核对中取得。
- 截图 03 的可视区域从 #7 开始，#6 在列表上方的内部滚动区之外；三条的存在以 receipt.json 中记录的列表文本为准。

## GET 响应
- 浏览器 `GET /api/v1/cases/SYN-W102-UI-001/reports/RPT-fed4483300944b529989/audit` → **200**，23490 字节，SHA-256 `da29b77ac196899edce6cf2d6d3bed1d75fc4b01616fba67c7291772eb202dc1`；返回 3 条，seq 6（report.generate，快照 RA-e7934a2f…）、seq 7（report.export，RA-0f2ec4fc…）、seq 16（report.export，RA-e16e0918…），第 16 条 reason 与界面显示一致。

## 网络摘要（共 197 条）
- 全部为 GET：197 条。**POST/PUT/PATCH/DELETE：0。**
- API GET 中：`…/reports/RPT-fed4483300944b529989/audit` 200 共 1 次。
- 演示案 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` 404 共 2 次（首页），单独记载，不算中立大厅通过。
- 无响应 4 条，都是开发模式页面切换时的 `ERR_ABORTED`（`/api/v1/cases`、report-templates、reports 列表、archive-history provenance 各 1 次）。外部请求 0。

## 审计（mode=ro）
- 服务停止后：副本全局审计与运行前相同，没有新增；报告审计仍为 3 条（seq 6/7/16）；仍只有 1 份报告 v1。

## 开发试跑（如实披露）
- 正式运行前，同一工装在另一个独立的正式库副本上试跑过一次（提交前的同一份脚本），退出 0，13/13 检查通过，列表同为 #6/#7/#16。它写的是自己的临时副本，原正式库目录没变，不算正式结果。文件列表和输出见 dev-run-scratch/。
- 更早的两次尝试被中断，只建了工作树和 server.py，没有运行、没有推送、没有留言。

## 未验
- 整包不因此通过。
- 审计行哈希是否在界面上可见：界面不显示，只在只读库核对。
- 多次刷新/重开的稳定性、其他报告、PDF 和英文输出、拒绝/故障/权限路径、生产构建、C# 核心：未验（不在本次范围）。

## 文件
- accept-out/：receipt.json（含列表原文、GET 响应体、网络摘要、原库前后哈希）、network.json、截图 01–03、stdout/stderr、services.log、start/end/exit。
- source-export/：run.py、server.py、name-status.txt、identity-checks.txt。
- dev-run-scratch/：试跑的 stdout、exit、文件列表。
- 不含任何 SQLite 文件；原始 NetLog 不入库（本工装也没有开 NetLog）。
