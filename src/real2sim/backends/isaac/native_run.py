"""Isolated physics worker for one accepted layout, with no policy server or benchmark score."""

import json, os, sys, traceback
from pathlib import Path
from kit import SLOT, start

root = Path(sys.argv[1])
key, backend = sys.argv[2:4]
source = Path((root / "source").read_text().strip()) / key
out = root / key / backend
out.mkdir(parents=True, exist_ok=True)
if any(out.iterdir()):
    raise FileExistsError(out)
sys.argv = sys.argv[:1]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
app = start("PathTracing")


def run():
    from isaaclab.scene import InteractiveScene
    from isaaclab.sim import SimulationContext
    import torch, numpy as np, omni.usd, omni.physx
    from pxr import Usd, PhysicsSchemaTools
    from real2sim.robots.dojo import Decoder, DT, SUBSTEPS
    import arx

    print(
        "VERSIONS",
        sys.executable,
        sys.version,
        torch.__version__,
        np.__version__,
        Usd.GetVersion(),
        flush=True,
    )
    ref = backend == "dojo"
    if ref:
        import reference

        cfg, scene_cfg, info = reference.prepare()
    elif backend == "real":
        cfg, scene_cfg = arx.prepare()
    else:
        raise ValueError(backend)
    sim = SimulationContext(cfg)
    import carb

    settings = carb.settings.get_settings()
    settings.set_int("/app/runLoops/main/rateLimitFrequency", 125)
    settings.set_bool("/physics/disableContactProcessing", False)
    stage = omni.usd.get_context().get_stage()
    layer = stage.GetRootLayer()
    layer.subLayerPaths = [str(source / "scene/ready.usdc")]
    for path in ["/Robot", "/Physics", "/Kitchen/x5_base/cam_head"]:
        stage.OverridePrim(path).SetActive(False)
    scene = InteractiveScene(scene_cfg)
    cal = json.loads((source / "scene/calibration.json").read_text())
    if ref:
        from env.camera_manager.camera_manager import CameraManager

        info[1].default_frequency = 25
        manager = CameraManager(1, info[1], "cpu", seeds_per_env=[0])
        manager.initialize(sim)
    else:
        arx.cameras(stage, cal)
    sim.reset()
    settings.set_bool("/physics/disableContactProcessing", False)
    if ref:
        manager.post_init()
        manager.init_camera_pose([0], use_randomization=False)
    arms = [scene["robot0"], scene["robot1"]]
    initial = np.load(source / "scene/initial.npz")
    q0 = initial["qpos"].reshape(2, 8).astype("f")
    names = json.loads((source / "scene/bodies.json").read_text())
    actions = json.loads((root / key / "actions.json").read_text())
    count = 1501 + SUBSTEPS * len(actions)
    from isaacsim.core.simulation_manager import SimulationManager

    view = SimulationManager.get_physics_sim_view()
    props = view.create_rigid_body_view("/Props/*")
    ids = [names.index(p.split("/")[-1]) for p in props.prim_paths]
    assert set(ids) == set(range(20, len(names)))
    positions = np.zeros((count, len(names), 7))
    positions[:, :2, :3] = initial["xpos"][0, :2]
    positions[:, :2, 3:] = initial["xquat"][0, :2]
    targets = np.empty((count, 2, 8), "f")
    qpos = np.empty_like(targets)
    link_indices = []
    for a in arms:
        assert a.joint_names == ["joint" + str(j) for j in range(1, 9)]
        link_indices.append(
            [
                a.body_names.index(k)
                for k in ["base_link"] + ["link" + str(j) for j in range(1, 9)]
            ]
        )
    contacts = {}
    paths = {}

    def label(code):
        if code not in paths:
            name = str(PhysicsSchemaTools.intToSdfPath(code))
            for k, d in enumerate(["left", "right"]):
                if "/robot" + str(k) + "/" in name:
                    name = d + "_" + name.split("/")[-1]
            paths[code] = name.split("/")[-1]
        return paths[code]

    def contact(headers, data):
        for h in headers:
            if h.num_contact_data:
                pair = "|".join(sorted([label(h.actor0), label(h.actor1)]))
                contacts.setdefault(pair, np.zeros(count, "i"))[i] += h.num_contact_data

    def read():
        return np.stack([a.data.joint_pos[0].cpu().numpy() for a in arms])

    camera = []
    link = []

    def record():
        trans = props.get_transforms().cpu().numpy()
        positions[i, ids] = trans[:, [0, 1, 2, 6, 3, 4, 5]]
        for n, a in enumerate(arms):
            positions[i, 2 + n * 9 : 11 + n * 9] = (
                a.data.body_link_pose_w[0, link_indices[n]].cpu().numpy()
            )
            targets[i, n] = a.data.joint_pos_target[0].cpu().numpy()
        qpos[i] = read()
        if i > 0 and i % 10 == 0:
            if ref:
                camera.append(
                    [
                        manager.get_camera_extrinsics(
                            manager.camera_names[0].index(name), 0
                        )
                        for name in cal["camera_order"]
                    ]
                )
                link.append(
                    [
                        env.robot_manager.get_real_endpose(r)[0]
                        for r in env.robot_manager.robot_list
                    ]
                )
            else:
                camera.append(arx.transforms(stage, cal))
        if i in (1, 1500, 1501, count - 1) or i % 500 == 0:
            print(
                "STEP",
                i,
                round(i * DT, 4),
                float(qpos[i, 0, 0]),
                positions[i, 22, :3],
                flush=True,
            )

    def step():
        nonlocal i
        i += 1
        scene.write_data_to_sim()
        sim.step(render=False)
        scene.update(DT)
        record()

    if ref:
        env = reference.connect(info, sim, scene, app, step, out)
    for a, q in zip(arms, q0):
        t = torch.as_tensor(q[None, :].copy())
        a.write_joint_state_to_sim(t, torch.zeros_like(t))
        a.set_joint_position_target(t)
        print(
            "ROBOT",
            a.joint_names,
            a.body_names,
            a.data.joint_stiffness,
            a.data.joint_damping,
            flush=True,
        )
    scene.write_data_to_sim()
    sim.forward()
    scene.update(DT)
    i = 0
    sub = omni.physx.get_physx_simulation_interface().subscribe_contact_report_events(
        contact
    )
    record()
    for _ in range(1500):
        step()
    config = arx.snapshot(
        stage, arms, cal, sim, scene_cfg, manager if ref else None, out, source
    )
    dec = Decoder()
    for k, row in enumerate(actions):
        action = row["action"]
        if ref:
            env.take_action(action)
        else:
            for drive in dec.expand(action, read):
                for a, u in zip(arms, drive):
                    a.set_joint_position_target(torch.as_tensor(u[None, :]))
                step()
        if i != 1500 + (k + 1) * SUBSTEPS:
            raise ValueError("control count mismatch")
    assert i + 1 == count
    np.savez(
        out / "states.npz",
        t=np.arange(count) * DT,
        qpos=qpos.reshape(count, 16),
        ctrl=targets.reshape(count, 16),
        xpos=positions[:, :, :3],
        xquat=positions[:, :, 3:],
        camera_gl=np.array(camera),
        link6_world=np.array(link),
    )
    np.savez(out / "contacts.npz", **contacts)
    (out / "config.json").write_text(json.dumps(config, indent=2))
    print(
        "RECORDED",
        count,
        {p: int(np.count_nonzero(v)) for p, v in contacts.items()},
        flush=True,
    )
    del sub
    (SLOT / "complete.json").write_text(json.dumps(dict(steps=i, backend=backend)))


try:
    run()
except BaseException:
    traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
# No outstanding rendering or model I/O. Kit's interactive timeline shutdown waits
# for a live USD context on this headless host. Use a one-shot worker.
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
