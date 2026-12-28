"""Launch the offline USD reader exclusively in the prepared Isaac runtime."""

import os
import subprocess
from pathlib import Path


def native(module, *args):
    home = Path(os.environ["R2S_SIM_HOME"])
    python = home / "bin/python"
    sim = home / "lib/python3.11/site-packages"
    isaac = sim / "isaacsim"
    (libs,) = (isaac / "extscache").glob("omni.usd.libs-*")
    cmeel = sim / "cmeel.prefix/lib"
    bundle = Path(os.environ["R2S_BUNDLE"]) / "system"
    if not python.is_file() or not (libs / "bin/usd").is_dir():
        raise RuntimeError("Missing Luminis or Isaac USD runtime")
    paths = [
        libs / "bin",
        libs / "bin/deps",
        isaac / "kit",
        isaac / "kit/kernel/plugins",
        cmeel,
        home / "lib",
        bundle / "gfx/usr/lib/x86_64-linux-gnu",
        bundle / "deps/usr/lib/x86_64-linux-gnu",
    ]
    env = dict(
        os.environ,
        CONDA_PREFIX=str(home),
        PYTHONPATH=os.pathsep.join(
            map(
                str,
                [
                    Path(__file__).resolve().parents[2],
                    libs,
                    cmeel / "python3.11/site-packages",
                ],
            )
        ),
        LD_LIBRARY_PATH=os.pathsep.join(map(str, paths)),
        PXR_PLUGINPATH_NAME=str(libs / "bin/usd"),
        PXR_WORK_THREAD_LIMIT="1",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    subprocess.run(
        [
            str(python),
            "-P",
            "-u",
            "-m",
            "real2sim.geometry." + module,
            *map(str, args),
        ],
        env=env,
        check=True,
    )


def launch(args):
    from real2sim.pick_library import COLLECTION

    native("batch", args.output, args.jobs, COLLECTION, "--", *args.scene)
