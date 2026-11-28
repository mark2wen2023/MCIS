# W11 外壳与 ECFC 页案件上下文一致（Grokbot 前端候选）

- 产品基线：`875ccc50b049fb24b82f6b0663f3f9476db1880e`
- 候选：`candidate/w11-ecfc-case-context` @ `e9fe08e979b75831ca4bdfc0563c66b72faafe50`（修复提交 `3a169d5ef3aab6b0dd096d2e54c11cd6a4bc328d` 加验收工装提交）
- 相对基线的改动：4 个文件，+125/−2。
  - `web/src/caseContext.ts` 改 1 行：`CASE_CONTEXT_ROUTES` 加入 `'ecfc'`。这是唯一的产品改动。
  - `web/tests/case-context.test.ts` 改 1 行：路由列表加入 `'ecfc'`，断言从 30 条增至 34 条。
  - `tests_acceptance/w11-ecfc-case-context/{server.py,run.py}` 为新增的验收工装。
- 没有改 editor/storage（web/src/ecfcDrafts）、服务、权限/身份、契约、试用版、main、CI 和 3D。没有安装、合并或部署。

## 复用核查
- 所有本地分支和远端分支上的 `web/src/caseContext.ts` 都没有 `'ecfc'`；`git log --all -S"'ecfc'"` 在 caseContext 上也没有命中。没有可复用的同类修复。
- 机制：Layout 用 `caseForLocation` 读 ?case，侧栏用 `navigationForCase` 生成链接，二者都只认白名单里的路由。ecfc 不在白名单里，所以头部回落到演示案；从侧栏进入 ECFC 时会丢掉 ?case，回到证据页时仍是演示案。
- OFFLINE 由 Layout 对当前案件的 GET 失败直接驱动（`setOnline(false)`），不是健康检查。本次没有改 OFFLINE 的计算方式，只靠正确传递案号来消除。

## 命令与退出码（均加 150 s 外部超时）
| 项 | 退出码 |
|---|---|
| 候选 `run.py`，固定 SHA，真实服务 + 沙箱 Chrome（accept-out/） | **0**，58/58 |
| 同一工装对基线 875ccc5 前端（W11_WEB_ROOT 指向基线工作树，服务相同）（red-baseline-875ccc5/） | **1**，30 条失败 |
| 候选 `case-context.test.ts`（unit/case-context-green.txt） | 0，34 条断言 |
| 同一测试文件放到基线源码上运行（unit/case-context-red-baseline.txt） | 1 |
| 候选 `tsc -b --noEmit`（unit/tsc.txt） | 0 |

## 浏览器流程（候选，receipt.json）
- 环境：Chrome 156.0.8078.47 headless，`chromium_sandbox=True`；既有 Vite；真实 FastAPI 跑在 127.0.0.1；临时 SQLite 只预置一次虚构案 W11-CTX-A 和 W11-CTX-B；没有 API 替身。
- 步骤：
  1. A 证据页（直链）
  2. 侧栏进入 ECFC（编辑器正常渲染）
  3. 侧栏回到证据页
  4. 用 URL 切到 B 证据页
  5. 侧栏进入 ECFC
  6. 侧栏回到证据页
  7. 用 URL 回到 A 证据页
  8. 侧栏进入 ECFC
  9. 新开浏览器上下文，首次直链 `#/ecfc?case=W11-CTX-B`
- 每一步都核对：URL 案号、头部案号、该步全部带案号的 API 请求都指向同一个案；没有演示案请求；页脚显示 ONLINE；页面里不出现另一个案的案号。
- 全局核对：只有 GET 请求；全部表的行数前后一致（只读）；没有非 2xx 响应；没有 page error；外部请求 0 条。

## 基线对照（同一工装）
- 侧栏进入 ECFC 后，URL 变成 `/#/ecfc`（丢了 ?case），头部显示 CASE-2026-DEMO-LILY-MARY，页脚 OFFLINE，并对演示案发出多条 404 请求（案件、ecfc/context、evidence、conflicts 等）。
- 回到证据页后仍是演示案。
- 首次直链 `#/ecfc?case=W11-CTX-B` 时，头部读的是演示案并显示 OFFLINE，ECFC 本身请求的是 B。

## 披露
- 切换案件（A↔B）用的是 URL 直链，没有走案件大厅。
- Vite HMR 的 WebSocket 是同源连接 127.0.0.1。

## 未验
保存/预览/.NET、布局、原文关联、归档、回放、其他未在白名单里的路由、案件大厅切案、生产构建、移动端视口。
