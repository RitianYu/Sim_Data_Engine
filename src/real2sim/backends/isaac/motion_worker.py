"""Long-lived PhysX and Path Tracing workers with separate USD stages."""

from pathlib import Path
import sys, os, traceback, time
import numpy as np
from kit import SLOT, start, reader, settings, rgb8

root = Path(sys.argv[1])
role = sys.argv[2]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from real2sim.motion.io import read, write, wait, turn, save_arrays
from real2sim.motion.controller import Control, state
from real2sim.measure import mat, measured_frames
from real2sim.robots.dojo import Decoder, DT

config = read(root / "session.json")
source = Path(config["scene"])
scene = source / "scene"
cal = read(scene / "calibration.json")
names = read(scene / "bodies.json")
support = read(source / "support.json")


class Plant:
    def __init__(self):
        import omni.physx
        import omni.physics.tensors as tensors
        from pxr import Usd, UsdUtils, PhysicsSchemaTools
        from stand_usd import inspect

        self.stage = Usd.Stage.Open(str(scene / "ready.usdc"))
        inspect(self.stage, support["rig"])
        ident = UsdUtils.StageCache.Get().Insert(self.stage).ToLongInt()
        self.sim = omni.physx.get_physx_simulation_interface()
        if not self.sim.attach_stage(ident):
            raise RuntimeError("PhysX attach")
        self.sim.simulate(1e-5, 0.0)
        self.sim.fetch_results()
        view = self.view = tensors.create_simulation_view("numpy", ident)
        view.set_subspace_roots("/")
        self.props = view.create_rigid_body_view("/Props/*")
        self.ids = [names.index(p.split("/")[-1]) for p in self.props.prim_paths]
        if sorted(self.ids) != list(range(20, len(names))):
            raise ValueError("prop mismatch")
        self.arms = []
        initial = np.load(scene / "initial.npz")
        self.home = initial["qpos"].reshape(2, 8).astype("f")
        self.static = np.column_stack(
            (initial["xpos"][0, :2], np.roll(initial["xquat"][0, :2], -1, axis=1))
        )
        for j in range(2):
            arm = view.create_articulation_view(f"/World/envs/env_0/robot{j}")
            if arm.count != 1 or list(arm.shared_metatype.dof_names) != [
                f"joint{k}" for k in range(1, 9)
            ]:
                raise ValueError("X5 joint order")
            if not np.allclose(
                arm.get_dof_stiffnesses()[0], [4400] * 6 + [2300] * 2
            ) or not np.allclose(arm.get_dof_dampings()[0], [40] * 6 + [100] * 2):
                raise ValueError("X5 drives")
            links = list(arm.shared_metatype.link_names)
            self.arms.append(
                (
                    arm,
                    [
                        links.index(k)
                        for k in ["base_link"] + [f"link{i}" for i in range(1, 9)]
                    ],
                )
            )
        self.slot = np.array([0], "i")
        self.decoder = Decoder()
        self.k = 0
        self.contacts = []
        self.samples = []
        self.current = self.home.copy()
        self.record()
        if (
            abs(self.q() - self.home).max() > 1e-5
            or abs(self.samples[0][0][20:, :3] - initial["xpos"][0, 20:]).max() > 1e-4
        ):
            raise ValueError("initial mismatch")
        tags = {}

        def tag(code):
            if code not in tags:
                path = str(PhysicsSchemaTools.intToSdfPath(code))
                side = (
                    "left_"
                    if "/robot0/" in path
                    else "right_"
                    if "/robot1/" in path
                    else ""
                )
                tags[code] = side + path.rsplit("/", 1)[-1]
            return tags[code]

        def contacts(headers, data):
            for h in headers:
                if h.num_contact_data:
                    self.contacts.append(
                        [self.k, tag(h.actor0), tag(h.actor1), int(h.num_contact_data)]
                    )

        self.sub = self.sim.subscribe_contact_report_events(contacts)

    def q(self):
        return np.stack([arm.get_dof_positions()[0] for arm, _ in self.arms])

    def tools(self):
        p = self.samples[-1][0][[8, 17]]
        links = np.linalg.inv(cal["T_world_base"]) @ mat(p[:, :3], p[:, [6, 3, 4, 5]])
        links[:, :3, 3] += links[:, :3, 0] * cal["tcp_m"]
        return links

    def record(self):
        p = np.empty((len(names), 7))
        p[:2] = self.static
        p[self.ids] = self.props.get_transforms()
        for j, (arm, ids) in enumerate(self.arms):
            p[2 + 9 * j : 11 + 9 * j] = arm.get_link_transforms()[0, ids]
        self.samples.append((p, self.q(), self.current.copy()))

    def step(self, drive):
        self.current = drive
        self.k += 1
        for u, (arm, _) in zip(drive, self.arms):
            arm.set_dof_position_targets(u[None, :].copy(), self.slot)
        self.sim.simulate(DT, self.k * DT)
        self.sim.fetch_results()
        self.record()
        if self.k in (1, 1500, 1501) or self.k % 500 == 0:
            print("STEP", self.k, self.q()[0, 0], flush=True)

    def advance(self, move):
        for drive in self.decoder.expand(move, self.q):
            self.step(drive)

    def dump(self, d):
        d.mkdir(exist_ok=True, parents=True)
        p, q, u = map(np.stack, zip(*self.samples))
        raw = dict(
            t=np.arange(self.k - len(p) + 1, self.k + 1) * DT,
            xpos=p[:, :, :3],
            xquat=p[:, :, [6, 3, 4, 5]],
            qpos=q.reshape(-1, 16),
            ctrl=u.reshape(-1, 16),
        )
        _, _, base, fk = measured_frames(raw, cal, names)
        if not all(np.isfinite(v).all() for v in raw.values()):
            raise ValueError("nonfinite physical state")
        save_arrays(d / "states.npz", **raw)
        write(d / "contacts.json", self.contacts)
        self.contacts.clear()
        self.samples = self.samples[-1:]
        return dict(mount_error=base, fk_error=fk, samples=len(p))


