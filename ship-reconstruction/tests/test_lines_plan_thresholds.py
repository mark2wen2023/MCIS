"""型线图整船路径里写死的判别门槛：冻结值（研发侧 2026-12-10 冻结，不是验收）。

取值、相对什么、管什么、理由和敏感性见 `references/lines-plan-thresholds.md`。改了其中任何一个值，这里就失败：
那时要同时改那份说明，并重跑合成套件（`benchmarks/lines-plan/run_suite.py`）和真实图的回归。只读源码，不画图。"""
import ast
import re
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))                                # 缺省值那一类要导入模块看函数的签名
FILES = {"dxfio": "scripts/linesplan/dxfio.py", "table": "scripts/linesplan/table.py", "lines": "scripts/linesplan/lines.py",
         "hull": "scripts/linesplan/hull.py", "metrics": "scripts/linesplan/metrics.py", "fallback": "scripts/linesplan/fallback.py"}
# (编号, 模块, 作用域, 正则——捕获组就是那个字面量, 处数, 冻结值)
INLINE = [["IO-01", "dxfio", "_axis_segments", "<= (1e-3) \\* abs\\(a\\[0\\] - b\\[0\\]\\)", 1, 0.001], ["IO-01", "dxfio", "_axis_segments", "<= (1e-3) \\* abs\\(a\\[1\\] - b\\[1\\]\\)", 1, 0.001], ["IO-01", "table", "_find_in_frame", "<= (1e-3) \\* abs\\(p\\[1\\] - q\\[1\\]\\)", 1, 0.001], ["IO-01", "table", "_find_in_frame", "<= (1e-3) \\* abs\\(p\\[0\\] - q\\[0\\]\\)", 1, 0.001], ["IO-02", "dxfio", "Drawing.__init__", "flatten or (0\\.004) \\* self\\.scale", 1, 0.004], ["TB-01", "table", "tilted_frames", "L >= (0\\.5) \\* d\\.scale", 1, 0.5], ["TB-02", "table", "tilted_frames", "sum\\(w\\) < (0\\.5) \\* \\(hv \\+ sum\\(w\\)\\)", 1, 0.5], ["TB-03", "table", "tilted_frames", "abs\\(e\\) <= (2\\.0)", 1, 2.0], ["TB-04", "table", "tilted_frames", "in near\\) < (0\\.6) \\* sum\\(w\\)", 1, 0.6], ["TB-05", "table", "_find_in_frame", "key = \\(round\\(xa / \\((0\\.02) \\* u\\)", 1, 0.02], ["TB-05", "table", "_find_in_frame", "round\\(xb / \\((0\\.02) \\* u\\)", 1, 0.02], ["TB-06", "table", "_find_in_frame", "min\\(y1, yb\\) - max\\(y0, ya\\) >= (0\\.5) \\* \\(yb - ya\\)", 1, 0.5], ["TB-07", "table", "_find_in_frame", "abs\\(xs\\[0\\] - xa\\) > (0\\.1) \\* u", 1, 0.1], ["TB-07", "table", "_find_in_frame", "abs\\(xs\\[-1\\] - xb\\) > (0\\.1) \\* u", 1, 0.1], ["TB-08", "table", "_find_in_frame", "(0\\.01) \\* u", 13, 0.01], ["TB-09", "table", "_find_in_frame", "min\\(x1, xb\\) - max\\(x0, xa\\) >= (0\\.5) \\* \\(xb - xa\\)", 2, 0.5], ["TB-10", "table", "_find_in_frame", "t\\.tol = (0\\.2) \\* float\\(min\\(np\\.diff\\(xs\\)\\)\\)", 1, 0.2], ["TB-11", "table", "_find_in_frame", "tx\\.h <= (1\\.2) \\* u", 1, 1.2], ["TB-11", "table", "_find_borderless", "t\\.h <= (1\\.2) \\* u", 1, 1.2], ["TB-12", "table", "_without_through", "(0\\.25) \\* cell", 2, 0.25], ["TB-13", "table", "Table.spans", ">= (0\\.5) \\* \\(y1 - y0\\)", 1, 0.5], ["TB-14", "table", "_find_borderless", "% 180\\)\\) <= (5\\.0)", 1, 5.0], ["TB-14", "table", "find_tables", "% 180\\)\\) <= (5\\.0)", 1, 5.0], ["TB-15", "table", "_find_borderless", "(0\\.6) \\* th", 4, 0.6], ["TB-16", "table", "_find_borderless", "b - a > (0\\.25) \\* th", 1, 0.25], ["TB-17", "table", "_find_borderless", "(0\\.4) \\* cw", 4, 0.4], ["TB-18", "table", "_find_borderless", ">= (0\\.6) \\* len\\(m\\)", 1, 0.6], ["TB-19", "table", "_find_borderless", "(0\\.45) \\* rh <= side", 1, 0.45], ["TB-25", "table", "_find_borderless", "<= (1\\.7) \\* rh", 1, 1.7], ["TB-20", "table", "_find_borderless", "(0\\.6) \\* cw", 4, 0.6], ["TB-21", "table", "_find_borderless", "t\\.tol, t\\._ct = (0\\.2) \\* cw", 1, 0.2], ["TB-22", "table", "transposed", ">= (0\\.5) \\* rh", 1, 0.5], ["TB-22", "table", "transposed", ">= (0\\.5) \\* cw", 1, 0.5], ["LN-04", "lines", "find_lattices", "yb - ya > (2) \\* fd\\.scale", 1, 2], ["LN-05", "lines", "collect_curves", "lo - (0\\.3) \\* span", 1, 0.3], ["LN-06", "lines", "collect_curves", "c\\.len > (0\\.3) \\* fd\\.scale", 1, 0.3], ["LN-07", "lines", "match_curves", "> (3\\.0) \\* prec\\b", 1, 3.0], ["LN-08", "lines", "match_curves", "<= (0\\.5) \\* res \\+ 3\\.0 \\* prec\\)", 2, 0.5], ["LN-09", "lines", "match_curves", "> (0\\.5) \\* res \\+ 5\\.0 \\* prec\\)", 1, 0.5], ["LN-10", "lines", "match_curves", "max\\(MATCH_GAP, (5\\.0) \\* prec / refmax\\)", 1, 5.0], ["LN-11", "lines", "_regress", ">= (0\\.1) \\* refmax", 1, 0.1], ["LN-12", "lines", "frame_candidates", "m\\.sum\\(\\) >= (3) ", 1, 3], ["LN-13", "lines", "frame_candidates", "spread_ <= (0\\.05) and", 1, 0.05], ["LN-14", "lines", "frame_candidates", "abs\\(s_ / c - 1\\) < (0\\.01) for", 1, 0.01], ["LN-15", "lines", "frame_candidates", "abs\\(s_fixed / c - 1\\) <= (0\\.05) for", 1, 0.05], ["LN-16", "lines", "frame_candidates", "abs\\(ratio - 1\\) < (1e-3) or", 1, 0.001], ["LN-17", "lines", "frame_candidates", "abs\\(ratio - 1\\) > (0\\.05)", 1, 0.05], ["LN-18", "lines", "frame_candidates", "- 1\\) <= (0\\.015)", 1, 0.015], ["LN-19", "lines", "frame_candidates", "for _ in range\\((3)\\)", 1, 3], ["LN-20", "lines", "frame_candidates", "if len\\(okm\\) >= (2) and", 1, 2], ["LN-21", "lines", "strong", "lp\\.plan\\[\"n\"\\] >= (6)", 1, 6], ["LN-22", "lines", "strong", "lp\\.prof\\[\"n\"\\] >= (2)", 1, 2], ["LN-23", "lines", "strong", "b\\[\"n\"\\] for b in lp\\.body\\.values\\(\\)\\) >= (3)", 1, 3], ["LN-24", "lines", "_body_search", "<= (0\\.02) \\* Hmax", 1, 0.02], ["LN-25", "lines", "_body_search", ">= (0\\.5) \\* Hmax", 1, 0.5], ["LN-26", "lines", "_analyze_in_frame", ">= (0\\.9) \\* \\(span \\* 1\\.1\\)", 1, 0.9], ["LN-27", "lines", "_analyze_in_frame", "span \\* (1\\.1)\\)", 1, 1.1], ["LN-28", "lines", "_analyze_in_frame", "(0\\.05) \\* span", 2, 0.05], ["LN-29", "lines", "_analyze_in_frame", "Bmax \\* (1\\.05)", 1, 1.05], ["LN-30", "lines", "_analyze_in_frame", "ph\\[:(3)\\]", 1, 3], ["LN-31", "lines", "line_hits", "<= (0\\.02) \\* f \\* step", 1, 0.02], ["LN-32", "lines", "provisional_units", ">= (0\\.6) \\* len\\(stations\\)", 1, 0.6], ["LN-33", "lines", "pair_labels", "<= (0\\.8) \\* max\\(", 1, 0.8], ["LN-33", "lines", "pair_labels", "<= (0\\.8) \\* h\\]", 1, 0.8], ["LN-34", "lines", "unit_evidence", "abs\\(v / k - 1\\) < (0\\.01)", 1, 0.01], ["LN-35", "lines", "unit_evidence", "abs\\(c / kk - 1\\) < (0\\.05) for", 1, 0.05], ["HU-01", "hull", "Model._notes_unit", "\\((?:b2|self\\.spacing|lpp), (0\\.05)\\)", 6, 0.05], ["HU-02", "hull", "Model._notes_unit", "\\(dz, (0\\.15)\\)", 1, 0.15], ["HU-03", "hull", "Model._notes_unit", "\\(lpp, (0\\.2)\\)", 2, 0.2], ["HU-04", "hull", "Model._notes_unit", "\\((0\\.98) <= q <= 1 \\+ tol\\)", 1, 0.98], ["HU-05", "hull", "Model._bilge_radius", "<= (1\\.05) \\* self\\.bmax", 1, 1.05], ["HU-06", "hull", "Model._bilge_radius", "-(0\\.3) <= dz <= 1\\.6", 1, 0.3], ["HU-07", "hull", "Model._bilge_radius", "dz <= (1\\.6)", 1, 1.6], ["HU-08", "hull", "Model._bilge_radius", "> (0\\.02) \\* np\\.median\\(v\\)", 1, 0.02], ["HU-09", "hull", "Model.measure", "ok = \\(h > (1e-3)\\)", 1, 0.001], ["HU-09", "hull", "Model.measure", "& \\(a > (1e-3)\\)", 1, 0.001], ["HU-10", "hull", "Model.measure", "r_i\\[h <= (0\\.1)\\]", 1, 0.1], ["HU-10", "hull", "Model.measure", "\\(h <= (0\\.1)\\)\\.sum", 1, 0.1], ["HU-11", "hull", "Model.measure", "\\.sum\\(\\) >= (3) else None", 1, 3], ["HU-12", "hull", "Model.measure", "ok\\.sum\\(\\) < (6)", 1, 6], ["HU-13", "hull", "Model._bilge_from_body", ">= (0\\.25e-3)", 1, 0.00025], ["HU-14", "hull", "Model._bilge_from_body", "len\\(P\\) < (8)", 1, 8], ["HU-15", "hull", "Model._bilge_from_body", "r is not None and r > (0\\.02)", 1, 0.02], ["HU-16", "hull", "Model._classify_extras", "< (0\\.08) \\* abs\\(dl\\)", 2, 0.08], ["HU-17", "hull", "Model._classify_extras", "< (1\\.2) \\* u for p in", 1, 1.2], ["HU-18", "hull", "Model._classify_extras", "< (1\\.5) \\* u", 4, 1.5], ["HU-19", "hull", "Model._classify_extras", "\\* (1\\.15)\\)", 2, 1.15], ["HU-20", "hull", "Model._classify_extras", "<= (1\\.1) \\*", 2, 1.1], ["HU-21", "hull", "Model._classify_extras", "x0 \\+ (0\\.01) \\* abs\\(dl\\)", 3, 0.01], ["HU-22", "hull", "Model._classify_extras", "<= (7\\.0) \\* u", 1, 7.0], ["HU-23", "hull", "Model._classify_extras", "_on_knuckle\\(xx, zz\\) >= (2)", 1, 2], ["HU-24", "hull", "Model._classify_extras", "lattice\\.x\\(s_last - (4)\\)", 1, 4], ["HU-25", "hull", "Model._classify_extras", "<= (0\\.02) \\* self\\.bmax and", 1, 0.02], ["HU-26", "hull", "Model._classify_extras", ">= (0\\.5) \\* Bm", 1, 0.5], ["HU-27", "hull", "Model._classify_extras", "lattice\\.x\\(s_last\\) - (0\\.01) \\* abs\\(dl\\)", 1, 0.01], ["HU-28", "hull", "Model._is_deck_center", "len\\(x\\) < (4) or", 1, 4], ["HU-29", "hull", "Model._is_deck_center", "< (0\\.5) \\* L", 1, 0.5], ["HU-30", "hull", "Model._is_deck_center", "d <= (1\\.3) \\* self\\.camber", 1, 1.3], ["HU-30", "hull", "Model.camber_rise", "0\\.0, (1\\.3) \\* self\\.camber\\)", 1, 1.3], ["HU-31", "hull", "Model._is_deck_center", "ok\\.mean\\(\\) < (0\\.9)", 1, 0.9], ["HU-32", "hull", "Model._is_deck_center", "<= (0\\.15) \\* self\\.camber", 1, 0.15], ["HU-33", "hull", "Model._attach_stern_deck", "< (0\\.01) \\* self\\.bmax", 1, 0.01], ["HU-34", "hull", "Model._on_knuckle", "max\\(self\\.S\\) - (4)", 1, 4], ["HU-35", "hull", "Model._on_knuckle", "< (0\\.03) ", 2, 0.03], ["HU-36", "hull", "Model._stem_chain", "tol = (0\\.01) \\* self\\.spacing", 1, 0.01], ["HU-37", "hull", "Model._flat_of", "station\\\"\\] - b\\[\\\"station\\\"\\]\\) < (0\\.3) and", 1, 0.3], ["HU-38", "hull", "Model._flat_of", "e\\[\\\"z0\\\"\\] - z0\\) < (0\\.02) and", 1, 0.02], ["HU-39", "hull", "Model._flat_of", "e\\[\\\"bl\\\"\\] - y\\) < (0\\.05)", 1, 0.05], ["HU-40", "hull", "Model._flat_of", "noise < (0\\.25) \\* tol", 1, 0.25], ["HU-41", "hull", "Model.body_noise", "len\\(z\\) >= (6)", 1, 6], ["HU-42", "hull", "Model._flat_of_noisy", "lv \\+ (0\\.5) \\* h", 2, 0.5], ["HU-43", "hull", "Model._flat_of_noisy", "max\\((3\\.0) \\* noise, 1\\.5 \\* tol\\)", 1, 3.0], ["HU-44", "hull", "Model._flat_of_noisy", "3\\.0 \\* noise, (1\\.5) \\* tol\\)", 1, 1.5], ["HU-45", "hull", "Model._flat_of_noisy", "W >= (0\\.5) \\* top", 1, 0.5], ["HU-46", "hull", "Model._flat_of_noisy", "a - (2\\.5) \\* max\\(tol,", 1, 2.5], ["HU-47", "hull", "Model._bl_ends", "<= (2\\.0) \\* self\\.spacing", 1, 2.0], ["HU-48", "hull", "Model.flat", "yd_t <= (0\\.02) \\* yd_e", 1, 0.02], ["HU-49", "hull", "Model.flat", "w > (0\\.9) \\* yd", 1, 0.9], ["HU-50", "hull", "Model._arc_radius", "max\\((0\\.1) \\* r, 5e-3\\)", 1, 0.1], ["HU-50", "hull", "Model._knots", "max\\((0\\.1) \\* \\(self\\._r_at\\(x\\) or 0\\.0\\), 5e-3\\)", 1, 0.1], ["HU-51", "hull", "Model._tangent_arc", "max\\((0\\.05) \\* r, 5e-3\\)", 1, 0.05], ["HU-52", "hull", "Model._qc_arc", "(0\\.06) \\* r", 2, 0.06], ["HU-53", "hull", "Model._verdicts", "min\\(gaps\\) \\+ (0\\.5e-3)", 1, 0.0005], ["HU-54", "hull", "Model._verdicts", "dR - gaps\\[i\\] < (2e-3)", 1, 0.002], ["HU-55", "hull", "Model._verdicts", "range\\((11)\\)", 1, 11], ["HU-56", "hull", "Model._on_arc", "r \\* (1\\.02)", 1, 1.02], ["HU-57", "hull", "Model._bilge", "< (0\\.06) \\* r and z1 >= r - 0\\.06 \\* r", 1, 0.06], ["HU-57", "hull", "Model._bilge", "r - (0\\.06) \\* r", 1, 0.06], ["HU-58", "hull", "Model._feats", "zb \\+ (1e-3) < z < ztop - 1e-3", 1, 0.001], ["HU-59", "hull", "Model._feats", "np\\.linspace\\(0, 1, (17)\\)", 1, 17], ["HU-60", "hull", "Model._feats", "np\\.linspace\\(0, 1, (7)\\)", 1, 7], ["HU-61", "hull", "Model._top_kind", "zk < zd - (0\\.01) and", 1, 0.01], ["HU-62", "hull", "Model._top_kind", "< (0\\.02)\\) else \\\"deck\\\"", 1, 0.02], ["HU-63", "hull", "Model._fusion", "ss\\[0\\] - (1) >=", 1, 1], ["HU-63", "hull", "Model._fusion", "\\[ss\\[0\\] - (1)\\] if pad_lo", 1, 1], ["HU-63", "hull", "Model._fusion", "ss\\[-1\\] \\+ (1) <=", 1, 1], ["HU-63", "hull", "Model._fusion", "\\[ss\\[-1\\] \\+ (1)\\] if pad_hi", 1, 1], ["HU-64", "hull", "Model._fusion", "min\\(st_j\\) - (1\\.0) - 1e-9", 1, 1.0], ["HU-64", "hull", "Model._fusion", "max\\(st_j\\) \\+ (1\\.0) \\+ 1e-9", 1, 1.0], ["HU-65", "hull", "Model._fusion", "> (2\\.0) \\+ 1e-9", 1, 2.0], ["HU-66", "hull", "Model.section_points", "outside / (0\\.1)", 1, 0.1], ["HU-67", "hull", "Model.section_points", "<= (1e-3) and abs\\(ztop", 1, 0.001], ["HU-68", "hull", "Model._half_section", "max\\((0\\.02) \\* yd, 2e-3\\)", 1, 0.02], ["HU-69", "hull", "Model._half_section", "yd, (2e-3)\\)", 1, 0.002], ["HU-70", "hull", "build", "> (0\\.03)\\)", 2, 0.03], ["MT-01", "metrics", "MeshAccess.wl", "slope < (0\\.3)", 1, 0.3], ["MT-01", "metrics", "MeshAccess.buttock", "< (0\\.3)\\s", 1, 0.3], ["MT-03", "metrics", "table_check", "> (5\\.0)\\]", 1, 5.0], ["MT-04", "metrics", "body_check", "P\\[:, 0\\] > (0\\.02)", 1, 0.02], ["MT-05", "metrics", "body_check", "b\\[\"ymax\"\\] \\+ (0\\.05)", 1, 0.05], ["LN-40", "lines", "_seed_from_every_column", "m\\.sum\\(\\) >= (3) ", 1, 3], ["LN-41", "lines", "_drawn_body_height", "v >= (0\\.5) \\* e", 1, 0.5], ["LN-42", "lines", "_drawn_body_height", ">= (2)\\), float\\(\"nan\"\\)\\)", 1, 2], ["LN-43", "lines", "_breadth_corroboration", "abs\\(k / kk - 1\\) < (0\\.01) for", 1, 0.01], ["LN-44", "lines", "registration_evidence", "view_height\\(lp, S, view, lp\\.s_t\\) \\* (1\\.05)", 1, 1.05], ["LN-45", "lines", "registration_evidence", "lp\\.s_t\\) \\* (1\\.15)\\)\\)\\)", 1, 1.15], ["LN-46", "lines", "registration_evidence", "both\\.sum\\(\\) >= (2) and", 1, 2], ["LN-47", "lines", "registration_evidence", "> (3\\.0) / lp\\.s_t", 1, 3.0], ["LN-48", "lines", "_line_handles", "<= (0\\.01) \\* lp\\.fd\\.scale", 1, 0.01], ["FB-01", "fallback", "grid_of", "max\\(zs\\) - min\\(zs\\) <= (1e-6)", 1, 1e-6], ["FB-02", "fallback", "grid_of", "max\\(zs\\) - min\\(zs\\) <= (1e-3)", 1, 1e-3], ["FB-03", "fallback", "complete_block", "j - i \\+ 1 >= (2) and", 1, 2], ["FB-04", "fallback", "complete_block", "k1 - k0 \\+ 1 >= (2):", 1, 2], ["FB-05", "fallback", "_label_m", "< (5e-4)", 1, 5e-4], ["LN-69", "lines", "wl_labels", "WL_LONG_LINE \* \(\(hi - lo\) \* (1\.1)\)", 1, 1.1]]
# (编号, 模块, 常量名, 冻结值)
CONSTS = [["LN-01", "lines", "MATCH_TOL", 0.006], ["LN-02", "lines", "MATCH_MARGIN", 1.8], ["LN-03", "lines", "MATCH_GAP", 0.004], ["HU-72", "hull", "T_KEEL", 0.005], ["HU-73", "hull", "RHO_OK", 1.15], ["HU-74", "hull", "RHO_OFF", 1.6], ["HU-75", "hull", "K_MAX", 4.0], ["HU-76", "hull", "N_MIN", 1.2], ["HU-77", "hull", "N_MAX", 6.0], ["HU-78", "hull", "SHAPE_LAM", 0.0005], ["HU-79", "hull", "KNOT_TOL", 0.01], ["HU-80", "hull", "COARSE_REL", 0.005], ["HU-81", "hull", "EXP_LO", 0.01], ["HU-82", "hull", "LOW_H", 0.05], ["HU-83", "hull", "LOW_TOL", 0.02], ["HU-84", "hull", "LOW_SLOPE", 100.0], ["HU-85", "hull", "LOW_EDGE", 0.12], ["RS-01", "hull", "NT", 200], ["LN-36", "lines", "SEED_MERGE", 0.01], ["LN-37", "lines", "SEED_CAP", 16], ["LN-38", "lines", "OUTER_OVERLAP", 0.5], ["LN-39", "lines", "OUTER_LIMIT", 1.5], ["LN-49", "lines", "ASYM_TOL", 0.005], ["LN-50", "lines", "ASYM_SHARE", 0.9], ["LN-51", "lines", "ASYM_PAIR", 5], ["LN-52", "lines", "ASYM_PAIR_SHARE", 0.5], ["LN-53", "lines", "ASYM_BAND", 1.03], ["LN-54", "lines", "ASYM_SPAN", 3], ["LN-55", "lines", "ASYM_CONVERGE", 0.3], ["LN-56", "lines", "ASYM_XTOL", 0.1], ["LN-57", "lines", "ASYM_SAMPLES", 400], ["LN-58", "lines", "LABEL_DEV", 0.01], ["LN-59", "lines", "STATION_LABEL_X", 0.3], ["LN-60", "lines", "STATION_LABEL_Y", 0.5], ["LN-61", "lines", "STATION_LABEL_MIN", 3], ["LN-62", "lines", "STATION_LINE_X", 0.01], ["LN-63", "lines", "WL_LABEL_TOL", 0.02], ["LN-64", "lines", "WL_LABEL_HALF", 0.5], ["LN-65", "lines", "WL_LABEL_XH", 3], ["LN-66", "lines", "WL_LONG_LINE", 0.9], ["LN-67", "lines", "WL_BAND", 1.05], ["LN-68", "lines", "WL_MARGIN", 0.05]]
# (编号, 模块, 函数, 参数名, 冻结值)
DEFAULTS = [["IO-03", "dxfio", "Drawing.curves_in", "frac", 0.9], ["TB-23", "table", "find_tables", "min_rows", 3], ["TB-24", "table", "find_tables", "min_cols", 2], ["RS-02", "hull", "corners", "min_turn_deg", 20.0], ["RS-03", "hull", "densify", "n", 400], ["RS-04", "hull", "Model._shape_pts", "N", 30], ["RS-05", "hull", "Model._blend", "n", 30], ["RS-06", "hull", "build", "dx", 0.1], ["RS-07", "hull", "build", "ND", 11], ["MT-02", "metrics", "cell_semantics", "tol_mm", 5.0]]
# (编号, 选项名, 冻结的搭法用的值)
OPTIONS = [["HU-71", "ring_n", 128]]

