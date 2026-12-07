"""从具有同一原件指纹的 CAD 读取原生箭头与图元，隔离不同次转换的句柄。"""
from collections import defaultdict
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

import ezdxf
from cad_input import convert, fingerprint
from s2lib import cad, orthographic


def evaluate(source, geometry, views, oda, supplement=None):
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file()
                                                      and p.suffix.lower() in {".dwg",".dxf"})
    by_digest = defaultdict(list)
    for path in files:
        by_digest[fingerprint(path)].append(path)
    sheets, diagnostics, additions = [], [], []
    view_map = {v["source_sha256"]:v for v in views}
    for inv in geometry["inventory"]:
        digest=inv["source_sha256"]
        matches=by_digest[digest]
        if len(matches)!=1 or digest not in view_map:
            diagnostics.append(dict(source_sha256=digest,reason="source_or_view_not_unique"))
            continue
        try:
            with TemporaryDirectory() as tmp:
                dx, _ = convert(matches[0],Path(tmp),oda)
                replay_digest=fingerprint(dx)
                doc=ezdxf.readfile(dx)
                if replay_digest!=fingerprint(dx) or digest!=fingerprint(matches[0]):
                    raise ValueError("原件或转换件在读取期间变化")
                data=cad.read(doc)
                if replay_digest != inv["dxf_sha256"]:
                    # Some DWG converters regenerate the DXF header. A second conversion
                    # cannot borrow entity bindings from the first by assumption.
                    diagnostics.append(dict(source_sha256=digest,reason="conversion_fingerprint_changed",
                                            replay_dxf_sha256=replay_digest,first_dxf_sha256=inv["dxf_sha256"]))
                    continue
                sheets.append(orthographic.observations(doc,inv,data))
                if supplement is not None:
                    additions.append(supplement(data,inv,view_map[digest]))
        except (ValueError, OSError, TimeoutExpired, ezdxf.DXFError) as exc:
            diagnostics.append(dict(source_sha256=digest, reason=str(exc)))
    result=orthographic.solve(sheets)
    if geometry["issues"] or diagnostics:
        for d in result["datums"]:
            d["status"]="needs_confirmation"
            d["issues"].append("incomplete_input_or_replay")
        for p in result["points"]:
            if p["status"]=="verified_3d":
                p["status"]="candidate"
                p["issues"].append("incomplete_input_or_replay")
    result["input_diagnostics"]=diagnostics
    return result, additions
