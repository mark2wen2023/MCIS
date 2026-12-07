# 独立船舶三维重建 Skill · EVID-04 研究候选

本目录提供可安装的 Python wheel、对应运行源码、两平台依赖锁、相对冻结版本的源码补丁，以及可以从零生成 DXF 和局部 GLB 的合成复验入口。

源码来自本地研发提交 `910f02037e2bba5b010f3f46f449bc0b504db897`，增量补丁的基线为 `7061f8be8e0e7e2282c4eb3e75204525ffca3f0e`。此公开快照基于已发布的集成分支建立。历史验收工作区和实船资料单独保管。

## 安装及复验

在本目录执行。以下命令使用 CPython 3.13 和 macOS arm64。在 Linux x86_64 上请将锁文件名改为 `linux-amd64-cp313.lock`。离线安装时为两条安装命令提供本机已备好的 wheelhouse，例如设置 PIP_NO_INDEX=1 和 PIP_FIND_LINKS。

```sh
shasum -a 256 -c SHA256SUMS
python3.13 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r ship-reconstruction/references/macos-arm64-cp313.lock
.venv/bin/python -m pip install --no-deps ./ship_reconstruction_skill-1.0.0rc2+research.evid04-py3-none-any.whl
.venv/bin/ship-reconstruction --help
.venv/bin/python ship-reconstruction/benchmarks/evid04/replay.py --out ./synthetic-replay
```

复验输出目录须尚未存在。程序自行生成合成 DXF、请求、批准记录和模型；`geometry.json` 记录两次 GLB 的实际指纹，并对顶点和三角面逐项比较。`verification/` 提供一次实际复跑的几何摘要、退出状态和合成局部模型，供独立检查。合成测试可以使用新的 DXF 文件标识，应按各次运行自己的输入与输出指纹核查。

能力边界及 Agent 调用说明见 [SKILL.md](ship-reconstruction/SKILL.md)。此次 EVID-04 准入范围是具备批准证据的局部船体；生成资产仅供研究，工程认证与实船物理计算权限关闭。
