# W7 历史列表登记文案：记录

- 派工：#106 评论 7643231968（2026-12-12 11:17 北京时间）
- 记录时间：2026-12-12 11:30（北京时间，UTC+8）
- 结论：**同版本没有已有修正。已在独立候选只改历史列表一处展示标签「发出」→「登记」；正常页面真实浏览器读回：base 显示「发出」，候选显示「登记」，同一轮次的登记时间、期限、关闭标记不变。候选提交只在本地，未推送。未发评论，未写表格。**

## 1. 是否已有修正

- #106：只读 API 拉取全部 343 条评论（最后一条 7643231968），快照 `issue106-comments-snapshot.json`。检索「历史列表」「· 发出」「RecommendationsPage.tsx:27/28」等，只有派工 7643231968 本身提到历史列表，没有修正回执。
- 远程：`git ls-remote origin` 共 836 个 ref（含 157 个 refs/pull/*/merge，这些 merge ref 本地没有对象，未检查）。远程 heads 全部在本地有对象。
- 以 b2ecb50 为祖先的 ref 共 5 个（含 b2ecb50 自身）：1f329c3、0092734、c81b8c2、8379c8b4，全部仍是「· 发出 {toLocal(r.openedUtc)}」。
- 所有本地与远程分支（refs/heads、refs/remotes）的 `web/src/pages/RecommendationsPage.tsx` 中含 openedUtc 的历史行，没有任何一个不是「发出」。`git log --all -S` 显示「· 发出」自初始导入 ddb9dffa 起未变过。
- origin/main = 94d5e38c926fda232bb987b60fa9145e4bcf01a7，同样是「发出」。b2ecb50 不是 main 的祖先。
- 历史证据：/workspace/mcis-w7-deadline-report、/workspace/mcis-w7-deadline-b2ecb50-job 中没有涉及该标签的修正。

## 2. base / head 与最小 diff

- base：`b2ecb50b32b721c9f171b74ecd576691c0048b94`
- head：`a64b2cf2d727de23bbf6f7eaa013f44ed1c0be68`，本地分支 `candidate/w7-history-registered-label-20261212`（worktree /workspace/mcis-w7-history-label-cand），未推送
- base worktree：/workspace/mcis-w7-history-label-base（detached b2ecb50）
- 行号说明：派工写的是 RecommendationsPage.tsx:280；在 b2ecb50 中「发出 {toLocal(r.openedUtc)}」实际在**第 279 行**，第 280 行是关闭/剩余天数那一行。改的就是历史列表这一处。

```diff
diff --git a/web/src/pages/RecommendationsPage.tsx b/web/src/pages/RecommendationsPage.tsx
index acc6a5f9..ea9ffa16 100644
--- a/web/src/pages/RecommendationsPage.tsx
+++ b/web/src/pages/RecommendationsPage.tsx
@@ -276,7 +276,7 @@ function ConsultationTable({ rounds }: { rounds: ConsultationRound[] }) {
       <div style={{ padding: '8px 10px' }}>
         {rounds.map((r) => (
           <div key={r.roundNo} className="p6-note">
-            第 {r.roundNo} 轮 · {r.draftVersion} · 发出 {toLocal(r.openedUtc)} · 期限 {toLocal(r.deadlineUtc)}
+            第 {r.roundNo} 轮 · {r.draftVersion} · 登记 {toLocal(r.openedUtc)} · 期限 {toLocal(r.deadlineUtc)}
             {r.isClosed ? ' · 已关闭' : ` · 剩余 ${r.daysRemaining} 天${r.allReplied ? ' · 各方均已回复' : ''}`}
           </div>
         ))}
```
1 file changed, 1 insertion(+), 1 deletion(-)。字段、审计历史、发送、期限逻辑未改。

## 3. 夹具准备（如实说明）

- 11 月 25 日那次运行的 SQLite 在临时目录里，已经不存在，所以没有可直接复用的既有数据库。
- 重新按既有纯合成轮次的同一套数据准备：案 SYN-W7-CHROMIUM-DEADLINE（isFictionalDemo=true），第 1 轮 SYN-DEADLINE-1 默认 30 天，第 2 轮 SYN-DEADLINE-2 标记商定 45 天，两轮各登记一条合成回复并关闭。payload 与 0092734 工装的数据一致。
- **准备方式是官方回环 HTTP 接口**（脚本 `prep_fixture.py`），不是界面操作。这只是夹具准备，不是读回结果。
- 服务 `MCIS_SEED_DEMO=0`，只监听 127.0.0.1；案件列表只有 SYN-W7-CHROMIUM-DEADLINE 一个案。
- 准备结果：openedUtc 2026-12-12T03:27:56Z（北京时间 11:27）；期限 2027-01-11T03:27:56Z（30 天）、2027-01-26T03:27:56Z（45 天）；两轮 isClosed=true；审计 open 记录「（默认 30 天）」「（标记商定 45 天）」，共 6 条。见 `logs/prep-record.json`。
- 同一份数据目录分别复制给 base 和候选，两边读的是同一轮次。

## 4. 读回方式

- 真实浏览器正常页面：打开 `/#/recs?case=SYN-W7-CHROMIUM-DEADLINE`，选择角色「首席调查员（LeadInvestigator）」，读取页面上征求意见区的历史列表（.w7-consultation .p6-note）和「选择轮次」下拉项，然后截图。读回过程没有写入（POST/PUT/PATCH/DELETE 为 0），没有拦截或 mock，没有非本源请求。
- Google Chrome **157.0.8103.78**，headless，`chromium_sandbox=True`；运行中检查 Chrome 进程参数，没有 `--no-sandbox`。Python Playwright 1.65.2（/workspace/w17-pyplaywright-venv）。没有使用产品树里带 --no-sandbox 的 consultation_browser.py。
- Vite 与 FastAPI 只监听 127.0.0.1（ss 输出见 json）；`MCIS_SEED_DEMO=0`。
- 依赖都是现成的：node_modules 来自 /workspace/mcis-w11-lobby-edit-cand/web/node_modules（Vite 8.3.8、React 19.3.1），服务 Python 来自 /workspace/mcis-w11-nodefault-cand/service/.venv（Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0）。原来 W7 工装引用的 /workspace/mcis-w17-871db66/web/node_modules 已不存在。没有安装，没有联网补依赖。

## 5. 命令与退出码

| 步骤 | 命令 | 退出码 |
|---|---|---|
| 夹具准备 | `timeout --signal=TERM --kill-after=10s 150s python3 -B prep_fixture.py /workspace/mcis-w7-history-label-base/service /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python …/local-fixture/data` | 0 |
| base 读回 | `timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B readback.py base /workspace/mcis-w7-history-label-base /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python logs/readback-base.json` | 0 |
| 候选读回 | `timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B readback.py candidate /workspace/mcis-w7-history-label-cand /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python logs/readback-candidate.json` | 0 |
| tsc -b（base / 候选） | `node node_modules/typescript/bin/tsc -b` | 0 / 0 |
| oxlint RecommendationsPage.tsx（base / 候选） | `node node_modules/oxlint/bin/oxlint src/pages/RecommendationsPage.tsx` | 0 / 0，无输出 |

读回脚本只负责采集和截图，没有断言；对比是事后按采集到的原文做的。

## 6. 读回原文

base（b2ecb50，RecommendationsPage.tsx blob acc6a5f9）：
```
第 1 轮 · SYN-DEADLINE-1 · 发出 12-12 11:27 · 期限 01-11 11:27 · 已关闭
第 2 轮 · SYN-DEADLINE-2 · 发出 12-12 11:27 · 期限 01-26 11:27 · 已关闭
```
候选（a64b2cf2，blob ea9ffa16）：
```
第 1 轮 · SYN-DEADLINE-1 · 登记 12-12 11:27 · 期限 01-11 11:27 · 已关闭
第 2 轮 · SYN-DEADLINE-2 · 登记 12-12 11:27 · 期限 01-26 11:27 · 已关闭
```
两边第三行说明文字相同：「MSC.255(84) 第 13 章：草案征求意见默认 30 天；非“采纳”的处理须写反馈理由。」
「选择轮次」下拉两边相同：「第 1 轮 · SYN-DEADLINE-1 · 已关闭」「第 2 轮 · SYN-DEADLINE-2 · 已关闭」。
对比：只有「发出」变成「登记」；登记时间 12-12 11:27、期限 01-11 11:27 / 01-26 11:27、「已关闭」两边一致（时间为北京时间显示）。

## 7. 截图

- screenshots/base-01-full.png、base-02-history.png（历史列表裁剪，显示「发出」）、base-03-consultation-panel.png
- screenshots/candidate-01-full.png、candidate-02-history.png（历史列表裁剪，显示「登记」）、candidate-03-consultation-panel.png
- 日志：logs/readback-base.json、logs/readback-candidate.json、logs/*.exit、logs/prep-record.json、runs/*/api.log、runs/*/web.log
- SQLite 只留在本地 /workspace/mcis-w7-history-label-localdb/，不在本证据目录。

## 8. 通过范围

- 仅限：b2ecb50 → a64b2cf2 这一处历史列表展示标签；在既有纯合成两轮（均已关闭，默认 30 天 / 标记商定 45 天）的正常页面读回中，候选显示「登记」，时间值、期限、关闭标记与 base 一致。
- 不代表 W7 整包，也不代表合并或部署。

## 9. 未验

- 未关闭轮次的历史行（「剩余 N 天」「各方均已回复」分支）：夹具两轮都已关闭，未验。
- 审计历史内容、发送行为、期限计算：源码 diff 显示未改，但没有单独跑审计或流程核对；本次没有重跑完整流程。
- 准备夹具用的是接口，不是界面登记；读回本身是真实浏览器正常页面。
- Firefox / WebKit、headed、其他分辨率、main 94d5e38：未验。
- 远程 refs/pull/*/merge 未检查（本地无对象）。

## 10. 边界

未推送任何分支；未发 #106 评论；未写表格；未改 main；未合并、未部署；未触发远程 CI；未接真实数据；未调用模型。
