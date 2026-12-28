"""Check that the published USD can be reopened without the generating Isaac Lab process."""

from pathlib import Path
import sys, json, os, traceback
from kit import SLOT, start

folder = Path(sys.argv[1])
keys = sys.argv[2:]
app = start("PathTracing")
try:
    import numpy as np, omni.physx, omni.physics.tensors as tensors
    from pxr import Usd, UsdUtils, UsdGeom

    sim = omni.physx.get_physx_simulation_interface()
    result = {}
    for key in keys:
        scene = folder / key / "scene"
        stage = Usd.Stage.Open(str(scene / "ready.usdc"))
        assert len([p for p in stage.Traverse() if p.IsA(UsdGeom.Camera)]) == 3
        cache = UsdUtils.StageCache.Get()
        sid = cache.Insert(stage)
        assert sim.attach_stage(sid.ToLongInt())
        sim.simulate(0.00001, 0.0)
        sim.fetch_results()
        view = tensors.create_simulation_view("numpy", sid.ToLongInt())
        view.set_subspace_roots("/")
        arms = [
            view.create_articulation_view(f"/World/envs/env_0/robot{n}")
            for n in range(2)
        ]
        q = np.load(scene / "initial.npz")["qpos"].reshape(2, 8)
        targets = np.load(folder / key / "real/states.npz")["ctrl"][1501:1511].reshape(
            10, 2, 8
        )

        def measure(arms):
            return np.stack([a.get_dof_positions()[0].copy() for a in arms])

        def gains(arms, name):
            return [getattr(a, name)()[0].copy().tolist() for a in arms]

        initial = measure(arms)
        print("INITIAL", key, initial, q, flush=True)
        for i, u in enumerate(targets):
            for a, t in zip(arms, u):
                a.set_dof_position_targets(t[None].copy(), np.array([0], dtype="i"))
            sim.simulate(0.004, 0.004 * i)
            sim.fetch_results()
        current = measure(arms)
        row = dict(
            initial_error=float(abs(initial - q).max()),
            response=(current - initial)[:, 0].tolist(),
            stiffness=gains(arms, "get_dof_stiffnesses"),
            damping=gains(arms, "get_dof_dampings"),
        )
        print("RELOAD", key, row, flush=True)
        assert (
            row["initial_error"] < 0.0001
            and min(row["response"]) > 0.01
            and np.allclose(row["stiffness"], [4400] * 6 + [2300] * 2)
            and np.allclose(row["damping"], [40] * 6 + [100] * 2)
        )
        result[key] = row
        del arms, a, view
        sim.detach_stage()
        cache.Erase(sid)
    (SLOT / "complete.json").write_text(json.dumps(result))
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
