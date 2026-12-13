"""按用途定级（scripts/grade_by_use.py）的测试。运行目录大多是现场搭的（回执、质量数字、模型文件的内容随意，指纹对得上就行），
再用两条路径真跑出来的小船核一遍定级工具读的是不是它们实际写的格式。不读任何真实图纸。

三类各过各的门禁：视觉展示看网格和共用基准，科学几何看船壳自量的数字、弱项和读图时图跟船壳对不对得上，
结构功能看结构件的来源、板厚、互核，和两项这个 Skill 现在拿不出的东西（独立验收记录、工程批准）；
每道门槛超了只翻自己那一项；文件和回执记的指纹对不上是阻塞；假设逐条列进清单；连跑两遍输出逐字节一样。

异常证据（T28，独立验收 Issue #108 的八类）一概不放行：NaN/Infinity 的 JSON、负的或不成数的误差、布尔/小数冒充整数计数、
残缺的坐标契约、和另一次运行混着来的 quality.json、声称封闭可网格本身对不上的 hull.glb、没有网格证据的实体构件、
和这一套对不上的读图目录——该卡的卡（门禁项不过），证据对不上号的阻塞（退出码 4）。"""
import contextlib
import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "benchmarks" / "lines-plan"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_by_use as G                                             # noqa: E402
import delivery_note as N                                            # noqa: E402
import lines_plan as cli                                              # noqa: E402
from synth_lines_plan import CASES, Form, build                        # noqa: E402
from test_arrangement import Fixtures, complete_plan, run_cli, write_json   # noqa: E402
from test_lines_plan import without_displacement_figures               # noqa: E402

TINY = Form(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0],
            aft_body=1.0, fore_body=3.0, bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04,
            drafts={"A": 0.5, "B": 0.6})
CONTRACT = dict(version="S6.1", reference_frame="vessel", storage="gltf_y_up", unit="m", origin_in_reference_m=[0.0, 0.0, 0.0],
                reference_to_storage_rotation=[[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
POP = object()
# 各项都在门槛以内的质量数字（数值取合成套件里常见的量级）
GOOD = dict(
    网格与拓扑=dict(verification_status="executed", closed_verified=True, self_intersection_pairs=0, components=1, topology={k: 0 for k in G.BAD_MESH}),
    型值表_对网格=dict(比了的格数=308, 平均毫米=0.3, 最大毫米=3.0),
    横剖线图剖面=dict(剖面条数=18, 平均毫米=0.4, 最大毫米=5.0, 不到10毫米的剖面="18/18"),
    留一法=dict(平均毫米=0.8, 最大毫米=24.0, 不到10毫米的剖面="17/18"),
    图线落在模型上=dict(线数=56, 最远不到20毫米的线=44, 全部线里最远毫米=1687.0),
    排水体积={"A级": dict(模型立方米=100.0, 图上吨=100.05, 差百分比=-0.05)})


def digest(b):
    return hashlib.sha256(b).hexdigest()


def glb_bytes(meshes):
    """现场搭一个最小的 GLB（一个命名网格一份顶点/三角形），够定级工具解析就行。"""
    js = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=list(range(len(meshes))))],
              nodes=[dict(mesh=i, name=n) for i, (n, _, _) in enumerate(meshes)], meshes=[],
              accessors=[], bufferViews=[], buffers=[])
    buf = bytearray()

    def view(b):
        js["bufferViews"].append(dict(buffer=0, byteOffset=len(buf), byteLength=len(b)))
        buf.extend(b)
        return len(js["bufferViews"]) - 1

    for i, (name, verts, faces) in enumerate(meshes):
        pv = view(b"".join(struct.pack("<3f", *v) for v in verts))
        js["accessors"].append(dict(bufferView=pv, componentType=5126, count=len(verts), type="VEC3",
                                    min=[min(v[k] for v in verts) for k in range(3)], max=[max(v[k] for v in verts) for k in range(3)]))
        iv = view(b"".join(struct.pack("<3I", *f) for f in faces))
        js["accessors"].append(dict(bufferView=iv, componentType=5125, count=3 * len(faces), type="SCALAR"))
        js["meshes"].append(dict(primitives=[dict(attributes=dict(POSITION=2 * i), indices=2 * i + 1)]))
    js["buffers"].append(dict(byteLength=len(buf)))
    j = json.dumps(js).encode("utf-8")
    body = [struct.pack("<I4s", len(j) + (-len(j) % 4), b"JSON"), j, b" " * (-len(j) % 4),
            struct.pack("<I4s", len(buf) + (-len(buf) % 4), b"BIN\x00"), bytes(buf), b"\0" * (-len(buf) % 4)]
    return struct.pack("<4sII", b"glTF", 2, 12 + sum(map(len, body))) + b"".join(body)


# 一个四面体：封闭、无自交、绕向一致、一整块——夹具里“回执说的”和“网格本身”要一致；一块三角形/两个四面体是坏的
TETRA_V, TETRA_F = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)]
CLOSED_GLB = glb_bytes([("hull", TETRA_V, TETRA_F)])
OPEN_GLB = glb_bytes([("hull", TETRA_V[:3], [(0, 1, 2)])])
TWO_SHELL_GLB = glb_bytes([("hull", TETRA_V, TETRA_F), ("x", [(p[0] + 5.0, p[1], p[2]) for p in TETRA_V], TETRA_F)])


def put(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False)
    Path(path).write_text(text, encoding="utf-8")
    return digest(text.encode("utf-8"))


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def changed(base, **over):
    """复制一份，按路径改几项：changed(GOOD, **{"型值表_对网格.平均毫米": 2.5})；值给 POP 是删掉这一项。"""
    q = json.loads(json.dumps(base))
    for path, v in over.items():
        keys, o = path.split("."), q
        for k in keys[:-1]:
            o = o[k]
        if v is POP:
            del o[keys[-1]]
        else:
            o[keys[-1]] = v
    return q


def hull_run(root, name="hull", status="partial", weak=("stern_flat: 测试",), assumptions=("测试：梁拱的分布是假设",), quality=None, glb=CLOSED_GLB,
             coordinates=None, **receipt):
    d = root / name
    d.mkdir(parents=True)
    (d / "hull.glb").write_bytes(glb)
    q_sha = put(d / "quality.json", GOOD if quality is None else quality)
    rec = dict(schema="test", status=status, engineering_approved=False, formal_calculation_authorized=False, weak=list(weak), assumptions=list(assumptions),
               source=dict(file="lines.dxf", sha256="0" * 64), summary=dict(size_m=dict(length=58.8, breadth=11.0, height=4.4)),
               asset=dict(file="hull.glb", sha256=digest(glb), coordinates=CONTRACT if coordinates is None else coordinates),
               evidence={"quality.json": q_sha})
    rec.update(receipt)
    put(d / "receipt.json", rec)
    return d