SOURCE = {}


def source(mod):
    """一个模块的源码和语法树只读一遍。"""
    if mod not in SOURCE:
        text = (SKILL / FILES[mod]).read_text(encoding="utf-8")
        SOURCE[mod] = (text.splitlines(), ast.parse(text))
    return SOURCE[mod]


def scope_node(tree, qual):
    cand = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if "." in qual:
        cls, meth = qual.split(".")
        hit = [m for n in cand if isinstance(n, ast.ClassDef) and n.name == cls
               for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == meth]
        hit = hit or [n for n in cand if n.name == meth]           # 嵌在方法里的函数，名字记成 Class.函数
    else:
        hit = [n for n in cand if n.name == qual]
    return hit[0] if len(hit) == 1 else None


def module_constants(tree):
    """模块级的简单赋值：NAME = 值；NAME, NAME = 值, 值。每个名字对应赋过它的值（可能不止一次）。"""
    out = {}
    for n in tree.body:
        if not isinstance(n, ast.Assign) or len(n.targets) != 1:
            continue
        tgt, val = n.targets[0], n.value
        if isinstance(tgt, ast.Name):
            out.setdefault(tgt.id, []).append(val)
        elif isinstance(tgt, ast.Tuple) and isinstance(val, ast.Tuple) and len(tgt.elts) == len(val.elts) and all(isinstance(e, ast.Name) for e in tgt.elts):
            for e, v in zip(tgt.elts, val.elts):
                out.setdefault(e.id, []).append(v)
    return out


