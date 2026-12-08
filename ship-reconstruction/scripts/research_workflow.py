"""从整套原图运行既有独立技能，研究输出不具备整船安装或工程资格。"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sys

import ezdxf

import agent_workflow
import cad_input
import evidence_axes
import evidence_graph
import independent_cli as cli
import local_controls
import plan_drawings
import projection_survey
import s6
from surface_feedback import repair


def read(path):
    return json.loads(path.read_bytes())


def prepare(drawings, retained, oda, cad):
    """复用留存转换时须同时重读所有原件；单一指纹不得对应多个实例。"""
    rows = agent_workflow.snapshot(drawings)
    if not rows or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("需要非空且可唯一区分的原件")
    root = drawings.parent if drawings.is_file() else drawings
    receipts = read(retained/"conversion.json") if retained else []
    if retained and sorted((r["file"],r["source_sha256"]) for r in receipts) != sorted((r["path"],r["sha256"]) for r in rows):
        raise ValueError("留存转换的整套输入与原件不符")
    by_name = {r["file"]:r for r in receipts}
    cad.mkdir()
    verified = []
    for row in rows:
        src = cli.safe_relative(root,row["path"])
        dst = cad/(row["sha256"]+".dxf")
        if retained:
            receipt = by_name[row["path"]]
            dx = cli.safe_relative(retained,dst.name)
            if src.suffix.lower()==".dxf" and receipt["dxf_sha256"]!=row["sha256"]:
                raise ValueError("原生 DXF 不得以其他文件代替")
            if src.suffix.lower()==".dwg" and not (receipt.get("tool") and len(receipt.get("tool_sha256",""))==64):
                raise ValueError("DWG 转换缺少工具身份及指纹")
        else:
            dx, record = cad_input.convert(src,cad,oda)
            receipt = dict(record or {}, file=row["path"],source_sha256=row["sha256"],dxf_sha256=cli.sha256(dx))
        if dx != dst:
            shutil.copyfile(dx,dst)
        if cli.sha256(dst)!=receipt["dxf_sha256"] or cli.sha256(src)!=row["sha256"]:
            raise ValueError("原件或 DXF 与回执不符")
        verified.append(receipt)
    cli.write_json(cad/"conversion.json",verified)
    return root, rows, verified


def reconstruct(drawings, out, retained, oda):
    env = cli.preflight()
    cli.write_json(out/"preflight.json",env)
    if env["status"]!="ready":
        raise ValueError("依赖预检失败")
    cad = out/"cad"
    originals, rows, receipts = prepare(drawings,retained,oda,cad)
    plan = out/"plan"
    plan.mkdir()
    summary = plan_drawings.build_plan(cad,plan)
    cli.write_json(plan/"plan.json",summary)
    if summary["phase"]=="needs_evidence":
        raise ValueError("原件解析不完整，见 plan/plan.json")
    geo = read(plan/"geometry.json")
    views = read(plan/"view-evidence.json")
    evidence_axes.run(cad,geo,out/"axes.json",receipts)
    axes = read(out/"axes.json")
    rulers = evidence_graph.scope_rulers(axes,views)
    # 此路径只使用当前已提取的标注；完整具名特征调查仍保留在原图调查记录。
    text_index = {"drawing_text_review":[{"dxf_sha256":a["source"],"observations":{
        "datum_labels":a["datum_labels"],"revision_notes":a["revision_notes"]}} for a in axes]}
    graph = evidence_graph.frame_graph(axes,geo,text_index)
    cli.write_json(out/"coordinate-evidence.json",dict(rulers=rulers,frame_graph=graph))
    missing = []
    if rulers:
        missing.append(dict(scope="图解尺适用范围",needed=["目标视图区与尺寸两端的界线句柄","独立横向比例","船轴方向与共同原点"],evidence="coordinate-evidence.json#/rulers"))
    if graph["links"]:
        missing.append(dict(scope="跨图共同基准",needed=graph["required"],evidence="coordinate-evidence.json#/frame_graph/links"))
    projection_survey.run(plan,cad,originals,out/"survey")
    records = read(out/"survey/actual-survey.json")["records"]
    counts = Counter(r["source_sha256"] for r in records)
    assets = []
    trace = ["plan_drawings.build_plan","evidence_axes.run","evidence_graph","projection_survey.run"]
    for i, record in enumerate(records):
        sub = out/f"sheet-{i+1}"
        sub.mkdir()
        source = record["source_sha256"]
        if counts[source] != 1:
            missing.append(dict(scope=source,needed="同图多表的身份及有效版次"))
            continue
        doc = ezdxf.readfile(cad/(record["conversion"]["source_sha256"]+".dxf"))
        try:
            profile, anchors = local_controls.select(doc,source,record,geo)
        except (ValueError,StopIteration) as exc:
            missing.append(dict(scope=source,needed=str(exc) or "原表与图面对应缺失"));continue
        if not profile["regions"]:
            missing.append(dict(scope=source,needed="有独立横剖支持的连续站及原水线"));continue
        # 和历史形成流程使用同一序列化，以便逐字节核验同源证据。
        projection_survey.save(sub/"profile.json",profile)
        projection_survey.save(sub/"anchors.json",anchors)
        base = sub/"model"
        base.mkdir()
        trace.extend(["local_controls.select","s6.local_curve_fallback"])
        s6.local_curve_fallback({"status":"blocked"},sorted(cad.glob("*.dxf")),cad,base,None,
                                "strict",sub/"profile.json",cli.sha256(sub/"profile.json"))
        patches = base/"strict-surfaces"
        report = read(patches/"patch-report.json")
        for ix,region in enumerate(profile["regions"]):
            name = region["id"]
            asset = report["assets"].get(name)
            if not asset:
                missing.append(dict(scope=name,needed="原始 S6 局部建模门禁未通过"));continue
            before = cli.safe_relative(patches,asset["path"])
            row = next(r for r in report["regions"] if r["id"]==name)
            ev = cli.safe_relative(patches,row["evidence"])
            if cli.sha256(before)!=asset["sha256"] or cli.sha256(ev)!=row["evidence_sha256"]:
                raise ValueError("基线模型与逐面证据不一致")
            proof = read(ev)
            if proof["asset"]!=asset["sha256"] or proof["profile"]!=cli.sha256(sub/"profile.json"):
                raise ValueError("原图配准、面证据与模型不一致")
            target = sub/f"feedback-{ix+1}"
            try:
                result = repair(target,before,region,{source:doc},report["vertex_budget_m"],proof)
            except (ValueError,RuntimeError) as exc:
                result = dict(decision="retain_baseline",reason=str(exc),maximum_attempts=1)
            cli.write_json(sub/f"decision-{ix+1}.json",result)
            chosen = target/"waterlines_pchip.glb" if result["decision"]=="accept_local" else before
            assets.append(dict(path=chosen.relative_to(out).as_posix(),sha256=cli.sha256(chosen),
                               role="unsigned_local_hull",common_frame=False,source_dxf_sha256=source,
                               decision=(sub/f"decision-{ix+1}.json").relative_to(out).as_posix(),
                               baseline=before.relative_to(out).as_posix(),baseline_face_evidence=ev.relative_to(out).as_posix(),
                               face_evidence=((target/"face-evidence.json") if chosen!=before else ev).relative_to(out).as_posix(),
                               curve_profile_sha256=proof["profile"]))
            trace.extend(["surface_feedback.repair","holdout_quality"])
    if not assets:
        missing.append(dict(scope="局部船体",needed=["有唯一对应的 XY/XZ/YZ 视图及单位刻度","同一物理位置的横剖及带来源的型值；或独立复核的建模请求"]))
    if agent_workflow.snapshot(drawings)!=rows or any(cli.sha256(cad/(r["source_sha256"]+".dxf"))!=r["dxf_sha256"] for r in receipts):
        raise ValueError("调查或建模期间输入变化")
    cli.write_json(out/"review-needed.json",dict(items=missing,review_route="workflow --review",
                   evidence_fields=["source_sha256","entity_handle","view","reviewer","decision"]))
    code = agent_workflow.record(out,"partial" if assets else "needs_confirmation",10 if assets else 4,
           models=[a["path"] for a in assets],assets=assets,trace=trace,input_bundle_sha256=cli.digest_json(rows),
           registration_approved=False,formal_calculation_authorized=False,missing="review-needed.json")
    cli.write_sums(out)
    return code


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("drawings",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--retained-cad",type=Path,help="可选的已封存转换目录，须带整套原件回执")
    p.add_argument("--oda")
    p.add_argument("--review",type=Path,default=os.environ.get("SHIP_REVIEW_REQUEST"))
    a=p.parse_args()
    source=a.drawings.resolve(strict=True)
    out=a.out.resolve()
    inputs=[source]+([a.retained_cad.resolve(strict=True)] if a.retained_cad else [])
    if any(out.is_relative_to(path) or path.is_relative_to(out) for path in inputs):
        p.error("输入与运行目录须分离")
    out.mkdir(parents=True,exist_ok=False)
    try:
        if a.review:
            return agent_workflow.workflow(source,out,a.review.resolve(strict=True),a.oda)
        return reconstruct(source,out,a.retained_cad,a.oda)
    except (OSError,ValueError,cli.BlockedInput) as exc:
        return agent_workflow.record(out,"blocked",4,reason=str(exc))
    except Exception as exc:
        import traceback
        (out/"error.log").write_text(traceback.format_exc())
        return agent_workflow.record(out,"failed",1,reason=str(exc),diagnostic="error.log")


if __name__=="__main__":
    sys.exit(main())
