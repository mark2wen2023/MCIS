## 5. 命令与退出码

| 步骤 | 命令 | 退出码 |
|---|---|---|
| 夹具准备 | `timeout --signal=TERM --kill-after=10s 150s python3 -B prep_fixture.py /workspace/mcis-w7-history-label-base/service /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python …/local-fixture/data` | 0 |
| base 读回 | `timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B readback.py base /workspace/mcis-w7-history-label-base /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python logs/readback-base.json` | 0 |
| 候选读回 | `timeout --signal=TERM --kill-after=10s 150s /workspace/w17-pyplaywright-venv/bin/python -B readback.py candidate /workspace/mcis-w7-history-label-cand /workspace/mcis-w11-nodefault-cand/service/.venv/bin/python logs/readback-candidate.json` | 0 |
| tsc -b（base / 候选） | `node node_modules/typescript/bin/tsc -b` | 0 / 0 |
| oxlint RecommendationsPage.tsx（base / 候选） | `node node_modules/oxlint/bin/oxlint src/pages/RecommendationsPage.tsx` | 0 / 0，无输出 |

说明：夹具准备命令在当时的记录里就写成了「…/local-fixture/data」，完整路径没有另行留存，这里按原样转存，不补写。夹具数据目录位于证据目录之外（/workspace/mcis-w7-history-label-localdb/），其中的 SQLite 不转存。
