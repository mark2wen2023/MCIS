"""既有实验入口，调用正式安装模块。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from projection_survey import *

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("plan", "cad", "originals", "out"):
        p.add_argument("--" + k, type=Path, required=True)
    a = p.parse_args()
    run(a.plan, a.cad, a.originals, a.out)
