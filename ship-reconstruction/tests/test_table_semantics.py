"""图纸语义中间层（core/table_semantics.py）：表头、站号、格子里的数各是什么意思。整船路径（linesplan/table.py）和历史链（s2lib/tables.py、cad_input.py）
都从这一处取表头的含义，两边对同一张表读出来的站号、水线高度、纵向位置、每一格的数要一致。

- 隔着空白的两个数字不拼成一个数：“WL1 0.750m” 是水线编号 1、高度 0.750 米，不是 10.75 米；
- 站号（没有量纲的编号）和纵向位置（带单位的量）是两样东西：表里两行并存时纵向位置不当站号，记下来当证据；
- 重复的表头不让后一列盖住前一列：数一致就合并，数矛盾就不取数，并说清是哪几格；
- 读不出来的写法（两个数都没写单位）不猜，写明原因；想过的别的读法留作否决记录。
表格都是人工数据（其中五张照 Issue #109 公开的极简表），不含任何真实船舶的数据。"""
import sys
import tempfile
import unittest
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from cad_input import label_metres                                                   # noqa: E402
from core.table_semantics import axis_kind, read_label, read_number, station_positions   # noqa: E402
from linesplan.dxfio import Drawing                                                  # noqa: E402
from linesplan.table import find_tables, read_offset_table, station_positions_of      # noqa: E402
from s2lib import cad, tables                                                        # noqa: E402

# Issue #109 的极简表：行是物理表里的行。A、B、C 按这个排法（站号沿一行）；D、E 是 A、B 物理转置（站号沿一列）
I109 = {"站号": ["0", "1", "2", "3", "4"], "纵向位置(m)": ["0.000", "2.500", "5.000", "7.500", "10.000"],
        "WL0 0.000m": [".400", ".900", "1.100", ".800", ".300"], "WL1 0.750m": [".600", "1.200", "1.500", "1.100", ".500"],
        "WL2 1.500m": [".800", "1.400", "1.700", "1.300", ".700"]}
SHORT = {"WL0 0.000m": "0WL", "WL1 0.750m": "0.75WL", "WL2 1.500m": "1.5WL"}      # B、C、E 把水线表头换成这种写法
NAMES = ["s0", "s1", "s2", "s3", "s4"]
XS = [0.0, 2.5, 5.0, 7.5, 10.0]


def table_dxf(path, rows, insunits=4, cw=60.0, rh=12.0, height=3.5):
    """rows：自上而下的二维文字表（None 是空格）。画全格线，TEXT 居中。"""
    doc = ezdxf.new("R2013")
    doc.header["$INSUNITS"] = insunits
    msp = doc.modelspace()
    n, m = len(rows), max(len(r) for r in rows)
    for i in range(n + 1):
        msp.add_line((0, -i * rh), (m * cw, -i * rh))
    for j in range(m + 1):
        msp.add_line((j * cw, 0), (j * cw, -n * rh))
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            if text:
                msp.add_text(text, dxfattribs={"height": height}).set_placement(((j + 0.5) * cw, -(i + 0.5) * rh), align=TextEntityAlignment.MIDDLE_CENTER)
    doc.saveas(path)
    return path


def transpose(rows):
    return [list(r) for r in zip(*rows)]


def plain(matrix, titled=True):
    """首列是项目名，s0…s4 沿一行。titled：画不画 s0…s4 这一行表头。"""
    head = [["Field"] + NAMES] if titled else [[None] * (1 + len(NAMES))]
    return head + [[k] + v for k, v in matrix.items()]


def issue109_layouts():
    a = dict(I109)
    b = {SHORT.get(k, k): v for k, v in I109.items()}
    c = {k: v for k, v in b.items() if k != "纵向位置(m)"}
    return {"A": plain(a), "B": plain(b), "C": plain(c), "D": transpose(plain(a)), "E": transpose(plain(b)),
            "A-untitled": plain(a, titled=False), "B-untitled": plain(b, titled=False), "C-untitled": plain(c, titled=False),
            "D-untitled": transpose(plain(a, titled=False)), "E-untitled": transpose(plain(b, titled=False))}


