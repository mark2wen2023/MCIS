"""既有实验入口，调用正式安装模块。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from local_controls import *

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("geometry", "survey", "cad", "out"):
        p.add_argument("--" + k, type=Path, required=True)
    a = p.parse_args()
    g = json.loads(a.geometry.read_bytes())
    observations = json.loads(a.survey.read_bytes())
    if digest(a.geometry) != observations["plan_geometry_sha256"]:
        raise ValueError("测量审计不属于本几何输入")
    records = observations["records"]
    if len(records) != 1:
        raise ValueError("多份候选证据需分别建立图级作业")
    s = records[0]
    source = s["source_sha256"]
    dx = a.cad / (s["conversion"]["source_sha256"] + ".dxf")
    if digest(dx) != source or source != s["conversion"]["dxf_sha256"]:
        raise ValueError("转换件与审核输入不一致")
    profile, evidence = select(ezdxf.readfile(dx), source, s, g)
    a.out.mkdir(exist_ok=False)
    save(a.out / "derived-profile.json", profile)
    save(a.out / "admissible-evidence.json", evidence)
