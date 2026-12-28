"""One stationary scene audit. No task trajectory or dataset capture."""

from pathlib import Path
import sys, os, json, traceback, time
from kit import SLOT, start, settings, reader, rgb8

folder = Path(sys.argv[1])
scene = folder / "scene"
dest = scene / "settle"


def read(p):
    return json.loads(p.read_text())


meta = read(folder / "support.json")
spec = read(folder / "scene_spec.json")
names = read(scene / "bodies.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
begin = time.monotonic()
times = {}


def done(label):
    times[label] = time.monotonic() - begin - sum(times.values())
    print("STAGE", label, times[label], flush=True)


app = start("PathTracing")


def settle(st, sim):
    ident = UsdUtils.StageCache.Get().Insert(st).ToLongInt()
    if not sim.attach_stage(ident):
        raise RuntimeError("PhysX attach")
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident)
    view.set_subspace_roots("/")
    props = view.create_rigid_body_view("/Props/*")
    ids = [names.index(p.split("/")[-1]) for p in props.prim_paths]
    assert set(ids) == set(range(20, len(names)))
    a = dict(np.load(scene / "initial.npz"))
    n = 1501
    poses = np.zeros((n, len(names), 7))
    poses[:, :2, :3] = a["xpos"][0, :2]
    poses[:, :2, 3:] = np.roll(a["xquat"][0, :2], -1, axis=1)
    ctrl = np.tile(a["qpos"], (n, 1))
    q = np.zeros_like(ctrl)
    arms = []
    for j, side in enumerate(["left", "right"]):
        arm = view.create_articulation_view("/World/envs/env_0/robot" + str(j))
        order = list(arm.shared_metatype.link_names)
        assert arm.count == 1 and list(arm.shared_metatype.dof_names) == [
            "joint" + str(i) for i in range(1, 9)
        ]
        assert np.allclose(arm.get_dof_stiffnesses()[0], [4400] * 6 + [2300] * 2)
        assert np.allclose(arm.get_dof_dampings()[0], [40] * 6 + [100] * 2)
        indices = [
            order.index(k)
            for k in ["base_link"] + ["link" + str(i) for i in range(1, 9)]
        ]
        arms.append((arm, indices, ctrl[:, 8 * j : 8 * j + 8].copy()))
    contacts = {}

    def tag(code):
        s = str(PhysicsSchemaTools.intToSdfPath(code))
        return s.rsplit("/", 1)[-1]

    def contact(headers, data):
        for h in headers:
            if h.num_contact_data:
                label = "|".join(sorted([tag(h.actor0), tag(h.actor1)]))
                contacts.setdefault(label, np.zeros(n, "i"))[i] += h.num_contact_data

    subscription = sim.subscribe_contact_report_events(contact)
    slot = np.array([0], "i")
    for i in range(n):
        if i:
            for arm, links, targets in arms:
                arm.set_dof_position_targets(targets[:1], slot)
            sim.simulate(0.004, i * 0.004)
            sim.fetch_results()
        poses[i, ids] = props.get_transforms()
        for j, (arm, links, targets) in enumerate(arms):
            poses[i, 2 + j * 9 : 11 + j * 9] = arm.get_link_transforms()[0, links]
            q[i, 8 * j : 8 * j + 8] = arm.get_dof_positions()[0]
        if i in (1, 500, 1000, 1500):
            print("STEP", i, q[i, 0], poses[i, 20, :3], flush=True)
    del subscription
    raw = dict(
        t=np.arange(n) * 0.004,
        xpos=poses[:, :, :3],
        xquat=poses[:, :, [6, 3, 4, 5]],
        qpos=q,
        ctrl=ctrl,
    )
    np.savez_compressed(dest / "raw.npz", **raw)
    np.savez_compressed(dest / "contacts.npz", **contacts)
    print("CONTACT", list(contacts), flush=True)
    assert (
        abs(q[0] - ctrl[0]).max() < 1e-5
        and abs(raw["xpos"][0, 20:] - a["xpos"][0, 20:]).max() < 0.0001
    )
    done("hold")
    probes_out = dict(joints=probes.articulation(sim, arms, 6.0, dt=0.004))
    if "drawer" in meta.get("fixture", {}):
        import sliding_tray

        probes_out["drawer"] = sliding_tray.probe(
            st, sim, view, meta["fixture"]["drawer"], props, spec["instances"]
        )
    del props, arm, arms, view
    probes_out["cavities"] = (
        probes.cavities(sim, st, spec["cavities"], 0.004) if spec["cavities"] else {}
    )
    sim.detach_stage()
    (dest / "probes.json").write_text(json.dumps(probes_out))
    done("probes")
    return raw


