# W16 接续：GISIS 本地准备件真浏览器验收（固定产品 94d5e38）

对应派工：#106 评论 7623760435（Dot，2026-12-11 22:33 Asia/Shanghai）。接单：#106 评论 7623859446（22:37 Asia/Shanghai）。
结论：**待复核**。正式运行 1 次，退出码 **0**，检查 43/43。只覆盖 GISIS 本地准备件这一条路径，**不是 W16 整包通过**。

## 查重
- #106 全部 320 条评论（4 页）中，提到 GISIS 或 W16 的只有本次派工 7623760435，没有更早的 W16 GISIS 回执。
- 远端没有 `evidence/*w16*` 分支。与 GISIS 有关的候选分支有 `candidate/w16-gisis-numeric-validation`（993942f0）和 `fix/gisis-stale-validation`（16f159be），都不是本项回执。
- 基线 94d5e38 已含所需界面：报告页 `#/report`（导航「15 国际格式报告」）右侧「GISIS 上报字段」面板，按钮为 JSON / CSV / 校验字段 / 校验并导出。

## 固定对象与工作树
- 产品：`94d5e38c926fda232bb987b60fa9145e4bcf01a7`，未改。
- 工作树：`/workspace/mcis-w16-gisis-94d5e38`，`git worktree add --detach … 94d5e38`。
- 工装分支：`candidate/w16-gisis-prep-94d5e38` @ `78a56faccc476f0e96321888e78952d895e509bd`，相对 94d5e38 只新增 `tests_acceptance/w16-gisis-prep-94d5e38/run.py`、`server.py`。产品文件 diff 为 0（identity-checks.txt）。
- `git status`：只有 `?? service/.venv`（依赖软链接，未被忽略规则覆盖）。
- 依赖：`service/.venv`、`web/node_modules` 软链接到 `/workspace/mcis-w11-lobby-edit-cand` 下已有依赖；没有安装，除 git 外没有联网。
- 夹具：仓库内置合成演示种子 `service/mcis_service/seed/lily_mary.py`（`CASE-2026-DEMO-LILY-MARY`，isFictionalDemo=true）。服务以 `seed_demo=True` 在工装新建的临时数据目录启动，没有复制旧库。W16 测试（`service/tests/test_reports_w16.py` 等）用的也是这个合成案。
- 仓库内已有的 W16 相关脚本：`tests_acceptance/W162/browser_real.py`、`web/tests/report-session-w162.browser.py`（访问边界），本次没有改动，也没有使用。

## 版本与环境
- 工装 Python 3.13.5（`/workspace/w17-pyplaywright-venv`，Playwright 1.65.2）；服务 Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0；Node v24.22.3；Vite 8.3.8；Google Chrome 157.0.8103.78；Linux 6.12.115+ x86_64。
- Chrome `chromium_sandbox=True`，没有 `--no-sandbox`，headless，1440×1000。后端和 Vite 只监听 127.0.0.1。
- 所有 GISIS 动作都是真实界面点击或输入。没有 route/拦截/替身，没有用 API 或写库代替界面。SQLite 只在步骤之间和停服后以 `mode=ro` 读取。
- 网络记录是 Playwright 请求/响应事件的精简摘要（`formal-out/network-api-summary.json`），不是原始 NetLog。外部请求 0，页面错误 0。

## 命令与退出码（正式运行）
```
cd /workspace/mcis-w16-gisis-94d5e38/tests_acceptance/w16-gisis-prep-94d5e38
W16_OUT=/workspace/mcis-w16-gisis-job/formal timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B run.py < /dev/null
exit 0
```
正式运行时间：2026-12-11 22:40:52 – 22:41:09（Asia/Shanghai）。步骤日志见 `formal-out/steps.log`。