def physics():
    plant = Plant()
    for _ in range(1500):
        plant.step(plant.home)
    hold = plant.dump(root / "settle")
    ref = np.load(scene / "settle/raw.npz")
    drift = float(abs(ref["xpos"][-1, 20:] - plant.samples[0][0][20:, :3]).max())
    if drift > 0.002:
        raise ValueError(("settled scene changed", drift))
    write(root / "settle" / "check.json", dict(**hold, delta_m=drift))
    control = Control(cal, plant.home)
    i = 0
    while True:
        d = turn(root, i)
        d.mkdir(exist_ok=True, parents=True)
        p, q, u = plant.samples[-1]
        save_arrays(
            d / "snapshot.npz",
            t=np.array([plant.k * DT]),
            xpos=p[None, :, :3],
            xquat=p[:, [6, 3, 4, 5]][None],
            qpos=q.reshape(1, 16),
            ctrl=u.reshape(1, 16),
        )
        write(d / "obs.json", dict(state=state(plant.tools(), q, cal), step=plant.k))
        print("OBS", i, plant.k, flush=True)
        cmd = wait(d / "command.json", root, config["timeout"] + 420)
        if (
            cmd["turn"] != i
            or cmd["step"] != plant.k
            or not np.array_equal(q, plant.q())
        ):
            raise ValueError("clock advanced or stale command")
        if cmd["finish"]:
            # Hold the last physical drive. No synthetic policy action or camera turn.
            ticks = config.get("hold_steps", config.get("settle_steps", 0))
            if ticks:
                drive = plant.current.copy()
                for _ in range(ticks):
                    plant.step(drive)
                plant.dump(root / "postroll")
            break
        k = plant.k
        result = control.execute(cmd["action"], plant, hold_ticks=config.get("hold_ticks",1))
        report = plant.dump(d)
        write(d / "result.json", dict(start=k, end=plant.k, **report, **result))
        print("ACTION", i, result["outcome"], plant.k, flush=True)
        i += 1
    del plant.sub
    plant.sim.detach_stage()
    return i


def render():
    import carb, omni.usd, omni.replicator.core as rep
    from pxr import UsdGeom as G
    from PIL import Image
    from pose_usd import author, view

    stage = omni.usd.get_context().get_stage()
    G.SetStageMetersPerUnit(stage, 1.0)
    G.SetStageUpAxis(stage, "Z")
    stage.GetRootLayer().subLayerPaths = [str(scene / "ready.usdc")]
    stage.Load()
    rep.orchestrator.set_capture_on_play(False)
    paths = [support["cameras"][name]["path"] for name in cal["camera_order"]]
    streams = [reader(path, (640, 480)) for path in paths]
    desired = settings("PathTracing", 16, True)
    if (
        desired["/rtx/pathtracing/spp"],
        desired["/rtx/pathtracing/totalSpp"],
        desired["/rtx/pathtracing/maxBounces"],
    ) != (16, 16, 6):
        raise RuntimeError("PT settings not applied")
    i = 0
    while True:
        d = turn(root, i)
        obs = wait(d / "obs.json", root)
        tick = time.monotonic()
        raw = dict(np.load(d / "snapshot.npz"))
        measured_frames(raw, cal, names)
        author(stage, raw, {}, names, 0, False)
        expected = raw["T_world_base"][0] @ raw["T_base_camera"][0] @ cal["T_cv_gl"]
        cameras = np.stack([view(stage, p) for p in paths])
        err = float(abs(cameras - expected).max())
        if err > 1e-5:
            raise ValueError(("camera drift", err))
        for j, path in enumerate(paths):
            c = G.Camera.Get(stage, path)
            if (
                abs(
                    c.GetFocalLengthAttr().Get()
                    * 640
                    / c.GetHorizontalApertureAttr().Get()
                    - cal["K"][j][0][0]
                )
                > 0.001
            ):
                raise ValueError("camera focal length")
        # One reset and several fully accumulated frames after the pose change.
        for _ in range(4 if i == 0 else 2):
            rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        actual = {k: carb.settings.get_settings().get(k) for k in desired}
        if actual != desired or omni.usd.get_context().get_stage_loading_status()[2]:
            raise RuntimeError("PT settings or assets")
        for name, (_, sensor) in zip(cal["camera_order"], streams):
            pixels = rgb8(sensor)
            if pixels.shape != (480, 640, 3) or pixels.std() < 5:
                raise ValueError(name)
            Image.fromarray(pixels).save(d / (name + ".png"), compress_level=2)
        write(
            d / "frame.json",
            dict(
                step=obs["step"],
                settings=actual,
                camera_error=err,
                cameras=cameras.tolist(),
                seconds=time.monotonic() - tick,
            ),
        )
        print("FRAME", i, obs["step"], flush=True)
        command = wait(d / "command.json", root, config["timeout"] + 90)
        if command["finish"]:
            return i
        i += 1


try:
    app = start("PathTracing")
    import scipy
    from pxr import Usd

    print(
        "ENV",
        sys.executable,
        sys.version,
        np.__version__,
        scipy.__version__,
        Usd.GetVersion(),
        flush=True,
    )
    t = physics() if role == "physics" else render()
    write(SLOT / "complete.json", dict(role=role, turns=t))
    status = 0
except BaseException:
    traceback.print_exc()
    write(root / "abort.json", dict(role=role))
    status = 1
sys.stdout.flush()
sys.stderr.flush()
os._exit(status)
