# Ship Reconstruction Skill V1.0 MVP RC2

This package runs the existing S2-S6 ship reconstruction pipeline without MCIS. It has no case database dependency. The RC2 CLI validates the request, confirms the complete input drawing bundle and human-review binding, checks the locked geometry runtime, then delegates to the existing `scripts/s6.py`. It does not contain a second reconstruction algorithm.

## 研究候选版新增：新路径的子命令、自检、离线安装包（wheel 版本 `research.convergence`）

研究候选版，没有经过独立验收。原证据链（S2–S6）和 EVID-04 的算法没有改动；下面是它新增的东西。选路径的做法以 `SKILL.md` 开头的“先选路径”为准。

- **轮包安装的环境里**，启动命令是 `ship-reconstruction <子命令>`，参数和 `SKILL.md` 里 `python scripts/<脚本>` 的写法相同：`route`、`hull`、`fallback`、`arrangement-read`、`arrangement-find`、`arrangement`、`grade`、`note` 是新增的路径；`reconstruct`、`plan`、`workflow`、`preflight`、`seal`、`run`、`verify` 是原有的。
- **自检**：`ship-reconstruction selftest --out <新目录>`（源码目录里是 `python scripts/selftest.py --out <新目录>`）。只用合成图，把原证据链和新增的各条路径各走一遍，每一步和已知的答案比；全过退出码 0。
- **离线安装包**：`python packaging/build_package.py --wheel <轮包> --wheelhouse <平台>=<依赖轮包目录> --out <新目录>` 把轮包、依赖轮包、安装程序和手册打成一个包；使用者解压后一条命令安装并自检：`python3.13 install.py --venv <新环境>`。做法见 [离线安装与自检](packaging/offline-install-guide.md)。`scripts/install_env.py` 只建依赖环境，不装 Skill 本身。

## Quick start

1. Use a clean Python 3.13 environment for one of the supported platforms: macOS arm64 or Linux x86_64.
2. Install the matching hash-pinned dependency lock. For offline use, provide the complete wheelhouse.
3. Run `python scripts/independent_cli.py preflight`; do not run if it reports `blocked`.
4. Prepare a request conforming to `schemas/request.schema.json`. The request binds every DWG/DXF file SHA-256, a canonical bundle digest, reviewer, confirmed units and ship axes, view transforms, assumptions, and source evidence references.
5. After the reviewer has approved that exact request, run `python scripts/independent_cli.py seal --request request.json` to record its approval digest. This is an integrity binding, not a cryptographic identity signature.
6. Run `python scripts/independent_cli.py run --request request.json --out runs/<new-run-id>`.
7. Read `result.json`, stage statuses, `assembly-index.json` when present, and the quality/evidence reports. Validate all outputs with `python scripts/independent_cli.py verify --out runs/<new-run-id>`.

## Standalone CLI

```sh
python scripts/independent_cli.py preflight
python scripts/independent_cli.py seal --request path/to/request.json
python scripts/independent_cli.py run --request path/to/request.json --out path/to/new-run
python scripts/independent_cli.py verify --out path/to/run
```

The output directory must be new. Existing output is never overwritten. `result.json` uses `complete`, `partial`, `blocked`, or `failed`. Exit codes are respectively 0, 10, 4, and 1. Input, schema, evidence, environment, solver, and output failures are recorded in the result and CLI log when a run directory was created.

The wrapper requires the review to bind the exact sorted set of source paths and hashes. Any missing, extra, changed, symlinked or unlisted drawing blocks execution. Review changes alter `review_binding_sha256`. The confirmed frame must match the frozen S6 vessel convention (X forward, Y port, Z up, right-handed); each drawing needs a confirmed unit and view with evidence. These values are preserved in `input-review.json`. The current frozen S6 pipeline still runs its own extraction and geometry admission; the wrapper does not override S6 geometry with arbitrary confirmation matrices. An S6-supported curve profile can be passed through `execution.curve_profile`.

## Output and asset roles

Each run contains a frozen S6 run, a review receipt, logs, a result, a recursive `SHA256SUMS`, and—only where the inputs explicitly declare a synthetic common datum and both S6 hull/equipment stages pass—an assembled research GLB and `assembly-index.json`. A structure with unresolved installation evidence stays withheld. The S6 quality report remains authoritative for geometry checks. Every output sets engineering approval and formal calculation authorization to false.

`assembly-index.json` identifies hull, equipment, joints, and withheld structure by evidence and asset fingerprint. Synthetic joint controls are research-only. A joint missing its axis or pivot is disabled; a revolute joint also requires valid limits. Only the existing S6 runtime/auditor can enable controls when installation, axis, pivot and limit evidence meet its requirements. A demo/synthetic assembly is never an engineering model.

## Dependencies and offline installation

The tested locks are `references/macos-arm64-cp313.lock` and `references/linux-amd64-cp313.lock`. The installer checks the matching lock, runs `pip check`, then runs the geometry preflight:

```sh
python scripts/install_env.py --venv /path/to/new-venv --wheelhouse /path/to/wheelhouse
```

Online installation is available only when explicitly requested: `--online --lock references/<platform-lock>`. For platform eligibility and native CGAL/libigl checks, run `scripts/preflight.py` after installation.

## Known boundaries

- RC2 is a research MVP, not engineering certification. It does not authorize formal calculations or accident conclusions.
- The adapter records reviewer-confirmed view/unit/frame evidence but the frozen S6 algorithms independently parse and gate geometry. General-purpose arbitrary matrix override is intentionally not implemented.
- DWG conversion still needs a separately installed, authorized LibreDWG or ODA executable; converted files must retain original and conversion hashes.
- Real ship structures and devices without installation evidence remain separate, partial, blocked, or unknown. No geometry or parameter is invented to complete an assembly.
- Cross-platform Linux execution must be performed on the pinned Linux x86_64 CPython 3.13 environment. macOS arm64 is the current local acceptance environment.
- The bundled synthetic joint demo is not evidence that 7388 rudders or propellers are movable.

See `SKILL.md` for the agent-facing procedure, `schemas/` for the API contract, `references/` for the engineering rules, and `benchmarks/quality-status/d4383-quality-fix/` for the prior candidate verification record. The RC2 release contains no private 7388 assets; retained logs have local absolute paths redacted.

RC2 使用行主序 4×4 矩阵。单位换算由单位声明单独描述。单图仅接受恒等配准；不同图的合法刚体配准不一致时，仅可交付已有局部成果。外部矩阵应用状态见 input-review.json。单位确认须引用本图明确标注的句柄。封存摘要包含 mode、synthetic_common_datum、assumptions 及 curve_profile、local_reference 的路径和文件摘要，RC1 复核需重新封存。

## 独立工程候选

安装后执行 `ship-reconstruction reconstruct 原图目录 --out 新运行目录`。该入口只使用锁定环境、本地 CAD 和可选的独立审核。查看 receipt.json 的 models 及研究资格、review-needed.json 的补证项、各片 decision 文件的修正对照与逐面证据。完整路径及恢复说明在 SKILL.md。研究开放面不参与静态排水计算。补证请标出原件指纹、视图、图元句柄、坐标含义、审核者及版次，再按既有确认流程封存。未经确认不要补值或装配。
