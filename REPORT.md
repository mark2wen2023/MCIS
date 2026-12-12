# W11 大厅最小修复候选：用户选案前不自动加载默认案（Dot #106 派工 7640030121）

结论：**待 Dot 复核**。候选 `candidate/w11-lobby-no-default-case-20261212` @ **`ab9cf9ff46feea88fee5e441035320c5900355d2`**，基线 main `94d5e38c926fda232bb987b60fa9145e4bcf01a7`。正式运行 1 次，退出码 **0**，检查全部通过。只覆盖「W11 大厅在用户选案前不自动请求案件详情」这一项的正常页面使用，**不是整包通过**。

- 派工：#106 评论 7640030121（2026-12-12 08:28 Asia/Shanghai）。接单：#106 评论 7640249875（08:38 Asia/Shanghai）。
- 开工时远程 main = `94d5e38c926fda232bb987b60fa9145e4bcf01a7`，与派工一致，**无新提交**。
- 历史候选 9cf3f89 只作参考：未 merge、未 cherry-pick（identity-checks.txt：9cf3f89 不是本候选的祖先）。

## 修改（逐文件 diff 见 source-export/94d5e38..ab9cf9f.diff）
只改 2 个前端文件，共 5 行增、4 行删：
- `web/src/main.tsx`：把首页（index）和 `*` 到 `/lobby` 的 `<Navigate>` 从 Layout 父路由内移到 `<Routes>` 直属，使 `/` 等中立 URL 在重定向前不再挂载 Layout。
- `web/src/Layout.tsx`：大厅判断由 `loc.pathname.endsWith('/lobby')` 改为 `useMatch('/lobby') !== null`。
- 后端 `service/`、其余 `web/`（含 LobbyPage、caseContext、AIS 相关 trackInput/TrackPage/tracks）、CSS、导入文案、GISIS、CI 均未改（identity-checks.txt 中 git diff --quiet 退出码 0）。
- `tsc -b` 类型检查退出码 0。

## 环境
- Linux 6.12.115+ x86_64；Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless 1440×1000。
- 服务 Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0；Node v24.22.3；Vite 8.3.8（dev server）；工装 Python 3.13.5 + Playwright 1.65.2（/workspace/w17-pyplaywright-venv）。
- 依赖复用 /workspace/mcis-w11-lobby-edit-cand 的 service/.venv 与 web/node_modules（软链接，未提交）。没有安装，除 git 外没有联网。
- 后端与 Vite 只监听 127.0.0.1。没有 route/拦截/替身，工装不直接调 API，不访问数据库。
- 两个独立合成库，各在工装新建的临时数据目录：demo = 仓库内置种子（seed_demo=True，大厅列出 3 个内置案件）；nodemo = 不播种（seed_demo=False），大厅显示「暂无案件。当前没有可进入的案件。」，按空库如实记录，未塞数据。
- 每个场景一个新浏览器上下文（导航前 cookies 0），无旧会话状态。监听在首次导航前挂上。大厅就绪后再等 2.5 s 收尾，迟到请求也计入。
- 网络记录是 Playwright 请求/响应事件摘要，不是原始 NetLog。证据中没有 SQLite。

## 命令与退出码
```
cd /workspace/mcis-w11-nodefault-cand/web && timeout --signal=TERM --kill-after=10s 150s ./node_modules/.bin/tsc -b --pretty false   # exit 0
# 基线对照（detached 94d5e38，同一工装）
W11ND_ROOT=/workspace/mcis-w11-nodefault-base W11ND_LABEL=baseline-94d5e38 W11ND_OUT=/workspace/mcis-w11-nodefault-job/baseline timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-nodefault-job/harness/run.py < /dev/null   # exit 1（基线存在选案前详情请求，符合预期）
# 候选正式运行
W11ND_ROOT=/workspace/mcis-w11-nodefault-cand W11ND_LABEL=candidate W11ND_OUT=/workspace/mcis-w11-nodefault-job/formal timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-nodefault-job/harness/run.py < /dev/null   # exit 0
```
正式运行时间 2026-12-12 08:41:15–08:41:42（Asia/Shanghai）；基线 08:40:48–08:41:15。

## 结果：选案前案件详情请求数（含 200、404、无响应）
| 库 | 场景 / 阶段 | 基线 94d5e38 | 候选 ab9cf9f |
|---|---|---|---|
| demo（有内置演示案） | 首页 `/` → 大厅 | **2**（GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY，200×2） | **0** |
| demo | 显式 `/#/lobby` | 0 | **0** |
| demo | 选案场景：点击前（首页进入） | **2**（200×2） | **0** |
| demo | 选案场景：点「进入案件 →」CASE-2025-HAILI5-WANA17 之后 | 18，全部 HAILI5，200 | 18，全部 HAILI5，200 |
| nodemo（空库） | 首页 `/` → 大厅 | **2**（GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY，404×2） | **0** |
| nodemo | 显式 `/#/lobby` | 0 | **0** |
| nodemo | 选案场景（空库无可选案件） | **2**（404×2） | **0** |

- 候选各导航阶段 API 请求只有 2 次 `GET /api/v1/cases`（案件列表，200；Vite 开发模式 StrictMode 双调用）。
- 选案：demo 库优先点选非默认案 CASE-2025-HAILI5-WANA17。点击后 URL `/#/evidence?case=CASE-2025-HAILI5-WANA17`，头部「当前案件 CASE-2025-HAILI5-WANA17 广州港“10·25”海力5 / WAN HAI A17 碰撞事故」，之后 18 个案级请求全部是该案且 200，没有默认案请求。截图 formal-out/demo-select-2-entered.png。
- nodemo 库为空库，没有案件可选，选案后加载未执行（不适用），未插入数据。截图 formal-out/nodemo-home-1-lobby.png。
- 页面错误 0，外部请求 0。
- 分段记录：formal-out/phases.txt、baseline-out/phases.txt；计数 formal-out/counts-per-phase.json；完整事件 receipt.json。

## 试跑（非正式）
- trials/trial-cand：候选未提交时（工作树内容同 ab9cf9f）试跑 1 次，exit 0。当时工装点选的是列表第一项，即默认演示案本身，所以改为优先选非默认案后才做正式运行。

## 未验
- 生产构建（vite build + preview，非 StrictMode）下的行为。
- 未知 hash 路由（如 `/#/nope`）重定向、直接打开 `/#/lobby/` 带尾斜杠。
- 「基本档案 / 文字编辑 →」入口进入案件；通过侧栏返回大厅。
- 空库以外的「无内置演示案但有其他合成案」库：nodemo 库为空库。
- AIS 精确点取值未做专门回归；相关文件未改。
- 重复稳定性（正式运行 1 次）、其他浏览器、同事机器。
- 整包。
