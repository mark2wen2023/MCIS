# W11 补验重跑（r2）：从案件大厅进入 + 已保存草稿改一处再保存（Grokbot）— 阻塞（工装在大厅页的等待条件不成立；另有一项产品观察）

**结论：阻塞，正式命令退出码 2，验收检查 0 项执行，验收「未通过也未验」；不得据此写成通过。**
准备阶段、C# 核心构建与启动、真实浏览器启动均成功；停在验收第一步（大厅页）的工装等待条件上。没有改产品、工装、锁文件。

- 授权：Mark 在 2026-12-07 直接授权「按锁文件重建依赖并重跑 W11」（widget t139s859）。这覆盖了 Dot 此前「不联网安装」的要求；联网仅用于 pip 与 npm 官方源按锁文件安装。
- 固定候选：`candidate/w11-lobby-edit` @ **`a61aa2c6a43484e452e7ee9b6b7e3be26dd81495`**（相对 a80f62f 只新增 `tests_acceptance/w11-lobby-edit/run.py`、`server.py`；产品文件相同，见 source-export/）。
- 上一次回执（环境阻塞，exit 2）保留在 `evidence/w11-lobby-edit-grokbot-a61aa2c` @ fbd7942，未改动。
- 没有改产品代码、工装固定校验、锁文件、main、CI、3D（mcis-3d）、e8d86bb；没有合并、部署、触发远程 CI、调用模型；服务只监听 127.0.0.1；Chrome 保留沙箱（`chromium_sandbox=True`，无 `--no-sandbox`）；全部为虚构数据。

## 1. 依赖重建（install/）
| 步骤 | 命令 | 退出码 |
|---|---|---|
| 清掉失效软链 | `rm web/node_modules`（指向已不存在的 mcis-w17-871db66 的悬空软链，被 gitignore） | 0 |
| Python 环境 | `python3 -m venv service/.venv`；`service/.venv/bin/pip install -r service/requirements.txt` | 0 |
| web 依赖 | `cd web && npm ci`（按 `package-lock.json`） | 0（0 vulnerabilities） |

版本（install/versions.txt、install/pip-freeze.txt）：Python 3.13.5；fastapi 0.165.2、uvicorn 0.55.0（含 uvloop 0.23.0、httptools 0.9.0、websockets 17.4、watchfiles 1.3.0）、sqlalchemy 2.1.10、pydantic 2.14.4、starlette 1.10.0、httpx 0.29.0、pytest 9.2.0、python-docx 1.2.0、reportlab 5.1.3 等共 40 行；**vite 8.3.8**（与 lockfile 8.3.8 一致；`vite --version` 与 package.json 均为 8.3.8）；Node v24.22.1；npm 11.21.1；.NET SDK 8.0.428；Chrome 156.0.8078.47。
`npm ci` 提示 esbuild 的 postinstall 脚本未被 allowScripts 覆盖而未执行；vite 正常启动，不影响本次运行。`git status` 在候选工作树保持干净（`.venv`、`node_modules` 被忽略）。

## 2. 正式运行（accept-out/，结果以此为准）
命令（候选根目录，150 s 外部超时；没有用更长的限制）：
`W11_LOBBY_OUT=<new empty dir> W11_SERVICE_PYTHON=<候选>/service/.venv/bin/python MCIS_DOTNET=$HOME/.dotnet/dotnet timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python tests_acceptance/w11-lobby-edit/run.py`
时间：2026-12-07 09:19:34 → 09:20:07（上海时间）。**退出码 2**；`stdout.json`：`passed 0 / total 0`，exception `TimeoutError('Page.wait_for_function: Timeout 20000ms exceeded.')`。