## 逐项结果
### 1. 打开合成案 GISIS 字段准备页 —— 通过
- 路径：首页案件大厅 → 角色切到首席调查官（LeadInvestigator）→ 「进入案件」→ 导航「国际格式报告」。页面通过 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY/gisis` 读取字段，服务返回 200。
- 界面共 25 个字段，与服务返回的数量、顺序、值、缺失标记、必填标记、来源文字逐项一致。
- 已知字段 14 个，例如 Lily/Mary 的 IMO 号 9900101 / 9900202、船名、船旗国、船舶类型、涉事船舶数 2、事故时间 2026-05-18T06:24:00Z、纬度 21.796667、经度 113.7、事件类型 Collision、严重程度 Very serious marine casualty。
- 缺失字段 11 个，界面标「缺数据 / Missing data · null」：两船总吨、事发水域类型、死亡/失踪/受伤人数、是否污染、污染说明、船舶灭失、调查国、报告状态。其中必填但缺失的是事发水域类型和调查国。
- 来源说明：每个字段显示「来源：…」；面板顶部写明「GISIS 本地准备字段，未向 IMO 提交；虚构示例 / Fictional；不作责任认定」；映射栏显示通函条目与「完全对应 / 部分对应 / 无对应 / 待核」。
- 打开并读取准备页后，本案没有新增审计行。
- 截图：`formal-out/01-gisis-prep-open.png`、`02-gisis-panel.png`；字段表 `formal-out/ui-fields.json`；服务返回 `formal-out/service-get-gisis-bodies.json`。

### 2. 「校验并导出」 —— 校验拒绝通过；校验后 JSON 通过；校验后 CSV 为「UI 未验」
- 拒绝：字段保持原样点「校验并导出」，`POST …/gisis:validate`（export=true, format=json）返回 **422** `report_gisis_validation_failed`，共 4 项：两船 IMO 号校验位不符、locationCategory 缺数据、investigatingState 缺数据。界面显示「校验未通过（4 项）」。**浏览器没有产生下载**（下载事件只有后续 4 次成功导出）。审计 #57 validate valid=false，#58 export_rejected（validated=false），没有 export 行。截图 `03`、`04`。
- 补为合法值：在界面把 Lily IMO 改为 9900100，Mary IMO 改为 9900203，事发水域类型选 Open sea，调查国填「示例调查国（虚构）」。再点「校验并导出」，返回 200，页面提示「GISIS 字段校验通过并已导出。」，下载 1 个 JSON。截图 `05`、`06`。
- 下载原件与 SHA-256（独立重算）：
  - `downloads/validated-export.json`（15428 字节）`5807aa240af1d085cc0febb21360b23152143a597ff5448469c1b6953faa5c76` = 审计 **#60** `report.gisis.export` format=json **validated=true** 的 sha256。文件内 4 个修正字段的来源标为 `request.values.… (Investigator temporary input …)`。
  - `downloads/plain-export.json`（15083 字节）`1437a85bdb9193795669bfd8fda3e0781e9406be516d626c8415cbf81c647071` = 审计 **#61** format=json **validated=false**。
  - `downloads/plain-export.csv`（11507 字节）`f90d354dbec551abb842062f0731df355f7398315601ed91fb7bc12b3898aaf7` = 审计 **#62** format=csv **validated=false**。
  - 三个文件的 SHA-256 也都等于各自响应头 `X-Sha256`。
- **校验后 CSV：UI 未验。**「校验并导出」在界面固定按 JSON 导出（`gisisValidateExport` 默认 format='json'），面板没有选择校验后 CSV 的控件。CSV 只能用普通「CSV」按钮下载，属于未经校验的普通导出（validated=false）。本次没有用接口代替界面去取校验后 CSV。
- 普通 JSON/CSV 按已登记案件字段导出：普通 JSON 中 Lily IMO 仍为 9900101、调查国和水域类型仍为 null，说明界面临时修正没有写回案件。

### 3. 新建 Chrome 会话重开 —— 通过
- 关闭第一个浏览器上下文，新建上下文（新会话），从首页重新走同样路径打开准备页。截图 `08`、`09`。
- 重开只发出 GET 请求，本案审计**没有新增**任何行：普通字段读取不写审计。
- 重开后字段与第一次打开完全相同，仍是原始登记值。
- 在新会话点普通「CSV」按钮（`GET …/gisis/export?format=csv`）：下载 `downloads/reopen-plain-export.csv`，SHA-256 `f90d354d…aaf7`，审计新增 **#63** `report.gisis.export` validated=false，sha256 相同。说明独立导出 GET 会记审计，不能把所有 GET 都当成零写入。截图 `10`。
- `validated: true` 的准备件只有 #60 对应的 validated-export.json；#61、#62、#63 都是 validated=false 的普通导出。
- 没有访问或提交到 IMO GISIS。

## 观察（不是本轮判定项）
- 页面底部「报告审计」面板显示「暂无报告审计记录」：该面板按报告读取审计，GISIS 操作的 reportId 为空，且本案没有生成报告。因此 GISIS 审计只能从数据库只读读取对账（`formal-out/audit-this-case.json`）。
- 历史记录中提到的演示案 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` 404，本次运行中该请求返回 200。

## 试跑记录（非正式）
- trial1 退出码 2：工装等待 URL 含 `?case=`，而实际地址是 `#/report`，超时停下；页面当时已打开 GISIS 面板。是工装问题，已修正等待条件。
- trial2 退出码 1，40/43：工装用 Playwright 读取附件响应体，得到 0 字节，导致 3 项「下载 = 响应体摘要」失败；下载文件与 X-Sha256、审计摘要均一致。改为核对 X-Sha256 响应头。
- trial3 退出码 0，43/43（提交工装前）。
- 三次试跑的步骤日志在 `trials/`。

## 未验
- 校验后 CSV（界面未提供）。
- 从全新机器安装依赖；同事在自己机器上运行。
- 「校验字段」按钮（只校验不导出）本次没有点击。
- W16 整包。

## 证据文件
- `formal-out/`：截图、步骤日志、退出码、下载原件、`downloads.sha256`、精简 receipt、本案审计、服务 GET /gisis 返回、界面字段表、API 请求摘要。
- `harness/`：run.py、server.py（与候选 78a56fa 相同）。
- `identity-checks.txt`；`trials/`。
- 不含数据库、凭据、原始 NetLog。
