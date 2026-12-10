# W10.2 再次交接 · 浏览器复验报告（固定产品 94d5e38）

结论：**待复核**。3/3 步浏览器通过，界面检查 20/20 通过（其中 S0 复用与输入包核对 4 项），运行后对两个 SQLite 只读（mode=ro）核查 6/6 通过，退出码 **0**。没有遇到缺 UI 的断点，产品也没有拒绝。
这次只做一个交接动作：DB1 网页再导出 → 空库 DB2 预览、确认、重开。**不是整包通过**，也没有重跑上一条完整流程。

## 版本与环境
- 固定产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（只读，未改）。
- 工装候选：`candidate/w102-rehandoff-94d5e38` @ `27a518be9d8e54a3fd5aa0751b8be7c27c5f2cd5`，只新增 `tests_acceptance/w102-rehandoff-browser/run.py`、`server.py`；其余树与 94d5e38 相同。父提交 `05b70a07341fef2835ab838d51321eb93c589ce7` 是第一次尝试的版本（见「第一次尝试」）。
- 浏览器：Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless，1440×1000。两套 FastAPI + Vite 只监听 127.0.0.1，`seed_demo=False`；无安装、无联网、无模型调用。
- 没有 `page.route` / `context.route`，没有拦截、替身，也没有用 API 或写库代替界面。外部请求 0，页面错误 0。
- 命令：`HO_OUT=<新空目录> HO_INPUT_PACKAGE=<60d1c5f 的 accept-out/source-case.mcase> HO_SOURCE_SEED=<c04d2ce 目标库目录> HO_SERVICE_PYTHON=<工作树>/service/.venv/bin/python timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w102-rehandoff-browser/run.py` → **0**。时间 2026-12-10 22:39:07 → 22:39:23（上海时间）。
- 退出语义：0 表示全部步骤完成、所有检查（含运行后只读核查）为真；1 表示有检查失败；2 表示停在某步或缺 UI。

## 输入与 DB1
- **固定输入包**：用 `git show 60d1c5f6bbcaba5cc49fa454e8d15d9b99a6299e:accept-out/source-case.mcase` 取出，SHA-256 `dca3539b43d4613983a08356e2132f13ce800cf6292e4110ab581c1fa769f2b8`，副本见 input/source-case.mcase。
- **DB1 = 复用，不是重建**：上一条 c04d2ce 正式运行的目标库目录还在。它当时就是通过网页「选择基础资料包→预览→确认」导入 dca3539b 得到的。工装把该目录逐字节复制成 DB1，复制件与原件哈希一致。原目录没有被任何服务打开，运行后再次哈希仍不变。
- DB1 只读核对：3 点，本地航迹回执 0，报告 1 份，导入历史 1 条；DB1 留存的原包 `_package_intake/source.mcase` 与固定输入包逐字节相同。
- DB2：全新空目录。SQLite 文件一律不入库。

## 分项
| 步骤 | 结果 | 内容 |
|---|---|---|
| S0 | 4/4（只读） | DB1 复制件等于原目录；3 点、0 本地回执、1 报告、1 导入历史；DB1 留存原包 = dca3539b；固定输入包摘要为 dca3539b，且与 DB1 留存原包相同 |
| S1 | 浏览器通过 7/7 | DB1 从首页进大厅，本案列 1 次 →「导出案件包」→ 新包 `db1-reexport.mcase`（27590 字节，SHA-256 `fc410abffb3b48733dc1218e53c10d4be5268c3bec3867dc364cfb1466eaa9b6`）。本地解包核对见下 |
| S2 | 浏览器通过 3/3 | DB2 大厅显示「暂无案件」→「选择基础资料包」→「上传并预览基础资料」：同案号、同新包 SHA，显示「1.3.0 受限工作记录归档」「航迹历史回执数（不激活）1」「已存报告版本数 1」→ 勾选 →「确认首次导入」→「已核验服务端导入回执」 |
| S3 | 浏览器通过 6/6 | DB2 从首页重开，本案列 1 次 → 航迹页 3 点与上一条逐列相同（UTC、SOG/COG、逐行来源 `CSV:EV-001:row:1..3`）→ 点「读取本船导入回执（只读）」，界面显示「这是只读归档历史，不是当前保存回执。不能核验或解除当前未知写入；请独立读取历史资料。」，该请求 HTTP 409，没有出现保存回执 →「独立读取本船归档历史」显示同摘要 `7c887b22…519f`、3 个原导入点 → 下载的历史 CSV（`ff2bee0a…acfc`）和导入说明 JSON（`611174c9…15a7`）与原件逐字节相同 → 报告页只有 1 个版本，为 `IMO 格式 · 中英双语 · v1 · Draft · RPT-fed4483300944b529989` |

### 新包分项（S1，本地解包核对；不比较整包 SHA）
- manifest `packageVersion=1.3.0`，`working-records/backup.v1.json` `version=2`。
- `history/artifacts/dca3539b43d4613983a08356e2132f13ce800cf6292e4110ab581c1fa769f2b8.bin` 与固定输入包逐字节相同。
- 以下三件与输入包对应成员逐字节相同：
  - `derived/tracks/SYN-V1.track.json`：`534d0d25b9ced639855e5ed0a14755443cd353c5a83a808d728f65b4c207e7e6`
  - `raw/track-imports/7c887b22…519f/source.csv`：`ff2bee0a8a89893968d1aa74595d7403c88d5bfd768ef8184e231afd6919acfc`
  - `raw/track-imports/7c887b22…519f/report.json`：`611174c943af5f0b58fea7fdf3009bc024921f9ea1b8a9cc19f74e36433a15a7`