def member(cid, cls, status="traced", assumed_fields=None, built=True, check="ok", closed=True, **src):
    s = dict(status=status, status_name="来自图纸" if status == "traced" else "别的", assumed=None, assumed_fields=dict(assumed_fields or {}),
             drawing="ga", entities=[dict(handle="A1", found=True)])
    s.update(src)
    mesh = None if cls == "compartment" else dict(closed_verified=closed, watertight=closed, winding_consistent=closed, pieces=1, self_intersection_pairs=0)
    return dict(id=cid, **{"class": cls}, label=cid, source=s, geometry_spec=dict(thickness=0.008), mesh=mesh,
                geometry_check=None if check is None else dict(status=check), withheld_by=[], built=built, installed=built)


def assembly_run(root, hull, name="assembly", components=(), drawings=None, unresolved=(), assumptions=(), weak=("components_not_all_traced: 测试",),
                 status="partial", readback_ok=True, glb=None, size=(58.8, 11.0, 4.4), hull_sha=None, coordinates=None, **receipt):
    d = root / name
    d.mkdir(parents=True)
    installed = [f"{x['class']}__{x['id']}" for x in components if x.get("class") != "compartment" and x.get("mesh")]
    glb = glb_bytes([("hull", TETRA_V, TETRA_F)] + [(n, [(p[0] + 5.0 + 5.0 * i, p[1], p[2]) for p in TETRA_V], TETRA_F)
                                                    for i, n in enumerate(installed)]) if glb is None else glb
    (d / "assembly.glb").write_bytes(glb)
    i_sha = put(d / "assembly-index.json", list(components))
    r_sha = put(d / "assembly-report.json", dict(components=[]))
    rec = dict(schema="arrangement/1", status=status, engineering_approved=False, formal_calculation_authorized=False,
               hull=dict(file="hull.glb", sha256=hull_sha or load(hull / "receipt.json")["asset"]["sha256"], size_m=list(size),
                         coordinates=CONTRACT if coordinates is None else coordinates),
               plan=dict(file="plan.json", sha256="1" * 64), drawings={"ga": dict(file="ga.dxf", sha256="2" * 64)} if drawings is None else drawings,
               asset=dict(file="assembly.glb", sha256=digest(glb), nodes=len(components) + 1, installed=installed, readback_ok=readback_ok,
                          extras=dict(coordinates=CONTRACT)),
               assumptions=list(assumptions), weak=list(weak), unresolved_notes=list(unresolved),
               evidence={"assembly-index.json": i_sha, "assembly-report.json": r_sha})
    rec.update(receipt)
    put(d / "receipt.json", rec)
    return d


def read_run(root, hull=None, name="read", weak=(), drawing_sha="2" * 64, status="partial", hull_sha=None):
    d = root / name
    d.mkdir(parents=True)
    put(d / "receipt.json", dict(schema="arrangement-candidates/1", status=status, weak=list(weak),
                                 drawing=dict(name="ga", file="ga.dxf", sha256=drawing_sha),
                                 hull=dict(file="hull.glb", sha256=hull_sha or (load(hull / "receipt.json")["asset"]["sha256"] if hull else "9" * 64))))
    return d


def grade(root, hull, assembly=None, reads=(), where="out", extra=()):
    out = root / where
    argv = ["--hull", str(hull), "--out", str(out)] + (["--assembly", str(assembly)] if assembly else []) + sum([["--read", str(r)] for r in reads], [])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = G.main(argv + list(extra))
    return code, json.loads(buf.getvalue()), out


def lines_plan_cli(src, out, ring_n=None):
    """型线图路径的命令行入口（输出目录要它自己建）：回执文件是它写的。"""
    opts = ["--opts", json.dumps(dict(ring_n=ring_n))] if ring_n else []
    buf = io.StringIO()
    with patch.object(sys, "argv", ["lines_plan.py", str(src), "--out", str(out)] + opts), contextlib.redirect_stdout(buf):
        code = cli.main()
    return code, json.loads(buf.getvalue()), load(out / "receipt.json")


def failed(out, cls):
    return [x["name"] for x in load(out / "grading.json")["classes"][cls] if not x["passed"]]


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def usage_error(self, argv):
        """命令行参数写错：退出码 2，不写任何文件。"""
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
            G.main(argv)
        return cm.exception.code


