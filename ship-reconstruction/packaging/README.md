# 本地打包和离线安装

运行目标为 CPython 3.13、macOS arm64 或 glibc Linux x86_64。二进制轮包受各自最低系统版本限制，例如 macOS 的 NumPy 轮包要求 macOS 14。命令行调用已安装的 Python 子进程，保留 venv 解释器、退出状态和已审核请求的证据门禁。独立 wheel 的本地 PEP 440 发行版本与冻结请求中的 `skill_version` 分别管理。

## 构建 wheel

在干净的源码快照根目录执行。BUILD_WHEELS 指向已核对指纹的构建轮包目录，发布候选记录具体 Git 提交和 wheel 的 SHA-256。运行端无需安装 setuptools 和 wheel 构建工具。

```sh
python3.13 -m venv /tmp/ship-build
/tmp/ship-build/bin/python -m pip --isolated install --no-index --find-links "$BUILD_WHEELS" --only-binary=:all: --require-hashes -r packaging/build-tools.lock
SOURCE_DATE_EPOCH=315532800 /tmp/ship-build/bin/python -m pip wheel --no-index --no-deps --no-build-isolation --no-cache-dir -w "$DIST_DIR" .
```

## 内网安装与验收

WHEEL 指向上述项目 wheel。WHEEL_SHA256 取自独立交付指纹，WHEELHOUSE 只需提供该平台 references 锁中的 15 个运行依赖 wheel。不要将真实船舶资产加入安装目录。以下命令从空环境开始。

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
