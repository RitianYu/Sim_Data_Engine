"""Derive a Habitat static scene from a signed Blender room master."""

import os
import shutil
import subprocess
from pathlib import Path

from real2sim import engine
from real2sim.assets.factory import checksum
from real2sim.harness import study, visual
from real2sim.navigation.config import validate as validate_config
from real2sim.scenes.checks import digest


def executable(key):
    path = Path(os.environ.get(key, ""))
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(
            f"Configure an absolute executable {key} in environment.local.env"
        )
    return path


def doctor():
    python = executable("R2S_HABITAT_PY")
    return subprocess.check_output(
        [
            str(python),
            "-I",
            "-c",
            "import sys, habitat_sim, numpy, PIL; print(sys.executable, habitat_sim.__version__, numpy.__version__, PIL.__version__)",
        ],
        text=True,
    ).strip()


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
    config = validate_config(engine.read(folder / "config.json"))
    report = engine.read(folder / "navigation_checks.json")
    if report.get("passed") is not True or len(report["routes"]) != len(
        config["routes"]
    ):
        raise ValueError("Incomplete Habitat scene checks")
    paths = [
        "navigation.json",
        "config.json",
        "scene.glb",
        "scene.stage_config.json",
        "scene.navmesh",
        "navigation_checks.json",
    ]
    for i, (route, requested) in enumerate(
        zip(report["routes"], config["routes"], strict=True)
    ):
        expected = [f"route_{i:03d}_{name}.png" for name in ("start", "step", "goal")]
        if (
            route["requested"] != requested
            or route["images"] != expected
            or route["collided"] is not False
        ):
            raise ValueError("Invalid route evidence")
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
    engine.write(out / "navigation.json", record)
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
