# W11 候选生产构建补验（Dot #106 派工 7641418624）

结论：**待 Dot 复核**。产品候选 `candidate/w11-lobby-no-default-case-20261212` @ **`ab9cf9ff46feea88fee5e441035320c5900355d2`** 未改（构建和运行前后 HEAD 相同，已跟踪文件无改动，远程候选仍为 ab9cf9f；见 identity-and-prior-receipts.txt）。
只补先前未验的生产构建（`npm run build` + `vite preview`），没有重跑 Vite 开发模式的 17/17。
生产构建 exit **0**；正式浏览器运行 1 次，exit **0**，检查 **19/19**。只覆盖「生产页面首次进大厅 → 选案前零案级请求 → 选择合成 B → 正常进入」，**不是整包通过**。

## 已有回执检查
- 远程 evidence 分支中提到 ab9cf9f 的只有 `evidence/w11-lobby-no-default-case-grokbot-ab9cf9f`（202432bf）和 `evidence/w11-lobby-pure-synthetic-select-grokbot-ab9cf9f`（b637d733），两者都把「生产构建（vite build + preview）下的行为」列为未验。
- #106 在派工 7641418624 之后、开跑前没有其他评论。
- 结论：没有同 SHA、同条件（生产构建）的已有回执，因此本次实跑。

## 构建
- 用已有 `web/node_modules`（软链到 /workspace/mcis-w11-lobby-edit-cand/web/node_modules），没有安装，除 git 外没有联网。
- 命令（/workspace/mcis-w11-nodefault-cand/web，2026-12-12 09:46:10–09:46:12 北京时间）：
```
timeout --signal=TERM --kill-after=10s 150s npm run build < /dev/null   # exit 0
```
- `npm run build` = `tsc -b && vite build`，Vite 8.3.8，766 modules。产物：dist/index.html、dist/assets/index-CwmIL_Ij.js（1,856.40 kB，仅体积告警）、dist/assets/index-D5reRpCB.css。sha256 见 build/dist-sha256.txt，日志见 build/build.log。
- dist/ 被 git 忽略；tsc 的 tsbuildinfo 写在 node_modules/.tmp 内。

## 运行环境
- Linux 6.12.115+ x86_64；Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless 1440×1000。
- 服务 Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0；Node v24.22.3；工装 Playwright 1.65.2。
- 前端：`node node_modules/vite/bin/vite.js preview`（服务 web/dist），后端：真实本地 FastAPI；两者只监听 127.0.0.1，/api 由 preview 代理到后端。
- 页面确实来自生产构建：返回的 index 引用带哈希的 `/assets/index-CwmIL_Ij.js`；没有加载 /@vite/client、/src/、react-refresh 等开发资源；工装另取一次该 bundle，sha256 与 dist 一致（917dd39b…59c8）。选案前只有 4 个请求：文档 /、bundle、css、列表 API。
- 无 route/拦截/替身；浏览器工装不直接调 API。新浏览器上下文（导航前 cookies 0）。监听在首次导航前挂上。
- 网络记录是 Playwright 请求/响应事件，不是原始 NetLog；原始 NetLog 未采集。证据中没有 SQLite。
- 工装由 b637d733 的 harness 改来，server.py 完全相同；run.py 只把 Vite dev 换成 `vite preview`，并加了两项「确实是生产构建」的检查（diff 可由对照 b637d733 的 harness/run.py 得到）。

## 夹具（沿用 b637d733 的纯合成夹具）
- 新建临时数据目录，`seed_demo=False` 启动，内置种子块（lily_mary、haili5、yangze22）整体不执行。
- `CASE-2026-DEMO-LILY-MARY`：仓内 `service/mcis_service/seed/lily_mary.py` 的 `seed()`，文件头注明全部虚构（isFictionalDemo = true）。
- `CASE-2026-SYNTH-LILY-MARY-B`：复制 `lily_mary.case_doc()` 案件字段，改案号、标题，`isFictionalDemo=True`；只有案件记录。
- 启动时记录库内案件行（formal-out/fixture-manifest.json）：恰好上述 2 案，均 `isFictionalDemo: true`。
- 大厅列出 2 案，标签均为「虚构演示」，页面文字不含「非虚构案件」。两张截图已查看，没有非虚构案件。

## 运行命令与退出码
正式运行 1 次（2026-12-12 09:46:46–09:46:56 北京时间），没有试跑：
```
W11ND_ROOT=/workspace/mcis-w11-nodefault-cand W11ND_LABEL=formal-production W11ND_OUT=/workspace/mcis-w11-prod-build-job/formal timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-prod-build-job/harness/run.py < /dev/null   # exit 0
```

## 分阶段请求摘要（正式运行）
| 阶段 | 全部请求 | API 请求 | 案件详情（案级）请求 |
|---|---|---|---|
| 选案前：首次打开 `/` → `/#/lobby`，头部「案件大厅 尚未选择」，「共 2 个案件」 | 4（文档、bundle、css、列表） | 1 × `GET /api/v1/cases`（列表） | **0** |
| 选案后：点击 `CASE-2026-SYNTH-LILY-MARY-B` 的「进入案件 →」 | 8 | 8 | **8，全部是 CASE-2026-SYNTH-LILY-MARY-B，全部 200**；默认案 0，非虚构案 0 |

- 选案后 8 个请求：access-policy、案件详情 ×2、evidence、custody:verify-chain、timeline、conflicts、tracks。URL `/#/evidence?case=CASE-2026-SYNTH-LILY-MARY-B`，头部「当前案件 CASE-2026-SYNTH-LILY-MARY-B …」，左侧「示例数据（虚构）」，证据中心正常显示。
- 与开发模式对照：开发模式选案前列 2 次列表、选案后 15 个案级请求；生产构建分别为 1 次和 8 次，与开发模式 React StrictMode 双执行的差别一致。
- 记录缺口：选案前的 `GET /`、css 和 `GET /api/v1/cases` 三条请求，Playwright 没有记录到响应状态（receipt 中为 null，phases.txt 写作 not-captured；汇总里显示为 no-response），也没有 requestfailed。开发模式补证中 `GET /` 同样没有记录到状态。列表请求是否成功，以页面表现为旁证：大厅显示「共 2 个案件」并列出两个虚构案。这三条的 HTTP 状态码本身未记录。
- 页面错误 0，外部请求 0，选案后无 4xx/5xx。
- 明细：formal-out/phases.txt；计数：formal-out/counts-per-phase.json；完整记录：formal-out/receipt.json。

## 未验
- 选案前列表请求的 HTTP 状态码（见上，未记录到）。
- `/#/lobby/` 尾斜杠；「基本档案 / 文字编辑 →」入口进案；点击 Lily/Mary 默认演示案进入。
- 第二个虚构案只有案件记录，其内容为空；本次只验证进入并加载所选案件。
- 权限或越权（按派工不在范围）；AIS 专门回归；重复稳定性（正式 1 次）；其他浏览器。
- 整包。
