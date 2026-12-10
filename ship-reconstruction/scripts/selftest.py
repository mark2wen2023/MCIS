#!/usr/bin/env python3
"""自检：装好以后跑一遍，确认这个安装里的各条路径都能用。只用包里自带的合成样例和现场生成的合成图，不读任何真实图纸。

  python scripts/selftest.py --out <新目录>          （安装后：ship-reconstruction selftest --out <新目录>）

每一步都经启动命令走（entrypoint.py；安装后就是 ship-reconstruction <子命令>），所以启动命令认不认这些子命令也一并核了。
依次做，每一步的结果都和已知的答案比（合成图的答案是确定的），不是只看退出码 0：
  预检              preflight：依赖和几何算子能实际执行
  原证据链          用包里自带的合成样例走 plan → workflow（没有审核记录：needs_confirmation）→ seal → run → verify
  判图种、分流      三张现场生成的合成图：型线图认成型线图，认不出的两张报认不出
  整船船壳          5 个站的小型线图 → lines_plan.py：出封闭的船壳，弱项如实列出
  读布置图          没有肋位刻度尺的图：如实报读不出肋位表
  按位置找图元      人工读定的坐标架里按字样找字：句柄对得上
  装配              两个纯假设的构件装到船壳上：来源记成假设，读回一致
  按用途定级        船壳＋装配：只到视觉展示；结构功能卡在独立验收记录和工程批准
  交付说明          把上面的回执和定级结果读回来写成给评审人的一页：结论和定级一致
  只给船壳定级      船壳单独定级：结构功能如实记成没评；这一页照样写得出来，写的也是没评（不是没过，更不是都过了）
  图纸的比例        1:25 缩着画、说明文字不写单位的图：不猜比例，如实阻塞（没有模型、退出码 4，交付说明照实写）；把核对过的比例用 --units-per-m 给了
                    以后，模型和 1:1 的图交出来的一样大
  不认识的子命令    启动命令如实报错，退出码 2

输出（--out 目录里）：selftest.json（每一步的子命令、退出码、耗时，每一项核对的期望值和实际值）、selftest.md（同样的表），以及各步自己的输出目录。
退出码：0 全部和已知答案一致；10 有不一致的（看 selftest.json 里 ok 为假的项：某一步的退出码不对时，后面的步骤不再做）；4 预检没过，后面不做；
       2 命令行参数写错；1 失败（异常）。"""
import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

EXIT = dict(complete=0, partial=10, blocked=4, failed=1)
VERDICT = dict(complete=lambda n: "全部和已知答案一致",
               partial=lambda n: f"有 {n} 项和已知答案不一致",          # 某一步的退出码或某一项核对和预期不一样，后面没做完
               blocked=lambda n: "预检没过，后面的步骤没有做",          # 预检能做，但结果不是 ready
               failed=lambda n: "自检中途出错，没有做完")                # 程序异常；明细在 logs/error.log
HERE = Path(__file__).resolve().parent                  # scripts/
ROOT = HERE.parent                                      # 包根：examples/、tests/、benchmarks/ 的合成图发生器在它下面
# 5 个站的小船：画起来快。它认出的线不够多，所以定级只到视觉展示——这是已知的答案
TINY = dict(name="tiny", L=8.0, B=2.4, D=1.0, n=4, stations=[0, 1, 2, 3, 4], wls=[0.3, 0.6, 0.9], buttocks=[0.5, 1.0], aft_body=1.0, fore_body=3.0,
            bow_overhang=0.4, bilge=0.15, camber=0.03, sheer_aft=0.02, sheer_fwd=0.04, drafts={"A": 0.5, "B": 0.6})
PLAN = dict(schema="arrangement/1", components=[
    dict(id="DECK_SELFTEST", **{"class": "deck"}, geometry=dict(x=[1.0, 6.0], thickness=0.02), source={"assumed": "自检：假设的甲板，不来自任何图纸"}),
    dict(id="BH_SELFTEST", **{"class": "bulkhead"}, geometry=dict(x=2.0, thickness=0.01, z=[0.0, None]), source={"assumed": "自检：假设的横舱壁，不来自任何图纸"})])


