"""Run the installed cuRobo MotionPlanner in the dedicated Luminis process."""

import json
import os
import sys
import time
from pathlib import Path

import curobo
import numpy as np
import torch
import yaml
from curobo.motion_planner import MotionPlanner, MotionPlannerCfg
from curobo.types import GoalToolPose, JointState, Pose


def plan(data, out):
    print(
        "RUNTIME",
        sys.executable,
        torch.__version__,
        curobo.__version__,
        curobo.__file__,
        torch.cuda.get_device_name(),
        flush=True,
    )
    robot = Path(data["asset"])
    cfg = yaml.safe_load((robot / "curobo_tmp.yml").read_text())["robot_cfg"]
    kin = cfg["kinematics"]
    kin.update(
        urdf_path=str(robot / "X5A.urdf"), asset_root_path=str(robot), lock_joints=None
    )
    cs = kin["cspace"]
    for k, v in cs.items():
        if isinstance(v, list) and len(v) == 8:
            cs[k] = v[:6]
    cs["default_joint_position"] = data["initial"]
    cs["velocity_scale"] = [0.003] * 6
    ts = time.perf_counter()
    config = MotionPlannerCfg.create(
        robot=cfg,
        scene_model=data["world"],
        num_ik_seeds=32,
        num_trajopt_seeds=4,
        position_tolerance=0.0015,
        orientation_tolerance=0.012,
        use_cuda_graph=True,
        optimizer_collision_activation_distance=0.005,
        random_seed=123,
    )
    planner = MotionPlanner(config)
    print("READY", planner.joint_names, time.perf_counter() - ts, flush=True)
    if list(planner.joint_names) != ["joint" + str(j) for j in range(1, 7)]:
        raise RuntimeError("unexpected X5 chain")
    return planner


def solve(planner, data, out):
    paths = {}
    times = {}
    q = data["initial"]
    for target in data["goals"]:
        stage = target["stage"]
        now = time.perf_counter()
        tens = lambda a: torch.tensor([a], device="cuda:0", dtype=torch.float32)
        js = JointState.from_position(tens(q), joint_names=planner.joint_names)
        pose = Pose(position=tens(target["position"]), quaternion=tens(target["wxyz"]))
        goals = GoalToolPose.from_poses({"link6": pose}, ordered_tool_frames=["link6"])
        ik = planner.ik_solver.solve_pose(goals, return_seeds=12, current_state=js)
        candidates = ik.solution[ik.success].view(-1, 6)
        print(stage, "IK", candidates.shape, candidates[:2], flush=True)
        if not len(candidates):
            raise ValueError("no IK " + stage)
        dist = (candidates - js.position).norm(dim=-1)
        target_q = candidates[dist.argmin()].view(1, -1).contiguous()
        res = planner.graph_planner.find_path(
            js.position.clone(),
            target_q.clone(),
            interpolation_steps=100,
            validate_interpolated_trajectory=True,
        )
        if not res.success.all().item():
            raise ValueError(f"cuRobo failed to plan {stage}")
        path = res.interpolated_waypoints.detach().cpu().numpy().reshape(-1, 6)
        if (
            len(path) < 2
            or not np.isfinite(path).all()
            or abs(path[0] - np.asarray(q)).max() > 0.005
        ):
            raise ValueError(f"bad joint path {stage}")
        q = path[-1].tolist()
        paths[stage] = path
        times[stage] = time.perf_counter() - now
        print("SOLVED", stage, len(path), times[stage], path[-1], flush=True)
    np.savez_compressed(out / "joints.npz", **paths)
    (out / "complete.json").write_text(
        json.dumps(
            {
                "backend": "curobo.motion_planner.MotionPlanner",
                "method": "IK + PRM",
                "version": curobo.__version__,
                "seconds": times,
            }
        )
    )


if __name__ == "__main__":
    out = Path(os.environ["SLOT"])
    request = json.loads(Path(sys.argv[1]).read_text())
    if "screen" not in request:
        solve(plan(request, out), request, out)
    else:
        results = {}
        planner = None
        prev = None
        for item in request["screen"]:
            key = str(int(item["index"]))
            data = item["request"]
            identity = [data[x] for x in ("initial", "asset", "world", "arm")]
            if prev != identity:
                planner = None
                torch.cuda.empty_cache()
                planner = plan(data, out)
                prev = identity
            target = out / key
            target.mkdir()
            try:
                solve(planner, data, target)
                results[key] = "planned"
            except ValueError as exc:
                if not str(exc).startswith(("no IK ", "cuRobo failed to plan ")):
                    raise
                results[key] = str(exc)
            if sum(v == "planned" for v in results.values()) >= request["limit"]:
                break
        (out / "complete.json").write_text(json.dumps(results))
