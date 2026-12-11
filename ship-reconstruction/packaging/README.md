# 本地打包和离线安装

运行目标为 CPython 3.13、macOS arm64 或 glibc Linux x86_64。二进制轮包受各自最低系统版本限制，例如 macOS 的 NumPy 轮包要求 macOS 14。命令行调用已安装的 Python 子进程，保留 venv 解释器、退出状态和已审核请求的证据门禁。独立 wheel 的本地 PEP 440 发行版本与冻结请求中的 `skill_version` 分别管理。

## 构建 wheel

在干净的源码快照根目录执行。BUILD_WHEELS 指向已核对指纹的构建轮包目录，发布候选记录具体 Git 提交和 wheel 的 SHA-256。运行端无需安装 setuptools 和 wheel 构建工具。

```sh
python3.13 -m venv /tmp/ship-build
/tmp/ship-build/bin/python -m pip --isolated install --no-index --find-links "$BUILD_WHEELS" --only-binary=:all: --require-hashes -r packaging/build-tools.lock
SOURCE_DATE_EPOCH=315532800 /tmp/ship-build/bin/python -m pip wheel --no-index --no-deps --no-build-isolation --no-cache-dir -w "$DIST_DIR" .
```

## 打离线安装包

先按上面的命令构建 wheel，再打包。打包以前会核三件事：轮包的名字；每个平台的依赖轮包和 `references/` 里带哈希的锁逐个对得上；轮包里有安装和自检要用的文件（装配工具的 `arrangelib`、自检脚本、自检用的合成样例和合成图发生器），而且手册和说明与源码逐字节相同。

```sh
python3 packaging/build_package.py --wheel "$DIST_DIR/<轮包>" --wheelhouse macos-arm64-cp313="$WHEELHOUSE_MAC" --wheelhouse linux-amd64-cp313="$WHEELHOUSE_LINUX" --out "$NEW_PACKAGE" --source-commit <提交号>
```

打包还会在输出目录旁边写一个 `<包名>.fingerprint`：包指纹（`SHA256SUMS` 文件自己的 SHA-256）。包里的清单没有签名，连清单一起换掉就发现不了；所以要随交付记录从别的渠道交给拿到包的人，让他用 `verify_package.py --expect-fingerprint` 或 `install.py --expect-fingerprint` 核。使用者拿到包以后的做法见 [离线安装与自检](offline-install-guide.md)（包里是 `使用说明.md`）：先 `python3.13 verify_package.py <包目录> --expect-fingerprint <包指纹>`，再 `python3.13 install.py --venv <新环境> --expect-fingerprint <包指纹>` 一条命令安装并自检（要登记加 `--agent-project`）。

## 自检

```sh
ship-reconstruction selftest --out <新目录>          # 源码目录里：python scripts/selftest.py --out <新目录>
```

只用合成图：预检；用包里自带的合成样例走 plan → workflow（没有审核记录）→ seal → run → verify；再用现场生成的合成图把判图种、整船船壳、读布置图、按位置找图元、装配、按用途定级、写交付说明各走一遍；只给船壳定级（结构功能如实记成没评）、1:25 缩着画又不写单位的图（阻塞 `scale_conflict`；把核对过的比例用 `--units-per-m` 给了以后模型和 1:1 的一样大）、没有交出模型时交付说明照实写；最后试一个不认识的子命令。每一步都经启动命令走，每一步的退出码和关键结果都和已知的答案比，全过退出码 0；结果在输出目录的 `selftest.md`、`selftest.json`。`packaging/verify_install.py` 仍然只回放原证据链那一段。

## 登记给智能体

在项目里写一份入口 `SKILL.md`，只指向本机的启动命令和安装里的手册：说明（name、description、when_to_use）从安装里的 `SKILL.md` 原样抄过来，不另写一套；正文列出全部子命令，并提醒先按手册选路径。已有的不同内容不会被覆盖。入口里写着这次安装的身份（版本、源码提交、包指纹、轮包指纹、手册和脚本的指纹、安装时的自检），`ship-reconstruction identity` 随时再报一遍——验收对账时拿它核“宿主加载的入口、实际运行的工具、安装的候选是不是同一份”。