class Stop(Exception):
    """某一步的退出码和预期的不一样：后面的步骤做不了了。"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def kinds(weak):
    return sorted({str(w).split(":")[0] for w in weak or []})


def cell(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else "—" if v is None else str(v)


class Selftest:
    def __init__(self, out):
        self.out = out
        self.steps, self.checks, self.error = [], [], None
        self.log = out / "logs"
        self.log.mkdir()

    def run(self, name, subcommand, args, expected):
        """经启动命令跑一个子命令（安装后就是 ship-reconstruction <子命令>），记下命令、退出码、耗时；退出码不在预期里就停。"""
        argv = [sys.executable, str(ROOT / "entrypoint.py"), subcommand, *map(str, args)]
        started = time.monotonic()
        p = subprocess.run(argv, capture_output=True)
        (self.log / f"{name}.stdout").write_bytes(p.stdout)
        (self.log / f"{name}.stderr").write_bytes(p.stderr)
        self.steps.append(dict(step=name, command=f"ship-reconstruction {subcommand}", exit=p.returncode, seconds=round(time.monotonic() - started, 3)))
        (self.out / "selftest.json").write_text(json.dumps(self.report(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if p.returncode not in expected:
            self.checks.append(dict(step=name, item="exit", ok=False, expected=list(expected), actual=p.returncode,
                                    note="退出码和预期不一样；标准输出、标准错误在 logs/ 里"))
            raise Stop(name)
        return p

    def check(self, step, item, passed, expected, actual):
        self.checks.append(dict(step=step, item=item, ok=bool(passed), expected=expected, actual=actual))

    def report(self):
        bad = [c for c in self.checks if not c["ok"]]
        return dict(schema="ship-reconstruction-selftest/1", python=sys.version.split()[0], steps=self.steps, checks=self.checks,
                    failed=len(bad), status="complete" if not bad else "partial", engineering_approved=False, formal_calculation_authorized=False)

    def md(self, status=None):
        rep = self.report()
        status = status or rep["status"]
        if self.error:
            rep["error"] = self.error.strip().splitlines()[-1][:300]
        L = ["# 自检", "", f"**退出码 {EXIT[status]}，结论：{VERDICT[status](rep['failed'])}**", "",
             "只用合成图。下表里退出码 10 的那几步是预期里的：这几条路径在合成图上本来就带着写明的弱项，或者输入本来就不完整。", "",
             "| 步骤 | 命令 | 退出码 | 耗时（秒） |", "|---|---|---|---|"]
        L += [f"| {s['step']} | `{s['command']}` | {s['exit']} | {s['seconds']} |" for s in self.steps]
        L += ["", "| 步骤 | 核对什么 | 结果 | 期望 | 实际 |", "|---|---|---|---|---|"]
        L += [f"| {c['step']} | {c['item']} | {'一致' if c['ok'] else '**不一致**'} | {cell(c['expected'])} | {cell(c['actual'])} |" for c in self.checks]
        if self.error:
            L += ["", "出错那一步的现场（最后几行，全文在 `logs/error.log`）：", "", "```", *self.error.strip().splitlines()[-8:], "```"]
        return "\n".join(L) + "\n"

    def finish(self, status):
        rep = self.report()
        rep["status"], rep["exit"] = status, EXIT[status]
        if self.error:
            rep["error"] = self.error.strip().splitlines()[-1][:300]
        (self.out / "selftest.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (self.out / "selftest.md").write_text(self.md(status), encoding="utf-8")
        print(json.dumps(dict(output="selftest.json", status=status, exit=EXIT[status], steps=len(self.steps), failed=rep["failed"],
                              **({"first_failed": next(c["step"] for c in self.checks if not c["ok"])} if rep["failed"] else {}),
                              **({"error": rep["error"]} if self.error else {})), ensure_ascii=False))
        return EXIT[status]


def original_chain(t):
    """原证据链：和 packaging/verify_install.py 同一组步骤、同一组核对。"""
    fixture = t.out / "fixture"
    shutil.copytree(ROOT / "examples" / "rc1-synthetic", fixture)
    p = t.run("preflight", "preflight", [], {0, 4})
    ready = json.loads(p.stdout).get("status") == "ready"
    t.check("preflight", "status", ready, "ready", json.loads(p.stdout).get("status"))
    if not ready:
        return "blocked"
    t.run("plan", "plan", [fixture / "inputs", "--out", t.out / "plan"], {0})
    review = t.out / "workflow"
    t.run("workflow_unapproved", "workflow", [fixture / "inputs", "--out", review], {4})
    st = load(review / "receipt.json")["status"]
    t.check("workflow_unapproved", "status", st == "needs_confirmation", "needs_confirmation", st)
    t.run("seal", "seal", ["--request", fixture / "request.json"], {0})
    result_dir = t.out / "result"
    p = t.run("run", "run", ["--request", fixture / "request.json", "--out", result_dir], {0, 10})
    t.run("verify", "verify", ["--out", result_dir], {0})
    result = load(result_dir / "result.json")
    t.check("run", "status", result["status"] in ("complete", "partial"), ["complete", "partial"], result["status"])
    t.check("run", "exit_code", result["exit_code"] == p.returncode, p.returncode, result["exit_code"])
    t.check("run", "research_only", result["engineering_approved"] is False and result["formal_calculation_authorized"] is False, [False, False],
            [result["engineering_approved"], result["formal_calculation_authorized"]])
    glbs = 0
    for row in result["assets"]:
        if row["path"].endswith(".glb"):
            data = (result_dir / row["path"]).read_bytes()
            ok = data[:4] == b"glTF" and len(data) == int.from_bytes(data[8:12], "little") and hashlib.sha256(data).hexdigest() == row["sha256"]
            t.check("run", "glb " + row["path"], ok, "glTF 头、长度、指纹都对得上", "对不上" if not ok else "对得上")
            glbs += ok
    t.check("run", "glb_count", glbs > 0, "至少 1 个", glbs)


def synthetic_drawings(t):
    """现场生成三张合成图：小型线图、没有肋位刻度尺的布置图、只有一根线一行字的图。"""
    d = t.out / "drawings"
    d.mkdir()
    lines = module("synth_lines_plan", ROOT / "benchmarks" / "lines-plan" / "synth_lines_plan.py")
    src, _ = lines.build(lines.Form(**TINY), {}, out=d, name="lines_plan")
    arrangement = module("synth_arrangement", ROOT / "tests" / "synth_arrangement.py")
    handles = arrangement.write_drawing(d / "general_arrangement.dxf", blocking=False)
    import ezdxf
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (1000, 0))
    msp.add_text("说明", dxfattribs={"height": 50}).set_placement((0, 200))
    doc.saveas(str(d / "notes.dxf"))
    return d, src, handles


def new_paths(t):
    d, src, handles = synthetic_drawings(t)
    lines = module("synth_lines_plan", ROOT / "benchmarks" / "lines-plan" / "synth_lines_plan.py")
    p = t.run("route", "route", [d, "--out", t.out / "route", "--task", "arrangement"], {10})
    routing = load(t.out / "route" / "routing.json")
    got = {r["file"]: r["kind"] for r in routing["drawings"]}
    t.check("route", "lines_plan.dxf 的图种", got.get("lines_plan.dxf") == "lines", "lines", got.get("lines_plan.dxf"))
    t.check("route", "notes.dxf 的图种", got.get("notes.dxf") == "unknown", "unknown", got.get("notes.dxf"))
    unknown = sorted(w[len("kind_unknown: "):].split(" ")[0] for w in routing["weak"] if w.startswith("kind_unknown: "))
    t.check("route", "认不出的图报出来", unknown == ["general_arrangement.dxf", "notes.dxf"], ["general_arrangement.dxf", "notes.dxf"], unknown)

    hull = t.out / "hull"
    t.run("hull", "hull", [src, "--out", hull, "--opts", '{"ring_n": 24}'], {10})
    rec = load(hull / "receipt.json")
    t.check("hull", "status", rec["status"] == "partial", "partial", rec["status"])
    t.check("hull", "weak", set(kinds(rec["weak"])) == {"weak_registration", "stern_flat"}, ["stern_flat", "weak_registration"], kinds(rec["weak"]))
    t.check("hull", "指纹", load(hull / "receipt.json")["asset"]["sha256"] == sha256(hull / "hull.glb"), "回执里的指纹等于文件指纹", sha256(hull / "hull.glb")[:12])
    t.check("hull", "网格封闭", rec["summary"]["mesh"]["closed"] is True and rec["summary"]["mesh"]["self_intersection_pairs"] == 0, "封闭、自交 0 对",
            rec["summary"]["mesh"])

    ga = d / "general_arrangement.dxf"
    read = t.out / "read"
    t.run("arrangement-read", "arrangement-read", [ga, "--out", read, "--name", "ga"], {10})
    weak = kinds(load(read / "receipt.json")["weak"])
    t.check("arrangement-read", "读不出肋位表如实报", {"ruler_not_found", "frames_not_read"} <= set(weak), ["frames_not_read", "ruler_not_found"], weak)

    p = t.run("arrangement-find", "arrangement-find", ["--drawing", ga, "--hand-view", "profile", "--origin", "0", "0", "--units-per-m", "0.001", "--axes", "xz",
                                                           "--text", "主甲板"], {0})
    found = json.loads(p.stdout)
    t.check("arrangement-find", "字的句柄", found.get("cites", {}).get("texts") == [handles["deck"]], [handles["deck"]], found.get("cites", {}).get("texts"))

    plan = t.out / "plan.json"
    plan.write_text(json.dumps(PLAN, ensure_ascii=False), encoding="utf-8")
    asm = t.out / "assembly"
    t.run("arrangement", "arrangement", [hull / "hull.glb", "--plan", plan, "--out", asm], {10})
    arec = load(asm / "receipt.json")
    t.check("arrangement", "来源记成假设", arec["summary"]["totals"]["assumed"] == 2 and arec["summary"]["totals"]["traced"] == 0, "假设 2、来自图纸 0", arec["summary"]["totals"])
    t.check("arrangement", "读回一致", arec["asset"]["readback_ok"] is True, True, arec["asset"]["readback_ok"])
    t.check("arrangement", "用的是同一个船壳", arec["hull"]["sha256"] == rec["asset"]["sha256"], "装配回执里的船壳指纹等于船壳的", arec["hull"]["sha256"][:12])

    grade = t.out / "grade"
    t.run("grade", "grade", ["--hull", hull, "--assembly", asm, "--out", grade], {10})
    g = load(grade / "grading.json")
    failed = {k: [x["name"] for x in g["classes"][k] if not x["passed"]] for k in ("scientific", "structure")}
    t.check("grade", "整套只到视觉展示", g["level"] == "display", "display", g["level"])
    t.check("grade", "科学几何卡在认出的线不够多、构件是假设", set(failed["scientific"]) == {"no_blocking_weak", "components_from_drawings", "components_cross_checked"},
            ["no_blocking_weak", "components_from_drawings", "components_cross_checked"], failed["scientific"])
    t.check("grade", "结构功能卡在独立验收记录和工程批准", {"independent_acceptance_on_record", "engineering_approved", "structural_members_traced"} <= set(failed["structure"]),
            "independent_acceptance_on_record、engineering_approved、structural_members_traced 在没过的项里", failed["structure"])
    t.check("grade", "假设清单", len(load(grade / "assumptions.json")["assembly"]["components"]) == 2, "装配的构件 2 个都列在假设清单里", len(load(grade / "assumptions.json")["assembly"]["components"]))

    p = t.run("note", "note", ["--route", t.out / "route", "--hull", hull, "--read", read, "--assembly", asm, "--grade", grade, "--run", t.out / "result",
                              "--out", t.out / "note"], {0})
    page = (t.out / "note" / "交付说明.md").read_text(encoding="utf-8")
    t.check("note", "结论和定级一致", f"**这套成果定到：{g['level_name']}。**" in page, f"这套成果定到：{g['level_name']}", "写了" if f"**这套成果定到：{g['level_name']}。**" in page else "没写")
    t.check("note", "船壳指纹对得上", rec["asset"]["sha256"][:12] in page, rec["asset"]["sha256"][:12], "在" if rec["asset"]["sha256"][:12] in page else "不在")
    sections = [h for h in ("## 出了什么", "## 依据是什么", "## 哪里弱", "## 哪里要人看", "## 不能用来做什么") if h in page]
    t.check("note", "四问都在", len(sections) == 5, 5, len(sections))
    basis = load(t.out / "note" / "说明依据.json")["files"]
    t.check("note", "读了哪些文件都记了指纹", len(basis) == 7 and all(len(b["sha256"]) == 64 for b in basis), "7 个文件（分流、船壳、读图、装配、定级两份、原证据链），每个 64 位的指纹", len(basis))

    grade_h = t.out / "grade-hull-only"
    t.run("grade-hull-only", "grade", ["--hull", hull, "--out", grade_h], {10})
    gh = load(grade_h / "grading.json")
    t.check("grade-hull-only", "没有装配时结构功能不评", gh["classes"]["structure"] is None and gh["passed"]["structure"] is None, [None, None],
            [gh["classes"]["structure"], gh["passed"]["structure"]])
    t.run("note-hull-only", "note", ["--hull", hull, "--grade", grade_h, "--out", t.out / "note-hull-only"], {0})
    page = (t.out / "note-hull-only" / "交付说明.md").read_text(encoding="utf-8")
    t.check("note-hull-only", "结论和定级一致", f"**这套成果定到：{gh['level_name']}。**" in page, f"这套成果定到：{gh['level_name']}", "写了" if f"**这套成果定到：{gh['level_name']}。**" in page else "没写")
    said = [s for s in ("结构功能没评（没有给装配的运行目录）。", "- **结构功能**：没评（没有给装配的运行目录）。") if s in page]
    t.check("note-hull-only", "结构功能两处都写的是没评", len(said) == 2, "结论里一处、哪里弱里一处", len(said))
    wrong = [s for s in ("结构功能的门禁项都过了", "结构功能没过。", "**结构功能**：门禁项全过", "**结构功能**：0 项没过") if s in page]
    t.check("note-hull-only", "没把没评说成过或没过", not wrong, "都没有", wrong or "都没有")
    t.check("note-hull-only", "没有装配也写了装配", "| 装配 |" not in page and "整条是假设" not in page, "都没有", "都没有" if "| 装配 |" not in page and "整条是假设" not in page else "写了")

    # ---- 图纸的比例：图按 1:25 缩着画、说明文字里不写单位（以前会崩）----
    reduced, _ = lines.build(lines.CASES["boxy"], dict(units_per_m=40.0, insunits=4, label_units=False), out=d, name="lines_plan_reduced")
    opts = '{"ring_n": 16, "use_body": false}'
    conflict = t.out / "hull-scale-conflict"
    t.run("hull-scale-conflict", "hull", [reduced, "--out", conflict, "--opts", opts], {4})
    rec = load(conflict / "receipt.json")
    t.check("hull-scale-conflict", "不猜比例，如实阻塞", bool(rec.get("blocked")) and rec["blocked"][0].startswith("scale_conflict") and not (conflict / "hull.glb").exists()
            and "error" not in rec, "阻塞 scale_conflict，没有模型，程序没有出错", (rec.get("blocked") or ["没有写原因"])[0][:120])
    t.check("hull-scale-conflict", "两头的数各是多少、怎么办都写了", bool(rec.get("blocked")) and all(s in rec["blocked"][0] for s in ("每米 1000 个图纸单位", "每米就是 40 个图纸单位（1:25 的图）", "--units-per-m")),
            "文件头的比例、型值表算出来的比例、--units-per-m 都在话里", "都在" if rec.get("blocked") and "--units-per-m" in rec["blocked"][0] else "不全")
    p = t.run("note-no-model", "note", ["--hull", conflict, "--out", t.out / "note-no-model"], {0})
    page = (t.out / "note-no-model" / "交付说明.md").read_text(encoding="utf-8")
    t.check("note-no-model", "没有交出模型照实写", "| 船壳 | 没有交出模型 | blocked | — | — |" in page and "scale_conflict" in page, "写了“没有交出模型”和原因", "写了" if "没有交出模型" in page else "没写")
    given = t.out / "hull-scale-given"
    t.run("hull-scale-given", "hull", [reduced, "--out", given, "--units-per-m", "40", "--opts", opts], {10})
    rec = load(given / "receipt.json")
    t.check("hull-scale-given", "用的是调用方给的比例，记成调用方给的", abs(rec["units"]["units_per_m"] - 40) < 1e-6 and "调用方给定" in rec["units"]["basis"]
            and kinds(rec["weak"]) == ["body_sections_not_used", "scale_given_by_caller", "stern_flat"], "每米 40 个图纸单位；弱项 scale_given_by_caller、body_sections_not_used、stern_flat",
            [rec["units"]["units_per_m"], rec["units"]["basis"], kinds(rec["weak"])])
    size = rec["summary"]["size_m"]
    t.check("hull-scale-given", "模型和 1:1 的图交出来的一样大", [round(size[k], 3) for k in ("length", "breadth", "height")] == [58.8, 11.0, 4.4] and rec["summary"]["mesh"]["closed"] is True
            and rec["summary"]["mesh"]["self_intersection_pairs"] == 0 and (given / "hull.glb").is_file(), "长 58.8、宽 11、高 4.4 米，封闭、自交 0 对", [size, rec["summary"]["mesh"]])

    p = t.run("unknown_subcommand", "no-such-subcommand", [], {2})
    err = p.stderr.decode("utf-8", "replace").strip()
    t.check("unknown_subcommand", "不认识的子命令如实报错", "no-such-subcommand" in err, "退出码 2，错误里带着这个子命令的名字", err[-200:])


def main(argv=None):
    p = argparse.ArgumentParser(description="自检：确认这个安装里的各条路径都能用（只用合成图）", formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True, help="输出目录（必须是新目录）")
    a = p.parse_args(argv)
    out = a.out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        p.error(f"输出目录必须是新的：{exc}")
    t = None
    try:
        t = Selftest(out)
        status = "complete"
        if original_chain(t) == "blocked":                      # 预检没过：后面不做
            status = "blocked"
        else:
            new_paths(t)
        if t.report()["failed"]:                           # 退出码都对、但有哪一项核对和已知答案不一致：也是没全过
            status = "partial"
    except Stop as exc:
        status = "blocked" if exc.args[0] == "preflight" else "partial"      # 预检这一步就没跑成：后面的都做不了
    except Exception:                                           # noqa: BLE001 —— 失败也留下记录
        error = traceback.format_exc()
        (t.log if t else out).joinpath("error.log").write_text(error, encoding="utf-8")
        if t is None:
            return EXIT["failed"]
        t.error, status = error, "failed"
    return t.finish(status)


if __name__ == "__main__":
    raise SystemExit(main())