def capture(raw):
    from inspection import design
    from pose_usd import author, view
    from real2sim.measure import measured_frames
    from PIL import Image
    import carb, omni.usd, omni.replicator.core as rep

    st = omni.usd.get_context().get_stage()
    G.SetStageMetersPerUnit(st, 1.0)
    G.SetStageUpAxis(st, "Z")
    st.GetRootLayer().subLayerPaths = [str(scene / "candidate.usdc")]
    st.Load()
    author(st, raw, {}, names, -1, False)
    cal = read(scene / "calibration.json")
    measured_frames(raw, cal, names)
    refs = raw["T_world_base"][-1, None] @ raw["T_base_camera"][-1] @ cal["T_cv_gl"]
    np.savez_compressed(
        dest / "frames.npz",
        **{k: raw[k] for k in ("eef_base", "link6_base", "T_base_camera")},
    )
    paths = {k: (meta["cameras"][k]["path"], (640, 480)) for k in cal["camera_order"]}
    # A tall enclosure would obscure the entire work volume from the ceiling.
    fixture = meta.get("fixture", {})
    if any(w[2] + w[5] / 2 > 1.6 for w in fixture.get("walls", [])):
        paths["room"] = design(st, "room", [0, 0, 0.99], [1.18, -3.55, 1.79], 39.0)
        paths["top"] = design(st, "top", [0, -0.055, 0.82], [0, -0.51, 1.83], 32.0)
    else:
        paths["room"] = design(st, "room", [0, 0.025, 0.645], [1.79, -2.57, 1.88], 40.0)
        paths["top"] = design(st, "top", [0.0, 0.035, 0.73], [0.0, 0.035, 3.145], 41.0)
    cameras = {}
    for i, (k, (path, size)) in enumerate(paths.items()):
        T = view(st, path)
        sensor = G.Camera.Get(st, path)
        f = (
            sensor.GetFocalLengthAttr().Get()
            * size[0]
            / sensor.GetHorizontalApertureAttr().Get()
        )
        if i < 3:
            if abs(T - refs[i]).max() > 1e-5 or abs(f - cal["K"][i][0][0]) > 0.001:
                raise ValueError("Camera " + k)
        cameras[k] = dict(size_wh=size, T_world_gl=T.tolist(), fx=f, fy=f)
    rep.orchestrator.set_capture_on_play(False)
    streams = {k: reader(*v) for k, v in paths.items()}
    mask = rep.AnnotatorRegistry.get_annotator(
        "instance_id_segmentation", init_params={"colorize": False}
    )
    mask.attach([streams["cam_head"][0]])
    desired = settings("PathTracing", 16, True)
    done("setup_views")
    for i in range(4):
        rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        print("FRAME", i, flush=True)
    applied = {k: carb.settings.get_settings().get(k) for k in desired}
    assert (
        applied == desired and not omni.usd.get_context().get_stage_loading_status()[2]
    )
    out = folder / "preview"
    out.mkdir()
    seg = mask.get_data()
    np.savez_compressed(out / "instances.npz", ids=seg["data"].astype(np.uint32))
    for name, (_, sensor) in streams.items():
        im = rgb8(sensor)
        assert im.std() > 5
        Image.fromarray(im).save(out / (name + ".png"), compress_level=2)
    (out / "capture.json").write_text(
        json.dumps(
            dict(
                labels=seg["info"]["idToLabels"],
                cameras=cameras,
                settings=applied,
                step=1500,
            )
        )
    )
    done("render")
    if meta.get("inspection_poses"):
        import inspection_rgb

        inspection_rgb.capture(st, raw, cal, names, meta, out, streams, applied)
        done("inspection")


try:
    import numpy as np, omni.physx, omni.physics.tensors as tensors
    from pxr import Usd, UsdUtils, UsdGeom as G, PhysicsSchemaTools
    import support_stage, probes

    print(
        "ENV", sys.executable, sys.version, Usd.GetVersion(), np.__version__, flush=True
    )
    done("startup")
    report = support_stage.compose(folder, meta, spec)
    st = Usd.Stage.Open(str(scene / "candidate.usdc"))
    if "rig" in meta:
        from stand_usd import inspect

        report["stand"] = inspect(st, meta["rig"])
    done("compose")
    raw = settle(st, omni.physx.get_physx_simulation_interface())
    capture(raw)
    (SLOT / "complete.json").write_text(json.dumps(dict(times=times, **report)))
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