```sh
python3.13 packaging/register_agent.py --project "$PROJECT" --launcher "$NEW_VENV/bin/ship-reconstruction" --client codex      # 或 --client claude、zcode、hermes、qoder-ide、qoder-cli（qoder 是 qoder-cli 的别名）；可以给多个
python3.13 packaging/register_agent.py --project "$PROJECT" --launcher "$NEW_VENV/bin/ship-reconstruction" --client claude --scope user   # 写进用户目录（缺省写在项目里）
python3.13 packaging/register_agent.py --project "$PROJECT" --launcher "$NEW_VENV/bin/ship-reconstruction" --skills-dir .cursor/skills    # 别的宿主：自己指定目录
python3.13 packaging/register_agent.py --project "$PROJECT" --launcher "$NEW_VENV/bin/ship-reconstruction" --check                        # 只查：每个宿主里同名的技能按文件系统上的登记谁排在前面
python3.13 packaging/register_agent.py --project "$PROJECT" --launcher "$NEW_VENV/bin/ship-reconstruction" --check --host-version claude=2.1.257 --loaded claude=<宿主报告加载的 SKILL.md> --json
```

登记写在文件系统上，不等于宿主加载了它。信任、策略、配置文件、启用状态这里都核不了：登记和 `--check` 只按各家的文档说“同名的技能谁排在前面”（哪个宿主读哪几个目录、依据哪份文档，见[离线安装说明](offline-install-guide.md)的“宿主读哪里、依据什么”），每一行都写明宿主实际加载了没有核不了；文档没写明先后的宿主（codex）两处各有一份时只说“说不清”。排在前面的不是这一次的登记、或者说不清的，退出码 3，不覆盖别人的。`--host-version 宿主=版本[:配置文件]` 只是记下宿主的版本；`--loaded 宿主=路径` 把宿主自己报告加载的入口交给它比内容和指纹（宿主报告过什么是调用方给的，这里只比，不替宿主证明）。
`--skills-dir` 给相对项目根的目录。离线安装包的 `install.py --agent-project [--agents …] [--agent-skills-dir …] [--user-scope]` 一次做完（自检通过以后才登记）。

## 内网安装与验收

要用一个现成的离线安装包（推荐给使用者），见上面“打离线安装包”。下面是只用脚本的手工做法：WHEEL 指向上述项目 wheel。WHEEL_SHA256 取自独立交付指纹，WHEELHOUSE 只需提供该平台 references 锁中的 15 个运行依赖 wheel。不要将真实船舶资产加入安装目录。以下命令从空环境开始。

```sh
python3.13 packaging/install_wheel.py --venv "$NEW_VENV" --wheelhouse "$WHEELHOUSE" --wheel "$WHEEL" --sha256 "$WHEEL_SHA256"
"$NEW_VENV/bin/ship-reconstruction" preflight
"$NEW_VENV/bin/ship-reconstruction" workflow "$DRAWINGS_DIR" --out "$NEW_TASK_DIR"
python3.13 packaging/verify_install.py --python "$NEW_VENV/bin/python" --fixture examples/rc1-synthetic --out "$NEW_CHECK_DIR"
```

用 `ship-reconstruction plan` 可单独检查原图。workflow 接受调查员另外封存的 `--review` 文件。缺少有效审核时输出需求和状态。完整请求仍使用 seal、run、verify。验证目录必须新建；安装失败时保留日志及失败目录，并指定新的空目录重试。

## 离线 Linux 容器

先用 stage_offline 固定应用轮包及所有运行依赖。构建机须预先导入 Dockerfile 指定的已核验官方 CPython 基础镜像，使用 linux/amd64。

```sh
python3.13 packaging/stage_offline.py --platform linux-amd64-cp313 --wheelhouse "$WHEELHOUSE" --wheel "$WHEEL" --sha256 "$WHEEL_SHA256" --out "$NEW_CONTEXT"
docker build --pull=false --network none --platform linux/amd64 -t ship-skill:offline "$NEW_CONTEXT"
docker run --rm --pull never --read-only --tmpfs /tmp --network none --platform linux/amd64 ship-skill:offline preflight
```

运行依赖的用途及来源见同目录 dependency-roles.md。DWG 转换器与 CAD 审核软件单独管理。保持原图只读，任务输出另挂可写目录。
