"""Isaac subprocess. Success requires a complete file, even if Kit intercepts an exception."""

import json
import sys
from pathlib import Path

from kit import SLOT, start

root = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from real2sim.tasks import plugin

spec = json.loads((root / "scene_spec.json").read_text())
app = start("PathTracing")
try:
    import omni.physx
    import physics

    static = sys.argv[2:] == ["--static"]
    gate = None if static else plugin(spec["task"], "feedback").gate
    dst = root / ("scene/settle" if static else "physics")
    dst.mkdir(exist_ok=True)
    physics.run(root / "scene", root / "plan", dst, gate)
    (SLOT / "complete.json").write_text(json.dumps({"simulator": "PhysX", "dt": 0.002}))
except BaseException:
    import traceback

    traceback.print_exc()
    raise
finally:
    omni.physx.get_physx_simulation_interface().detach_stage()
    app.close()
