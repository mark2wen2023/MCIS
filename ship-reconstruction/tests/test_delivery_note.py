"""交付说明（FB-12）：给评审人先看的一页。它只把回执和定级结果读回来重述——结论和定级一致，数字能拿指纹回查，读不到的写明；不下新的结论。
夹具是自检在一套很小的合成图上留下的输出（只用现场生成的合成图）。
T38 续（Issue #107 评论 7660378544、7660818833）：只有阻塞的船壳回执（可附同图的分流）时没有可定级的模型，结论一栏直接写
“本次提供的船壳运行未交出可定级模型，不作模型定级”，不再叫人去跑必然退出 4 的定级；有模型却没给定级目录的提醒照旧，
别的回执混在一起给时不走这一支，定级结果和交付文件对不上的拒绝照旧。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import grade_by_use as G                                              # noqa: E402
import delivery_note as N                                              # noqa: E402

FULL = (("--route", "route"), ("--hull", "hull"), ("--read", "read"), ("--assembly", "assembly"), ("--grade", "grade"), ("--run", "result"))
SECTIONS = ("## 结论：定到哪一级", "## 出了什么", "## 依据是什么", "## 哪里弱", "## 哪里要人看", "## 不能用来做什么")
UNLINKED = "- **分流记录未能与此船壳原图指纹关联，不作为其恢复依据**"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class DeliveryNoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.work = cls.root / "selftest"
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "selftest", "--out", str(cls.work)], capture_output=True, text=True)
        assert p.returncode == 0, p.stdout[-500:] + p.stderr[-500:]

    def note(self, name, *args):
        out = self.root / name
        p = subprocess.run([sys.executable, str(SKILL / "scripts" / "delivery_note.py"), "--out", str(out), *map(str, args)], capture_output=True, text=True)
        return p, out

    def full(self):
        return [x for pair in FULL for x in (pair[0], self.work / pair[1])]

    def page(self, name="note"):
        return (self.root / name / "交付说明.md").read_text(encoding="utf-8")

    def test_the_page_agrees_with_the_grading_and_names_every_file_it_read(self):
        p, out = self.note("note", *self.full())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "complete")
        self.assertEqual(sorted(x.name for x in out.iterdir()), ["SHA256SUMS", "交付说明.md", "说明依据.json"])
        page = self.page()
        grading = json.loads((self.work / "grade" / "grading.json").read_text(encoding="utf-8"))
        self.assertIn(f"**这套成果定到：{grading['level_name']}。**", page)
        for heading in SECTIONS:
            self.assertIn(heading, page)
        self.assertNotIn(str(self.root), page)                           # 说明里不带本机路径
        basis = json.loads((out / "说明依据.json").read_text(encoding="utf-8"))
        self.assertIs(basis["engineering_approved"], False)
        self.assertEqual(len(basis["files"]), 7)
        for row in basis["files"]:
            self.assertEqual(len(row["sha256"]), 64, row)
        self.assertEqual({r["file"]: r["sha256"] for r in basis["files"]}["grading.json"], sha(self.work / "grade" / "grading.json"))
        self.assertEqual({r["role"] for r in basis["files"]}, {"分流", "船壳", "读布置图", "装配", "定级", "原证据链"})
        for line in (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(sha(out / name), digest)

    def test_the_numbers_are_the_ones_in_the_receipts(self):
        self.note("numbers", *self.full())
        page = self.page("numbers")
        hull = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        asm = json.loads((self.work / "assembly" / "receipt.json").read_text(encoding="utf-8"))
        grading = json.loads((self.work / "grade" / "grading.json").read_text(encoding="utf-8"))
        self.assertIn(hull["asset"]["sha256"][:12], page)
        self.assertIn(asm["asset"]["sha256"][:12], page)
        self.assertIn(f"装配用的船壳就是这一个", page)
        for cls in ("scientific", "structure"):
            for item in grading["classes"][cls]:
                if not item["passed"]:
                    self.assertIn(G.ITEM_NAME[item["name"]], page)
            self.assertIn(f"{G.CLASS_NAME[cls]}**", page)
        self.assertIn("整条是假设的 2 个", page)                           # 自检的两个构件都是纯假设的
        for component in ("DECK_SELFTEST", "BH_SELFTEST"):
            self.assertIn(component, page)
        self.assertIn("视觉展示（研究模型）", page)                        # 自检的小船只到视觉展示
        self.assertNotIn('{"count"', page)                                # T09（F-1）：带清单的实测值写成人话
        self.assertNotIn('{"ok"', page)
        self.assertNotIn('{"线数"', page)

    def test_two_runs_write_the_same_page(self):
        self.note("a", *self.full())
        self.note("b", *self.full())
        for name in ("交付说明.md", "说明依据.json", "SHA256SUMS"):
            self.assertEqual((self.root / "a" / name).read_bytes(), (self.root / "b" / name).read_bytes(), name)

    def test_without_a_grading_directory_it_refuses_to_claim_a_level(self):
        p, _ = self.note("nograde", "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 0, p.stderr)
        page = self.page("nograde")
        self.assertIn("这一页不说能交付到哪一级", page)
        self.assertNotIn("这套成果定到", page)
        self.assertIn("没有定级结果，哪一级都不能说", page)
        self.assertIn("交付以前先跑", page)                                   # 有模型却没给定级目录：提醒照旧（T38 续，Issue #107 评论 7660378544）
        self.assertNotIn("未交出可定级模型", page)
        self.assertIn("weak_registration", page)                          # 回执里的弱项照列

    def test_grading_the_hull_alone_says_the_structure_class_was_not_evaluated(self):
        """只给船壳定级（没有装配）：结构功能在定级结果里是“没评”。这一页要写得出来，写的也是没评——不是没过，更不是都过了。"""
        grade = self.root / "grade-hull-only"
        p = subprocess.run([sys.executable, str(SKILL / "entrypoint.py"), "grade", "--hull", str(self.work / "hull"), "--out", str(grade)], capture_output=True, text=True)
        assert p.returncode == 10, p.stdout[-500:] + p.stderr[-500:]
        grading = json.loads((grade / "grading.json").read_text(encoding="utf-8"))
        self.assertIsNone(grading["classes"]["structure"])
        p, out = self.note("hull-only", "--hull", self.work / "hull", "--grade", grade)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("hull-only")
        self.assertIn(f"**这套成果定到：{grading['level_name']}。**", page)
        self.assertIn("结构功能没评（没有给装配的运行目录）", page)
        for said in ("结构功能的门禁项都过了", "结构功能没过。", "**结构功能**：门禁项全过", "**结构功能**：0 项没过"):
            self.assertNotIn(said, page)
        self.assertIn(f"**{G.CLASS_NAME['scientific']}**", page)            # 评了的那两类照常列没过的项
        self.assertIn(f"**{G.CLASS_NAME['display']}**：门禁项全过", page)
        self.assertNotIn("| 装配 |", page)
        self.assertNotIn("整条是假设", page)
        basis = json.loads((out / "说明依据.json").read_text(encoding="utf-8"))
        self.assertEqual({r["role"] for r in basis["files"]}, {"船壳", "定级"})

    def test_a_hull_run_that_produced_no_model_is_said_so(self):
        """阻塞的整船路径：回执在、模型没有。这一页写“没有交出模型”和原因，不写成出了模型。"""
        hull = self.root / "hull-no-model"
        hull.mkdir()
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        rec.update(status="blocked", asset=None, blocked=["scale_conflict: 图上没有带单位的文字。"], weak=[])
        (hull / "receipt.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        p, _ = self.note("no-model", "--hull", hull)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("no-model")
        self.assertIn("| 船壳 | 没有交出模型 | blocked | — | — |", page)
        self.assertIn("scale_conflict: 图上没有带单位的文字。", page)
        self.assertNotIn("hull.glb", page)
        self.assertNotIn("坐标：契约", page)
        # T38 续（Issue #107 评论 7660378544、7660818833）：只有阻塞的船壳回执时没有可定级的模型，不再叫人去跑必然退出 4 的定级
        self.assertIn("**本次提供的船壳运行未交出可定级模型，不作模型定级。**保留阻塞回执和本说明；缺失证据见下文“出了什么”。", page)
        self.assertNotIn("交付以前先跑", page)
        self.assertNotIn("这一页不说能交付到哪一级", page)

    def no_model_hull(self, name):
        """一份阻塞的船壳回执（回执在、模型没有）。"""
        hull = self.root / name
        hull.mkdir()
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        rec.update(status="blocked", asset=None, blocked=["no_view_registration: 没有一对基准线能让曲线对上型值表。"], weak=[])
        (hull / "receipt.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        return hull

    def test_a_blocked_hull_with_the_routing_of_the_same_drawing_is_not_sent_to_grade_either(self):
        """只给阻塞的船壳回执和同图的分流（真实宿主最终阻塞时的交付）：说明照实写没有可定级的模型，依据里引着这两份回执。"""
        hull = self.no_model_hull("hull-no-model-route")
        p, out = self.note("no-model-route", "--route", self.work / "route", "--hull", hull)
        self.assertEqual((p.returncode, json.loads(p.stdout)["status"]), (0, "complete"), p.stdout + p.stderr)
        page = self.page("no-model-route")
        self.assertIn("**本次提供的船壳运行未交出可定级模型，不作模型定级。**", page)
        self.assertIn("no_view_registration: 没有一对基准线能让曲线对上型值表。", page)
        self.assertIn("没有定级结果，哪一级都不能说", page)
        self.assertNotIn("交付以前先跑", page)
        basis = json.loads((out / "说明依据.json").read_text(encoding="utf-8"))
        self.assertEqual([(r["role"], r["file"]) for r in basis["files"]], [("船壳", "receipt.json"), ("分流", "routing.json")])
        self.assertEqual(basis["files"][0]["sha256"], sha(hull / "receipt.json"), "说明引的回执就是给的那一份（手册里按这个核是哪一次失败）")
        self.assertIs(basis["identity"]["checked"], False)
        # 已关联、没被初筛拦住的正向（T40 续，Issue #109 评论 7663272984）：自检里真实的同图分流，对上的那一行就是船壳回执记的那张原图
        routing = json.loads((self.work / "route" / "routing.json").read_text(encoding="utf-8"))
        source = json.loads((hull / "receipt.json").read_text(encoding="utf-8"))["source"]
        row = next(r for r in routing["drawings"] if r["sha256"] == source["sha256"])
        self.assertEqual((row["file"], row["kind"]), (source["file"], "lines"))
        for said in ("未能与此船壳原图指纹关联", "初筛受阻", "船壳回执记录的结果", "船壳回执记录的解释核验", "`None`"):
            self.assertNotIn(said, page)                                 # 关联上了、分流没拦这张图：不写未关联，也不写成初筛受阻以后的恢复

    def test_a_blocked_hull_mixed_with_other_receipts_keeps_the_usual_reminder(self):
        """阻塞的船壳回执和别的回执（读布置图）一起给时不走“未交出可定级模型”那一支：不把混在一起的几份回执推定成没有模型（Issue #107 评论 7660818833）。"""
        hull = self.no_model_hull("hull-no-model-mixed")
        p, _ = self.note("no-model-mixed", "--hull", hull, "--read", self.work / "read")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("no-model-mixed")
        self.assertIn("这一页不说能交付到哪一级", page)
        self.assertIn("交付以前先跑", page)
        self.assertNotIn("未交出可定级模型", page)
        self.assertIn("| 船壳 | 没有交出模型 | blocked | — | — |", page)

    def test_only_the_original_chain(self):
        p, _ = self.note("chain", "--run", self.work / "result")
        self.assertEqual(p.returncode, 0, p.stderr)
        page = self.page("chain")
        self.assertIn("| 原证据链 | s6/demo-hull.glb |", page)
        self.assertIn("审批指纹", page)
        self.assertNotIn("| 船壳 |", page)

    def test_a_missing_file_blocks_and_says_which(self):
        empty = self.root / "empty"
        empty.mkdir()
        p, out = self.note("blocked", "--hull", empty)
        self.assertEqual(p.returncode, 4)
        self.assertIn("receipt.json", json.loads(p.stdout)["reason"])
        self.assertFalse(out.exists())

    def test_the_grading_must_refer_to_exactly_these_files(self):
        """T28（Issue #108）：定级结果和交付的文件要是一套。换了质量报告，就不写这份说明（退出码 4）。"""
        good, _ = self.note("same", "--hull", self.work / "hull", "--grade", self.work / "grade")
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("定级结果记的证据指纹逐份对过", self.page("same"))
        basis = json.loads((self.root / "same" / "说明依据.json").read_text(encoding="utf-8"))
        self.assertIs(basis["identity"]["checked"], True)
        self.assertIn("hull.glb", {r["file"] for r in basis["identity"]["files"]})
        other = self.root / "hull-swapped"
        shutil.copytree(self.work / "hull", other)
        (other / "quality.json").write_text((self.work / "hull" / "quality.json").read_text(encoding="utf-8").replace("0.", "1."), encoding="utf-8")
        p, out = self.note("swapped", "--hull", other, "--grade", self.work / "grade")
        self.assertEqual(p.returncode, 4)
        self.assertIn("quality.json", json.loads(p.stdout)["reason"])
        self.assertFalse(out.exists())

    def test_nothing_given_or_an_existing_output_directory_is_a_usage_error(self):
        p, _ = self.note("nothing")
        self.assertEqual(p.returncode, 2)
        p, _ = self.note("selftest", "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 2)

    def test_long_lists_name_the_file_that_has_them_all(self):
        many = self.root / "many"
        (many / "hull").mkdir(parents=True)
        receipt = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        receipt["weak"] = [f"weak_{i}: 第 {i} 条写明的弱项" for i in range(10)]
        (many / "hull" / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        self.note("manyout", "--hull", many / "hull")
        page = self.page("manyout")
        self.assertIn("船壳的弱项（10 条，全文见 船壳回执 `receipt.json` 的 `weak`）", page)
        self.assertIn("……其余 2 条见", page)
        self.assertNotIn("weak_9", page)
        self.assertIn("weak_7", page)

    def routing(self, name, drawings=(), cannot=(), weak=(), task="hull"):
        """一份分流回执，字段和 route_drawings.py 写的一样。"""
        d = self.root / name
        d.mkdir()
        (d / "routing.json").write_text(json.dumps(dict(schema="drawing-routes/1", task=task, drawings=list(drawings), paths=[], cannot=list(cannot), weak=list(weak)),
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
        return d

    def hull_like(self, name, **changes):
        """照自检的船壳回执抄一份，改掉几项。"""
        d = self.root / name
        d.mkdir()
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        rec.update(changes)
        (d / "receipt.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        return d

    def test_a_routing_reason_about_the_whole_set_is_not_printed_as_None(self):
        """T40（Issue #109 评论 7654244959）：分流给整套图说的话没有文件名，以前在说明里印成 `None`。
        这份手造的分流里没有 `drawings`，和这份船壳对不上原图指纹：它同时是“缺关联”的对照——整套原因照留，可不拿它当这份船壳的恢复依据（T40 续）。"""
        route = self.routing("route-set", cannot=[dict(drawing=None, why="这套图里没有认得出的型线图，走不了型线图整船路径。原证据链的自动路径只出带证据的局部片体，不是整船")],
                             weak=["no_lines_drawing: 没有型线图，出不了整船船壳"])
        p, _ = self.note("note-set", "--route", route, "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("note-set")
        self.assertIn("整套图纸：这套图里没有认得出的型线图，走不了型线图整船路径", page)
        self.assertNotIn("`None`", page)
        self.assertIn("no_lines_drawing: 没有型线图，出不了整船船壳", page)          # 原分流回执原样保留
        self.assertIn(UNLINKED + "：分流回执里没有原图指纹和它相同的行（不按文件名认）。下面的分流事项原样保留，不用来解释这份船壳是怎么来的。", page)
        self.assertIn("- 分流时报的事（2 条）：", page)
        for said in ("初筛受阻", "船壳回执记录的结果", "船壳回执记录的解释核验"):
            self.assertNotIn(said, page)                                 # 对不上这张图，整套的“没有型线图”就不算拦过它

    def test_the_screening_and_the_hull_receipt_are_told_apart(self):
        """T40：初筛把船壳所依据的那张图判成认不出图种，船壳回执记录的这一路还是跑了。原分流回执留着，另外分别写明初筛受阻和这份船壳回执的结果。
        两份回执谁先谁后，回执里没有记，说明里不断言先后（T40 续）。"""
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        name, said = rec["source"]["file"], "文字里有图种词，但图上既没有认得出的型值表，也没有两头标着 BL 或 CL 的肋位刻度尺"
        route = self.routing("route-unknown", drawings=[dict(file=name, sha256=rec["source"]["sha256"], kind="unknown", kind_name="认不出图种", agreement="none", notes=[said])],
                             cannot=[dict(drawing=name, why=f"认不出图种：{said}。先看图；或者走原证据链的调查")], weak=[f"kind_unknown: {name} 认不出图种"])
        check = dict(status="verified", checks=dict(table_vs_mesh_mean=dict(value=1.25), table_vs_mesh_max=dict(value=3.5)))
        given = dict(table_interpretation=dict(table=1, transposed=False, columns={}), table_interpretation_check=check)
        p, _ = self.note("note-verified", "--route", route, "--hull", self.hull_like("hull-verified", **given))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("note-verified")
        self.assertIn("- 初筛受阻时分流报的事（原分流回执，原样保留）（2 条）：", page)
        self.assertIn(f"`{name}`：认不出图种：{said}。先看图；或者走原证据链的调查", page)
        self.assertIn("**本次提供的船壳回执记录的解释核验**：交付的船壳出自这份船壳回执记录的那次重跑，带着调用方（智能体）的候选解释，"
                      "`table_interpretation_check.status` 是 `verified`——已拿图纸核住", page)
        self.assertNotIn(UNLINKED, page)
        for said in ("随后", "后来", "当时"):
            self.assertNotIn(said, page.split("## 哪里弱")[1].split("## 哪里要人看")[0])     # 不凭两份回执断言先后
        self.note("note-not-verified", "--route", route, "--hull", self.hull_like("hull-not-verified", **dict(given, table_interpretation_check=dict(check, status="not_verified"))))
        weak_part = self.page("note-not-verified").split("## 哪里弱")[1].split("## 哪里要人看")[0]
        self.assertIn("`table_interpretation_check.status` 是 `not_verified`——没有通过图纸证据的核验", weak_part)
        self.assertNotIn("已拿图纸核住", weak_part)                                     # 没核住就不说核住了
        self.note("note-blocked", "--route", route, "--hull", self.hull_like("hull-blocked", status="blocked", asset=None,
                                                                           blocked=["no_view_registration: 没有一对基准线能让两个视图同时对上型值表。"], weak=[]))
        page = self.page("note-blocked")
        self.assertIn("- 初筛受阻时分流报的事（原分流回执，原样保留）", page)
        self.assertIn("- **本次提供的船壳回执记录的结果**：这一份船壳回执记录的是阻塞、没有交出模型", page)

    def test_a_routing_record_that_only_knows_another_drawing_is_not_linked_to_the_hull(self):
        """分流回执里只有另一张图：和这份船壳对不上原图指纹。照旧写“分流时报的事”，另写明未能关联、不作为恢复依据；
        不加初筛受阻和船壳回执结果那两句（T40 续）。"""
        route = self.routing("route-other", drawings=[dict(file="notes.dxf", kind="unknown", kind_name="认不出图种", notes=[])],
                             cannot=[dict(drawing="notes.dxf", why="认不出图种：没有认得出的型值表，没有肋位刻度尺，文字里也没有图种词。先看图；或者走原证据链的调查")],
                             weak=["kind_unknown: notes.dxf 认不出图种"])
        p, _ = self.note("note-other", "--route", route, "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("note-other")
        self.assertIn(UNLINKED, page)
        self.assertIn("- 分流时报的事（2 条）：", page)
        self.assertIn("`notes.dxf`：认不出图种", page)
        for said in ("初筛受阻", "船壳回执记录的结果", "船壳回执记录的解释核验", "`None`"):
            self.assertNotIn(said, page)

    def test_two_different_drawings_with_the_same_file_name_are_not_joined_into_one_recovery(self):
        """T40 续（Issue #109 评论 7658463801、7659016250）：另一套图的分流回执和这份船壳的原图都叫 `input.dxf`，以前按文件名把它们串成同一次恢复。
        现在按原图指纹对：对不上，就写未能关联，不写初筛受阻，也不写船壳回执的结果。"""
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        route = self.routing("route-same-name", drawings=[dict(file="input.dxf", sha256="0" * 64, dxf_sha256="1" * 64, kind="unknown", kind_name="认不出图种", notes=[])],
                             cannot=[dict(drawing="input.dxf", why="认不出图种：没有认得出的型值表，没有肋位刻度尺，文字里也没有图种词。先看图；或者走原证据链的调查")],
                             weak=["kind_unknown: input.dxf 认不出图种"])
        hull = self.hull_like("hull-same-name", source=dict(rec["source"], file="input.dxf"))
        p, _ = self.note("note-same-name", "--route", route, "--hull", hull)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("note-same-name")
        self.assertIn(UNLINKED + "：分流回执里没有原图指纹和它相同的行（不按文件名认）。", page)
        self.assertIn("`input.dxf`：认不出图种", page)
        for said in ("初筛受阻", "船壳回执记录的结果", "船壳回执记录的解释核验"):
            self.assertNotIn(said, page)

    def test_linking_a_routing_record_to_a_hull_has_three_states(self):
        """T40 续：`screened_out` 的三态。None 是未关联，True 是对上了、分流说过做不了，False 是对上了、分流没这么说。只用转换前原件的摘要，不用转换后 DXF 的摘要。"""
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        want = rec["source"]["sha256"]
        row = lambda **changes: dict(dict(file="input.dxf", sha256=want, dxf_sha256="2" * 64, kind="lines", kind_name="型线图"), **changes)
        route = lambda drawings=(), weak=(): dict(drawings=list(drawings), weak=list(weak))
        self.assertIsNone(N.screened_out(None, rec))                                   # 没有分流回执
        self.assertIsNone(N.screened_out(route([row()]), None))                         # 没有船壳回执
        self.assertIsNone(N.screened_out(route([row()]), dict(rec, source=dict(rec["source"], sha256=""))))   # 船壳回执没记原图指纹
        self.assertIsNone(N.screened_out(route([row()]), {k: v for k, v in rec.items() if k != "source"}))
        self.assertIsNone(N.screened_out(route([row(sha256=None)]), rec))               # 分流行没记原图指纹
        self.assertIsNone(N.screened_out(route([dict(file="input.dxf", kind="unknown")]), rec))
        self.assertIsNone(N.screened_out(route([row(sha256="0" * 64, dxf_sha256=want, kind="unknown")]), rec))   # 转换后 DXF 的摘要相同不算对上
        self.assertIsNone(N.screened_out(route([row(sha256="0" * 64)]), rec))           # 没有指纹相同的行
        self.assertIsNone(N.screened_out(route([row(), row(kind="unknown")], ["no_lines_drawing: 没有型线图，出不了整船船壳"]), rec))   # 对上的几行图种矛盾
        self.assertIs(N.screened_out(route([row(kind="unknown")]), rec), True)          # 对上了、认不出图种
        self.assertIs(N.screened_out(route([row(kind="unreadable", dxf_sha256="3" * 64)], ["no_lines_drawing: 没有型线图，出不了整船船壳"]), rec), True)   # 对上了行，整套的“没有型线图”才算拦过它
        self.assertIs(N.screened_out(route([row(kind="unreadable")]), rec), False)   # 对上了行、整套也没说没有型线图
        self.assertIs(N.screened_out(route([row()], ["no_lines_drawing: 没有型线图，出不了整船船壳"]), rec), True)
        self.assertIs(N.screened_out(route([row()], ["kind_unknown: notes.dxf 认不出图种"]), rec), False)   # 对上了、分流没拦这张图
        self.assertIs(N.screened_out(route([row(), row(file="copy.dxf")], ["kind_unknown: notes.dxf 认不出图种"]), rec), False)   # 同一张图在两行里
        self.assertIs(N.screened_out(route([row(kind="unreadable")]), rec), False)

    def test_a_whole_set_reason_counts_only_after_a_row_is_linked(self):
        """T40 续：分流说整套图里没有认得出的型线图，而它的 `drawings` 里有一行和这份船壳的原图指纹相同（那一行读不了）——对上了行，这才算拦过这张图。"""
        rec = json.loads((self.work / "hull" / "receipt.json").read_text(encoding="utf-8"))
        route = self.routing("route-linked-set", drawings=[dict(file=rec["source"]["file"], sha256=rec["source"]["sha256"], kind="unreadable", kind_name="读不了", why="不是 DXF")],
                             cannot=[dict(drawing=None, why="这套图里没有认得出的型线图，走不了型线图整船路径。原证据链的自动路径只出带证据的局部片体，不是整船")],
                             weak=["drawing_unreadable", "no_lines_drawing: 没有型线图，出不了整船船壳"])
        p, _ = self.note("note-linked-set", "--route", route, "--hull", self.work / "hull")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        page = self.page("note-linked-set")
        self.assertIn("- 初筛受阻时分流报的事（原分流回执，原样保留）", page)
        self.assertIn("**本次提供的船壳回执记录的结果**：交付的船壳出自这份船壳回执记录的那次型线图路径运行，没有用候选解释", page)
        self.assertNotIn(UNLINKED, page)

    def test_a_routing_record_given_alone_neither_claims_a_link_nor_fails(self):
        """T40 续：只给分流回执（没有船壳回执可对）：照常出说明、列出分流事项，不写未能关联，也不报错。"""
        route = self.routing("route-alone", drawings=[dict(file="notes.dxf", kind="unknown", kind_name="认不出图种", notes=[])], weak=["kind_unknown: notes.dxf 认不出图种"])
        p, _ = self.note("note-alone", "--route", route)
        self.assertEqual((p.returncode, json.loads(p.stdout)["status"]), (0, "complete"), p.stdout + p.stderr)
        page = self.page("note-alone")
        self.assertIn("kind_unknown: notes.dxf 认不出图种", page)          # 分流的弱项原样列出（弱项是不带文件名字段的字符串）
        for said in (UNLINKED, "初筛受阻", "船壳回执记录的结果", "船壳回执记录的解释核验"):
            self.assertNotIn(said, page)


if __name__ == "__main__":
    unittest.main()
