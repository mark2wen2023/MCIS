# W11 补验：从案件大厅进入 + 已保存草稿改一处再保存（Grokbot）— 阻塞

**结论：阻塞（运行环境缺依赖），浏览器验收未运行，全部验收项「未验」。不是产品停点。**

- 固定产品基线：`a80f62f8cccf308c406b97897a04af0d9307f1a0`（`candidate/w11-combined-gate`，已复核 41/41）
- 本次候选：`candidate/w11-lobby-edit` @ **`a61aa2c6a43484e452e7ee9b6b7e3be26dd81495`**（在 a80f62f 上加一个提交）
- `git diff --stat a80f62f HEAD`：只新增 `tests_acceptance/w11-lobby-edit/run.py`（191 行）和 `server.py`（19 行），2 个文件、210 行新增。产品文件与 a80f62f 完全相同（`git diff --quiet a80f62f HEAD -- . ':!tests_acceptance/w11-lobby-edit'` 退出 0），见 source-export/。
- 没有改产品、服务、权限/契约、旧脚本固定校验、试用版、main、CI、3D；没有安装、联网下载、调用模型、合并或部署。

## 命令与退出码（候选根目录，150 s 外部超时）
`W11_LOBBY_OUT=<out> W11_SERVICE_PYTHON=/workspace/mcis-w17-871db66/service/.venv/bin/python MCIS_DOTNET=$HOME/.dotnet/dotnet timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w11-lobby-edit/run.py`

| 项 | 结果 |
|---|---|
| 退出码（accept-out/exit.txt） | **2**（工装前置检查失败，0 项检查执行） |
| 原因（accept-out/receipt.json → preflight） | `servicePython` 不存在：`/workspace/mcis-w17-871db66/service/.venv/bin/python`；`viteEntry` 不存在：`web/node_modules/vite/bin/vite.js`（软链目标 `/workspace/mcis-w17-871db66/web/node_modules` 已不存在） |
| 仍在 | Chrome `/opt/google/chrome/google-chrome`、Python Playwright 虚拟环境、`$HOME/.dotnet/dotnet` |

服务端没有启动，Chrome 没有启动，没有建立任何数据库或页面会话，所以也没有截图。

## 阻塞说明
共享电脑在 2026-12-05 01:14（上海时间）重启/更换后，此前 41/41 实跑所用的两项本地运行时已不在：FastAPI 服务虚拟环境（`service/.venv`）和 web 依赖（`web/node_modules`，含 vite）。本机其他 Python（系统 python3、Playwright 虚拟环境）都没有 fastapi；全盘找不到 vite。按红线不安装、不联网下载，所以无法实跑。
恢复需要授权：用仓库锁定的 `service/requirements.txt` 与 `web/package-lock.json` 在本机重建这两个依赖目录（需要联网安装）。授权后用同一候选 a61aa2c、同一命令重跑，不改工装。

## 工装设计（已提交，未运行）
- **准备（不计入验收）**：隔离临时 SQLite，只预置虚构案 `W11-LOBBY-FICTIONAL` 与虚构证据 EV-901；在单独的浏览器上下文里用现有 ECFC 界面建一份干净草稿（事件 N1→N2，条件 N3 在泳道 −1 指向 N2，避免 E05），显式保存成版本 1，记录版本 1 文档和审计行原始字节。
- **验收**（新浏览器上下文，无 URL 直链）：
  1. 打开产品首页 `/`，确认跳到 `#/lobby`，头部显示「尚未选择」，列表里该案恰有一项。
  2. 点该案的「进入案件 →」，落到该案证据页；再点侧栏「ECFC 因果链」，界面显示「已读取保存版本 1。」，节点描述 1 为原值；进入过程零写入。
  3. 只改节点描述 1，勾选备份确认，显式保存一次。
  4. 核对：同案号；保存请求绑定版本 1 摘要；服务端版本恰为 2；节点描述读回为新值，其余节点、连线、范围、来源不变；核心无 error；重新打开后界面显示版本 2 与新值；审计摘要显示版本 2、版本 1 各一次。
  5. 查库：计数 [1,2,2]；旧审计行逐字节不变；只多一行，revision 2、action ecfc.draft.save、requestId 等于这次保存请求、before/after 摘要为版本 1→2、prevHash 接旧行 hash。
  6. 每步核对 URL/头部案号、只请求本案、无演示案、页脚 ONLINE；验收阶段只有 GET 和这一次 save；证据表不变；无页面错误、无外部请求。
- 若大厅不存在、进不了该案或进不到 ECFC，工装会记下停点 URL、截图和页面可见文本后停止（99-stop.png、stopUrl、stopVisibleText）。

## 未验
以上全部验收项（大厅入口、编辑、版本 1→2、审计）；C# 核心 CLI 离线构建（`tools/mcis-ecfc/build.py`）在新机器上能否成功也未验。没有做原文关联、归档、另案写入、回放、真实数据，也没有重跑已复核的 41 项。