CONSTS_OF = {}


def constants(mod):
    if mod not in CONSTS_OF:
        CONSTS_OF[mod] = module_constants(source(mod)[1])
    return CONSTS_OF[mod]


def func_of(mod, func):
    """函数，或者类的方法（名字记成 Class.方法）。"""
    f = mod
    for part in func.split("."):
        f = getattr(f, part)
    return f.__func__ if hasattr(f, "__func__") else f


class FrozenThresholds(unittest.TestCase):
    def test_inline_thresholds_have_the_frozen_values(self):
        bad = []
        for id_, file, scope, pattern, n, value in INLINE:
            lines, tree = source(file)
            node = scope_node(tree, scope)
            if node is None:
                bad.append((id_, f"找不到作用域 {scope}"))
                continue
            found = [m.group(1) for ln in range(node.lineno, node.end_lineno + 1) for m in re.finditer(pattern, lines[ln - 1])]
            vals = {float(x.replace("\\", "")) for x in found}
            if len(found) != n or vals != {float(value)}:
                bad.append((id_, f"规格 {n} 处、{value!r}；现在 {len(found)} 处、{sorted(vals)!r}"))
        self.assertEqual(bad, [], "写死在函数里的判别门槛和冻结表不一样了；改了值要同时改 references/lines-plan-thresholds.md")

    def test_module_constants_have_the_frozen_values(self):
        bad = []
        for id_, file, name, value in CONSTS:
            got = [ast.literal_eval(v) for v in constants(file).get(name, [])]
            if len(got) != 1 or got[0] != value or type(got[0]) is not type(value):
                bad.append((id_, name, got))
        self.assertEqual(bad, [], "模块级常量和冻结表不一样了；改了值要同时改 references/lines-plan-thresholds.md")

    def test_default_arguments_have_the_frozen_values(self):
        bad = []
        for id_, file, func, param, value in DEFAULTS:
            f = func_of(__import__(f"linesplan.{file}", fromlist=[file]), func)
            code = f.__code__
            pos = list(code.co_varnames[:code.co_argcount])                      # 位置参数（含只能按位置传的）
            kwo = list(code.co_varnames[code.co_argcount:code.co_argcount + code.co_kwonlyargcount])     # 只能按名字传的
            d = dict(zip(pos[code.co_argcount - len(f.__defaults__ or ()):], f.__defaults__ or ()))
            d.update({a: v for a, v in zip(kwo, f.__kwdefaults__ or ()) if v is not None})
            if d.get(param) != value or type(d.get(param)) is not type(value):
                bad.append((id_, func, param, d.get(param)))
        self.assertEqual(bad, [], "函数参数的缺省值和冻结表不一样了；改了值要同时改 references/lines-plan-thresholds.md")

    def test_the_frozen_build_options(self):
        opts = __import__("lines_plan").DEFAULT_OPTS
        bad = [(id_, key) for id_, key, value in OPTIONS if opts.get(key) != value or type(opts.get(key)) is not type(value)]
        self.assertEqual(bad, [], "冻结的搭法用的选项和冻结表不一样了；改了值要同时改 references/lines-plan-thresholds.md")

    def test_the_manual_lists_every_threshold(self):
        doc = (SKILL / "references/lines-plan-thresholds.md").read_text(encoding="utf-8")
        ids = {x[0] for x in INLINE + CONSTS + DEFAULTS + OPTIONS}
        self.assertEqual(len(ids), 199, "清点的门槛数和说明里写的对不上")
        missing = [i for i in sorted(ids) if f"`{i}`" not in doc and f"| {i} |" not in doc]
        self.assertEqual(missing, [], "冻结表里的门槛，说明里没有列")


if __name__ == "__main__":
    unittest.main()