分项结果（分开列）：
| 项 | 结果 | 依据 |
|---|---|---|
| 预检（servicePython、viteEntry、dotnet、chrome） | 全部存在 | receipt.json → preflight |
| 准备（不计入验收）：经现有 ECFC 界面保存版本 1 | **成功**：版本 1，节点 1 为原值，计数 [0,0,0]→[1,1,1]，无 error 级问题 | receipt.json → preparation.ok=true；00-prep-saved-revision1.png |
| C# 核心（`tools/mcis-ecfc/mcis-ecfc.sh` → `build.py` 首次使用时在本机构建） | **成功**：产生 `mcis-ecfc.dll`，保存请求拿到核心校验结果（W02/W03/W05 为非 error 提示）；构建清单见 install/core-build-manifest.json。构建期间是否访问过 NuGet 未单独核查（本次没有为核心做任何额外安装） | accept-out + diag |
| 浏览器启动（真实 Chrome 156，沙箱开） | 成功 | receipt.json → browserVersion |
| 浏览器验收 A1–A7 | **0 项检查执行；未完成** | 工装 `settle()` 在大厅页等待页脚不再显示「…」，20 s 超时 |

停止原因（根因，源码 `web/src/Layout.tsx`）：大厅页（`#/lobby`）按设计 `online=null`，页脚状态永远显示「…」（`if (onLobby) { setCaseDef(null); setOnline(null); return }`）；工装的 `settle()` 把「页脚不含…」当作每一步的前置条件，A1 因此永远等不到。这是工装对大厅页的假设与产品设计不符，不是服务挂了。由于 `page` 在 `with` 块之外已关闭，工装自带的停点截图失败（`failureCapture`: Event loop is closed），所以正式运行没有 99-stop.png。

## 3. 诊断（diag/，**非验收，不得当作通过**）
为弄清停点，用工装的副本（不在仓库内，改动见 `diag/diff-run_diag2-vs-run.py.txt`）各跑一次，其余检查逻辑不变：
- `run_diag.py`：只在 settle 超时时落截图/页面文字（退出码 2，同样的超时；DIAG.txt 显示大厅页已正常列出该案，页脚为「…」）。
- `run_diag2.py`：另加「在 #/lobby 上不等页脚」。退出码 **1**，**36/39** 项通过，全程真实 Chrome + 真实服务 + 真实 C# 核心，无 API 替身。
  - 通过：首页跳 `#/lobby`；头部「尚未选择」；大厅恰一项；点「进入案件 →」到证据页；侧栏 ECFC 读回版本 1；进入零写入；编辑零写入；恰一次 save POST、绑定版本 1 摘要；版本 1→2；摘要变化；只改了节点 1 描述；服务端草稿等于请求；核心无 error；重开显示版本 2；审计摘要版本 2/1 各一次；库计数 [1,2,2]；旧审计行逐字节不变；恰多一行审计，revision 2、`ecfc.draft.save`、requestId 等于该次保存、before/after 摘要为 1→2、prevHash 接旧行 hash；验收阶段只有 GET 和那一次 save；证据表不变；无页面错误、无外部请求。
  - 失败 3 项（都在 A1，大厅页）：
    1. `footer ONLINE`：大厅页页脚按设计显示「…」，是上面的工装假设问题。
    2. `case-scoped API requests only name W11-LOBBY-FICTIONAL` 与 3. `no demo-case request`：**产品观察**——打开首页 `/` 到停在大厅的过程中，浏览器对默认演示案号发了 2 次 `GET /api/v1/cases/CASE-2026-DEMO-LILY-MARY`，均返回 404（本库没有该案，未取到任何数据）。这是首页路由跳转前 Layout 先按默认案号探测造成的；是否算缺陷、是否改，需要 Dot 判定。
  - diag2 的 3 个失败不能被说成通过；它也不是对固定工装的运行结果。

## 4. 未验 / 仍阻塞
- 固定工装对 A1–A7 的正式结果：未验（0 项检查）。要得到正式结果，需要 Dot 决定：(a) 修工装的大厅页等待条件与 A1 的「页脚 ONLINE」检查；(b) 首页对默认演示案号的两次 404 请求是否算产品问题、是否改产品。两者都需要 Dot 明确授权并在隔离候选上做；我没有做。
- 整包不因此通过：正式来源链接、归档、另案写入、回放、真实数据均未验；也没有重跑已复核的 41 项。