class HullOnly(Base):
    def test_a_good_hull_is_delivered_as_scientific_geometry(self):
        hull = hull_run(self.root)
        code, line, out = grade(self.root, hull)
        self.assertEqual((code, line["status"], line["level"]), (0, "complete", "scientific"))
        self.assertEqual(line["passed"], dict(display=True, scientific=True, structure=None))
        res = load(out / "grading.json")
        self.assertEqual(res["classes"]["structure"], None)                           # 没给装配：结构功能是“没评”，不是“没过”
        self.assertEqual(res["assets"]["hull"]["sha256"], load(hull / "receipt.json")["asset"]["sha256"])
        self.assertEqual(res["engineering_approved"], False)
        self.assertEqual(res["shared_basis"], dict(checked=False, passed=None, evidence={}))
        for f in ("grading.json", "grading.md", "assumptions.json", "SHA256SUMS"):
            self.assertTrue((out / f).is_file(), f)
        self.assertIn("**能交付到的一级：科学几何（研究级）**", (out / "grading.md").read_text(encoding="utf-8"))

    def test_every_assumption_and_weak_item_goes_into_the_inventory(self):
        hull = hull_run(self.root, weak=("stern_flat: 测试甲", "bilge_assumed: 测试乙"), assumptions=("假设一", "假设二"))
        code, line, out = grade(self.root, hull)
        inv = load(out / "assumptions.json")
        self.assertEqual(inv["hull"], dict(status="partial", assumptions=["假设一", "假设二"], weak=["stern_flat: 测试甲", "bilge_assumed: 测试乙"]))
        self.assertEqual(inv["reads"], [])
        self.assertIsNone(inv["assembly"])
        c = load(out / "grading.json")["assumptions_count"]
        self.assertEqual((c["hull"], c["hull_weak"]), (2, 2))

    def test_each_limit_over_turns_only_its_own_item(self):
        cases = {"型值表_对网格.平均毫米": 2.5, "型值表_对网格.最大毫米": 12.0, "横剖线图剖面.平均毫米": 2.5, "留一法.平均毫米": 3.5,
                 "排水体积.A级.差百分比": 1.5, "排水体积.A级.差百分比": -1.5}
        names = {"型值表_对网格.平均毫米": "table_vs_mesh_mean", "型值表_对网格.最大毫米": "table_vs_mesh_max", "横剖线图剖面.平均毫米": "body_sections_mean",
                 "留一法.平均毫米": "loo_mean", "排水体积.A级.差百分比": "displacement_vs_drawing"}
        for i, (path, v) in enumerate(cases.items()):
            with self.subTest(path=path, value=v):
                code, line, out = grade(self.root, hull_run(self.root, name=f"hull{i}", quality=changed(GOOD, **{path: v})), where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "display"))
                self.assertEqual(line["passed"]["display"], True)
                self.assertEqual(failed(out, "scientific"), [names[path]])

    def test_numbers_that_are_missing_or_not_numbers_do_not_pass(self):
        for i, q in enumerate((changed(GOOD, **{"留一法": POP}), changed(GOOD, **{"型值表_对网格.平均毫米": "0.3"}), changed(GOOD, **{"横剖线图剖面.平均毫米": True}))):
            with self.subTest(i=i):
                code, line, out = grade(self.root, hull_run(self.root, name=f"hull{i}", quality=q), where=f"out{i}")
                self.assertEqual(line["passed"]["scientific"], False)
                self.assertEqual(line["passed"]["display"], True)

    def test_a_drawing_without_a_displacement_figure_is_not_penalised(self):
        code, line, out = grade(self.root, hull_run(self.root, quality=changed(GOOD, 排水体积={})))
        self.assertEqual(line["level"], "scientific")
        item = [x for x in load(out / "grading.json")["classes"]["scientific"] if x["name"] == "displacement_vs_drawing"][0]
        self.assertEqual((item["passed"], item["actual"], item["note"]), (True, None, "本次质量报告没有可用的排水量对图比较结果，未比较"))

    def test_a_compared_displacement_item_names_the_density_premise(self):
        """T42（Issue #108 评论 7657750156、7658046001）：比过排水体积和图上写的吨数，说明里要写明换算的水密度；恰为 0% 也是比过。
        没比的、写成不成数的（证据坏）两种说明照旧，不带这一句。过没过只看差百分比，不看这句话。"""
        def item_of(tag, quality):
            code, line, out = grade(self.root, hull_run(self.root, name="hull-" + tag, quality=quality), where="out-" + tag)
            return line, [x for x in load(out / "grading.json")["classes"]["scientific"] if x["name"] == "displacement_vs_drawing"][0]
        line, item = item_of("compared", GOOD)
        self.assertEqual((line["level"], item["passed"], item["actual"], item["limit"]), ("scientific", True, 0.05, 1.0))
        self.assertTrue(item["note"].startswith("%；各载重情况的排水体积对图上写的数，取最差的一个（"), item["note"])
        self.assertIn("按水密度 1.000 t/m³ 将模型浸没体积换算为质量再比，比较结果仅在此假设下成立", item["note"])
        for tag, v, passed in (("zero", 0.0, True), ("over", 1.5, False)):
            line, item = item_of(tag, changed(GOOD, **{"排水体积.A级.差百分比": v}))
            self.assertEqual((item["passed"], item["actual"]), (passed, v), "恰为 0% 也是比过；超了门槛也是比过，门槛不变")
            self.assertIn("1.000 t/m³", item["note"])
        for tag, q in (("empty", changed(GOOD, 排水体积={})), ("none", changed(GOOD, **{"排水体积.A级.差百分比": None})),
                       ("bool", changed(GOOD, **{"排水体积.A级.差百分比": True}))):
            line, item = item_of(tag, q)
            self.assertNotIn("t/m³", item["note"], item["note"])

    def test_weak_items_that_carry_assumptions_are_allowed_and_others_block(self):
        cases = ((("bilge_assumed: 甲", "stern_flat: 乙", "no_camber: 丙"), True), (("weak_registration: 甲",), False), (("coarse_table: 甲",), False),
                 (("scale_from_header_only: 甲",), False), (("something_new: 甲",), False))
        for i, (weak, ok) in enumerate(cases):
            with self.subTest(weak=weak):
                code, line, out = grade(self.root, hull_run(self.root, name=f"hull{i}", weak=weak), where=f"out{i}")
                self.assertEqual(line["passed"]["scientific"], ok, weak)
                self.assertEqual("no_blocking_weak" in failed(out, "scientific"), not ok, weak)
                rep = load(out / "grading.json")["report"]["allowed_weak_present"]
                self.assertEqual(rep, sorted(w.split(":")[0] for w in weak) if ok else [])

    def test_reported_but_not_gated_numbers_come_from_the_quality_file(self):
        code, line, out = grade(self.root, hull_run(self.root))
        r = load(out / "grading.json")["report"]
        self.assertEqual((r["body_sections_max_mm"], r["body_sections_within_10mm"], r["loo_max_mm"]), (5.0, "18/18", 24.0))
        self.assertEqual(r["curves_on_model"], dict(线数=56, 最远不到20毫米的线=44, 全部线里最远毫米=1687.0))
        # 留一法最大、剖面对模型最大很大，也不卡科学几何
        q = changed(GOOD, **{"留一法.最大毫米": 159.2, "横剖线图剖面.最大毫米": 19.8})
        code, line, out = grade(self.root, hull_run(self.root, name="h2", quality=q), where="out2")
        self.assertEqual(line["level"], "scientific")

    def test_mesh_defects_fail_display(self):
        cases = {"网格与拓扑.closed_verified": False, "网格与拓扑.self_intersection_pairs": 3, "网格与拓扑.components": 2,
                 "网格与拓扑.topology.boundary_edges": 4, "网格与拓扑.topology.degenerate_faces": 1}
        for i, (path, v) in enumerate(cases.items()):
            with self.subTest(path=path):
                code, line, out = grade(self.root, hull_run(self.root, name=f"hull{i}", quality=changed(GOOD, **{path: v})), where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "none"))
                self.assertEqual(line["passed"], dict(display=False, scientific=False, structure=None))

    def test_a_hull_without_a_coordinate_contract_is_not_delivered(self):
        bare = hull_run(self.root, asset=dict(file="hull.glb", sha256=digest(CLOSED_GLB), coordinates=None))
        code, line, out = grade(self.root, bare)
        self.assertEqual((code, line["level"]), (10, "none"))
        self.assertEqual(failed(out, "display"), ["hull_has_contract"])

    def test_gates_can_be_tightened_and_the_gates_used_are_recorded(self):
        code, line, out = grade(self.root, hull_run(self.root), extra=["--gates", '{"table_mean_mm": 0.1}'])
        self.assertEqual((code, failed(out, "scientific")), (10, ["table_vs_mesh_mean"]))
        self.assertEqual(load(out / "grading.json")["gates_used"]["table_mean_mm"], 0.1)
        self.assertEqual(load(out / "grading.json")["gates_used"]["table_max_mm"], G.GATES["scientific"]["table_max_mm"])
        hull = hull_run(self.root, name="h2")
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(self.root / "x"), "--gates", '{"table_mean": 0.1}']), 2)
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(self.root / "x"), "--gates", "[1]"]), 2)
        self.assertFalse((self.root / "x").exists())

    def test_require_decides_the_exit_code_not_the_level(self):
        q = changed(GOOD, **{"型值表_对网格.平均毫米": 2.5})
        hull = hull_run(self.root, quality=q)
        for i, (req, code) in enumerate((("display", 0), ("scientific", 10), ("none", 0))):
            with self.subTest(require=req):
                c, line, out = grade(self.root, hull, where=f"out{i}", extra=["--require", req])
                self.assertEqual((c, line["status"], line["level"]), (code, "complete" if code == 0 else "partial", "display"))
        hull = hull_run(self.root, name="h2")
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(self.root / "x"), "--require", "structure"]), 2)

    def test_a_model_file_that_changed_after_the_run_is_blocked(self):
        hull = hull_run(self.root)
        (hull / "hull.glb").write_bytes(b"hull-bytes-and-more")
        code, line, out = grade(self.root, hull)
        self.assertEqual((code, line["status"]), (4, "blocked"))
        self.assertIn("指纹对不上", load(out / "grading.json")["error"]["message"])
        self.assertFalse((out / "assumptions.json").exists())

    def test_inputs_that_cannot_be_graded_are_blocked_with_a_reason(self):
        cases = [hull_run(self.root, name="b0", status="blocked"), hull_run(self.root, name="b1", status="failed")]
        miss = hull_run(self.root, name="b2")
        (miss / "quality.json").unlink()
        bad = hull_run(self.root, name="b3")
        (bad / "receipt.json").write_text("{", encoding="utf-8")
        cases += [miss, bad]
        for i, d in enumerate(cases):
            with self.subTest(d=d.name):
                code, line, out = grade(self.root, d, where=f"out{i}")
                self.assertEqual((code, line["status"]), (4, "blocked"), d.name)
                self.assertTrue(load(out / "grading.json")["error"]["message"])

    def test_output_directory_rules(self):
        hull = hull_run(self.root)
        (self.root / "exists").mkdir()
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(self.root / "exists")]), 2)
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(hull / "inside")]), 2)
        self.assertEqual(self.usage_error(["--hull", str(hull), "--out", str(self.root)]), 2)
        self.assertFalse((hull / "inside").exists())

    def test_two_runs_are_byte_identical(self):
        hull = hull_run(self.root)
        grade(self.root, hull, where="out1")
        grade(self.root, hull, where="out2")
        for f in ("grading.json", "grading.md", "assumptions.json", "SHA256SUMS"):
            self.assertEqual((self.root / "out1" / f).read_bytes(), (self.root / "out2" / f).read_bytes(), f)


