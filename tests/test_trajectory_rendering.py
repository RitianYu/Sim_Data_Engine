"""CPU regression tests for the native X5 offline RGB boundary."""

import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from real2sim import cycles
from real2sim.harness import cli, film, trajectory
from real2sim.labels import author, dense, rendered
from real2sim.motion.io import read, save_arrays, turn, write
from real2sim.motion.protocol import CAMERAS


class Routing(unittest.TestCase):
    def test_defaults_and_opt_in(self):
        parser = argparse.ArgumentParser()
        cli.register(parser.add_subparsers())
        args = ["agent", "render-trajectory", "src", "--output", "dest", "--gpus", "1"]
        self.assertEqual(parser.parse_args(args).renderer, "blender")
        self.assertEqual(
            parser.parse_args([*args, "--renderer", "isaac"]).renderer, "isaac"
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "req.json"
            write(src, {"through": "trajectory"})
            args = parser.parse_args(
                ["agent", "build", str(src), "--output", tmp, "--gpus", "0", "1"]
            )
            with patch.object(trajectory, "build", return_value={}) as call:
                cli.execute(args)
                self.assertEqual(call.call_args.kwargs["renderer"], "blender")

    def test_missing_or_rejected_replay_stops_before_rgb(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cycles, "render") as render,
        ):
            path = Path(tmp)
            with (
                patch.object(dense, "verify", return_value={"task_verified": False}),
                self.assertRaisesRegex(ValueError, "verified trajectory"),
            ):
                dense.collect(path, path / "target", [0])
            self.assertFalse((path / "target").exists())
            render.assert_not_called()

    def test_no_silent_substitution(self):
        path = Path(".")
        for ids, opts in (
            ([], {}),
            ([0, 0], {}),
            ([-1], {}),
            ([0], {"reuse": path}),
            ([0], {"renderer": "unknown"}),
        ):
            with self.assertRaises(ValueError):
                dense.collect(path, path, ids, **opts)
        with tempfile.TemporaryDirectory() as tmp:
            scene = Path(tmp)
            write(scene / "request.json", {})
            with self.assertRaisesRegex(ValueError, "--renderer isaac"):
                cycles.source(scene)

    def test_new_order_requires_matching_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            batch = {"scene": "dummy", "operation": {}, "indices": [0], "limit": 2}
            req = {
                "scene": "dummy",
                "operation": {},
                "eligible": [0],
                "limit": 2,
                "count": 1,
            }
            result = {
                "totals": {"complete": True},
                "scene": "dummy",
                "objective": {},
                "trajectories": ["dummy"],
            }
            for name, body in (
                ("intent", {}),
                ("request", req),
                ("batch/request", batch),
                ("operation", {}),
                ("selection", result),
            ):
                write(run / f"{name}.json", body)
            with (
                patch.object(trajectory, "resolve_request", return_value=req),
                patch.object(trajectory, "summarize", return_value=result),
            ):
                write(run / "status.json", {"stage": "trajectory"})
                write(run / "trajectory.json", trajectory.receipt(result))
                self.assertNotIn("rgb", trajectory.verify(run))
                write(
                    run / "status.json", {"stage": "trajectory", "renderer": "blender"}
                )
                write(run / "trajectory.json", trajectory.receipt(result, "blender"))
                with self.assertRaises(FileNotFoundError):
                    trajectory.verify(run)
                write(run / "rgb/render.json", {"order": str(run), "renderer": "isaac"})
                with self.assertRaisesRegex(ValueError, "backend"):
                    trajectory.verify(run)

    def test_render_failure_preserves_physics(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "new"
            with (
                patch.object(film.engine, "OUTPUT", out.parent),
                patch.object(
                    trajectory, "verify", return_value={"trajectories": ["parent/run"]}
                ),
                patch.object(film, "collect", side_effect=RuntimeError("CUDA")),
            ):
                with self.assertRaisesRegex(RuntimeError, "CUDA"):
                    film.render(out.parent, out, [0])
                self.assertEqual(read(out / "status.json")["stage"], "error")
                self.assertFalse((out / "render.json").exists())
                with self.assertRaises(FileExistsError):
                    film.render(out.parent, out, [0])


class DenseFrames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / "capture"
        self.folder.mkdir()
        self.root = self.base / "run"
        self.scene = self.base / "scene"
        self.cal = {"T_cv_gl": np.eye(4).tolist()}
        write(self.scene / "scene/calibration.json", self.cal)
        write(self.root / "session.json", {"scene": str(self.scene), "mode": "expert"})
        for i, t in enumerate((1500, 1520)):
            write(turn(self.root, i) / "obs.json", {"step": t, "state": {"test": i}})
        self.raw = {
            "t": np.arange(1500, 1521) / 250,
            "T_base_camera": np.tile(np.eye(4), (21, 3, 1, 1)),
            "T_world_base": np.tile(np.eye(4), (21, 1, 1)),
        }
        save_arrays(turn(self.root, 0) / "states.npz", **self.raw)
        save_arrays(self.folder / "measured.npz", **self.raw)
        write(self.folder / "calibration.json", self.cal)
        plan = patch.object(cycles, "scene_plan", return_value={"source": "fixture"})
        plan.start()
        self.addCleanup(plan.stop)
        self.frames()

    def frames(self, backend="blender"):
        rows = []
        for i in range(3):
            step = 1500 + i * 10
            d = self.folder / "rgb" / f"{i:04d}"
            settings = {
                "engine": "CYCLES",
                "cuda": ["GPU"],
                "device": "GPU",
                "ev": 0,
                "spp": 32,
                "bounces": 16,
                "denoise": True,
                "adaptive": False,
                "seed": 41,
                "sensor": "vtt-x5-pinhole-v1",
            }
            origin = "measured"
            if backend == "isaac":
                settings = {
                    "/rtx/rendermode": "PathTracing",
                    "/rtx/pathtracing/spp": 16,
                    "/rtx/pathtracing/totalSpp": 16,
                    "/rtx/pathtracing/maxBounces": 6,
                    "/rtx/pathtracing/clampSpp": 0,
                }
                origin = "original" if i != 1 else "supplement"
            write(
                d / "frame.json",
                {
                    "step": step,
                    "settings": settings,
                    "cameras": self.raw["T_base_camera"][0].tolist(),
                    "pixel_error": 0.001,
                    "body_error": 1e-7,
                },
            )
            images = {}
            for j, c in enumerate(CAMERAS):
                filename = f"cam_{c}.png"
                path = d / filename
                Image.new("RGB", (640, 480), (i, j, 10)).save(path)
                images[c] = dense.sha(path)
                if i != 1:
                    (turn(self.root, i // 2) / filename).write_bytes(
                        path.read_bytes() if backend == "isaac" else b"live"
                    )
            rows.append(
                {
                    "index": i,
                    "step": step,
                    "images": images,
                    "metadata": dense.sha(d / "frame.json"),
                    "origin": origin,
                }
            )
        write(
            self.folder / "frames.json",
            {
                "source": str(self.base),
                "renderer": backend,
                "rgb_hz": 25,
                "physics_hz": 250,
                "frames": rows,
                "plan": cycles.scene_plan(self.scene),
            },
        )

    def check_frames(self):
        return dense.check_dense(self.folder, self.root, 1)

    def test_episode_and_bound_decisions(self):
        self.assertEqual(self.check_frames(), 3)
        idx = {"mode": "expert", "source": str(self.base)}
        rendered.bind(idx, self.folder, 1)
        self.assertEqual(rendered.check_export(idx, self.folder, self.root, 1), 3)
        state, images = rendered.observation(self.root, 1, rendered.bound(idx))
        self.assertEqual(state, {"test": 1})
        self.assertEqual(
            images,
            [(self.folder / "rgb/0002" / f"cam_{c}.png").read_bytes() for c in CAMERAS],
        )
        with self.assertRaisesRegex(ValueError, "binding"):
            rendered.bound({**idx, "dense_manifest": "changed"})
        with self.assertRaisesRegex(ValueError, "requires expert"):
            rendered.check_export({"mode": "teacher"}, self.folder, self.root, 1)
        write(self.root / "session.json", {"mode": "teacher"})
        with self.assertRaisesRegex(ValueError, "original policy"):
            author.prepare(self.base, self.base / "teacher", dense=self.folder)

    def test_missing_or_changed_frame(self):
        frame = self.folder / "rgb/0001/cam_head.png"
        Image.new("RGB", (640, 480)).save(frame)
        with self.assertRaisesRegex(ValueError, "stale RGB"):
            self.check_frames()
        frame.unlink()
        with self.assertRaisesRegex(ValueError, "frame source"):
            self.check_frames()

    def test_misalignment_even_after_rehash(self):
        path = self.folder / "rgb/0001/frame.json"
        doc = read(path)
        for key, value in (
            ("cameras", np.zeros((3, 4, 4)).tolist()),
            ("body_error", 0.1),
            ("pixel_error", 1),
            ("step", 1511),
        ):
            with self.subTest(key=key):
                write(path, {**doc, key: value})
                manifest = read(self.folder / "frames.json")
                manifest["frames"][1]["metadata"] = dense.sha(path)
                write(self.folder / "frames.json", manifest)
                with self.assertRaises(ValueError):
                    self.check_frames()

    def test_isaac_live_evidence_is_immutable(self):
        self.frames("isaac")
        self.assertEqual(self.check_frames(), 3)
        (turn(self.root, 0) / "cam_head.png").write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "stale RGB"):
            self.check_frames()

    def test_wrong_clock(self):
        write(turn(self.root, 1) / "obs.json", {"step": 1517})
        with self.assertRaisesRegex(ValueError, "RGB clock"):
            rendered.decision_rgb(self.root, 1, self.folder)
        self.raw["t"][3] += 0.002
        with (turn(self.root, 0) / "states.npz").open("wb") as f:
            np.savez(f, **self.raw)
        with self.assertRaisesRegex(ValueError, "physical clock"):
            self.check_frames()
