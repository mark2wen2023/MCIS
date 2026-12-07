"""从原图开始的可恢复研究任务。审批只从操作者配置的独立封存记录读取。"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp

import independent_cli as cli


def snapshot(drawings):
    files = [drawings] if drawings.is_file() else sorted(drawings.rglob("*"))
    base = drawings.parent if drawings.is_file() else drawings
    return [{"path": p.relative_to(base).as_posix(), "sha256": cli.sha256(p)}
            for p in files if p.is_file() and p.suffix.lower() in {".dwg", ".dxf"}]


def record(root, status, code, **details):
    receipt = dict(status=status, exit_code=code, engineering_approved=False, **details)
    tmp = root / ".receipt.tmp"
    tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(root / "receipt.json")
    print(json.dumps(receipt, ensure_ascii=False))
    return code


def workflow(drawings, out, review, oda):
    rows = snapshot(drawings)
    bundle = cli.digest_json(rows)
    handle = out / "binding.json"
    scripts = Path(__file__).resolve().parent
    runtime = cli.digest_json([(p.relative_to(scripts).as_posix(), cli.sha256(p))
                               for p in sorted(scripts.rglob("*.py"))])
    binding = {"files": rows, "converter": oda, "runtime_sha256": runtime, "workflow": 1}
    if handle.exists() and json.loads(handle.read_text()) != binding:
        raise ValueError("原图、执行代码或转换配置已改变，请为新版本使用新的运行目录")
    cli.write_json(handle, binding)
    environment = cli.preflight()
    cli.write_json(out / "preflight.json", environment)
    if environment["status"] != "ready":
        return record(out, "blocked", 4, reason="environment", diagnostic="preflight.json")

    if review is not None:
        request = json.loads(review.read_bytes())
        if "evidence_subset" in request.get("review", {}):
            if sorted(rows, key=lambda r: r["path"]) != sorted(request["inputs"]["files"], key=lambda r: r["path"]):
                raise ValueError("子集批准与本次原图集合不符")
            # The unrestricted planning path must not inspect or model this task.
            execution = out / "execution"
            review_id = cli.digest_json(request)
            if execution.exists():
                if (out / "request.sha256").read_text() != review_id:
                    raise ValueError("子集审批变更，请使用新目录")
                cli.inspect_inputs(review, request)
            else:
                (out / "request.sha256").write_text(review_id)
                cli.run_request(review, execution)
            if snapshot(drawings) != rows or cli.digest_json(json.loads(review.read_bytes())) != review_id:
                raise ValueError("子集请求或调用方输入在运行期间改变")
            verified = cli.verify_output(execution)
            result = json.loads((execution / "result.json").read_bytes())
            if result["status"] in ("complete","partial") and (result["input_bundle_sha256"] != bundle or result["review_binding_sha256"] != request["review"]["approval_sha256"]):
                raise ValueError("交付资产未绑定当前原件与子集批准")
            return record(out, result["status"], result["exit_code"], result="execution/result.json",
                          models=[a["path"] for a in result["assets"] if a["path"].endswith(".glb")],
                          verified_files=verified["files"], input_bundle_sha256=bundle)
    plan_dir = out / "plan"
    draft = plan_dir / "plan.json"
    if not plan_dir.exists():
        scratch = Path(mkdtemp(prefix="intake-", dir=out)) / "plan"
        cmd = [sys.executable, str(Path(__file__).with_name("plan_drawings.py")), str(drawings),
               "--out", str(scratch)]
        if oda:
            cmd.extend(["--oda", oda])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        (scratch.parent / "stdout.log").write_text(proc.stdout)
        (scratch.parent / "stderr.log").write_text(proc.stderr)
        if proc.returncode not in (0, 4) or not (scratch / "plan.json").is_file():
            return record(out, "failed", 1, reason="intake", diagnostic=scratch.parent.name)
        (out / "plan.sha256").write_text(cli.sha256(scratch / "plan.json"))
        scratch.rename(plan_dir)
    if (cli.sha256(draft) != (out / "plan.sha256").read_text() or
            cli.sha256(plan_dir / "geometry.json") != json.loads(draft.read_text())["geometry_sha256"]):
        raise ValueError("规划文件完整性校验未通过")
    if snapshot(drawings) != rows:
        raise ValueError("调查期间输入发生改变")
    plan = json.loads(draft.read_text())
    view = plan.get("view_evidence")
    if view and cli.sha256(cli.safe_relative(plan_dir, view["path"])) != view["sha256"]:
        raise ValueError("视图证据指纹不一致")
    if not rows or plan["phase"] == "needs_evidence":
        return record(out, "blocked", 4, reason="needs_evidence", diagnostic="plan/plan.json")
    if review is None:
        if (out / "execution").exists():
            raise ValueError("读取原有运行需提供对应批准记录")
        return record(out, "needs_confirmation", 4, reason="independent_review_required",
                      diagnostic="plan/plan.json", input_bundle_sha256=bundle)
    request_bytes = review.read_bytes()
    request = json.loads(request_bytes)
    cli.validate_schema(request)
    _, approved_rows, _, _, _ = cli.inspect_inputs(review, request)
    if rows != approved_rows:
        raise ValueError("批准记录与本次输入图纸集合不符")

    execution = out / "execution"
    review_id = hashlib.sha256(request_bytes).hexdigest()
    if execution.exists():
        if (out / "request.sha256").read_text() != review_id:
            raise ValueError("执行请求已变更，请使用新的运行目录")
    else:
        stage = Path(mkdtemp(prefix="sealed-", dir=out))
        local_request = stage / "request.json"
        cli.write_json(local_request, request)
        staged_drawings = stage / request["inputs"]["drawings_dir"]
        for row in rows:
            dest = staged_drawings / row["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = drawings if drawings.is_file() else drawings / row["path"]
            shutil.copyfile(src, dest)
        for key in ("curve_profile", "local_reference"):
            item = request["execution"].get(key)
            if item:
                dest = stage / item["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cli.safe_relative(review.parent, item["path"]), dest)
        (out / "request.sha256").write_text(review_id)
        cli.run_request(local_request, stage / "execution")
        cli.verify_output(stage / "execution")
        (stage / "execution").rename(execution)
    verified = cli.verify_output(execution)
    result = json.loads((execution / "result.json").read_text())
    if result["status"] in ("complete", "partial") and result["input_bundle_sha256"] != bundle:
        raise ValueError("模型与原图集合不符")
    models = [a["path"] for a in result["assets"] if a["path"].lower().endswith(".glb")]
    return record(out, result["status"], result["exit_code"], result="execution/result.json",
                  models=models, verified_files=verified["files"], input_bundle_sha256=bundle)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("drawings", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--review", type=Path, default=os.environ.get("SHIP_REVIEW_REQUEST"))
    p.add_argument("--oda")
    args = p.parse_args()
    drawings = args.drawings.resolve(strict=True)
    out = args.out.resolve()
    if out.is_relative_to(drawings) or drawings.is_relative_to(out):
        p.error("原图与工作目录必须分开")
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("该目录正在运行", file=sys.stderr)
            return 1
        try:
            return workflow(drawings, out, args.review.resolve(strict=True) if args.review else None, args.oda)
        except (ValueError, OSError, RuntimeError, KeyError) as exc:
            # A failed retry must not replace a prior successful receipt.
            attempt = {"status": "blocked", "exit_code": 4, "reason": str(exc)}
            cli.write_json(out / "last-refusal.json", attempt)
            print(json.dumps(attempt, ensure_ascii=False))
            return 4


if __name__ == "__main__":
    raise SystemExit(main())
