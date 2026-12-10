# 干净环境复验（交付给同事）· 浏览器验收报告（固定产品 94d5e38）

对应派工：#106 评论 7597293767「下一项：交付给同事的干净环境复验，不加产品功能」。#7596796153 的历史回执保留，没有重跑或替换。

结论：**待复核**。在一个新建的干净 git 工作树（候选 `b1394d1`，里面没有本地数据库）里正式跑了一次。S0–S3 全部通过，检查 36/36，运行后只读核查 4/4，退出码 **0**。
- 新建的空库经现有「基础资料包首次导入」界面，用归档的合成输入包恢复。
- 在「当次可追溯下载包」里从界面生成了一次中文 DOCX ZIP，下载文件已落盘。
- 关闭页面后，用新的浏览器上下文从首页重开同一报告。「报告审计」列表 = 输入包里原有的 #6、#7 + 本次新增的 #14 report.export。#14 展开后显示**本次** DOCX 摘要 `5c8ab467…1954`。
- 重开没有新增任何记录。
没有遇到缺界面的断点。**这只是这一条交接路径通过，不是整包通过。**

## 查重
- #106 在 7597293767 之后没有别的留言，也没有本项的既有回执。远端没有同类的干净环境候选分支。

## 固定输入（唯一输入）
- 产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（未改）。
- 输入包：证据 `b634a0d758162c6bb18f07bff04e6524dd26b3be:accept-out/db1-reexport.mcase`，已随候选分支提交在 `tests_acceptance/clean-env-colleague-94d5e38/input/db1-reexport.mcase`（27,590 字节）。SHA-256 `fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6`，运行时校验通过，运行后文件未变。
- 合成性：`case.json` 里 `isFictionalDemo: true`，案号 SYN-W102-UI-001。包内没有凭据。
- 工装运行时从输入包读出：报告 `RPT-fed4483300944b529989` v1（1 份）；包内审计 12 行（seq 1–12）；报告审计快照 seq 6、7。这些值不是写死的。

## 候选分支
- `candidate/clean-env-colleague-94d5e38` @ `b1394d13332f5a393780148a245ec6b0996057f0`。相对 94d5e38 只新增 4 个文件：`run.py`、`server.py`、`验收说明.md`（中文窄验收说明）、`input/db1-reexport.mcase`。产品文件 diff 为 0（source-export/identity-checks.txt）。

## 写死的期望值核查
- `run.py` 里只有一个 64 位十六进制常量，就是输入包的 SHA-256 `fc410abf…`。这是输入完整性校验，输入是固定的，允许写死。
- 没有写死历史生成的 DOCX/ZIP 摘要，也没有写死审计序号。#6、#7 是运行时从输入包的 `reportSnapshots` 读出的；#14 是运行时从本次下载 ZIP 内的 `audit.json` 读出的。

## 版本与环境（receipt.json → environment）
- 工装 Python 3.13.5；服务 Python 3.13.5（fastapi 0.165.2，uvicorn 0.55.0）；Node v24.22.3；Vite 8.3.8；Python Playwright 1.65.2；Google Chrome 157.0.8103.78；Linux 6.12.115+ x86_64。
- Chrome `chromium_sandbox=True`，没有 `--no-sandbox`，headless，1440×1000。后端和 Vite 只监听 127.0.0.1，`seed_demo=False`。
- 没有 `page.route` / `context.route`，没有拦截或替身，也没有用 API 或写库代替界面。请求和响应只用监听器记录。步骤之间和运行后只以 `mode=ro` 打开 SQLite 读取。
- 没有安装，没有联网（除 git），没有模型调用。

## 「从干净工作树跑」和「从全新机器安装」的区别
- **从干净工作树跑：已验。** 用 `git worktree add --detach /workspace/mcis-clean-env-formal b1394d1` 新建工作树，里面没有 `service/data`，也没有任何 SQLite 文件。目标库由工装在临时目录里新建为空库：导入前界面显示「暂无案件。」，只读查库是 0 案、0 报告、0 审计。
  - 如实说明：这个工作树的 `service/.venv` 和 `web/node_modules` 是软链接，指向 12 月 7 日按锁文件重建的 `/workspace/mcis-w11-lobby-edit-cand` 下的依赖目录，不是本次新装的。
- **从全新机器安装：未验。** 按约束本次没有安装。要做的话需要：Linux、git、Python 3、Node、Chrome、Python Playwright，以及按 `service/requirements.txt` 建 `service/.venv`、按 `web/package-lock.json` 执行 `npm ci`。产品没有 Python 锁文件，全新安装出的 Python 依赖版本可能和本次不同。

