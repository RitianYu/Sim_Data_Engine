"""Derive a Habitat static scene from a signed Blender room master."""

import os
import shutil
import subprocess
import math
from importlib.metadata import version
from pathlib import Path

import numpy as np

from real2sim import engine
from real2sim.assets.factory import checksum
from real2sim.harness import study, visual
from real2sim.navigation.config import (
    COLLISION_CONTRACT,
    CYLINDER_SIDES,
    DEFAULT_NAVMESH_MARGIN_M,
    HEIGHT_TOLERANCE_M,
    ROUTE_TOLERANCE_M,
    SOLE_CLEARANCE_M,
    validate as validate_config,
)
from real2sim.scenes.checks import digest


def executable(key):
    path = Path(os.environ.get(key, ""))
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(
            f"Configure an absolute executable {key} in environment.local.env"
        )
    return path


def doctor():
    from . import collision

    python = executable("R2S_HABITAT_PY")
    habitat = subprocess.check_output(
        [
            str(python),
            "-I",
            "-c",
            "import sys, habitat_sim, numpy, PIL; print(sys.executable, habitat_sim.__version__, numpy.__version__, PIL.__version__)",
        ],
        text=True,
    ).strip()
    return habitat + (
        f"\nGeometry audit: trimesh {collision.trimesh.__version__}, "
        f"FCL {collision.fcl.__version__}, rtree {collision.rtree.__version__}, "
        f"manifold3d {version('manifold3d')}"
    )


def source(master):
    if not visual.master(master) or visual.movie(master):
        raise ValueError("Expected an approved static Blender room master")
    visual.verify(master)
    spec = study.validate(master)
    if spec.get("demo"):
        raise ValueError(
            "An animated demonstration requires a separate static room master"
        )
    if str(master / "room.blend") not in spec["files"]:
        raise ValueError("Missing frozen room.blend")
    return {
        "master": str(master),
        "master_receipt": checksum(master / "release.json"),
        "artist": spec["artist"],
        "requirements": engine.read(master / "design.json")["must_have"],
    }


def files(folder):
    if (
        engine.read(folder / "navigation.json").get("collision_contract")
        != COLLISION_CONTRACT
    ):
        raise ValueError(
            "Navigation run lacks the current collision audit. Rebuild in a fresh directory."
        )
    config = validate_config(engine.read(folder / "config.json"))
    report = engine.read(folder / "navigation_checks.json")
    checks = engine.read(folder / "collision_checks.json")
    if report.get("passed") is not True or len(report["routes"]) != len(
        config["routes"]
    ):
        raise ValueError("Incomplete Habitat scene checks")
    if not math.isclose(
        report["navmesh_settings"]["agent_radius"],
        config["agent_radius_m"]
        + config.get("navmesh_clearance_margin_m", DEFAULT_NAVMESH_MARGIN_M),
        abs_tol=1e-6,
    ):
        raise ValueError("NavMesh planning radius does not match requested clearance")
    if (
        checks.get("contract") != COLLISION_CONTRACT
        or checks.get("passed") is not True
        or checks["static"]["passed"] is not True
        or checks["navmesh"]["passed"] is not True
        or checks["swept"]["passed"] is not True
        or len(checks["swept"]["routes"]) != len(config["routes"])
    ):
        raise ValueError("Incomplete independent collision checks")
    with np.load(folder / "navmesh_geometry.npz", allow_pickle=False) as data:
        vertices, triangles = data["vertices"], data["triangles"]
        if (
            vertices.ndim != 2
            or vertices.shape[1] != 3
            or not np.isfinite(vertices).all()
            or triangles.ndim != 2
            or triangles.shape[1] != 3
            or not np.issubdtype(triangles.dtype, np.integer)
            or len(vertices) != report["navmesh_geometry"]["vertices"]
            or len(triangles) != report["navmesh_geometry"]["triangles"]
            or not len(triangles)
            or triangles.min() < 0
            or triangles.max() >= len(vertices)
            or checks["navmesh"]["triangles_checked"] != len(triangles)
            or checks["navmesh"]["intersections"]
        ):
            raise ValueError("Incomplete NavMesh clearance coverage")
    allowed = {
        tuple(sorted(item["objects"])): item["reason"]
        for item in config.get("allowed_overlaps", [])
    }
    if not checks["static"]["mesh_nodes"] or any(
        not hit.get("allowed_reason")
        or allowed.get(tuple(hit["objects"])) != hit["allowed_reason"]
        for hit in checks["static"]["intersections"]
    ):
        raise ValueError("Unapproved static intersection evidence")
    if checks["swept"]["body"] != {
        "radius_m": config["agent_radius_m"],
        "height_m": config["agent_height_m"],
        "sole_clearance_m": SOLE_CLEARANCE_M,
        "circumscribed_polygon_sides": CYLINDER_SIDES,
    }:
        raise ValueError("Swept body does not match navigation configuration")
    paths = [
        "navigation.json",
        "config.json",
        "scene.glb",
        "scene.stage_config.json",
        "scene.navmesh",
        "navmesh_geometry.npz",
        "navigation_checks.json",
        "collision_checks.json",
    ]
    for i, (route, requested) in enumerate(
        zip(report["routes"], config["routes"], strict=True)
    ):
        expected = [f"route_{i:03d}_{name}.png" for name in ("start", "step", "goal")]
        if (
            route["requested"] != requested
            or route["images"] != expected
            or route["collided"] is not False
            or route.get("replay_passed") is not True
            or not route.get("replay")
            or any(step["collided"] is not False for step in route["replay"])
            or not math.isfinite(route["goal_error_m"])
            or not 0
            <= route["goal_error_m"]
            <= math.hypot(ROUTE_TOLERANCE_M, HEIGHT_TOLERANCE_M)
        ):
            raise ValueError("Invalid route evidence")
        state = route["start"]
        for step in route["replay"]:
            action = step["action"]
            if action == "move_forward":
                limit = config["forward_step_m"]
            elif action in ("turn_left", "turn_right"):
                limit = config["turn_deg"]
            else:
                raise ValueError("Unknown native replay action")
            if step["before"] != state or not 0 < step["amount"] <= limit:
                raise ValueError("Discontinuous or invalid native replay")
            state = step["after"]
        if state != route["goal"] or not any(
            step["action"] == "move_forward" for step in route["replay"]
        ):
            raise ValueError("Incomplete native replay")
        swept = checks["swept"]["routes"][i]
        actual_segments = sum(
            step["action"] == "move_forward"
            or math.dist(step["before"]["position"], step["after"]["position"]) > 1e-6
            for step in route["replay"]
        )
        if (
            swept["route"] != i
            or swept["passed"] is not True
            or swept["intersections"]
            or swept["planned_segments_checked"] != len(route["path"]) - 1
            or swept["executed_segments_checked"] != actual_segments
        ):
            raise ValueError("Invalid swept collision evidence")
        paths.extend("rgb/" + image for image in expected)
    return paths


