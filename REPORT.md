# 导入提示核对：证据报告（Dot #106 派工 7641880811）

结论：证实矛盾。基线 `94d5e38c926fda232bb987b60fa9145e4bcf01a7` 的「已保存航迹检查」页（`#/track`）上，
选中没有已存航迹点的船舶时，下方只读检查区显示「本船没有已保存航迹点。新增船舶不会自动生成航迹；本页未开放导入。」，
同一页上方同时显示可用的 W10.2 入口「＋ 导入明确语义 UTC CSV / 查看导入原件」（调查员身份）。
因此做了最小文案修正，独立候选 `candidate/import-hint-scope-20261212` @ `f59465c8895c2178d52c34932bb11bf560f81b8c`。
未合并、未部署、未触发远程 CI，未整并 W11 候选 ab9cf9f。

## 两处文案各自指向
- 「本页未开放导入」：`web/src/tracks/TrackView.tsx:44`，仅当所选船舶已存点为 0 时显示。仓内唯一出现处（`git grep` 94d5e38）。
  由 W10 只读工作台提交 ade3439 引入（2026-11-12 11:59 北京时间）。
- 导入面板：`web/src/trackInput/TrackInputPanel.tsx`，由 W10.2 提交 55db0e91（2026-11-12 13:20 北京时间）加入同一页 `TrackPage.tsx`，
  渲染在 `TrackView` 之前。W10.2 同时把页头说明改为「下方已存航迹仅作只读技术检查。调查组可通过独立输入面板首次保存明确语义 UTC CSV」，
  但没有改 TrackView 的空船提示。见 history-w102-trackpage.diff。
- 导入面板的范围：「仅给本案已登记、尚无航迹的单船首次保存」。这正好就是空船提示出现的情形，所以两处针对的是同一入口、同一情形。

## 判断
「本页未开放导入」以整页（本页）为单位说未开放导入，而同一页上方就有导入入口，且该入口正是给尚无航迹的船首次保存用的。
真实浏览器中二者同屏出现（base-out/synth-5）。判定为误导。

## 修正（1 个文件，1 行改 1 行）
```
-    {points.length===0?<p role="status">本船没有已保存航迹点。新增船舶不会自动生成航迹；本页未开放导入。</p>:<>
+    {points.length===0?<p role="status">本船没有已保存航迹点。新增船舶不会自动生成航迹；此处只读检查不提供导入，明确语义 UTC CSV 的首次输入请使用本页上方的独立输入面板（仅对调查组开放）。</p>:<>
```
保留「此处只读检查不提供导入」这一限制说明（只缩小其范围，没有删除），并指向独立输入面板、注明仅对调查组开放。
导入逻辑、权限、后端、其他页面均未改。

## 命令与退出码（北京时间）
```
git ls-remote https://github.com/mark2wen2023/MCIS.git refs/heads/main      # 94d5e38c926fda232bb987b60fa9145e4bcf01a7
git worktree add -b candidate/import-hint-scope-20261212 /workspace/mcis-import-hint-cand 94d5e38
git worktree add --detach /workspace/mcis-import-hint-base 94d5e38

# 候选 web/：构建与 lint
timeout --signal=TERM --kill-after=10s 150s npm run build < /dev/null     # exit 0（仅体积告警）
timeout --signal=TERM --kill-after=10s 150s npm run lint < /dev/null      # exit 0（4 条既有 warning，均不在 TrackView）

# 调试试跑（非正式）：trial-base exit 2、trial-base2 exit 2（工装选择器问题，未到航迹页）、trial-base3 exit 0、trial-base4 exit 0、trial-cand exit 0

# 正式：基线 2026-12-12 10:08:26–10:08:35
IH_EXPECT=base IH_ROOT=/workspace/mcis-import-hint-base IH_LABEL=formal-base IH_OUT=/workspace/mcis-import-hint-job/formal-base timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B harness/run.py < /dev/null   # exit 0，检查 12/12

# 正式：候选 2026-12-12 10:08:36–10:08:45
IH_EXPECT=candidate IH_ROOT=/workspace/mcis-import-hint-cand IH_LABEL=formal-cand IH_OUT=/workspace/mcis-import-hint-job/formal-cand timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B harness/run.py < /dev/null   # exit 0，检查 15/15
```