## 命令与退出码（正式运行）
```
CE_OUT=/workspace/clean-env-formal-out timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/clean-env-colleague-94d5e38/run.py
```
→ 退出码 **0**（accept-out/exit.txt）。时间 2026-12-11 03:21:38 → 03:21:54（上海时间）。

## 分项
| 步骤 | 结果 | 内容 |
|---|---|---|
| S0 | 4/4 | 输入包 SHA = fc410abf；输入包含 1 份报告 v1；目标数据目录事先不存在；工作树产品文件与 94d5e38 一致 |
| S1 | 7/7 | 新库为空；界面预览显示案号和输入包 SHA；确认导入后 1 案 1 报告 v1；恢复的审计前 12 行动作与输入包一致，逐行文本逐字节一致；确认导入新增 1 条 package.import（seq 13）；报告审计快照 = 输入包的 6、7 |
| S2 | 18/18 | 打开报告 v1；生成前「报告审计」列表为 #6、#7；预览不写审计；1 次 POST output-bundle 200；下载 ZIP 落盘；ZIP 摘要重算 = 响应头 X-Sha256 = 界面提示；4 个成员；manifest 成员摘要重算一致；DOCX 合法、有中文正文（334 个汉字）、python-docx 可打开；恰好新增 1 条 report.export（seq 14 = audit.json seq），库中该行与 audit.json line 逐字节一致；报告未重新生成 |
| S3 | 7/7 | 新上下文从首页重开：同一报告版本；列表 #6、#7、#14；#14 展开显示本次 DOCX 摘要和报告文档摘要；原有 #6、#7 文字与生成前相同；审计 GET 200，seq 6、7、14；只读查库无新增；重开阶段写请求 0 |
| 运行后 | 4/4 | 输入包未变；服务停止后审计 = 生成后审计；导入恢复的审计行仍在且未变；S3 写请求 0 |

## 本次产物与本次记录对照
- 本次下载 `report-output.zip`：59,995 字节，SHA-256 `65356a11d95742639079d5b3e933863cf4bf85ac5c84aeb41795f6b14b454b57`（从落盘字节重算）= 响应头 X-Sha256 = 界面提示「整体 SHA-256」。
- 本次 `report.docx`：39,270 字节，SHA-256 `5c8ab467abf7d0e18e13507bd4162b6d86eaa6bd854add110292b0a43eb01954` = ZIP 内 audit.json reason.documentSha256 = 重开后 #14 展开的 documentSha256。
- 报告文档摘要 `00f9f73e670ae7d6eff2eff873db0b8cb0313e410b2f7d8581dc495baaaacf1f`：report.json = 预览摘要 = audit.json reason.reportDocumentSha256 = #14 展开文本。
- 全局审计（只读）：1–12 为输入包审计；13 package.import（本次导入确认）；14 report.export（本次生成）。

## 网络摘要（共 568 条）
- GET 565，POST 3：S1 `intakes:preview` 200、S1 `intakes:commit` 200、S2 `output-bundle` 200。S3 重开阶段写请求 0。
- 按阶段：S1 173，S2 198，S3 197。
- 演示案 `CASE-2026-DEMO-LILY-MARY` 404 共 6 次，单独记载，不算中立大厅通过。
- 无响应 8 条，都是页面切换时的 `ERR_ABORTED`。外部请求 0，页面错误 0。

## 开发试跑（如实披露）
- 提交前，在候选工作树 `/workspace/mcis-clean-env-94d5e38`（HEAD 还是 94d5e38，工装文件未提交）试跑过一次：退出 0，36/36 + 4/4。试跑的 ZIP `a089e45c…`、DOCX `5fd39eda…`，新审计也是 seq 14。不算正式结果（dev-run-scratch/）。
- 试跑和正式运行的 DOCX 摘要不同。两者的 19 个部件内容逐字节相同，差别只在 DOCX 内部 zip 条目的打包时间（03:20:38 对 03:21:48）。这说明不能拿历史生成的摘要当新跑的期望。

## 未验
- 从全新机器安装依赖后运行：未验。
- 整包验收；上游航迹、双库交接、历史回执重跑（按派工不做）。
- 英文/PDF 输出；拒绝、故障、权限路径；生产构建；C# 核心；同事在他们自己机器上的实际运行。
- 截图 07 的可视区域从 #7 开始，#6 在列表内部滚动区之外；三条以 receipt.json 记录的列表文本为准。

## 文件
- accept-out/：正式运行的 receipt.json、network.json（Playwright 监听器记录的请求/响应，不是 Chrome 原始 NetLog）、截图 01–07、本次下载的 report-output.zip 和 report.docx、bundle-*.json、stdout/stderr、services.log、start/end/exit。
- source-export/：候选的 run.py、server.py、验收说明.md、name-status、identity-checks。
- dev-run-scratch/：试跑输出。
- 不含任何 SQLite 文件。
