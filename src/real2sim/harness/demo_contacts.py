"""Optional local contact diagnostics. No takeover of episode release checks."""

import numpy as np

from real2sim.engine import read
from real2sim.schemas.scene import check


def inspect(take, tracks):
    manifest = take / "probes.json"
    if not manifest.exists():
        return [], []
    results, files = [], [manifest]
    for task in read(manifest):
        paths = [(take / task[k]).resolve(strict=True) for k in ("record", "replay")]
        check(not paths[0].samefile(paths[1]), "Use a separate contact replay")
        key = task["track"]
        check(key in tracks["labels"], "Probe references an unknown track")
        with (
            np.load(paths[0], allow_pickle=False) as a,
            np.load(paths[1], allow_pickle=False) as b,
        ):
            f, pose = a["frame"], a["motion"]
            n = len(f)
            check(
                n > 1
                and f.shape == (n,)
                and np.isfinite(f).all()
                and np.all(np.diff(f) > 0)
                and pose.shape == (n, 7)
                and np.isfinite(pose).all()
                and np.allclose(np.linalg.norm(pose[:, 3:], axis=1), 1, atol=1e-4),
                "Invalid contact timebase or poses",
            )
            check(
                np.array_equal(f, b["frame"])
                and np.array_equal(a["command"], b["command"])
                and np.array_equal(a["drivers"], b["drivers"])
                and pose.shape == b["motion"].shape
                and np.allclose(pose, b["motion"], rtol=0, atol=1e-5),
                "Contact replay mismatch",
            )
            lo, hi = task["frames"]
            check(
                type(lo) is int
                and type(hi) is int
                and 0 <= lo < hi < len(tracks["frames"])
                and f[0] <= lo
                and f[-1] >= hi,
                "Probe window outside source",
            )
            frames = np.arange(lo, hi + 1)
            idx = np.searchsorted(f, frames)
            check(
                np.allclose(f[idx], frames, atol=1e-6, rtol=0),
                "Missing aligned contact samples",
            )
            xy = np.array([tracks["frames"][i]["points"][key]["xyz"] for i in frames])
            error = np.linalg.norm(xy - pose[idx, :3], axis=1)
            check(error.max() <= 0.0002, "Contact probe differs from reconstruction")
            contacts = {}
            section = slice(idx[0], idx[-1] + 1)
            for pair in task["pairs"]:
                hits = a[pair]
                check(
                    hits.shape == (n,)
                    and np.array_equal(hits, b[pair])
                    and (hits[section] > 0).any(),
                    "Missing or inconsistent interaction",
                )
                contacts[pair] = int((hits[section] > 0).sum())
            check(
                contacts and np.isfinite(a["command"]).all(),
                "Missing commands or contacts",
            )
            p = pose[section, :3]
            results.append(
                {
                    "track": key,
                    "frames": [lo, hi],
                    "steps": len(p),
                    "contacts": contacts,
                    "displacement_cm": round(
                        float(np.linalg.norm(p[-1, :2] - p[0, :2])) * 100, 2
                    ),
                    "lift_cm": round(float(p[:, 2].max() - p[0, 2]) * 100, 2),
                    "replay_max_m": float(
                        np.linalg.norm(pose[:, :3] - b["motion"][:, :3], axis=1).max()
                    ),
                    "track_max_m": float(error.max()),
                    "scope": task["scope"],
                }
            )
        files.extend(paths)
    return results, files