def validate(folder):
    record = engine.read(folder / "navigation.json")
    if (
        record.get("mode") != "master"
        or source(Path(record["master"])) != record["source"]
    ):
        raise ValueError("Navigation scene requires its unchanged, approved master")
    if digest(folder, files(folder)) != engine.read(folder / "checks.json"):
        raise ValueError("Changed navigation scene evidence")
    return record["source"], engine.read(folder / "navigation_checks.json")


def build(input_path, config_path, out, gpu, *, diagnostic=False):
    from .collision import SceneGeometry

    study.fresh(out)
    if gpu < 0:
        raise ValueError("GPU must be a nonnegative device index")
    python = executable("R2S_HABITAT_PY")
    config = validate_config(engine.read(config_path))
    if diagnostic:
        if input_path.suffix.lower() != ".glb" or not input_path.is_file():
            raise ValueError("Diagnostic input must be a GLB")
        record = {
            "mode": "diagnostic",
            "input": str(input_path),
            "sha256": checksum(input_path),
        }
    else:
        executable("BLENDER")
        record = {
            "mode": "master",
            "master": str(input_path),
            "source": source(input_path),
        }
    out.mkdir(parents=True)
    (out / "work").mkdir()
    (out / "rgb").mkdir()
    engine.write(
        out / "navigation.json", dict(record, collision_contract=COLLISION_CONTRACT)
    )
    engine.write(out / "config.json", config)
    engine.status(out, "exporting", simulator="habitat")
    try:
        if diagnostic:
            shutil.copyfile(input_path, out / "scene.glb")
            if checksum(out / "scene.glb") != record["sha256"]:
                raise ValueError("Diagnostic source changed during copy")
        else:
            engine.blender(
                out,
                "export",
                input_path / "room.blend",
                "--disable-autoexec",
                "--python",
                engine.BASE / "backends/blender/export_habitat.py",
                "--",
                out / "scene.glb",
            )
        engine.status(out, "checking_geometry")
        geometry = SceneGeometry(out / "scene.glb")
        collisions = {
            "contract": COLLISION_CONTRACT,
            "passed": False,
            "static": geometry.static_audit(config),
        }
        engine.write(out / "collision_checks.json", collisions)
        if not collisions["static"]["passed"]:
            count = sum(
                not hit["allowed_reason"]
                for hit in collisions["static"]["intersections"]
            )
            raise ValueError(
                f"{count} undeclared static mesh intersections. See collision_checks.json"
            )
        engine.status(out, "checking_navigation", gpu=gpu)
        with (out / "work/habitat.log").open("x") as log:
            subprocess.run(
                [
                    str(python),
                    "-u",
                    "-m",
                    "real2sim.backends.habitat.runtime",
                    str(out),
                    "--gpu",
                    str(gpu),
                ],
                cwd=engine.REPO / "src",
                env=dict(
                    os.environ,
                    PYTHONPATH=str(engine.REPO / "src"),
                    PYTHONNOUSERSITE="1",
                ),
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        engine.status(out, "checking_navmesh_clearance")
        with np.load(out / "navmesh_geometry.npz", allow_pickle=False) as data:
            collisions["navmesh"] = geometry.navmesh_audit(
                data["vertices"], data["triangles"], config
            )
        engine.write(out / "collision_checks.json", collisions)
        engine.status(out, "checking_swept_collision")
        report = engine.read(out / "navigation_checks.json")
        collisions["swept"] = geometry.route_audit(report["routes"], config)
        collisions["passed"] = (
            collisions["static"]["passed"]
            and collisions["navmesh"]["passed"]
            and collisions["swept"]["passed"]
        )
        engine.write(out / "collision_checks.json", collisions)
        if not collisions["passed"]:
            raise ValueError(
                "Agent body intersects scene geometry on NavMesh or replayed route. See collision_checks.json"
            )
        engine.write(out / "checks.json", digest(out, files(out)))
        if not diagnostic:
            validate(out)
        engine.status(
            out,
            "diagnostic" if diagnostic else "review_required",
            through="scene",
            simulator="habitat",
        )
        return engine.read(out / "navigation_checks.json")
    except Exception as exc:
        engine.status(out, "failed", error=str(exc))
        raise