class WithAssembly(Base):
    TRACED = (member("DECK1", "deck"), member("TOP1", "plate"), member("BH1", "bulkhead"), member("FR1", "frame"), member("HOLD1", "compartment"))

    def test_structural_members_all_traced_still_lack_the_two_things_this_skill_cannot_issue(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=())
        read = read_run(self.root, hull)
        code, line, out = grade(self.root, hull, asm, [read])
        self.assertEqual((code, line["level"]), (0, "scientific"))
        self.assertEqual(line["passed"], dict(display=True, scientific=True, structure=False))
        self.assertEqual(failed(out, "display"), [])
        self.assertEqual(failed(out, "structure"), ["independent_acceptance_on_record", "engineering_approved"])
        res = load(out / "grading.json")
        self.assertEqual(res["shared_basis"]["passed"], True)
        self.assertEqual(res["shared_basis"]["evidence"]["drawings"], {"ga": dict(file="ga.dxf", sha256="2" * 64)})
        self.assertEqual(res["evidence"]["assembly"].keys(), {"receipt.json", "assembly.glb", "assembly-report.json", "assembly-index.json"})

    def test_untraced_members_assumed_thickness_and_missing_cross_checks_are_listed(self):
        comps = (member("DECK1", "deck", status="partial", assumed_fields={"thickness": "图上没注板厚"}), member("BH1", "bulkhead", status="assumed"),
                 member("FR1", "frame", check=None), member("BH9", "bulkhead", built=False), member("TOP1", "plate"), member("HOLD1", "compartment", status="partial"))
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=comps)
        code, line, out = grade(self.root, hull, asm, [read_run(self.root, hull)], extra=["--require", "none"])
        self.assertEqual((code, line["level"]), (0, "display"))                        # 有纯假设的构件：装配到不了科学几何
        self.assertEqual(failed(out, "scientific"), ["components_from_drawings", "components_cross_checked"])
        self.assertEqual({x["name"]: x for x in load(out / "grading.json")["classes"]["scientific"]}["components_from_drawings"]["actual"], dict(count=1, ids=["BH1"]))
        items = {x["name"]: x for x in load(out / "grading.json")["classes"]["structure"]}
        self.assertEqual([n for n in items if n.startswith("structural_") or n.startswith("thickness") or n == "no_unresolved_notes" if not items[n]["passed"]],
                         ["structural_members_all_built", "structural_members_traced", "thickness_from_drawing", "structural_members_cross_checked"])
        self.assertEqual(items["structural_members_traced"]["actual"], dict(ok=2, total=4, not_traced=["DECK1", "BH1"]))   # 建出来、装上的结构件 4 个（舱室不算，BH9 没建）
        self.assertEqual(items["thickness_from_drawing"]["actual"], dict(count=1, ids=["DECK1"]))
        self.assertEqual(items["structural_members_all_built"]["actual"], dict(count=1, ids=["BH9"]))
        self.assertEqual(items["structural_members_cross_checked"]["actual"], dict(ok=3, total=4, unchecked=["FR1"]))
        page = (out / "grading.md").read_text(encoding="utf-8")                # T09（F-1）：带清单的实测值写成人话，定级表里不再印 JSON
        self.assertNotIn('{"', page)
        self.assertIn("| 1 个：BH1 |", page)
        self.assertIn("| 2/4：DECK1、BH1 |", page)
        self.assertIn("| 3/4：FR1 |", page)

    def test_a_hull_that_is_scientific_does_not_lift_an_assembly_that_is_not(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=(member("BH1", "bulkhead"), member("FR1", "frame", status="assumed", assumed="测试：位置是猜的")))
        code, line, out = grade(self.root, hull, asm, extra=["--require", "none"])
        res = load(out / "grading.json")
        self.assertEqual((res["assets"]["hull"]["level"], res["assets"]["assembly"]["level"], res["level"]), ("scientific", "display", "display"))
        self.assertEqual(line["passed"], dict(display=True, scientific=False, structure=False))
        text = (out / "grading.md").read_text(encoding="utf-8")
        self.assertIn("| 船壳（`hull.glb`） | 科学几何（研究级） |", text)
        self.assertIn("| 船壳＋装配（`assembly.glb`） | 视觉展示（研究模型） |", text)
        grade(self.root, hull, where="hull-only")
        self.assertEqual(load(self.root / "hull-only" / "grading.json")["level"], "scientific")     # 船壳单独定级是科学几何
        code, line, out = grade(self.root, hull, asm, where="req-display", extra=["--require", "display"])
        self.assertEqual(code, 0)

    def test_without_structural_members_the_structure_gate_fails(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=(member("HOLD1", "compartment"),))
        code, line, out = grade(self.root, hull, asm, [read_run(self.root, hull)])
        self.assertIn("structural_members_present", failed(out, "structure"))

    def test_an_unresolved_note_blocks_structure(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=(), unresolved=[dict(clause="测试：禁止安装 WINCH2", kind="prohibited", kind_name="禁止安装")])
        code, line, out = grade(self.root, hull, asm, [read_run(self.root, hull)])
        self.assertEqual(failed(out, "structure"), ["no_unresolved_notes", "independent_acceptance_on_record", "engineering_approved"])
        self.assertEqual(load(out / "assumptions.json")["assembly"]["unresolved_notes"], [dict(clause="测试：禁止安装 WINCH2", kind_name="禁止安装")])

    def test_reads_must_be_given_and_belong_to_this_delivery(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=())
        code, line, out = grade(self.root, hull, asm)
        self.assertIn("reads_on_same_basis", failed(out, "structure"))                       # 没给读图目录：图和船壳对没对上无从核
        self.assertEqual(line["passed"]["scientific"], True)                                  # 没给读图目录不影响科学几何
        for i, read in enumerate((read_run(self.root, name="r1", hull_sha="9" * 64), read_run(self.root, hull, name="r2", drawing_sha="8" * 64))):
            with self.subTest(i=i):
                code, line, out = grade(self.root, hull, asm, [read], where=f"out{i}")
                self.assertIn("reads_on_same_basis", failed(out, "structure"))
                self.assertEqual(line["passed"]["scientific"], False)                         # T28：给了读图目录，它说的就得是这一套船壳、这一套图
                self.assertIn("reads_on_same_basis", failed(out, "scientific"))

    def test_a_drawing_that_disagrees_with_the_hull_fails_scientific_geometry(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=())
        for i, weak in enumerate((("hull_scale_mismatch: 测试",), ("hull_extent_mismatch: 测试",), ("frames_interpolated: 测试", "ruler_ticks_missing: 测试"))):
            with self.subTest(weak=weak):
                code, line, out = grade(self.root, hull, asm, [read_run(self.root, hull, name=f"r{i}", weak=weak)], where=f"out{i}")
                agree = "hull_" in weak[0]
                self.assertEqual(line["passed"]["scientific"], not agree, weak)
                self.assertEqual(line["passed"]["display"], True, weak)
                self.assertEqual("reads_agree_with_hull" in failed(out, "scientific"), agree, weak)
                self.assertEqual(load(out / "assumptions.json")["reads"][0]["weak"], list(weak))

    def test_an_assembly_of_another_hull_or_frame_is_not_delivered_with_this_hull(self):
        hull = hull_run(self.root)
        other = dict(size=(44.4, 9.6, 4.4))
        frame = dict(coordinates=dict(CONTRACT, reference_frame="world"))
        for i, kw in enumerate((dict(hull_sha="7" * 64), other, frame, dict(size=(58.8, 11.0)))):
            with self.subTest(kw=kw):
                asm = assembly_run(self.root, hull, name=f"a{i}", components=self.TRACED, weak=(), **kw)
                code, line, out = grade(self.root, hull, asm, where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "none"))
                self.assertEqual(len(failed(out, "display")), 1)

    def test_an_assembly_is_not_delivered_when_its_hull_is_not(self):
        hull = hull_run(self.root, quality=changed(GOOD, **{"网格与拓扑.closed_verified": False}))
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=())
        code, line, out = grade(self.root, hull, asm)
        self.assertEqual((code, line["level"]), (10, "none"))
        res = load(out / "grading.json")
        self.assertEqual((res["assets"]["hull"]["level"], res["assets"]["assembly"]["level"]), ("none", "none"))
        self.assertEqual(failed(out, "display"), ["hull_mesh_closed"])

    def test_assembly_mesh_problems_fail_display(self):
        hull = hull_run(self.root)
        for i, (comps, kw) in enumerate((((member("BH1", "bulkhead", closed=False),), {}), (self.TRACED, dict(readback_ok=False)))):
            with self.subTest(i=i):
                asm = assembly_run(self.root, hull, name=f"a{i}", components=comps, weak=(), **kw)
                code, line, out = grade(self.root, hull, asm, where=f"out{i}")
                self.assertEqual(line["passed"]["display"], False)
                self.assertEqual(failed(out, "display"), ["components_mesh_closed"] if i == 0 else ["assembly_readback"])

    def test_the_inventory_lists_every_component_with_its_source_state(self):
        comps = (member("DECK1", "deck", status="partial", assumed_fields={"thickness": "图上没注板厚"}), member("BH7", "bulkhead", status="assumed", assumed="测试：位置是猜的"),
                 member("HOLD1", "compartment"), member("WINCH1", "box", status="assumed", assumed="测试"))
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=comps, assumptions=("假设一", "假设二"))
        grade(self.root, hull, asm)
        a = load(self.root / "out" / "assumptions.json")["assembly"]
        self.assertEqual((a["assumptions"], len(a["components"])), (["假设一", "假设二"], 4))
        self.assertEqual([(c["id"], c["status"], c["assumed_fields"]) for c in a["components"]][:2],
                         [("DECK1", "partial", {"thickness": "图上没注板厚"}), ("BH7", "assumed", {})])
        c = load(self.root / "out" / "grading.json")["assumptions_count"]
        self.assertEqual((c["components"], c["installed"], c["installed_not_traced"], c["assembly"]), (4, 4, 3, 2))

    def test_every_item_has_a_chinese_name(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=(member("BH1", "bulkhead"),), unresolved=[dict(clause="测试", kind_name="禁止安装")])
        grade(self.root, hull, asm, [read_run(self.root, hull, weak=("hull_extent_mismatch: 测试",))])
        res = load(self.root / "out" / "grading.json")
        names = {x["name"] for its in res["classes"].values() for x in its}
        self.assertEqual(names, set(G.ITEM_NAME))
        self.assertIn("船壳网格封闭（`hull_mesh_closed`）", (self.root / "out" / "grading.md").read_text(encoding="utf-8"))

    def test_the_sum_file_lists_inputs_and_outputs(self):
        hull = hull_run(self.root)
        asm = assembly_run(self.root, hull, components=self.TRACED, weak=())
        grade(self.root, hull, asm, [read_run(self.root, hull)])
        lines = (self.root / "out" / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        listed = {l.split("  ", 1)[1]: l.split("  ", 1)[0] for l in lines}
        self.assertEqual(set(listed), {"hull/receipt.json", "hull/hull.glb", "hull/quality.json", "assembly/receipt.json", "assembly/assembly.glb",
                                       "assembly/assembly-report.json", "assembly/assembly-index.json", "read_1/receipt.json",
                                       "grading.json", "assumptions.json", "grading.md"})
        self.assertEqual(listed["hull/hull.glb"], digest(CLOSED_GLB))
        self.assertEqual(listed["grading.md"], digest((self.root / "out" / "grading.md").read_bytes()))
        self.assertNotIn(str(self.root), "\n".join(lines))                                    # 清单里不带本机路径


class MalformedEvidence(Base):
    """T28（独立验收 Issue #108）：异常证据一概不放行。该卡的卡（门禁项不过），证据和模型对不上号的阻塞（退出码 4）。"""

    def blocked(self, hull, assembly=None, reads=(), where="out"):
        code, line, out = grade(self.root, hull, assembly, reads, where=where)
        self.assertEqual((code, line["status"]), (4, "blocked"))
        self.assertTrue(load(out / "grading.json")["error"]["message"])
        return load(out / "grading.json")["error"]["message"]

    def test_json_with_nan_or_infinity_is_rejected(self):
        for i, q in enumerate((changed(GOOD, **{"留一法.平均毫米": float("nan")}), changed(GOOD, **{"排水体积.A级.差百分比": float("inf")}))):
            with self.subTest(i=i):
                hull = hull_run(self.root, name=f"h{i}", quality=q)
                message = self.blocked(hull, where=f"out{i}")
                self.assertIn("NaN/Infinity", message)

    def test_negative_or_nonfinite_error_magnitudes_do_not_pass(self):
        names = {"型值表_对网格.平均毫米": "table_vs_mesh_mean", "型值表_对网格.最大毫米": "table_vs_mesh_max", "留一法.平均毫米": "loo_mean"}
        for i, (path, name) in enumerate(names.items()):
            with self.subTest(path=path):
                hull = hull_run(self.root, name=f"h{i}", quality=changed(GOOD, **{path: -5.0}))
                code, line, out = grade(self.root, hull, where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "display"))
                self.assertEqual(line["passed"]["display"], True)
                self.assertEqual(failed(out, "scientific"), [name])
                items = {x["name"]: x for x in load(out / "grading.json")["classes"]["scientific"]}
                self.assertIn("不是非负", items[name]["note"])

    def test_booleans_and_fractions_do_not_pass_as_integer_counters(self):
        cases = {"网格与拓扑.self_intersection_pairs": False, "网格与拓扑.components": 1.0, "网格与拓扑.topology.boundary_edges": False,
                 "网格与拓扑.topology.degenerate_faces": 0.5}
        for i, (path, v) in enumerate(cases.items()):
            with self.subTest(path=path):
                hull = hull_run(self.root, name=f"h{i}", quality=changed(GOOD, **{path: v}))
                code, line, out = grade(self.root, hull, where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "none"), path)              # 布尔/小数冒充计数：不当作“封闭、干净”
                self.assertTrue({"hull_mesh_closed", "hull_mesh_clean"} & set(failed(out, "display")), path)

    def test_incomplete_coordinate_contracts_are_not_delivered(self):
        bare = (("缺旋转", dict(CONTRACT, reference_to_storage_rotation=None)), ("缺原点", dict(CONTRACT, origin_in_reference_m=None)),
                ("单位毫米", dict(CONTRACT, unit="mm")), ("原点两个数", dict(CONTRACT, origin_in_reference_m=[0.0, 0.0])),
                ("旋转不是数", dict(CONTRACT, reference_to_storage_rotation=[[1, "x", 0], [0, 0, 1], [0, -1, 0]])))
        for i, (what, c) in enumerate(bare):
            with self.subTest(what=what):
                hull = hull_run(self.root, name=f"h{i}", coordinates=c)
                code, line, out = grade(self.root, hull, where=f"out{i}")
                self.assertEqual((code, line["level"]), (10, "none"), what)
                self.assertEqual(failed(out, "display"), ["hull_has_contract"], what)

    def test_quality_evidence_must_be_bound_to_this_run(self):
        a = hull_run(self.root, name="a")
        b = hull_run(self.root, name="b", quality=changed(GOOD, **{"型值表_对网格.平均毫米": 0.4}))
        swapped = hull_run(self.root, name="swapped")
        (swapped / "quality.json").write_bytes((b / "quality.json").read_bytes())       # 拿另一次运行的 quality.json 冒充
        message = self.blocked(swapped)
        self.assertIn("quality.json", message)
        for i, kw in enumerate((dict(evidence={}), dict(evidence={"quality.json": "0" * 64}))):
            with self.subTest(i=i):
                self.assertIn("quality.json", self.blocked(hull_run(self.root, name=f"h{i}", **kw), where=f"out{i}"))

    def test_the_mesh_file_is_remeasured_independently_of_quality_json(self):
        for i, glb in enumerate((OPEN_GLB, TWO_SHELL_GLB)):
            with self.subTest(i=i):
                hull = hull_run(self.root, name=f"h{i}", glb=glb)                        # 回执、证据指纹都按这份文件如实记了
                message = self.blocked(hull, where=f"out{i}")
                self.assertIn("独立重测", message)

    def test_mesh_bearing_components_must_come_with_mesh_evidence(self):
        no_mesh = member("DECK1", "deck")
        del no_mesh["mesh"]                                                              # 装上的板类构件没有网格证据
        bool_pairs = member("TOP1", "plate")
        bool_pairs["mesh"] = dict(closed_verified=True, self_intersection_pairs=False, pieces=1)     # 布尔冒充自交对数 0
        two_pieces = member("BH1", "bulkhead")
        two_pieces["mesh"] = dict(closed_verified=True, self_intersection_pairs=0, pieces=2)         # 不是一整块
        compartment = member("HOLD1", "compartment")                                     # 舱室只算体积：没有网格不算坏
        for i, comps in enumerate(((no_mesh,), (bool_pairs,), (two_pieces, compartment))):
            with self.subTest(i=i):
                hull = hull_run(self.root, name=f"h{i}")
                asm = assembly_run(self.root, hull, name=f"a{i}", components=comps, weak=())
                code, line, out = grade(self.root, hull, asm, where=f"out{i}")
                self.assertEqual(line["passed"]["display"], False)
                self.assertEqual(failed(out, "display"), ["components_mesh_closed"])

    def test_installed_components_claims_are_checked_against_the_assembly_file(self):
        hull = hull_run(self.root, name="h")
        asm = assembly_run(self.root, hull, components=(member("DECK1", "deck"),), weak=(), glb=CLOSED_GLB,
                           asset=dict(file="assembly.glb", sha256=digest(CLOSED_GLB), nodes=1, installed=["deck__DECK1"], readback_ok=True))
        message = self.blocked(hull, asm)
        self.assertIn("deck__DECK1", message)

    def test_displacement_figures_that_are_not_numbers_fail(self):
        """图上没写吨位（差百分比 None）是“没比”，不罚；写了可不成数的（字符串、布尔）是证据坏，要卡。"""
        hull = hull_run(self.root, name="none", quality=changed(GOOD, **{"排水体积.A级.差百分比": None}))
        code, line, out = grade(self.root, hull, where="out-none")
        self.assertEqual(line["passed"]["scientific"], True)
        for i, v in enumerate(("百分之一", True)):
            with self.subTest(i=i):
                hull = hull_run(self.root, name=f"h{i}", quality=changed(GOOD, **{"排水体积.A级.差百分比": v}))
                code, line, out = grade(self.root, hull, where=f"out{i}")
                self.assertEqual(line["passed"]["scientific"], False)
                self.assertEqual(line["passed"]["display"], True)
                self.assertIn("displacement_vs_drawing", failed(out, "scientific"))