def by_id(ot, values):
    """{行号: 值} 按站号自小到大排成列表。"""
    return [values[ri] for ri in sorted(values, key=lambda r: ot.station_of_row[r])]


class LabelReading(unittest.TestCase):
    def test_compound_waterline_label_is_an_id_and_a_height(self):
        r = read_label("WL1 0.750m")
        self.assertEqual((r["kind"], r["id"], r["value"], r["unit"]), ("wl", 1.0, 0.75, "m"))
        joined = [x for x in r["rejected"] if "10.750" in x["reading"]]
        self.assertEqual(len(joined), 1)                                           # 以前“去掉空白再读”的读法留作否决，原因写明
        self.assertIn("空白", joined[0]["reason"])
        self.assertEqual((read_label("WL0 0.000m")["value"], read_label("WL2 1.500m")["value"]), (0.0, 1.5))
        self.assertEqual((read_label("WL 750 mm")["value"], read_label("WL 750 mm")["unit"]), (750.0, "mm"))
        self.assertEqual((read_label("WL1，750mm")["id"], read_label("WL1，750mm")["value"]), (1.0, 750.0))
        self.assertEqual((read_label("水线1 高750毫米")["id"], read_label("水线1 高750毫米")["value"]), (1.0, 750.0))

    def test_bare_number_labels_keep_their_number_as_the_id(self):
        for text, ident in (("300WL", 300.0), ("WL300", 300.0), ("0.75WL", 0.75), ("W.L.500", 500.0), ("水线300", 300.0), ("WL1", 1.0)):
            with self.subTest(text=text):
                r = read_label(text)
                self.assertEqual((r["kind"], r["id"], r["value"]), ("wl", ident, None))   # 没写单位：只记编号，高度的单位另找证据

    def test_two_numbers_without_units_are_not_decided(self):
        r = read_label("WL1 750")
        self.assertEqual((r["kind"], r["id"], r["value"]), ("wl", None, None))
        self.assertTrue(r["rejected"] and "单位" in r["rejected"][0]["reason"])
        self.assertEqual(axis_kind("WL1 750"), "field")                             # 它仍然是项目名，只是定不下是哪一条水线

    def test_station_id_and_longitudinal_coordinate_are_different_kinds(self):
        for text in ("站号", "站 号", "Station", "ST", "肋位", "站", "站 5", "ST5"):
            with self.subTest(text=text):
                self.assertEqual(read_label(text)["kind"], "station")
        for text in ("纵向位置(m)", "纵向坐标", "X (mm)", "x", "ST 2.5m", "站 2 2.500m"):
            with self.subTest(text=text):
                self.assertEqual(read_label(text)["kind"], "station_x")
        self.assertEqual((read_label("2.500")["kind"], read_label("2500mm")["kind"]), ("number", "quantity"))   # 光一个数不说它是哪一种轴
        self.assertEqual((read_label("纵向位置(m)")["free_unit"], read_label("X (mm)")["free_unit"]), ("m", "mm"))
        self.assertEqual((read_label("ST 2.5m")["value"], read_label("ST 2.5m")["unit"]), (2.5, "m"))
        self.assertEqual((axis_kind("纵向位置(m)"), axis_kind("站号"), axis_kind(""), axis_kind("300WL"), axis_kind("甲板边线")),
                         ("coordinate", "axis", "axis", "field", "field"))

    def test_the_other_header_words(self):
        for text, kind in (("BL", "bl"), ("B.L.", "bl"), ("基线", "bl"), ("船底线", "bl"), ("船底", "bottom"), ("Keel", "bottom"), ("基线高", "bottom"),
                           ("甲板边线", "deck"), ("主甲板边线", "deck"), ("Main deck", "deck"), ("甲板边线高度", "deck_z"), ("甲板边线半宽", "deck_y"),
                           ("1000剖", "buttock"), ("B500", "buttock"), ("纵剖1000", "buttock"), ("纵剖 1.000m", "buttock"),
                           ("半宽值", "half"), ("Half breadth", "half"), ("高度值", "height"), ("Height", "height"),
                           ("站号\\项目", "corner"), ("Station / Item", "corner"), ("0", "number"), (".400", "number"), ("2.500", "number"),
                           ("2500mm", "quantity"), ("1 2", "numbers"), ("", "blank"), ("Field", "unknown"), ("项目", "unknown"), ("WL1 750", "wl")):
            with self.subTest(text=text):
                self.assertEqual(read_label(text)["kind"], kind)
        self.assertEqual((read_label("1000剖")["id"], read_label("纵剖 1.000m")["value"]), (1000.0, 1.0))