- 包内 `audit/audit.jsonl` 含 report.export，记录的中文 PDF SHA-256 为 `921c401927cca5f396d63ec0fd9a1d47b4da6d3aca7aaff7b5636d11518f2f7d`。working-records 含报告 `RPT-fed4483300944b529989`。包内不含 PDF（合同不要求）；中文 PDF 单独保留在 60d1c5f 的 accept-out/source-report-zh.pdf。
- 包内审计的最后一条就是本次导出的 package.export。

### 整包 SHA 不作比较
本次新包 `fc410abf…a9b6` 和 Dot 的 `498d704e46eff922bf049395232f87095bd59f3b85e6898ca70d1dcaf5722e2a` 不同，和第一次尝试的 `0e1f432b…2ee` 也不同。按 Dot 7589197316 的清单，整包 SHA 本来就不比较：manifest 的 `lastModifiedAtUtc`（本次 2026-12-10T14:39:12Z）和包内 package.export 审计行每次导出都会变。Dot 的 DB1 是另外用 HTTP 导入的，审计内容也不同。固定的是输入包摘要和上面这些逐成员核对。

## 审计（按阶段，运行后只读）
- **导出阶段（S1，DB1）**：DB1 审计只多了 1 条，`seq 12 · 2026-12-10T14:39:12Z · package.export · SYN-W102-UI-001`。它由 `GET /api/v1/cases/SYN-W102-UI-001/export`（200）追加。这是一个 GET，所以写请求数量反映不出审计有没有写。
- **预览（S2）**：没有新增审计。DB2 审计等于包内审计序列，加上下面两个阶段的新行，中间没有别的。预览只是预览，导入在确认后才生效。
- **导入确认（S2）**：`seq 13 · 14:39:14Z · package.import`。
- **历史下载（S3）**：`seq 14/15 · 14:39:20Z · custody.access EV-001 / EV-002`，由界面「记录访问并下载」追加，这是产品设计。
- 预期的 ARCHIVE_HISTORY_ONLY 409 说明旧回执没有被激活，不是还原失败。
- 其他只读结果：DB2 `track_local_receipts`=0；DB2 的 3 个点文档与 DB1 完全相同；DB2 恰有 1 份报告；原 c04d2ce 目录在运行后不变。

## 网络摘要（Playwright 请求/响应记录，不是原始 NetLog）
- 共 560 条。写方法（POST）只有 2 条，都在 S2：`POST /api/v1/packages/intakes:preview` 200、`POST /api/v1/packages/intakes:commit` 200。
- 会写审计的 GET：
  - S1 `GET /api/v1/cases/SYN-W102-UI-001/export` 200（package.export）。
  - S3 两次 `GET …/archive-history/track-imports/<digest>/source|report` 200（custody.access）。
- 非 2xx：
  - 演示案 404 共 6 次（`GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY`：DB1 S1 2 次，DB2 S2 2 次、S3 2 次）。这是固定主线的已知问题，单独记载，不算中立大厅通过。
  - 预期的 `GET …/track-imports?vesselId=SYN-V1` 409 一次。
- 无响应 11 条，均为 DB2 开发模式页面切换时的 `net::ERR_ABORTED`，没有影响结果。外部请求 0。

## 第一次尝试（如实记录）
- 用工装 05b70a0（还没有加 Dot 清单里的检查）跑过一次，22:37:54 开始，输出在 attempt1-interrupted/。
- 脚本自身打印 exit 0、16/16，但外层 shell 包装在运行中被工具中断，没有写出 exit.txt 和 end.txt。所以那一次**不作为正式结果**，只列出文件清单和摘要。
- 之后按 7589197316 增加检查，提交为 27a518b，在新目录重新正式运行，即本报告的结果。

## 未验
- 整包不因此通过。
- DB2 再导出、英文和中英 PDF、DOCX、可追溯下载包：未验。
- 1.3.0 包的拒绝路径（篡改、缺依赖、超预算、重复导入同案号）：未验。
- 从空库直接网页导入 dca3539b 重建 DB1：没有做，因为原 DB1 仍在，按任务直接复用。
- 同船换版、重算、三维联动、W12：不在范围，未验。C# 核心本路径未调用，未验。生产构建、重复运行稳定性：未验。
- 没有碰 main、冻结分支、真实案件；没有合并、部署、远程 CI、模型调用。

## 文件
- accept-out/：exit.txt、start/end.txt、stdout/stderr、receipt.json、network.json、services.log、截图 01–07、新包 db1-reexport.mcase、DB2 下载的历史 CSV 与说明 JSON。
- input/source-case.mcase：固定输入包。
- source-export/：run.py、server.py、name-status.txt、identity-checks.txt。
- attempt1-interrupted/：第一次尝试的文件清单（SHA、字节数）、stdout 和开始时间。
- 全部是合成数据；不含 SQLite；home 路径已替换为 `~`。
