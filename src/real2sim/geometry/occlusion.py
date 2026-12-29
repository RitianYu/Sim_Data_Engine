"""Compare isolated projections of settled visual meshes with Isaac head instance IDs.

Run with the offline USD interpreter. Measure occlusion by other objects and
by the two arms separately. Missing pixels alone are not evidence.
"""

from pathlib import Path
import json
import sys
import numpy as np
from PIL import Image, ImageDraw
from pxr import Usd, UsdGeom as G
from scipy.spatial.transform import Rotation


def read(path):
    return json.loads(path.read_text())


def silhouette(stage, key, world, view, scale=2, *, behind=None):
    w, h = view["size_wh"]
    size = w * scale, h * scale
    image = Image.new("1", size)
    draw = ImageDraw.Draw(image)
    root = stage.GetPrimAtPath("/Props/" + key)
    xf = G.XformCache()
    H = np.linalg.inv(np.array(view["T_world_gl"]))
    T = H @ world @ np.linalg.inv(np.asarray(xf.GetLocalToWorldTransform(root)).T)
    for p in Usd.PrimRange(root):
        if not p.IsA(G.Mesh) or G.Imageable(p).ComputeVisibility() == "invisible":
            continue
        mesh = G.Mesh(p)
        M = T @ np.asarray(xf.GetLocalToWorldTransform(p)).T
        vs = np.asarray(mesh.GetPointsAttr().Get()) @ M[:3, :3].T + M[:3, 3]
        # A complete mesh behind the eye contributes no image area.
        # Keep an explicit record for asset QA. A straddling mesh still fails.
        if (vs[:, 2] >= 0).all():
            if behind is not None:
                behind.append(str(p.GetPath()))
            continue
        if (vs[:, 2] >= 0).any():
            raise ValueError("Visual mesh crosses camera plane")
        uv = vs[:, :2] / (-vs[:, 2:]) * [view["fx"], -view["fy"]] + [w / 2, h / 2]
        ids = np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
        pts = (uv * scale)[ids].astype(np.int32)
        off = 0
        for n in mesh.GetFaceVertexCountsAttr().Get():
            draw.polygon(pts[off : off + n].ravel().tolist(), fill=1)
            off += n
    return np.asarray(image)[scale // 2 :: scale, scale // 2 :: scale]


def analyze(folder):
    path = folder / "scene"
    file = path / "ready.usdc"
    if not file.exists():
        file = path / "candidate.usdc"
    stage = Usd.Stage.Open(str(file))
    meta = read(folder / "preview/capture.json")
    view = meta["cameras"]["cam_head"]
    names = read(path / "bodies.json")
    with np.load(path / "settle/raw.npz") as a:
        xyz = a["xpos"][-1]
        quat = a["xquat"][-1]
    with np.load(folder / "preview/instances.npz") as masks:
        ids = masks["ids"]
    labels = meta["labels"]
    visible = {
        k: np.isin(
            ids,
            [
                int(i)
                for i, name in labels.items()
                if name.startswith("/Props/" + k + "/")
            ],
        )
        for k in names[20:]
    }
    arm = np.isin(
        ids,
        [
            int(i)
            for i, name in labels.items()
            if name.startswith("/World/envs/env_0/robot")
        ],
    )
    out = {}
    for j, k in enumerate(names[20:], 20):
        world = np.eye(4)
        world[:3, :3] = Rotation.from_quat(np.roll(quat[j], -1)).as_matrix()
        world[:3, 3] = xyz[j]
        behind = []
        area = silhouette(stage, k, world, view, behind=behind)
        total = int(area.sum())
        covered = {
            item: int((area & mask).sum())
            for item, mask in visible.items()
            if item != k
        }
        covered = {key: v for key, v in covered.items() if v > 0}
        n = sum(covered.values())
        m = int((area & arm).sum())
        out[k] = dict(
            arm_px=m,
            arm_occluded=total >= 100 and m >= 30 and m >= 0.15 * total,
            isolated_px=total,
            visible_px=int(visible[k].sum()),
            prop_overlap_px=covered,
            occlusion=n / total if total >= 100 else None,
            occluded=total >= 100 and n >= 30 and n >= 0.15 * total,
        )
        if behind:
            out[k]['behind_camera_meshes'] = behind
    return out


if __name__ == "__main__":
    for name in sys.argv[1:]:
        p = Path(name)
        result = analyze(p)
        out = p.with_name(p.name + ".occlusion.json")
        if out.exists() and read(out) != result:
            raise ValueError("Changed projections")
        if not out.exists():
            out.write_text(json.dumps(result, indent=2))
        print(
            p.parent.name, [k for k, v in result.items() if v["occluded"]], flush=True
        )