class InterpretationEvidence(Base):
    """T26：型值表按调用方给的候选解释读的回执，核验记录要齐全、和弱项对得上，记的数字要和这一次的 quality.json 一样。"""
    SPEC = dict(schema="offset-interpretation/1", station_column=1, columns={"2": "bl"})

    def record(self, status="verified", mean=0.3):
        return dict(status=status, schema="offset-interpretation-check/1", standard="交付分级 use-class-gates/1", checks=dict(
            table_vs_mesh_mean=dict(value=mean, limit=2.0, passed=mean <= 2.0), table_vs_mesh_max=dict(value=3.0, limit=10.0, passed=True),
            cells_without_model=dict(value=0, limit=0, passed=True), body_sections_mean=dict(value=0.4, limit=2.0, passed=True),
            loo_mean=dict(value=0.8, limit=3.0, passed=True), labelled_dimensions_agree=dict(value="3/3", limit="全部一致", passed=True)), curves={}, units={})

    def message(self, name, **receipt):
        hull = hull_run(self.root, name=name, **receipt)
        code, line, out = grade(self.root, hull, where=f"out-{name}")
        self.assertEqual((code, line["status"]), (4, "blocked"), line)
        return load(out / "grading.json")["error"]["message"]

    def test_a_receipt_that_used_an_interpretation_without_a_check_record_is_blocked(self):
        self.assertIn("核验记录", self.message("none", table_interpretation=self.SPEC))
        self.assertIn("verified", self.message("bad", table_interpretation=self.SPEC, table_interpretation_check=dict(status="probably")))

    def test_the_check_record_must_agree_with_the_weak_items(self):
        self.assertIn("对不上", self.message("flagged", table_interpretation=self.SPEC, table_interpretation_check=self.record("verified"),
                                            weak=("table_interpretation_unverified: 测试",)))
        self.assertIn("对不上", self.message("unflagged", table_interpretation=self.SPEC, table_interpretation_check=self.record("not_verified")))

    def test_a_verified_record_must_carry_this_run_s_numbers(self):
        self.assertIn("quality.json 对不上", self.message("other", table_interpretation=self.SPEC, table_interpretation_check=self.record("verified", mean=0.25)))
        no_numbers = self.record("verified")
        no_numbers["checks"] = {}
        self.assertIn("没有逐项的数", self.message("bare", table_interpretation=self.SPEC, table_interpretation_check=no_numbers))

    def test_a_verified_interpretation_is_graded_on_its_numbers_and_said_in_the_report(self):
        hull = hull_run(self.root, table_interpretation=self.SPEC, table_interpretation_check=self.record())
        code, line, out = grade(self.root, hull)
        self.assertEqual((code, line["level"]), (0, "scientific"), failed(out, "scientific"))
        said = load(out / "grading.json")["report"]["table_interpretation"]
        self.assertEqual((said["status"], said["checks"]["table_vs_mesh_mean"]["value"]), ("verified", 0.3))
        self.assertEqual(load(out / "assumptions.json")["hull"]["weak"], ["stern_flat: 测试"])

    def test_an_unverified_interpretation_keeps_the_hull_below_scientific_geometry(self):
        hull = hull_run(self.root, table_interpretation=self.SPEC, table_interpretation_check=self.record("not_verified"),
                        weak=("stern_flat: 测试", "table_interpretation_unverified: 型值表对网格，平均 19.09（门槛 2.0）"))
        code, line, out = grade(self.root, hull)
        self.assertEqual((code, line["level"]), (10, "display"))
        self.assertEqual(failed(out, "scientific"), ["no_blocking_weak"])


