# W11 补验 r3：只修验收脚本，保留产品隔案门禁（Grokbot）— 正式运行 exit 1：37/39 项通过，2 项（默认演示案请求）按门禁保持失败

**结论：待 Dot 复核。** 工装修复生效（大厅不再卡在页脚等待），完整 A1–A7 链路跑通；原门禁「不探测其他案」没有豁免，首页→大厅过程中的 2 次默认演示案请求仍然出现，所以 A1 的 2 项检查**失败**，整次运行退出码 1。**不能写成整包通过。**

- 授权：Mark 同意（t140u），范围按 Dot 在 #106 的评论 7469018954。
- 固定验收候选：`candidate/w11-lobby-edit-r3` @ **`d994a1043eab108da418967b13587f5299dd3a44`**，基于 `a61aa2c6a43484e452e7ee9b6b7e3be26dd81495`。
- 相对 a61aa2c 只改 `tests_acceptance/w11-lobby-edit/run.py`（+38/−10，见 source-export/）；相对 a80f62f 产品字节完全相同（`git diff --quiet a80f62f d994a10 -- . ':!tests_acceptance/w11-lobby-edit'` 退出 0）。
- 保留不动：`a61aa2c`、r2 证据 `evidence/w11-lobby-edit-grokbot-a61aa2c-r2` @ adc9208、更早的 fbd7942。
- 没有改产品、锁文件、服务、契约、旧脚本固定校验、W12、main、CI、3D（mcis-3d）、e8d86bb；没有新安装、没有联网（复用 r2 候选里的 `service/.venv` 与 `web/node_modules`，在新工作树里以软链指向，未提交）；没有真案、4A、模型、合并或部署；服务只监听 127.0.0.1；Chrome 保留沙箱；全部虚构数据，全新临时 SQLite。

## 工装改动（仅 run.py）
1. 大厅等待：不再等页脚 ONLINE。等 `#/lobby` hash + 标题「案件大厅」+ 唯一合成案号行就绪；A1 断言头部「尚未选择」、页脚处于中立（文本为「…」，既不是 ONLINE 也不是 OFFLINE）、列表恰一项。进案后（A2/A3）仍要求 URL/头部案号对齐且页脚 ONLINE。仍从首页 `/` 起步，不使用大厅直链。
2. 全程网络日志 `accept-out/network.json`：从准备阶段起（含首次导航前）记录每个请求与响应（时间 UTC 毫秒、阶段、事件发生时的 URL、方法、路径、状态/失败），不过滤、不拦截、不白名单。阶段：prep、A1-home-bootstrap（首次导航到大厅标题与案号行就绪）、A1-lobby、A2-enter-case（点击进案到 ECFC 读回、编辑）、A5-save、A6-readback。`receipt.json.defaultCaseRequests` 单列所有含默认演示案号的请求。
3. 停止点截图：Playwright 改为手动启停，失败路径在页面关闭前截图（本次未触发）。
4. 所有原有断言不变：只保存一次、版本 1→2、重开读回、旧审计行逐字节不变且仅新增一条匹配审计、验收阶段只有 GET 加一次 save、证据表不变、无页面错误和外部请求；「只请求本案」「无演示案请求」两项门禁原样保留。

## 命令与退出码
`W11_LOBBY_OUT=<新空目录> W11_SERVICE_PYTHON=/workspace/mcis-w11-lobby-edit-r3-cand/service/.venv/bin/python MCIS_DOTNET=$HOME/.dotnet/dotnet timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w11-lobby-edit/run.py`
2026-12-07 09:45:45 → 09:45:59（上海时间）；150 s 限制足够，未加长。**退出码 1**（语义：0 全过；1 有检查失败、运行完成；2 异常/停止）。stdout.json：`passed 37 / total 39`，exception 无。服务退出 -15/143 为运行结束后由工装 TERM 停止。

