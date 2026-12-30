"""Agent entry point for a released scene, independent of the scene author's dialogue."""

from pathlib import Path

from real2sim.engine import OUTPUT, status
from real2sim.grasp.affordance import publish, require
from real2sim.grasp.paths import VARIANTS
from real2sim.grasp.planning import operation, plan
from real2sim.motion.batch import generate, validate
from real2sim.motion.diversity import summarize
from real2sim.motion.io import read, write

from . import library, tools, workflow


def proposals(scene, raw, indices, library=None):
    workflow.verify(scene)
    require(
        read(scene / "scene_spec.json").get("input_mode") == "prompt",
        "demonstration prior unavailable",
    )
    require(read(scene / "support.json")["rig"]["locked"], "unlocked rig")
    op = operation(scene, raw)
    if library:
        path = publish(scene, op["target"], library)
        op["profile"] = read(path)
    cal = read(scene / "scene/calibration.json")
    rows = []
    for index in indices:
        try:
            req = plan(scene, cal, op, index)
            rows.append(
                {
                    "variant": index,
                    "feasible": True,
                    "grasp": req["grasp"],
                    "legs": [g["stage"] for g in req["goals"]],
                }
            )
        except ValueError as e:
            rows.append({"variant": index, "feasible": False, "reason": str(e)})
    return {"operation": op, "candidates": rows, "task_verified": False}


def resolve(source):
    return resolve_request(read(source), source.parent)


def resolve_request(req, parent):
    required = {"through", "scene", "prompt", "planner", "operation"}
    require(
        required <= req.keys() <= required | {"count", "variants", "limit"},
        "invalid trajectory request fields",
    )
    require(
        req["through"] == "trajectory" and req["planner"] == "curobo",
        "requires cuRobo trajectory, use isolated motion run for GPT",
    )
    require(
        isinstance(req["prompt"], str) and req["prompt"].strip(),
        "missing original prompt",
    )
    scene = library.scene(req["scene"], parent)
    count = req.get("count", 1)
    require(type(count) is int and 1 <= count <= VARIANTS, "invalid count")
    indices = req.get("variants", list(range(min(VARIANTS, count + (count > 1)))))
    validate(indices, [0, 1])
    require(len(indices) >= count, "too few candidates")
    limit = req.get("limit", 21)
    require(type(limit) is int and 1 <= limit <= 50, "bad turn budget")
    result = proposals(scene, req["operation"], indices)
    return {
        **req,
        **result,
        "scene": str(scene),
        "limit": limit,
        "count": count,
        "skills": tools.route("adapt", "trajectory", "curobo"),
        "eligible": [v["variant"] for v in result["candidates"] if v["feasible"]],
    }


def build(source, root, gpus, *, renderer="blender"):
    from . import film

    require(renderer in film.RENDERERS, "unknown trajectory renderer")
    require(
        OUTPUT in root.parents and gpus, "use new exp_output folder and --gpus pairs"
    )
    request = resolve(source)
    validate([0], gpus)
    root.mkdir(parents=True)
    write(root / "intent.json", {**read(source), "scene": request["scene"]})
    write(root / "request.json", request)
    status(root, "preflight", eligible=request["eligible"])
    if len(request["eligible"]) < request["count"]:
        status(root, "shortfall", reason="insufficient feasible poses")
        raise ValueError("inspect rejected candidates in request.json")
    op = root / "operation.json"
    write(op, request["operation"])
    try:
        status(root, "running")
        batch = root / "batch"
        generate(
            Path(request["scene"]),
            batch,
            request["eligible"],
            gpus,
            request["limit"],
            op,
        )
        status(root, "verifying")
        result = summarize([batch], None, request["count"])
        write(root / "selection.json", result, exclusive=True)
    except (OSError, ValueError, RuntimeError, KeyError) as e:
        status(root, "error", reason=str(e))
        raise
    if not result["totals"]["complete"]:
        status(root, "shortfall", totals=result["totals"])
        raise ValueError("insufficient verified paths")
    release = receipt(result, renderer)
    write(root / "trajectory.json", release, exclusive=True)
    status(root, "trajectory", selected=result["selected"], renderer=renderer)
    release["rgb"] = film.render(root, root / "rgb", gpus[1::2], renderer)
    return release


def receipt(result, renderer=None):
    return {
        **({"renderer": renderer} if renderer else {}),
        "through": "trajectory",
        "scene": result["scene"],
        "objective": result["objective"],
        "trajectories": result["trajectories"],
        "totals": result["totals"],
        "sft_eligible": False,
    }


def verify(root, *, physics_only=False):
    progress = read(root / "status.json")
    require(progress["stage"] == "trajectory", "not released")
    renderer = progress.get("renderer")
    req = read(root / "request.json")
    original = read(root / "intent.json")
    require(resolve_request(original, root) == req, "request changed")
    batch = read(root / "batch/request.json")
    require(
        batch["scene"] == req["scene"]
        and batch["operation"] == req["operation"] == read(root / "operation.json")
        and batch["indices"] == req["eligible"]
        and batch["limit"] == req["limit"],
        "wrong batch",
    )
    result = summarize([root / "batch"], None, req["count"])
    require(
        result == read(root / "selection.json")
        and result["totals"]["complete"]
        and receipt(result, renderer) == read(root / "trajectory.json"),
        "changed trajectory selection",
    )
    release = receipt(result, renderer)
    if renderer and not physics_only:
        from . import film

        release["rgb"] = film.verify(root / "rgb", order=root, release=release)
    return release
