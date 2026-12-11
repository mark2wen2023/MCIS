# 首次接手同事从零安装盲测 — 步骤日志

候选：`b1394d13332f5a393780148a245ec6b0996057f0`（产品 = 94d5e38）。时间均为 Asia/Shanghai（UTC+8）。
隔离方式：本机无 docker/podman（`which docker podman` 均无结果），容器路线不可用，按 Dot 备选：全新 git worktree + 全新 venv + 全新 node_modules + 独立 pip/npm 缓存目录（`PIP_CACHE_DIR`、`npm_config_cache` 指向本次运行目录下新建空目录）。OS、Python、Node/npm、Chrome 沿用宿主机。不软链、不复用旧库/旧 venv/旧 node_modules，也未先看旧测试环境设置。

## A. 按原说明（命令照抄说明第 3 节，退出码为实测）

| 时间 | 命令 | 退出码 |
|---|---|---|
| 08:45:13 | `git worktree add --detach /workspace/mcis-fresh-colleague-b1394d1/repo b1394d13332f5a393780148a245ec6b0996057f0`（说明为 `../mcis-clean <候选分支提交>`；只改目录名。未做 `git fetch origin`，本地已有该提交） | 0 |
| 08:45:37–08:45:48 | `python3 -m venv service/.venv && service/.venv/bin/pip install -r service/requirements.txt` | 0 |
| 08:45:48 | `service/.venv/bin/pip freeze > pip-freeze-service.txt` | 0 |
| 08:45:52–08:45:54 | `(cd web && npm ci)` | 0（有警告：esbuild@0.28.2 postinstall 未执行，"install scripts not yet covered by allowScripts"；后续 Vite 8.3.8 仍正常启动） |
| 08:46:06 | `CE_OUT=…/out-attempt0 timeout --signal=TERM --kill-after=10s 150s service/.venv/bin/python tests_acceptance/clean-env-colleague-94d5e38/run.py` | **1**：`ModuleNotFoundError: No module named 'playwright'` |

### 第一个卡点（保留原文）
- 时间：2026-12-11 08:46:06
- 说明原文（第 3 节）：`CE_OUT=/tmp/clean-env-out-1 timeout --signal=TERM --kill-after=10s 150s \`  `  <装有 playwright 的 python> tests_acceptance/clean-env-colleague-94d5e38/run.py`
- 说明第 2 节只写了「Python Playwright（跑工装的解释器）和 Chromium 沙箱可用」，第 3 节的安装注释只装 `service/requirements.txt` 和 `npm ci`，**没有给出安装 Playwright 的命令**，也没说装进哪个 venv。新人按说明装完依赖后，手里唯一的 Python 环境是 `service/.venv`，用它跑即失败。
- 命令：见上表最后一行；退出码 1；输出：`ModuleNotFoundError: No module named 'playwright'`（`attempt0-no-playwright.log`）。该次未产生 CE_OUT 目录，不计为正式运行。

## B. 补了什么才成功（说明里没有的步骤）

| 时间 | 补充命令 | 退出码 |
|---|---|---|
| 08:46:11 起（约 4 秒） | `python3 -m venv harness-venv && harness-venv/bin/pip install playwright`（独立的全新工装 venv，不污染 service/.venv） | 0 |
| 08:46:15 前后 | `harness-venv/bin/pip freeze`（greenlet==3.5.6, playwright==1.66.0） | 0 |

- 未执行 `playwright install`：工装默认 `MCIS_BROWSER_BIN=/opt/google/chrome/google-chrome`，用宿主机系统 Chrome 157.0.8103.78，未下载 Playwright 自带浏览器。
- 只补了这一项，其余按原说明。

## C. 正式运行（仅一次）

| 时间 | 命令 | 退出码 |
|---|---|---|
| 08:46:20–08:46:36 | `CE_OUT=/workspace/mcis-fresh-colleague-b1394d1/out-official timeout --signal=TERM --kill-after=10s 150s ../harness-venv/bin/python tests_acceptance/clean-env-colleague-94d5e38/run.py` | **0**；36/36 检查通过，POST 只读复核 4/4 |

正式运行前未设置任何 CE_*/MCIS_* 环境变量（默认值）。浏览器 `chromium_sandbox=True`，未加 `--no-sandbox`；无 page/context 路由、无 API 替身。
说明：`receipt.json` 中 `environment.freshMachineInstall` 字段为工装内写死的字符串「未验 (dependencies not installed in this run)」，意思是工装本身不装依赖；本次的依赖安装是在工装之外按上表完成的，以本日志为准。