class EndToEnd(Fixtures, Base):
    """两条路径真跑出来的运行目录：定级工具读的就是它们实际写的格式。"""

    def test_a_small_ship_from_the_lines_plan_path_is_graded_from_its_own_numbers(self):
        src, _ = build(TINY, {}, out=self.root / "gen", name="tiny")
        code, line, rec = lines_plan_cli(src, self.root / "hull", ring_n=24)
        self.assertIn(line["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertIn("weak_registration", [w.split(":")[0] for w in rec["weak"]])      # 这张只有 5 个站的小图认出的线不够多
        code, line, out = grade(self.root, self.root / "hull")
        self.assertEqual((code, line["level"]), (10, "display"))                        # 所以只能当视觉展示：科学几何被弱项卡住
        self.assertEqual(failed(out, "scientific"), ["no_blocking_weak"])
        q = load(self.root / "hull" / "quality.json")
        items = {x["name"]: x for x in load(out / "grading.json")["classes"]["scientific"]}
        for name, group, key in (("table_vs_mesh_mean", "型值表_对网格", "平均毫米"), ("table_vs_mesh_max", "型值表_对网格", "最大毫米"),
                                 ("body_sections_mean", "横剖线图剖面", "平均毫米"), ("loo_mean", "留一法", "平均毫米")):
            self.assertEqual(items[name]["actual"], q[group][key], name)
        self.assertTrue(all(items[n]["passed"] for n in ("table_vs_mesh_mean", "table_vs_mesh_max", "body_sections_mean", "loo_mean")))
        self.assertEqual(load(out / "assumptions.json")["hull"]["assumptions"], rec["assumptions"])

    def test_the_density_premise_of_the_displacement_comparison_travels_with_the_result(self):
        """T42：这张小图印了排水量，比过。换算的水密度在回执假设的首条，假设清单、定级说明和交付说明里都看得到；
        定到的级别和弱项只看原来的数，不因为多这一句而变。"""
        src, _ = build(TINY, {}, out=self.root / "gen", name="tiny")
        code, line, rec = lines_plan_cli(src, self.root / "hull", ring_n=24)
        self.assertTrue(all(v["差百分比"] is not None for v in rec["summary"]["displacement"].values()))
        self.assertEqual(rec["assumptions"][0], cli.DISPLACEMENT_ASSUMPTION)
        code, line, out = grade(self.root, self.root / "hull")
        self.assertEqual((code, line["level"]), (10, "display"))
        self.assertEqual(failed(out, "scientific"), ["no_blocking_weak"])
        self.assertEqual(load(out / "assumptions.json")["hull"]["assumptions"][0], cli.DISPLACEMENT_ASSUMPTION)
        item = [x for x in load(out / "grading.json")["classes"]["scientific"] if x["name"] == "displacement_vs_drawing"][0]
        self.assertIn("1.000 t/m³", item["note"])
        self.assertIn("1.000 t/m³", (out / "grading.md").read_text(encoding="utf-8"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(N.main(["--out", str(self.root / "note"), "--grade", str(out), "--hull", str(self.root / "hull")]), 0, buf.getvalue()[-300:])
        self.assertIn(cli.DISPLACEMENT_ASSUMPTION, (self.root / "note" / "交付说明.md").read_text(encoding="utf-8"))

    def test_a_drawing_without_displacement_figures_adds_no_premise_anywhere(self):
        """图上没写排水量：回执假设、假设清单、定级说明、交付说明里都没有这一句，定级表里照旧记未比较。"""
        src, _ = build(TINY, {}, out=self.root / "gen", name="tiny")
        plain = self.root / "tiny-without-displacement.dxf"
        self.assertGreaterEqual(without_displacement_figures(src, plain), 2)
        code, line, rec = lines_plan_cli(plain, self.root / "hull", ring_n=24)
        self.assertIn(line["status"], ("partial", "complete"), rec.get("blocked"))
        self.assertTrue(all(v["差百分比"] is None for v in rec["summary"]["displacement"].values()))
        self.assertNotIn(cli.DISPLACEMENT_ASSUMPTION, rec["assumptions"])
        code, line, out = grade(self.root, self.root / "hull")
        item = [x for x in load(out / "grading.json")["classes"]["scientific"] if x["name"] == "displacement_vs_drawing"][0]
        self.assertEqual((item["passed"], item["note"]), (True, "本次质量报告没有可用的排水量对图比较结果，未比较"))
        self.assertNotIn("t/m³", (out / "grading.md").read_text(encoding="utf-8"))
        self.assertNotIn("水密度", json.dumps(load(out / "assumptions.json"), ensure_ascii=False))

    def test_the_standard_synthetic_ship_is_scientific_geometry(self):
        src, _ = build(CASES["boxy"], {}, out=self.root / "gen", name="boxy")
        code, line, rec = lines_plan_cli(src, self.root / "hull")
        self.assertIn(line["status"], ("partial", "complete"), rec.get("blocked"))
        code, line, out = grade(self.root, self.root / "hull")
        self.assertEqual((code, line["status"], line["level"]), (0, "complete", "scientific"), failed(out, "scientific"))
        self.assertEqual(failed(out, "display"), [])
        self.assertEqual(load(out / "grading.json")["report"]["allowed_weak_present"], ["stern_flat"])
        self.assertEqual(load(out / "assumptions.json")["hull"]["weak"], rec["weak"])

    def test_an_assembly_from_the_arrangement_tool_is_graded(self):
        plan = self.root / "plan.json"
        write_json(plan, complete_plan(self.h))
        code, line, arec = run_cli(self.dir / "hull.glb", plan, self.root / "assembly", [f"GA={self.dir / 'ga.dxf'}"])
        self.assertEqual(code, 0)
        size = arec["hull"]["size_m"]
        hull = hull_run(self.root, glb=(self.dir / "hull.glb").read_bytes(), coordinates=arec["hull"]["coordinates"],      # 这个合成船壳不是型线图路径出的，回执是搭的
                        summary=dict(size_m=dict(zip(("length", "breadth", "height"), size))))
        code, line, out = grade(self.root, hull, self.root / "assembly")
        self.assertEqual((code, line["level"]), (10, "display"))                        # 布置表里没写视图，构件没有和图纸互核过
        self.assertEqual(failed(out, "display"), [])
        self.assertEqual(failed(out, "scientific"), ["components_cross_checked"])
        self.assertEqual(failed(out, "structure"), ["scientific_gate_passed", "structural_members_cross_checked", "reads_on_same_basis",
                                                     "independent_acceptance_on_record", "engineering_approved"])
        items = {x["name"]: x for x in load(out / "grading.json")["classes"]["structure"]}
        self.assertEqual(items["structural_members_traced"]["actual"], "4/4")                    # 甲板、内底板、横舱壁、肋板都来自图纸
        self.assertEqual(items["thickness_from_drawing"]["actual"], "没有假设的板厚")
        index = load(self.root / "assembly" / "assembly-index.json")
        self.assertEqual(len(load(out / "assumptions.json")["assembly"]["components"]), len(index))


class ShownValueTests(unittest.TestCase):
    """T09（F-1）：带构件编号清单的实测值，在定级表、交付说明里写成人话；结构化的原值仍在 grading.json 里。"""

    def test_id_lists_are_written_in_words(self):
        twenty = [f"C{i:02d}" for i in range(20)]
        self.assertEqual(G.shown(dict(count=67, ids=twenty)), "67 个：C00、C01、C02、C03、C04 等（前 20 个见 grading.json）")
        self.assertEqual(G.shown(dict(count=2, ids=["A", "B"])), "2 个：A、B")
        self.assertEqual(G.shown(dict(count=0, ids=[])), "0 个")
        self.assertEqual(G.shown(dict(ok=8, total=140, not_traced=twenty)), "8/140：C00、C01、C02、C03、C04 等（不是来自图纸的共 132 个，前 20 个见 grading.json）")
        self.assertEqual(G.shown(dict(ok=2, total=4, not_traced=["DECK1", "BH1"])), "2/4：DECK1、BH1")
        self.assertEqual(G.shown(dict(ok=140, total=140, unchecked=[])), "140/140")
        self.assertEqual(G.shown(dict(线数=74, **{"最远不到20毫米的线": 73, "全部线里最远毫米": 29.8})), "线数 74，最远不到20毫米的线 73，全部线里最远毫米 29.8")
        self.assertEqual((G.shown([]), G.shown(["a", "b"])), ("没有", "a、b"))
        self.assertEqual((G.shown(None), G.shown(0.42), G.shown("全部")), ("—", "0.42", "全部"))
        self.assertEqual(G.shown(dict(ok=1, total=2, unchecked=["X"]), base=lambda v: "是" if v else "否"), "1/2：X")   # base 只管单个值
        self.assertEqual(G.shown(dict(a=dict(b=1))), '{"a": {"b": 1}}')           # 嵌套的字典原样按 JSON


if __name__ == "__main__":
    unittest.main()