## 环境与夹具
Linux 6.12.115+ x86_64；Google Chrome 157.0.8103.78，chromium_sandbox=True，无 --no-sandbox，headless 1440×1000；
Python 3.13.5，fastapi 0.165.2，uvicorn 0.55.0；Node v24.22.3；Vite 8.3.8（开发服务器）；Playwright 1.65.2。
前端 Vite 开发服务器、后端真实本地 FastAPI，均只监听 127.0.0.1。无拦截、无接口替身，浏览器工装不直接调 API。
依赖复用 /workspace/mcis-w11-lobby-edit-cand 的 web/node_modules 与 service/.venv（符号链接），没有安装。
夹具：新建临时数据目录，`seed_demo=False`，只调用仓内 `lily_mary.seed` 得到 CASE-2026-DEMO-LILY-MARY（虚构演示）。
库内案件恰好 1 个。第三艘船「合成船 C（虚构，无航迹）」vessel_synth_c 由浏览器在船舶参数页通过「＋ 新增船舶」登记（POST vessels 201），没有航迹点。
默认身份为调查员（Investigator）。

## 浏览器流程
大厅（只有 1 个虚构案）→ 进入案件 → 船舶参数 → 新增合成船 C → 航迹设定 → 默认选中 Lily（73 点，不显示空船提示）→
选择合成船 C（0 点）→ 记录提示与导入入口 → 点击导入入口打开面板（不选文件、不预览、不保存）。

## 结果
- 基线：合成船 C 的状态文字为「本船没有已保存航迹点。新增船舶不会自动生成航迹；本页未开放导入。」；导入入口「＋ 导入明确语义 UTC CSV / 查看导入原件」同时可见；
  打开面板后标题「首次输入航迹」，范围说明「仅给本案已登记、尚无航迹的单船首次保存，不覆盖或合并旧点。」，目标船舶含合成船 C，旧提示仍在页面上。
- 候选：合成船 C 的状态文字为「本船没有已保存航迹点。新增船舶不会自动生成航迹；此处只读检查不提供导入，明确语义 UTC CSV 的首次输入请使用本页上方的独立输入面板（仅对调查组开放）。」；
  「本页未开放导入」不再出现；导入入口仍可见；面板照常打开。
- 两次正式运行页面错误 0，外部请求 0。每次 33 个 API 请求：已记录状态的响应中没有 4xx/5xx；唯一写请求是登记合成船 C（201）。
- 记录缺口：每次进入航迹页时，开发模式 StrictMode 首次挂载发出的 GET 案件详情、/vessels、/tracks 三条请求没有记录到响应状态（随后同样三条均记录为 200）。页面正常显示航迹数据，但这三条的状态码本身未记录。

## 截图
- base-out/synth-5-track-empty-vessel-hint-and-import.png：基线，导入入口与「本页未开放导入」同屏。
- candidate-out/synth-5-track-empty-vessel-hint-and-import.png：候选，范围化后的提示。
- *-out/synth-6-import-panel-open.png：导入面板打开。
- *-out/synth-1..4：大厅、新增船舶、保存、默认船 Lily。

## 未验
- 生产构建（vite build + preview）下的显示：本次用 Vite 开发服务器；候选已通过 npm run build。
- 非调查组身份下的显示（面板此时显示「仅对调查组开放」）：未切换身份，未做权限测试。
- 导入执行、预览、保存与归档链：按派工不重复验证。
- 时间窗筛选导致有航迹的船只显示 0 点时的提示文字。
- 其他浏览器、重复稳定性（每个版本正式 1 次）、整包。
