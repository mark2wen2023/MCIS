# W11 独立验收：候选 9cf3f89（中立大厅）— 原 r3 工装 39/39 通过，退出码 0；选案前案件详情请求为 0

**结论：待 Dot 复核。** 这是 W11「大厅进入 + 已保存草稿改一处再保存」这一项的结果；**不代表整包通过**。正式来源链接、归档仍未验，Dot 并行盘点的部分不在本报告范围。

- 授权：Mark 在 t143u 要求检查并接手 Dot 的派工；范围按 #106 评论 7483689980、7483727430、7579164783。
- 固定候选：`candidate/w11-neutral-lobby-20261207` @ **`9cf3f899f71244f306bb67f28db5b2f2ef73bccd`**，detached 工作树，未另开候选。
- 与 d994a104 的关系（source-export/identity-checks.txt）：d994a104 是 9cf3f89 的祖先（0）；`git diff --name-status` 只有 `web/src/Layout.tsx`、`web/src/main.tsx` 两个文件（5 行增、4 行删）；`web/package-lock.json` 相同（0）；`tests_acceptance/`、`service/`、`web/package.json` 相同（0）；除这两个文件外全部相同（0）。r3 工装 `run.py` 未改（source-export/run.py.r3-unchanged）。
- 没有改产品、r3 工装、锁文件，没有新安装、没有联网（只做了对本仓库的 git fetch/push）；复用 `service/.venv`、`web/node_modules`（新工作树软链，未提交）。没有碰 main、真实案件、4A、mcis-3d、yuehai-*、CI、e8d86bb；没有合并、部署、远程 CI、模型调用；服务只监听 127.0.0.1；Chrome 保留沙箱；全部为合成数据；证据里没有原始 NetLog。

## 命令与退出码
`W11_LOBBY_OUT=<新空目录> W11_SERVICE_PYTHON=<候选工作树>/service/.venv/bin/python MCIS_DOTNET=$HOME/.dotnet/dotnet timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w11-lobby-edit/run.py`
2026-12-10 16:26:37 → 16:26:53（上海时间）。**退出码 0**；stdout.json：`passed 39 / total 39`，failed 空，exception 无。150 s 足够，未改任何门槛。

## 分项结果
| 项 | 结果 |
|---|---|
| 预检（servicePython、viteEntry、dotnet、chrome） | 通过 |
| 准备（不计入验收）：经现有 ECFC 界面保存版本 1 | 成功，版本 1，计数 [0,0,0]→[1,1,1] |
| C# 核心（本机构建并运行） | 成功，保存请求拿到核心校验结果，版本 2 核心无 error 级问题 |
| 浏览器（Chrome 156.0.8078.47，`chromium_sandbox=True`，无 `--no-sandbox`） | 启动成功 |
| A1 首页→大厅（共 6 项检查） | 6/6 通过：跳到 `#/lobby`；头部「尚未选择」；页脚中立；列表恰一项；**「只请求本案」通过；「无演示案请求」通过**（r3 上这两项曾失败） |
| A2 点「进入案件 →」→证据页 | 全部通过（URL/头部案号、只请求本案、无演示案、页脚 ONLINE、落到证据页） |
| A3 侧栏 ECFC 读回版本 1 | 全部通过，进入零写入 |
| A4 编辑 | 通过，保存前零写入 |
| A5 保存一次 | 全部通过：恰一次 save POST、绑定版本 1 摘要、版本 1→2、摘要变化、只改节点 1 描述、服务端草稿等于请求、核心无 error |
| A6 重开读回 + 审计摘要 | 全部通过 |
| A7 查库 | 全部通过：计数 [1,2,2]；旧审计行逐字节不变；恰多一行审计（`ecfc.draft.save`、版本 2、requestId 等于该次保存、前后摘要 1→2、prevHash 接旧行 hash） |
| 全局 | 验收阶段只有 GET 和那一次 save；证据表不变；无页面错误；无外部请求；`defaultCaseRequests` 为空；非 2xx 请求为 0 |
逐项检查名与结果见 accept-out/receipt.json 的 `checks`（39 项，0 项失败）。

## 网络复核（原始 network.json，398 条，含无响应请求；network-recheck/）
口径：路径匹配 `/api/v<N>/cases/<任意案号>…` 记为案件详情/案级请求（含其下所有子端点）；`/api/v1/cases`（列表）不计。无响应指没有 status 的请求。脚本与结果：network-recheck/recheck.py、counts-per-phase.json、home-lobby-api-requests.txt。

| 阶段 | 全部请求 | API 请求 | 案件列表 | **案件详情/案级** | 其中无响应 |
|---|---|---|---|---|---|
| prep（准备，直接打开证据页，不计验收） | 197 | 22 | 0 | 22 | 1 |
| **A1-home-bootstrap（首页→大厅就绪）** | 177 | 2 | 2 | **0** | 0 |
| **A1-lobby（大厅就绪后）** | 0 | 0 | 0 | **0** | 0 |
| A2-enter-case（进案、ECFC 读回、编辑） | 19 | 19 | 0 | 19 | 1 |
| A5-save | 1 | 1 | 0 | 1 | 0 |
| A6-readback | 4 | 4 | 0 | 4 | 0 |
- 首页与大厅阶段的 API 请求只有 2 次 `GET /api/v1/cases`（200，案件列表）：2026-12-10T08:26:50.061Z、.062Z，事件时 URL `/#/lobby`。首页与大厅阶段无任何没有响应的请求。选案前案件详情请求数为 **0**（r3 @ d994a10 同一阶段是 2 次 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY` → 404）。
- 首页阶段另有 5 个路径含 `cases` 的请求（`/src/cases/*.ts(x)`，Vite 源码模块，200），不是 API。
- 整个 network.json 里没有响应的请求共 2 条，均为 `GET …/W11-LOBBY-FICTIONAL/ecfc/context`（prep 与 A2 各 1），已选案之后，被随后同址请求取代，与 r3 相同，不在选案前阶段。
- 本次运行里没有默认演示案号的任何请求。

## 未验
- 整包不因此通过：正式来源链接、归档（Dot 并行盘点）未验；没有重跑直链 41 项。
- 生产构建（非 StrictMode）下的行为、库里真有默认演示案时的行为、未知 hash 路由（如 `/#/nope`）的重定向：本工装不覆盖，未验。Dot 说明的 4 个隔离前端检查（合成替身）不计入本报告。
- 只在本机 Linux、一次运行（单次，未做重复稳定性测试）。
