#!/usr/bin/env python3
"""备用几何建模路径的入口（T32）：就是整船工具（lines_plan.py）加上 --fallback，参数相同。经启动命令 ship-reconstruction fallback 调用，也可以直接按脚本路径运行。

  python scripts/fallback.py <型线图.dxf|.dwg> --out <新目录> [--units-per-m 每米图纸单位] [--table-interpretation <候选解释>] …

高精度路径走不完时用它（例如型值表没有甲板边线两列，整船工具停在 no_deck_edge）：拿历史链现成的船壳算法搭一个“表域模型”，
最多定到视觉展示。做什么、出什么、限制在哪里，见 lines_plan.py 文件头的 --fallback 一段和 references/lines-plan.md。
--dx、--opts 是高精度路径的搭法开关，这条路径不用它们。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lines_plan                                                # noqa: E402

if __name__ == "__main__":
    raise SystemExit(lines_plan.main(["--fallback", *sys.argv[1:]]))
