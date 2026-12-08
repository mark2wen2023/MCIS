"""Check whether measured edge correspondences share the same source and transform."""
import argparse
from pathlib import Path

from run import read, save


def evaluate(registration, pairs):
    regions={r["id"]:r for r in registration["regions"]}
    results=[]
    for pair in pairs:
        left,right=(regions[pair[key]] for key in ("left","right"))
        maps=[{spec["source_sha256"]+":"+spec["handle"]:spec for spec in region["curves"]} for region in (left,right)]
        matches=[]
        for edge in pair["coincident_edge_pairs"]:
            keys=edge["shared_face_sources"]
            same=bool(keys) and all(all(m[k]["use"]=="constraint" for m in maps) and
                      all(maps[0][k].get(f)==maps[1][k].get(f) for f in ("kind","matrix","fold_halfbreadth")) for k in keys)
            matches.append({**edge,"same_source_transform":same})
        eligible=bool(matches and all(e["opposite_direction"] and e["same_source_transform"] for e in matches)
                      and left["frame_evidence"]==right["frame_evidence"] and pair["overlap_xz_area_m2"]==0)
        results.append({"left":left["id"],"right":right["id"],"matching_edges":matches,
                        "local_edge_review_candidate":eligible,"claim_whole_patch_seam":False,
                        "vessel_installation_verified":False})
    return results

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registration",type=Path);parser.add_argument("pairs",type=Path);parser.add_argument("out",type=Path)
    args=parser.parse_args()
    if args.out.exists():raise SystemExit("输出已存在")
    save(args.out,evaluate(read(args.registration),read(args.pairs)))
