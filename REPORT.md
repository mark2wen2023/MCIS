# W11 组合关口：案号传递 + 本地显示布局 + 真实保存/重启读回（Grokbot）

- 固定基线：`875ccc50b049fb24b82f6b0663f3f9476db1880e`
- 唯一候选：`candidate/w11-combined-gate` @ **`a80f62f8cccf308c406b97897a04af0d9307f1a0`**
- 候选上的提交（cherry-pick -x，全部干净应用，无冲突），见 source-export/commits.txt：
  - `9db441f` ← `3a169d5`：案号传递（已复核）
  - `760d2c6` ← `49bf8a5`：本地显示布局
  - `c998fdb` ← `94cc3a3`：混合时间稳定排序
  - `a80f62f8cccf308c406b97897a04af0d9307f1a0`：本次验收工装（只有 tests_acceptance/w11-combined-gate/）
- 相对基线的产品差异只有三个文件：`web/src/caseContext.ts`（+1/−1）、`web/src/ecfcDrafts/Graph.tsx` 和 `web/src/ecfcDrafts/layout.ts`（新增）。两组改动不重叠，案号与布局没有共同文件。完整差异见 source-export/candidate-vs-875ccc50.diff。
- 随布局提交带入的测试文件：`web/tests/ecfc-auto-layout.test.tsx`、`run-ecfc-auto-layout.sh`、`ecfc-auto-layout.browser.py`。其中的布局浏览器脚本本次没有运行。
- 没有改服务、权限/身份、契约、editor 存储、试用版、main、CI 和 3D。没有安装、合并或部署。

## 命令（候选根目录，150 s 外部超时）
`W11_GATE_OUT=<out> W11_SERVICE_PYTHON=<service venv>/bin/python MCIS_DOTNET=~/.dotnet/dotnet timeout --signal=TERM --kill-after=10s 150s <python-playwright venv>/bin/python tests_acceptance/w11-combined-gate/run.py`

| 项 | 退出码 |
|---|---|
| 组合浏览器流程（accept-out/） | **0**，41/41 |
| 布局与 ECFC 模型单测（unit/ecfc-auto-layout-and-model.txt） | 0（27 + 82 条断言） |
| 案号单测（unit/case-context.txt） | 0（34 条断言） |
| `tsc -b --noEmit`（unit/tsc.txt） | 0 |

## 唯一一条流程
- 环境：Chrome 156.0.8078.47 headless，`chromium_sandbox=True`；既有 Vite；真实 FastAPI 跑在 127.0.0.1，经真实 C# CLI（核心版本 mcis-ecfc-draft/1）；临时 SQLite 只预置一次虚构案 W11-GATE-FICTIONAL 和一条虚构证据 EV-901；没有 API 替身，也没有拦截 /api。
- 步骤：
  1. 从该案证据页 `#/evidence?case=W11-GATE-FICTIONAL` 进入，再经侧栏「ECFC 因果链」进入 ECFC 页。
  2. 填写合成草稿：主序列事件 N1→N2；条件 N3 放在泳道 −1，指向 N2；勾选来源 EV-901。
  3. 预览：实际调用核心，零写入。
  4. 改一次布局：按一次「自动布局（仅调整显示坐标）」。N3 从 x=160 移到 N2 所在列（x=450，位于其上方），N1 和 N2 不变。
  5. 勾选确认后显式保存一次，数据库计数变为 [1,1,1]。
  6. 停止服务，在同一个库上重启（新 PID）。
  7. 新开浏览器上下文，从同一案的证据页经侧栏再次进入 ECFC，界面显示「已读取保存版本 1。」。
  8. 再次预览，然后读审计摘要。
- 每一步都核对：URL 和头部都是 W11-GATE-FICTIONAL；所有带案号的 API 请求只指向该案；没有演示案请求；页脚 ONLINE。
- 草稿与证据：
  - 布局前后，节点和连线的标题（文字、泳道、时间）一致，表单值一致；布局操作零写入。
  - 保存请求里的 draft 等于最后一次预览的 draft；服务端读到的 draft 等于保存请求的 draft。
  - 证据表的行前后一致。
  - 核心没有给出 error 级问题，只有 W02/W03/W05 方法提示。
- 重启读回：revision 都是 1，digest 一致，draft 和 sources 一致，status 为 Draft、strength 为 ToBeVerified（同一待核版本），案号一致。
- 审计：界面只显示「版本 1 ·」；数据库 ecfc_draft_audit 只有一行（ecfc.draft.save）；两个阶段合计只有一次保存 POST。
- 全局：只有 GET、preview 和这一次 save；没有非 2xx 响应、page error 或外部请求。

## 布局是否保留（按现有设计如实记录，不作断言）
- 布局只是 Graph 组件的本地 state（`useState`），只改显示坐标。
- 保存的文档里没有布局或坐标字段：文档键为 caseId/digest/draft/origin/revision/saved*/sources/status/strength/validation，节点键里也没有坐标。
- 重启读回后，示意图回到输入顺序（N3 在 x=160），与布局后的坐标不同，自动布局按钮处于未按下状态。
- 结论：按现有设计，自动布局不随草稿保存，也不会在重启后保留。

## 披露
- 进入 ECFC 走的是侧栏，但入口的证据页是用 URL 直链打开的，没有走案件大厅。
- Vite HMR 的 WebSocket 是同源连接 127.0.0.1。

## 未验
原文关联、归档、另案写入、回放、真实数据、案件大厅入口、生产构建，以及布局浏览器脚本和 58/58 案号流程的单独重跑（按要求不重复）。