## 分项结果
| 项 | 结果 |
|---|---|
| 预检（servicePython、viteEntry、dotnet、chrome） | 全部存在，通过 |
| 准备（不计入验收）：经现有 ECFC 界面保存版本 1 | 成功：版本 1，节点 1 原值，计数 [0,0,0]→[1,1,1]，无 error 级问题 |
| C# 核心（`mcis-ecfc.sh` 在新工作树首次使用时本机构建并运行） | 成功：保存请求拿到核心校验结果，版本 2 核心无 error 级问题（W02/W03/W05 提示） |
| 浏览器启动（Chrome 156.0.8078.47，`chromium_sandbox=True`） | 成功 |
| A1 首页→大厅 | 跳到 `#/lobby`✓；头部「尚未选择」✓；页脚中立「…」✓；列表恰一项✓；**「只请求本案」✗、「无演示案请求」✗**（见下） |
| A2 点「进入案件 →」→证据页 | 全部通过：URL 与头部均为 W11-LOBBY-FICTIONAL，只请求本案，无演示案请求，页脚 ONLINE |
| A3 侧栏 ECFC 读回版本 1 | 全部通过；界面显示原值；进入零写入 |
| A4 编辑 | 通过：保存前零写入 |
| A5 保存一次 | 通过：恰一次 save POST、绑定版本 1 摘要、版本 1→2、摘要变化、只改节点 1 描述、服务端草稿等于请求、核心无 error |
| A6 重开读回 + 审计摘要 | 通过：版本 2 与新值；摘要版本 2/1 各一次 |
| A7 查库 | 通过：计数 [1,2,2]；旧审计行逐字节不变；恰多一行，`ecfc.draft.save` 版本 2，requestId 等于那次保存，前后摘要为版本 1→2，prevHash 接旧行 hash |
| 其余全局检查 | 通过：验收阶段只有 GET 和那一次 save；证据表不变；无页面错误、无外部请求 |

## 默认演示案请求（门禁失败，未豁免，原样记录）
`receipt.json.defaultCaseRequests` / `network.json`：
| 时间（UTC） | 自首次导航起 | 阶段 | 事件时 URL | 方法与路径 | 结果 |
|---|---|---|---|---|---|
| 2026-12-07T01:45:55.476Z | 8093 ms（按脚本起点） | A1-home-bootstrap | `/#/lobby` | GET `/api/v1/cases/CASE-2026-DEMO-LILY-MARY` | 404（响应 01:45:55.489Z） |
| 2026-12-07T01:45:55.477Z | 8094 ms | A1-home-bootstrap | `/#/lobby` | GET `/api/v1/cases/CASE-2026-DEMO-LILY-MARY` | 404（响应 01:45:55.489Z） |
- 同一阶段紧接着是 2 次 `GET /api/v1/cases`（200，大厅列表）。进案后（A2 起）所有案件范围请求只命名 W11-LOBBY-FICTIONAL。
- 只能证明：本库没有该演示案，没读到数据。不能据此断言存在泄露，也不能说其他环境安全（例如库里恰有该案时，大厅页脚/横幅会不会先读到它，未验）。没有加真案或演示案去试探。
- 另：`network.json` 里一条 `ecfc/context` 请求状态为 null（被后续同址请求/导航取代，无响应），无失败原因记录，不影响判定。

## 最小修复落点与回归判据（只建议，未改产品，未验证）
- 成因（读源码）：`web/src/main.tsx` 的 index 路由 `<Navigate to="/lobby" replace />` 渲染在 `Layout` 之内，首次渲染 `Layout` 时 `loc.pathname` 为 `/`；`web/src/Layout.tsx` 第 25 行 `onLobby = loc.pathname.endsWith('/lobby')` 在 `/` 上为 false，`caseId` 回落为 `CASE_ID`（`web/src/api.ts` 默认 `CASE-2026-DEMO-LILY-MARY`），第 29–47 行的 effect 因此发起 `GET /cases/<默认案>`；`<StrictMode>` 下开发模式 effect 执行两次，解释了 2 次请求。生产构建是否只有 1 次：未验。
- 最小落点：`web/src/Layout.tsx` 的 `onLobby`（或该 effect 的入口）把 index 路径 `/` 同样视为大厅（不发案件探测）；`main.tsx` 里 `path="*"` 的重定向落在同一机制上，同样需要覆盖。
- 回归判据：(1) 全新上下文打开 `/` 到大厅就绪，`/api/v1/cases/<任何案号>` 请求数为 0，只有 `GET /api/v1/cases`；(2) 对任意未知 hash 路由（如 `/#/nope`）重定向到大厅同理为 0；(3) 本工装 A1 的「只请求本案」「无演示案请求」转为通过，A2–A7 不变（总计 39/39，退出码 0）；(4) 大厅头部「尚未选择」、页脚中立「…」、进案后页脚 ONLINE 不变；(5) 在 web/tests 增加覆盖 `/` 与未知路由的单测。以上需要 Dot 授权后在隔离候选上做。

## 未验
- 整包：不因此通过。正式来源链接、归档、另案写入、回放、真实数据均未验；没有重跑已通过的直链 41 项。
- 默认案探测在生产构建下的次数、库里存在该案时的行为：未验。
- 默认案请求的修复：未做、未验证。
