# W11 纯合成选案补证（Dot #106 复核 7640486768）

结论：**待 Dot 复核**。产品候选 `candidate/w11-lobby-no-default-case-20261212` @ **`ab9cf9ff46feea88fee5e441035320c5900355d2`** 保持不变（运行前后 HEAD 相同，已跟踪文件无改动，见 cause/seed-source-and-identity.txt）。
正式补跑 1 次，退出码 **0**，17/17 项检查通过。只补「进大厅 → 未选不取详情 → 点击纯合成案 → 正常进入」这一段，**不是整包通过**。上次已核过的两库选案前场景本次没有重跑。

## 上次为什么列出非虚构案件
- 上次工装的 demo 库用 `seed_demo=True` 启动（/workspace/mcis-w11-nodefault-job/harness/server.py）。
- 产品 `service/mcis_service/main.py` 在 `settings.seed_demo` 为真时依次执行三个内置种子：`seed(lily_mary)`、`seed_haili5`、`seed_yangze22`。后两个来自公开事故报告资料，大厅按 `isFictionalDemo` 标为「非虚构案件」（web/src/pages/LobbyPage.tsx：`c.isFictionalDemo ? '虚构演示' : '非虚构案件'`）。所以 demo 库大厅列出 3 个案件：Lily/Mary（虚构演示）、CASE-2025-HAILI5-WANA17（非虚构案件）、CJK-2024-1230-YangZe22-VegaDream（非虚构案件）。见 cause/previous-run-listed-cases.txt。
- 上次工装为了和默认案区分，规则是「优先选列表中不是默认案的第一个案件」，于是选中了 CASE-2025-HAILI5-WANA17。这是工装选案规则和内置种子组合造成的，不是产品改动。
- 上次 demo 库的大厅截图里也有这两个非虚构案件。

## 本次夹具（纯合成，临时库，不提交数据库）
- 新建临时数据目录，以 `seed_demo=False` 启动，内置种子块整体不执行，因此两个非虚构内置案不会被创建。
- 夹具 1：调用仓内 `service/mcis_service/seed/lily_mary.py` 的 `seed()`，生成 `CASE-2026-DEMO-LILY-MARY`。文件头注明「全部人物、船名、MMSI/IMO、证件号、电话、坐标、时间均为虚构（isFictionalDemo = true），不使用 reports/ 下任何真实报告内容」。sha256 d622515171a244b24857692aef651473758e631ed8128d345d5fedf49db96cde。
- 夹具 2（第二个虚构案，用来区分选择结果）：`CASE-2026-SYNTH-LILY-MARY-B`，复制 `lily_mary.case_doc()` 的案件字段，改案号、标题为「【虚构演示】合成对照案 B（Lily/Mary 虚构样本字段复制，仅用于区分选案）」，`isFictionalDemo=True`；只有案件记录，没有证据等附属数据。
- 服务启动时把库里的案件行写入 formal-out/fixture-manifest.json：恰好 2 个案件，均 `isFictionalDemo: true`。
- 大厅实际列出 2 个案件，标签都是「虚构演示」；大厅页面文字不含「非虚构案件」。截图 formal-out/synth-1-lobby-before-selection.png、synth-2-entered.png 已人工查看，没有非虚构案件。

## 环境
- Linux 6.12.115+ x86_64；Google Chrome 157.0.8103.78，`chromium_sandbox=True`，无 `--no-sandbox`，headless 1440×1000。
- 服务 Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0；Node v24.22.3；Vite 8.3.8（dev server）；工装 Playwright 1.65.2。
- 依赖沿用已有目录，没有安装，除 git 外没有联网。后端和 Vite 只监听 127.0.0.1。
- 没有 route/拦截/替身；浏览器工装不直接调 API。夹具由服务启动代码在开始服务前写入新临时库。
- 新浏览器上下文（导航前 cookies 0）。监听在首次导航前挂上。大厅就绪后等 2.5 s，进入后再等 2.5 s。
- 网络记录是 Playwright 请求/响应事件，不是原始 NetLog；原始 NetLog 未采集。证据中没有 SQLite。

## 命令与退出码
试跑（非正式）1 次：
```
W11ND_ROOT=/workspace/mcis-w11-nodefault-cand W11ND_LABEL=trial W11ND_OUT=/workspace/mcis-w11-synthselect-job/trial timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-synthselect-job/harness/run.py < /dev/null   # exit 0
```
正式补跑 1 次（2026-12-12 09:01:14–09:01:22 Asia/Shanghai）：
```
W11ND_ROOT=/workspace/mcis-w11-nodefault-cand W11ND_LABEL=formal W11ND_OUT=/workspace/mcis-w11-synthselect-job/formal timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B /workspace/mcis-w11-synthselect-job/harness/run.py < /dev/null   # exit 0
```

## 结果（正式补跑）
| 阶段 | API 请求 | 案件详情请求 |
|---|---|---|
| 选案前：首次打开 `/` → `/#/lobby`，头部「案件大厅 尚未选择」，列出 2 个虚构案 | 2 × `GET /api/v1/cases -> 200`（列表） | **0** |
| 选案后：点击 `CASE-2026-SYNTH-LILY-MARY-B` 的「进入案件 →」 | 15 | **15，全部是 CASE-2026-SYNTH-LILY-MARY-B，全部 200**；默认案 0，非虚构案 0 |

- 点击后 URL `/#/evidence?case=CASE-2026-SYNTH-LILY-MARY-B`，头部「当前案件 CASE-2026-SYNTH-LILY-MARY-B 合成对照案 B…」，左侧显示「示例数据（虚构）」。证据中心正常显示，无 4xx/5xx。
- 页面错误 0，外部请求 0。
- 分段明细：formal-out/phases.txt；计数：formal-out/counts-per-phase.json；完整事件：formal-out/receipt.json。

## 未验
- 生产构建（vite build + preview）下的行为。
- 带尾斜杠的大厅地址、从「基本档案 / 文字编辑 →」入口进入案件。
- 点击 Lily/Mary 本案（默认演示案）进入的路径：本次点击的是第二个虚构案。
- 第二个虚构案只有案件记录，其证据、时间线等内容为空，本次只验证进入与加载的是所选案件。
- AIS 专门回归；重复稳定性（正式 1 次）；其他浏览器。
- 整包。
