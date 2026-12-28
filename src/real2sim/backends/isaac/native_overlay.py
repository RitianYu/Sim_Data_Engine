"""Author only the modified prop transform, retaining the source USD as a sublayer."""

import json, os, sys
from pathlib import Path


def overlay(src, root, keys):
    from pxr import Usd, Gf, UsdGeom

    for k in keys:
        dst = root / "inputs" / k
        spec = json.loads((dst / "scene_spec.json").read_text())["instances"]["cola"]
        st = Usd.Stage.CreateNew(str(dst / "scene/ready.usdc"))
        st.GetRootLayer().subLayerPaths = [str(src / k / "scene/ready.usdc")]
        UsdGeom.SetStageMetersPerUnit(st, 1.0)
        UsdGeom.SetStageUpAxis(st, "Z")
        obj = st.GetPrimAtPath("/Props/cola")
        obj.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*spec["position_m"]))
        q = spec["quat_wxyz"]
        obj.GetAttribute("xformOp:orient").Set(Gf.Quatf(q[0], Gf.Vec3f(*q[1:])))
        st.GetRootLayer().Save()


if __name__ == "__main__":
    root = Path(sys.argv[1])
    keys = sys.argv[2:]
    parent = Path(json.loads((root / "protocol.json").read_text())["original"])
    overlay(Path((parent / "source").read_text().strip()), root, keys)
    (Path(os.environ["SLOT"]) / "complete.json").write_text(json.dumps(keys))
