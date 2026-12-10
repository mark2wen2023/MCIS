# W10.2 首次航迹导入 · 浏览器复验报告（固定产品 94d5e38）

结论：**待复核**。6/6 步浏览器通过，34/34 项界面检查通过；运行后对 SQLite 只读（mode=ro）核查 4/4 通过；退出码 **0**。
这是 W10.2「已登记合成船、无旧航迹、三点 UTC CSV 首次输入」这一条路径的用户操作视角复验，**不是整包通过**。

## 版本与环境
- 固定产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`（只读，未改产品代码、锁文件或阈值）。
- 工装候选：`candidate/w102-first-track-94d5e38` @ `2990d2900b8170792a0dd1c0b62a6a4df225109d`，相对 94d5e38 只新增 `tests_acceptance/w102-first-track-browser/run.py`、`server.py`；其余树与 94d5e38 相同（见 source-export/identity-checks.txt）。
- 合同：`contracts/W10.2-track-input.md`，blob `3574a42bb0f03f45040b7b652e29e42fd5f137ab`，55db0e9 与 94d5e38 两处完全相同。
- 浏览器：Google Chrome **157.0.8103.78**（`/opt/google/chrome/google-chrome`，本机已装，本次没有安装或升级；比此前记录的 156 新），`chromium_sandbox=True`，无 `--no-sandbox`，headless，1440×1000。
- 服务：FastAPI/uvicorn + Vite dev server，均只监听 127.0.0.1；全新空 SQLite（`seed_demo=False`）。复用已装 service/.venv 与 web/node_modules（软链），无安装、无联网、无模型调用。
- 没有 `page.route` / `context.route`，没有拦截、替身或 mock；没有用 API 调用或写库代替 UI 步骤。外部请求 0，页面错误 0。
- 命令：`W102_OUT=<新空目录> W102_SERVICE_PYTHON=<工作树>/service/.venv/bin/python timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w102-first-track-browser/run.py` → 0。2026-12-10 19:23:17 → 19:23:32（上海时间），150 s 足够。
- 退出语义：0 全部步骤完成且检查（含运行后只读核查）全真；1 有检查失败；2 停在某步/无 UI。

## 查重
- `dot/w102-utc-first-track-input` @ `55db0e9`（2026-11-12）是 94d5e38 的祖先，分支上没有更新的提交。
- 现有回执（tests_acceptance/W102/、logs/w102-*、web/tests/track-input-w102.browser.py）基线是 55db0e9 / 集成 7c1208d，不是 94d5e38；浏览器用 `--no-sandbox`；案件由 server.py 直接预建，页面直接 `goto #/track?case=...`，不是从首页进入；部分场景用了 `page.route`。三个条件都不满足，所以补跑完整路径。

## 合成输入
- 案件 `SYN-W102-UI-001`「Synthetic W10.2 first track UI recheck」，虚构演示，纪元 2026-01-01T08:30:00Z。
- 船舶 `SYN-V1`「Synthetic Vessel A (fictional)」。
- CSV `synthetic-w102-3pt.csv`，300 字节，CRLF，无 BOM，SHA-256 `ff2bee0a8a89893968d1aa74595d7403c88d5bfd768ef8184e231afd6919acfc`：
  1. 08:29:00Z，SOG **0** reported，COG 0，HDG 90 reported
  2. 08:30:00Z，SOG 5.5，COG **45.2** reported，HDG **511 unavailable**（艏向未知，COG 有效）
  3. 08:31:00.250Z，SOG 6.1，COG 47.8，HDG 48.5 reported
- 关于「未知艏向」的写法：按合同与 parser，只有 `hdgStatus=unavailable`（或整列省略）会存成 null 且允许保存；`hdgStatus=unknown` 会产生 NOT_EXACT_VALUE 阻断整批（parser.py 源码，本次**未在浏览器里试**）。本次用 `511,unavailable`。