class NumberReading(unittest.TestCase):
    def test_one_number_is_one_run_of_digits(self):
        for text, value in (("1250", 1250.0), (".400", 0.4), ("-3.5", -3.5), ("+.5", 0.5), ("5.", 5.0), ("１２.５", 12.5), ("−5", -5.0)):
            with self.subTest(text=text):
                self.assertEqual(read_number(text), (value, None))

    def test_numbers_separated_by_whitespace_are_not_joined_silently(self):
        self.assertEqual(read_number("1 250"), (1250.0, "千分位分组写法"))                 # 严格的千分位分组才算一个数，并写明
        self.assertEqual(read_number("12,500"), (12500.0, "千分位分组写法"))
        self.assertEqual(read_number("- 5"), (-5.0, "正负号和数字分开写"))
        for text in ("0 .400", "1 25", "1/2", "1,25", "1. 5"):
            with self.subTest(text=text):
                value, why = read_number(text)
                self.assertIsNone(value)
                self.assertIn("个数字", why)
        self.assertIsNone(read_number("abc")[0])
        self.assertIsNone(read_number("")[0])


class StationPositions(unittest.TestCase):
    def test_positions_must_be_equally_spaced_per_station(self):
        ok = station_positions([0, 1, 2, 3, 4], [0, 2.5, 5, 7.5, 10])
        self.assertEqual((ok["ok"], ok["spacing_m"], ok["origin_m"], ok["max_dev_mm"]), (True, 2.5, 0.0, 0.0))
        half = station_positions([0, 0.5, 1, 2], [None, 1.75, 3.5, 7.0])                   # 站号有小数：按站号等距
        self.assertEqual((half["ok"], round(half["spacing_m"], 6), half["n"]), (True, 3.5, 3))
        shifted = station_positions([0, 1, 2], [4.0, 7.5, 11.0])                           # 原点不在 0 号站
        self.assertEqual((shifted["ok"], shifted["spacing_m"], shifted["origin_m"]), (True, 3.5, 4.0))
        bad = station_positions([0, 1, 2, 3, 4], [0, 2.5, 5, 9, 10])
        self.assertEqual((bad["ok"], round(bad["max_dev_mm"])), (False, 1050.0))
        self.assertIn("不成等距", bad["reason"])
        self.assertIsNone(station_positions([0, 1], [0, 2.5])["ok"])                      # 不足 3 个，核不了


class BothToolsReadTheSameTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.paths = {name: table_dxf(cls.root / f"{name}.dxf", rows) for name, rows in issue109_layouts().items()}

    def whole_ship(self, name):
        ot, layout = read_offset_table(find_tables(Drawing(self.paths[name])))
        self.assertTrue(ot.station_of_row, name)
        return ot, layout

    def s2(self, name):
        data = cad.read(ezdxf.readfile(self.paths[name]))
        found = tables.extract(data, cad.inventory(data), None)
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_station_ids_are_not_the_longitudinal_coordinates(self):
        """Issue #109 的 A、B、D、E：站号行和纵向位置行并存。以前新整船工具在 B、E 里把 0、2.5、5、7.5、10 当成了站号，历史链则两条轴并列、放弃不读。"""
        for name in ("A", "B", "D", "E", "A-untitled", "B-untitled", "D-untitled", "E-untitled"):
            with self.subTest(name=name):
                ot, _ = self.whole_ship(name)
                self.assertEqual(by_id(ot, ot.station_of_row), [0, 1, 2, 3, 4])
                self.assertEqual(by_id(ot, ot.station_x_of_row), XS)
                self.assertEqual(ot.station_x_unit, "m")
                self.assertEqual([c.role for c in ot.columns if c.role == "x"], ["x"])
                pos = station_positions_of(ot)
                self.assertEqual((pos["ok"], pos["spacing_m"], pos["max_dev_mm"]), (True, 2.5, 0.0))
                rejected = [a for a in ot.rejected_axes if a["kind"] == "station_x"]
                self.assertEqual(len(rejected), 1)                                   # 没当站号列用的那条轴，连同原因留档
                self.assertIn("纵向位置", rejected[0]["why"])
                table = self.s2(name)
                self.assertEqual(sorted({float(c["station_label"]) for c in table["cells"]}), [0, 1, 2, 3, 4])
                self.assertEqual(sorted({c["station_m"] for c in table["cells"]}), XS)
                self.assertEqual(len(table["cells"]), 15)

    def test_without_the_longitudinal_row_there_is_no_x_axis(self):
        for name in ("C", "C-untitled"):
            with self.subTest(name=name):
                ot, layout = self.whole_ship(name)
                self.assertEqual((by_id(ot, ot.station_of_row), ot.station_x_of_row, layout), ([0, 1, 2, 3, 4], {}, "transposed"))
                table = self.s2(name)
                self.assertEqual((len(table["cells"]), sorted({c["station_m"] for c in table["cells"]})), (15, [None]))

    def test_compound_waterline_headers_give_the_height_in_both_tools(self):
        """Issue #109 的 A、D：表头“WL1 0.750m”。以前新整船工具三条水线都认不出，历史链读成 10.75 米、21.5 米。"""
        for name in ("A", "D", "A-untitled", "D-untitled"):
            with self.subTest(name=name):
                ot, _ = self.whole_ship(name)
                self.assertEqual(sorted(c.param for c in ot.columns if c.role == "wl"), [0.0, 750.0, 1500.0])   # 表头里写明了单位：换成毫米计
                self.assertEqual(ot.cells[(1, "wl", 750.0)][:2], (1.2, "1.200"))
                self.assertEqual(ot.cells[(0, "wl", 0.0)][:2], (0.4, ".400"))     # 小数点前没有 0 的数也是数
                levels = {c["field_label"]: c["level_m"] for c in self.s2(name)["cells"]}
                self.assertEqual(levels, {"WL0 0.000m": 0.0, "WL1 0.750m": 0.75, "WL2 1.500m": 1.5})

    def test_short_waterline_headers_are_unchanged(self):
        for name in ("B", "C", "E", "B-untitled", "C-untitled", "E-untitled"):
            with self.subTest(name=name):
                ot, _ = self.whole_ship(name)
                self.assertEqual(sorted(c.param for c in ot.columns if c.role == "wl"), [0.0, 0.75, 1.5])
                self.assertTrue(all(c["level_m"] is None for c in self.s2(name)["cells"]))   # 表里没写单位，高度是多少米历史链不知道，照实是 None

    def test_both_tools_read_every_cell_the_same(self):
        for name in issue109_layouts():
            with self.subTest(name=name):
                ot, _ = self.whole_ship(name)
                param = {c.label: c.param for c in ot.columns if c.role == "wl"}
                mine = {(st, param[c.label]): v[0] for (st, role, p), v in ot.cells.items() if role == "wl" for c in [ot.columns[v[3]]]}
                theirs = {(float(c["station_label"]), param[c["field_label"]]): c["value"] for c in self.s2(name)["cells"]}
                self.assertEqual(mine, theirs)
                self.assertEqual(len(mine), 15)


