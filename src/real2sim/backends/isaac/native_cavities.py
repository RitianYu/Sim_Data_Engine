"""Drop probes on the same containers and collision materials at the X5 timestep."""

import json, sys, traceback, os
from pathlib import Path
from kit import SLOT, start

root = Path(sys.argv[1])
keys = sys.argv[2:]
src = Path((root / "source").read_text().strip())
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
app = start("PathTracing")
try:
    import probes, omni.physx
    from pxr import Usd
    from real2sim.backends.isaac import native

    sim = omni.physx.get_physx_simulation_interface()
    for k in keys:
        scene = src / k / "scene"
        spec = json.loads((src / k / "scene_spec.json").read_text())
        st = Usd.Stage.Open(str(scene / "ready.usdc"))
        report = native.inspect(
            st, scene, {name: "/Props/" + name for name in spec["instances"]}
        )
        result = probes.cavities(sim, st, spec["cavities"], 0.004)
        (root / k / "containers.json").write_text(
            json.dumps(dict(native=report, cavities=result), indent=2)
        )
        print("DONE", k, flush=True)
    sim.detach_stage()
    (SLOT / "complete.json").write_text(json.dumps(keys))
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