## 分项（全部为真实浏览器 UI 操作）
| 步骤 | 结果 | 内容 |
|---|---|---|
| S1 | 浏览器通过 3/3 | 首页→大厅「暂无案件」，角色下拉选首席调查官，「＋ 新建案件」建合成案，回执含案号与名称 |
| S2 | 浏览器通过 2/2 | 侧栏「船舶参数」显示无船→「＋ 新增船舶」填编号与船名→「船舶已保存」 |
| S3 | 浏览器通过 11/11 | 侧栏「航迹设定」显示本船 0 点→打开导入面板→选船、选文件（本地 SHA 显示一致）、填来源和 UTC 依据→「服务端预览（不保存）」：3 行、已有 0 点、问题 0 项，文件 SHA 一致，3 行预览中第 1 点 SOG 0，第 2 点 HDG「不可用 / 未提供」（COG 45.2 未被拿来补）；未勾选确认前保存按钮禁用；预览阶段 commit 请求 0。预览挂着时在同一浏览器第二个标签页**从首页**进入本案：证据中心「暂无证据」，航迹页仍 0 点；回到第一标签页预览仍在 |
| S4 | 浏览器通过 5/5 | 勾选确认→点「确认保存本次航迹」**一次**→「已核对保存回执」：SYN-V1 · 3 点，原件 EV-001、说明 EV-002，摘要等于预览摘要 `7c887b22…519f`，原件 SHA 与本地一致，非重放；网络记录 commit POST 恰 1 次，HTTP 200 |
| S5 | 浏览器通过 10/10 | 关闭页面，新页面从首页→大厅（本案 1 条）→进入→「航迹设定」：3 个已存点 UTC、SOG/COG 与 CSV 一致，逐行来源 `CSV:EV-001:row:1..3`；点 1 详情 SOG 0 kn；点 2 详情 HDG「未提供」，COG 45.2 未被拿来补；点 3 HDG 48.5；浏览器刷新后 3 点相同；面板「读取本船导入回执（只读）」回执的摘要/SHA/证据号相同；「下载已保存 CSV 原件」与上传字节逐字节相同 |
| S6 | 浏览器通过 3/3 | 侧栏「证据中心」：EV-001 `synthetic-w102-3pt.csv` 只列 1 次；列表缩写 `ff2bee…acfc` 与本地一致；页面上完整 SHA-256 与本地 CSV 一致 |

运行后只读核查（服务停止后用 `file:…?mode=ro` 打开 SQLite，不写库）：
- evidence_items 恰 2 条（原 CSV + 导入记录），登记时间在确认点击之后；原件 sha256 等于上传字节。
- audit_events 5 条：case.create、vessel.create，然后在确认那一秒的 2×custody.register + 1×track.import；预览阶段没有审计。（审计时间精度为秒；预览“不落库”的主证据是 S3 第二标签页的界面检查与网络记录。）
- track_points 3 条：点 1 sogKn 0.0，点 2 hdgDeg null 且 cogDeg 45.2，source 为 `CSV:EV-001:row:n`。

## 观察（如实记录，不算通过项）
1. **演示案 404（单独记载，不能算中立大厅通过）**：94d5e38 每次从首页进大厅都请求 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` 并得到 404，每次 2 次，共 3 次进首页（S1、S3 第二标签页、S5）= **6 次**。这是 W11 在 9cf3f89 修的同一问题，94d5e38 不含该修复；本线不拼 W11。
2. 进入航迹页时，开发模式下首批 3 个 GET（case/vessels/tracks）出现 `net::ERR_ABORTED` 后重发（共 12 条），与 React StrictMode 开发双挂载一致，未影响结果；生产构建未验。
3. 已存航迹表在无点时显示「本页未开放导入」，但同一页上方有 W10.2 导入面板，文案与功能不一致（仅记录，不改产品）。
4. 已存点「来源类型记录」显示「未提供来源类型」，因为 W10.2 保存的点不写 provenance（合同：派生点不自动标为实测）。
5. 浏览器版本为 157.0.8103.78，不是此前记录的 156；本次没有安装或升级。
6. 正式运行前有 3 次未提交的开发运行：第 1 次因工装定位「目标船舶」用 get_by_label 精确匹配失败（标签里包含选项文本）而停在 S3，改成 label→select；之后加严 S6 的 SHA 检查，并加运行后只读核查。没改产品、没放宽检查。

## 未验
- 整包不因此通过；W10.2 合同「独立验收要求」中除本路径外的其余项目（坏日期/时区/乱序/重复/错案/单位/限额、lowerBound 与 102.2、权限与保密、回滚、竞态、响应丢失核查、关闭/切案/身份/Back 迟到隔离、案件包往返、1920 宽与键盘）本次均未验。
- `hdgStatus=unknown` 在浏览器里的阻断表现：未验（只读了源码）。
- 导入说明 JSON（EV-002）下载与内容：未验。
- 同船换版、实时重算、三维联动、W12 分析：不在范围，未验。
- C# 核心：本路径没有调用，未验。生产构建、重复运行稳定性：未验（单次正式运行）。
- 没有碰 main、C0、MCIS-3D、Skill、真实案件；没有合并、部署、远程 CI。

## 文件
- accept-out/：exit.txt、start/end.txt、stdout/stderr、receipt.json、network.json（Playwright 请求/响应记录，非原始 NetLog）、services.log、截图 01–09、上传的合成 CSV、浏览器下载的已保存 CSV。
- source-export/：run.py、server.py、name-status.txt、identity-checks.txt。
- 均为合成数据；路径中的 home 目录已替换为 `~`。