class OtherWritings(unittest.TestCase):
    """换一组数、换几种写法：不是只认 Issue #109 那一张。"""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)

    def read(self, name, rows):
        path = table_dxf(self.root / f"{name}.dxf", rows)
        ot, _ = read_offset_table(find_tables(Drawing(path)))
        data = cad.read(ezdxf.readfile(path))
        found = tables.extract(data, cad.inventory(data), None)
        return ot, (found[0] if len(found) == 1 else None)

    def test_frame_numbers_millimetres_and_chinese_words(self):
        ids = ["0", "2", "4", "6", "8", "10", "12"]
        matrix = {"肋位": ids, "X(mm)": [str(600 * i) for i in range(7)],
                  "水线0 500毫米": [str(300 + 10 * i) for i in range(7)], "水线1 1000毫米": [str(400 + 10 * i) for i in range(7)],
                  "水线2 1500毫米": [str(450 + 5 * i) for i in range(7)]}
        rows = [[None] + [f"F{i}" for i in range(7)]] + [[k] + v for k, v in matrix.items()]   # 三个项目才够得上一张型值表（至少认出 3 列）
        for name, layout in (("plain", rows), ("transposed", transpose(rows))):
            with self.subTest(layout=name):
                ot, table = self.read(name, layout)
                self.assertEqual(by_id(ot, ot.station_of_row), [0, 2, 4, 6, 8, 10, 12])
                self.assertEqual([round(x, 6) for x in by_id(ot, ot.station_x_of_row)], [0, 0.6, 1.2, 1.8, 2.4, 3.0, 3.6])
                self.assertEqual(sorted(c.param for c in ot.columns if c.role == "wl"), [500.0, 1000.0, 1500.0])
                self.assertEqual(round(station_positions_of(ot)["spacing_m"], 6), 0.3)     # 每两个肋位 0.6 米
                self.assertEqual(len(table["cells"]), 21)
                self.assertEqual(sorted({round(c["station_m"], 6) for c in table["cells"]}), [0, 0.6, 1.2, 1.8, 2.4, 3.0, 3.6])

    def test_a_table_with_only_longitudinal_positions(self):
        matrix = {"纵向位置(m)": ["0.000", "2.500", "5.000", "7.500", "10.000"], "0WL": [".400", ".900", "1.100", ".800", ".300"],
                  "0.75WL": [".600", "1.200", "1.500", "1.100", ".500"], "1.5WL": [".800", "1.400", "1.700", "1.300", ".700"]}
        ot, table = self.read("xonly", [[None] + NAMES] + [[k] + v for k, v in matrix.items()])
        self.assertEqual((by_id(ot, ot.station_of_row), by_id(ot, ot.station_x_of_row), ot.station_axis), (XS, XS, "station_x"))
        self.assertEqual(len(table["cells"]), 15)
        self.assertEqual(sorted({c["station_m"] for c in table["cells"]}), XS)

    def test_duplicate_headers_with_equal_numbers_are_merged(self):
        rows = [["站号", "300WL", "WL300", "500WL"]] + [[str(i), str(400 + 10 * i), str(400 + 10 * i), str(500 + 10 * i)] for i in range(5)]
        ot, table = self.read("dup", rows)
        self.assertEqual(sorted({c.param for c in ot.columns if c.role == "wl"}), [300.0, 500.0])   # 两列表头都还在，只是格合成了一格
        self.assertEqual({(d["role"], d["param"], tuple(d["columns"])) for d in ot.duplicates}, {("wl", 300.0, (2, 3))})
        self.assertEqual(ot.cells[(0, "wl", 300.0)][:2], (400.0, "400"))
        self.assertEqual(len(ot.cells), 10)
        self.assertEqual(len(table["cells"]), 10)                                   # 历史链：重复的那一列去掉了
        self.assertEqual(len(table["merged_fields"]), 5)
        self.assertEqual((table["merged_fields"][0]["fields"], table["merged_fields"][0]["value"]), (["300WL", "WL300"], 400.0))
        self.assertNotIn("conflicting_fields", table)                                 # 没有矛盾就不添这一项（历史链的结果不添空的字段）

    def test_duplicate_headers_with_different_numbers_are_not_overwritten(self):
        rows = [["站号", "300WL", "WL300", "500WL"]] + [[str(i), str(400 + 10 * i), str(900 - 10 * i), str(500 + 10 * i)] for i in range(5)]
        ot, table = self.read("conflict", rows)
        self.assertEqual(len(ot.conflicts), 5)
        c = next(x for x in ot.conflicts if x["station"] == 0)
        self.assertEqual((c["columns"], c["values"], c["raw"]), ([2, 3], [400.0, 900.0], ["400", "900"]))
        cell = ot.cells[(0, "wl", 300.0)]
        self.assertEqual((cell[0], cell[1], ot.columns[cell[3]].index + 1), (None, "400|900", 2))   # 这一格不取数；原文写两列印的数，不当空格补
        self.assertEqual(ot.cells[(0, "wl", 500.0)][0], 500.0)                       # 别的列照常
        self.assertTrue(any("不让后一列盖住前一列" in n for n in ot.notes))
        bad = [x for x in table["cells"] if x["status"] == "conflict"]
        self.assertEqual(len(bad), 10)                                              # 两列各 5 格
        self.assertEqual((sorted(bad[0]["values"]), bad[0]["value"], bad[0]["value_m"]), ([400.0, 900.0], None, None))
        self.assertEqual(len(table["conflicting_fields"]), 5)
        self.assertNotIn("merged_fields", table)

    def test_an_ambiguous_header_is_left_unknown_with_the_reason(self):
        rows = [["站号", "WL1 750", "0WL"]] + [[str(i), str(400 + 10 * i), str(300 + 10 * i)] for i in range(5)]
        ot, table = self.read("ambiguous", rows)
        self.assertEqual([c.role for c in ot.columns], ["station", "unknown", "wl"])
        self.assertTrue(any("第 2 列“WL1 750”" in n for n in ot.notes))
        self.assertEqual({c["field_label"]: c["level_m"] for c in table["cells"]}, {"WL1 750": None, "0WL": None})

    def test_cells_with_several_numbers(self):
        pairs = [("1 250", "0 .400"), ("2 500", "abc"), ("1250", "/"), ("1 25", "1250"), ("1250", "1250")]
        rows = [["站号", "300WL", "500WL"]] + [[str(i), a, b] for i, (a, b) in enumerate(pairs)]
        ot, table = self.read("cells", rows)
        self.assertEqual([ot.cells[(i, "wl", 300.0)][:2] for i in range(4)], [(1250.0, "1 250"), (2500.0, "2 500"), (1250.0, "1250"), (None, "1 25")])
        self.assertEqual(ot.cells[(0, "wl", 500.0)][:2], (None, "0 .400"))        # 分不清是一个数还是两个数：不读，原文留着，不崩
        self.assertEqual({c["status"] for c in table["cells"]}, {"numeric", "non_numeric"})
        self.assertEqual(next(c["value"] for c in table["cells"] if c["raw_texts"] == ["1 250"]), 1250.0)
        self.assertTrue(all(c["value"] is None for c in table["cells"] if c["raw_texts"] == ["0 .400"]))

    def test_two_longitudinal_columns_are_not_used(self):
        matrix = {"站号": ["0", "1", "2", "3", "4"], "纵向位置(m)": ["0.0", "2.5", "5.0", "7.5", "10.0"], "X(mm)": ["0", "2500", "5000", "7500", "10000"],
                  "0WL": [".400", ".900", "1.100", ".800", ".300"], "0.75WL": [".600", "1.200", "1.500", "1.100", ".500"],
                  "1.5WL": [".800", "1.400", "1.700", "1.300", ".700"]}
        ot, table = self.read("twox", [[None] + NAMES] + [[k] + v for k, v in matrix.items()])
        self.assertEqual(by_id(ot, ot.station_of_row), [0, 1, 2, 3, 4])
        self.assertEqual((ot.station_x_of_row, ot.station_x_unit), ({}, None))
        self.assertTrue(any("都是纵向坐标" in n for n in ot.notes))
        self.assertEqual(len(table["cells"]), 15)
        self.assertTrue(all("station_x_m" not in c for c in table["cells"]))

    def test_the_historical_locator_reads_compound_headers(self):
        for text, height in (("WL 0.75m", 0.75), ("WL 750mm", 0.75), ("WL1 0.750m", 0.75), ("W.L.750", None), ("WL1 750", None), ("ST 2.5m", None)):
            with self.subTest(text=text):
                self.assertEqual(label_metres(text, "height"), height)
        for text, x in (("ST 2.5m", 2.5), ("ST 2 2.500m", 2.5), ("站 2 2.500m", 2.5), ("ST 2", None), ("纵向位置(m)", None), ("WL1 0.750m", None)):
            with self.subTest(text=text):
                self.assertEqual(label_metres(text, "station"), x)


if __name__ == "__main__":
    unittest.main()
