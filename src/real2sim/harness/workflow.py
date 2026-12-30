"""Stateful, inspectable handoff from Codex-authored intent to an audited scene."""

import shutil
import time
from pathlib import Path

import numpy as np

from real2sim.assets import factory
from real2sim.engine import BASE, OUTPUT, REPO, blender, kit, read, status, write
from real2sim.inputs.request import inspect_media
from real2sim.pick_library import FORMAT as PICK_FORMAT
from real2sim.robots import stand
from real2sim.scenes import support_batch
from real2sim.scenes.checks import digest
from real2sim.schemas.scene import check, identifier, vector
from real2sim.tasks.lounge import supports

from . import fixtures, library, objects, realism, study, tools, visual


def reference():
    path = library.root() / "rig/x5.json"
    doc = read(path)
    check(doc["profile"] == "robodojo_dual_x5", "Missing verified native X5")
    parent = Path(doc["selected"]["v01"])
    support_batch.verify_parent(parent, doc)
    return path, parent


def resolve(source):
    req = read(source)
    mode = req["mode"]
    skills = tools.route(mode, req["through"], input_mode=req.get("input_mode", "prompt"))
    check(
        req["through"] == "scene" and mode in ("create", "adapt"),
        "This builder accepts create/adapt to scene. See agent route for other endpoints.",
    )
    common = {
        "mode",
        "through",
        "prompt",
        "id",
        "surface",
        "stand_height_m",
        "purpose",
        "input_mode",
        "images",
        "videos",
        "demonstrator",
        "annotations",
        "evidence_notes",
        "artist",
    }
    allowed = common | (
        {
            "world",
            "objects",
            "target",
            "container",
            "task",
            "fixture",
            "visual_manifest",
            "master",
            "lighting",
            "x5_finish",
            "inspection_poses",
        }
        if mode == "create"
        else {
            "base",
            "poses",
            "x5_finish",
            "variation",
            "resting_objects",
            "inspection_poses",
        }
    )
    check(not set(req) - allowed, "Unsupported fields: " + str(set(req) - allowed))
    check(
        identifier(req["id"])
        and isinstance(req["prompt"], str)
        and req["prompt"].strip(),
        "Expected ID and original prompt",
    )
    req["visual_standard"] = study.STANDARD
    requested_poses = req.get("inspection_poses")
    intent = req.setdefault("input_mode", "prompt")
    check(intent in ("prompt", "demonstration"), "Unknown intent")
    req["motion_policy"] = "expert" if intent == "prompt" else "motion_guided"

    def local(name):
        p = (source.parent / name).resolve(strict=True)
        check(p.is_file() and p.stat().st_size, "Empty evidence")
        return p

    refs = {}
    for kind in ("images", "videos"):
        check(isinstance(req.get(kind, []), list), f"{kind} must be a list")
        for name in req.get(kind, []):
            check(isinstance(name, str) and name.strip(), "Expected a media path")
            f = local(name)
            refs[str(f)] = dict(
                sha256=factory.checksum(f), kind=kind, **inspect_media(kind, f)
            )
    if intent == "demonstration":
        check(
            req.get("videos")
            and req.get("demonstrator") in ("human", "robot"),
            "Incomplete demonstration",
        )
        labels = req.get("annotations", [])
        check(isinstance(labels, list), "annotations must be a list of paths")
        for name in labels:
            check(isinstance(name, str) and name.strip(), "Invalid annotation path")
            f = local(name)
            check(str(f) not in refs, "Duplicate annotation or media path")
            refs[str(f)] = {"sha256": factory.checksum(f), "kind": "annotations"}
    else:
        check(
            not any(k in req for k in ("demonstrator", "annotations")),
            "Annotated input requires demonstration",
        )
    check(
        not refs or req.get("evidence_notes", "").strip(),
        "Record how evidence informed design",
    )
    req["evidence"] = refs
    key = req["surface"]
    check(
        key in factory.designs()
        and key != "x5_stand"
        or key == "fixture"
        or key == "walnut"
        and mode == "adapt",
        "Unsupported work surface",
    )
    if "purpose" in req:
        check(
            req["purpose"] == "pick"
            and not {"task", "target", "container"} & req.keys(),
            "Specify purpose pick without an episode task, target or container",
        )
    default_height = stand.NOMINAL
    if mode == "create":
        if req.get("purpose"):
            req["task"] = req["purpose"]
        check(identifier(req.get("task")), "Invalid task")
        req["world"] = str(local(req["world"]))
        check(Path(req["world"]).suffix == ".py", "Expected reviewed Blender author.py")
        check(
            isinstance(req["objects"], dict)
            and all(identifier(k) for k in req["objects"]),
            "Invalid objects",
        )
        check(req["objects"], "Empty inventory")
        if not req.get("purpose"):
            check(
                req.get("target") in req["objects"]
                and req.get("container") in req["objects"]
                and req["target"] != req["container"],
                "Expected distinct task objects",
            )
        if "lighting" in req:
            realism.lighting(req["lighting"])
        if "master" in req:
            check("visual_manifest" not in req, "Choose one visual lineage")
            visual.bind(req, source.parent / req["master"])
            folder = Path(req["world"]).parent
            layout = read(folder / "layout.json")
            check(
                layout["source"] == str(Path(req["master"]) / "room.blend")
                and layout["project"] == str(folder.parent),
                "Assembly points to a different room",
            )
            check(
                Path(req["world"]).read_text()
                == "room_layout = "
                + repr(layout)
                + "\n"
                + (BASE / "backends/blender/room_layer.py").read_text(),
                "Regenerate master assembly with agent rigs",
            )
            for p in [
                folder / "layout.json",
                folder.parent / "stations.json",
                *(folder.parent / "print" / (k + ".png") for k in req["objects"]),
            ]:
                req["evidence"][str(p)] = {
                    "kind": "assembly",
                    "sha256": factory.checksum(p),
                }
            req["reviewed_source"] = factory.checksum(Path(req["world"]))
            req["evidence"][req["world"]] = {
                "sha256": req["reviewed_source"],
                "kind": "assembly",
            }
            req["skills"] = tools.route(
                mode, req["through"], reference=req["reference_kind"], input_mode=intent
            )
            skills = req["skills"]
        if "visual_manifest" in req:
            req["art"] = realism.collect(local(req["visual_manifest"]), req)
            req["reviewed_source"] = factory.checksum(Path(req["world"]))
            if "artist" in req["art"]:
                req["artist"] = req["art"]["artist"]
        for v in req["objects"].values():
            objects.item(v)
    else:
        base = req["base"]
        if base == "lounge_sunroom_001":
            recipe = read(REPO / "configs/lounge_supports.json")
            poses = {**recipe["poses"], **recipe["overrides"].get(key, {})}
            req["task"] = "apple_transfer"
        else:
            old = library.scene(base, source.parent)
            verify(old)
            original = read(old / "request.json")
            req["base"] = str(old)
            req["parent_receipt"] = factory.checksum(old / "release.json")
            req["task"] = original["task"]
            if "master" in original:
                operator = req.get("artist")
                visual.bind(req, original["master"])
                if operator:
                    req["artist"] = operator
            if "artist" not in req:
                inherited = original.get("artist") or original.get("art", {}).get(
                    "artist"
                )
                if inherited:
                    req["artist"] = inherited
            if original.get("purpose"):
                req["purpose"] = original["purpose"]
            default_height = original["stand_height_m"]
            if "objects" in original:
                check(key != "walnut", "Select an independent support package")
                if "inspection_poses" in original:
                    req["inspection_poses"] = original["inspection_poses"]
                if original.get("fixture"):
                    req["fixture"] = original["fixture"]
                req["objects"] = original["objects"]
                if "lighting" in original:
                    req["lighting"] = original["lighting"]
                if not req.get("purpose"):
                    req.update({k: original[k] for k in ("target", "container")})
                req["world"] = str(old / "world/author.py")
                poses = {k: v["pose"] for k, v in req["objects"].items()}
            else:
                poses = original["poses"]
        changes = req.get("poses", {})
        check(
            not set(changes) - set(poses)
            and all(vector(v, 3) for v in changes.values()),
            "Unexpected group or pose",
        )
        req["poses"] = {**poses, **changes}
        if "objects" in req:
            for k, pose in req["poses"].items():
                req["objects"][k]["pose"] = pose
    if "resting_objects" in req:
        rest = req["resting_objects"]
        check(
            isinstance(rest, list)
            and rest
            and all(isinstance(x, str) for x in rest)
            and len(set(rest)) == len(rest)
            and set(rest) <= set(req.get("objects", {}))
            and key == "fixture"
            and "variation" in req
            and req.get("purpose") == "pick"
            and not req["variation"].get("relations"),
            "Need unique, directly supported objects from an unchanged fixture",
        )
    if req.get("purpose"):
        req["task"] = req["purpose"]
    if "variation" in req:
        from real2sim.scenes.variation import validate

        check(
            key == "fixture" and req.get("purpose") == "pick" and "objects" in req,
            "Need pick fixture",
        )
        validate(req["variation"], req["objects"])
        # Old reach-in poses describe a different robot installation and layout.
        req.pop("inspection_poses", None)
    if mode == "adapt" and requested_poses is not None:
        check("world" in req, "Additional camera poses require an authored world")
        req["inspection_poses"] = requested_poses
    if "inspection_poses" in req:
        from real2sim.scenes.inspection import validate

        validate(req["inspection_poses"])
    if "world" in req:
        # Never propagate a parent's experimental material overrides implicitly.
        req.setdefault("x5_finish", "stock")
    if "x5_finish" in req:
        check("world" in req, "Arm finish requires an authored world")
        check(req["x5_finish"] in ("stock", "coated"), "Unknown arm finish")
    h = req.setdefault("stand_height_m", default_height)
    if key == "fixture" or "fixture" in req:
        check(
            key == "fixture"
            and req.get("purpose")
            and "fixture" in req
            and "objects" in req,
            "Authored fixtures require a Pick world with its own panel geometry",
        )
        panels, frames = fixtures.describe(req["fixture"])
        stand.design(h, panels, frames, req.get("variation", {}).get("mount"))
        for name, obj in req["objects"].items():
            if "panel" in obj:
                objects.choose_panel(obj, objects.item(obj)[0], panels, name)
    elif key != "walnut":
        stand.design(h, factory.designs()[key])
    else:
        stand.design(h, [{"polygon": [[0, -0.38]]}])
    if "art" in req:
        from . import sourcing

        name = req["art"].get("sourcing")
        check(
            realism.text(name),
            "New baseline requires visual_manifest.sourcing from agent asset-fetch",
        )
        receipt = (local(req["visual_manifest"]).parent / name).resolve(strict=True)
        if key != "fixture":
            panels = factory.designs()[key]
        req["sourcing"] = sourcing.bind(receipt, req, panels)
    manifest, parent = reference()
    req.update(x5=str(manifest), reference=str(parent), skills=skills)
    return req


def evidence(p):
    names = [
        str(f.relative_to(p))
        for f in p.rglob("*")
        if f.is_file()
        and f.relative_to(p).parts[0]
        not in {
            "status.json",
            "history.jsonl",
            "review.json",
            "release.json",
            "checks.json",
            "work",
        }
    ]
    names.append("work/audit/complete.json")
    return digest(p, sorted(names))


def build(source, p, gpu):
    start = time.monotonic()
    req = resolve(source)
    check(OUTPUT in p.parents, "Use a fresh directory under exp_output")
    p.mkdir(parents=True)
    (p / "work").mkdir()
    try:
        shutil.copyfile(source, p / "intent.json")
        write(p / "request.json", req)
        status(p, "assets", skills=req["skills"])
        key = req["surface"]
        parent = Path(req["reference"])
        paths = {}
        if key not in ("walnut", "fixture"):
            rec = factory.build(p, key)
            paths[key] = factory.install(rec)
            write(p / "package.json", rec)
        if "world" in req:
            objects.prepare(parent, p, req, paths.get(key))
            if not req.get("purpose"):
                pre = supports.reach(p, np.load(p / "scene/initial.npz")["xpos"][0])
                write(p / "prescreen.json", pre)
            w = p / "world"
            status(p, "modeling")
            if req["mode"] == "adapt":
                shutil.copytree(Path(req["base"]) / "world", w)
            else:
                w.mkdir()
                shutil.copyfile(req["world"], w / "author.py")
                if "art" in req:
                    expected = req["evidence"][
                        str((source.parent / req["visual_manifest"]).resolve())
                    ]
                    check(
                        expected["sha256"]
                        == factory.checksum(
                            (source.parent / req["visual_manifest"]).resolve()
                        ),
                        "Manifest changed during build",
                    )
                    check(
                        factory.checksum(w / "author.py") == req["reviewed_source"],
                        "Changed Blender source",
                    )
                blender(
                    p,
                    "world",
                    "--python",
                    BASE / "backends/blender/environment.py",
                    "--",
                    w,
                )
        else:
            supports.prepare(
                parent,
                p,
                key,
                paths,
                req["poses"],
                req["stand_height_m"],
                inventory=bool(req.get("purpose")),
            )
            spec = read(p / "scene_spec.json")
            spec.update(
                instruction=req["prompt"],
                base_scene_id=req["id"],
                input_mode=req["input_mode"],
                demonstration_policy=req["motion_policy"],
            )
            write(p / "scene_spec.json", spec)
        status(p, "checking", gpu=gpu)
        report = kit(p, "audit", gpu, "support_audit.py")
        row = support_batch.audit(p)
        if "pick" in row:
            write(p / "pick_inventory.json", row["pick"])
        write(p / "scene/settle/validation.json", row)
        write(p / "cost.json", dict(wall=time.monotonic() - start, **report["times"]))
        check(row["accepted"], "Scene failed static or visibility checks")
        if "variation" in req:
            from real2sim.scenes.variation import check_head

            check_head(p)
        write(p / "checks.json", evidence(p))
        status(p, "review_required", pixels=row["pixels"], peak_mm=row["peak_mm"])
    except Exception as exc:
        status(p, "error", reason=str(exc))
        raise


def confirm(p, released=False):
    expected = read(p / "checks.json")
    if released:
        expected["scene/ready.usdc"] = expected.pop("scene/candidate.usdc")
    check(expected == evidence(p), "Scene or review evidence changed")
    req = read(p / "request.json")
    for f, data in req["evidence"].items():
        check(factory.checksum(Path(f)) == data["sha256"], "Input evidence changed")
    if "master" in req:
        check(
            factory.checksum(p / "world/author.py")
            == req.get("reviewed_source", factory.checksum(p / "world/author.py")),
            "Changed assembly",
        )
    if "parent_receipt" in req:
        check(
            factory.checksum(Path(req["base"]) / "release.json")
            == req["parent_receipt"],
            "Source receipt changed",
        )
    support_batch.verify_parent(Path(req["reference"]), read(Path(req["x5"])))
    row = support_batch.audit(p)
    if req.get("purpose"):
        check(
            row.get("pick") == read(p / "pick_inventory.json"), "Changed pick inventory"
        )
    check(
        row["accepted"] and row == read(p / "scene/settle/validation.json"),
        "Stale audit",
    )
    return row


def review(p, decision, note, critique_file=None):
    check(
        read(p / "status.json")["stage"] == "review_required" and note.strip(),
        "Need pending review and visual findings",
    )
    check(decision in ("accept", "reject"), "Invalid decision")
    row = confirm(p)
    if decision == "accept" and "variation" in read(p / "request.json"):
        from real2sim.scenes.variation import check_head

        check_head(p)
    review_data = {"decision": decision, "note": note}
    if decision == "accept":
        req = read(p / "request.json")
        check(critique_file is not None, "Use --critique with independent VTT review")
        check(
            req.get("visual_standard") == study.STANDARD,
            "Rebuild pending work under the current visual standard",
        )
        check(
            req["mode"] != "create" or "master" in req or "art" in req,
            "New scenes need reference-backed authoring",
        )
    if critique_file is not None:
        report = read(critique_file)
        if decision == "accept":
            quality = visual.assess(p, report)
            check(
                quality["passed"],
                "Resolve blocking visual defects: " + str(quality["issues"]),
            )
            if req["mode"] == "create":
                check(
                    visual.qualification(p, req, quality)["passed"],
                    "Invalid base visual evidence",
                )
            review_data.update(quality=quality)
        review_data.update(critique=report)
    write(p / "review.json", review_data)
    if decision == "reject":
        status(p, "rejected")
        return
    (p / "scene/candidate.usdc").rename(p / "scene/ready.usdc")
    write(
        p / "release.json",
        {
            "through": "scene",
            "visual_standard": study.STANDARD,
            "files": digest(p, ["checks.json", "review.json"]),
            "peak_mm": row["peak_mm"],
        },
    )
    status(p, "scene")
    return verify(p)


def verify(p, *, require_baseline=False):
    if (p / "release.json").is_file() and read(p / "release.json").get(
        "format"
    ) == PICK_FORMAT:
        from real2sim.geometry.release import verify_scene

        return verify_scene(p)
    check(
        read(p / "status.json")["stage"] == "scene"
        and read(p / "review.json")["decision"] == "accept",
        "Unreleased scene",
    )
    doc = read(p / "release.json")
    check(
        doc["through"] == "scene"
        and doc["files"] == digest(p, ["checks.json", "review.json"]),
        "Review receipt changed",
    )
    row = confirm(p, True)
    check(doc["peak_mm"] == row["peak_mm"], "Inconsistent release")
    decision = read(p / "review.json")
    req = read(p / "request.json")
    if "visual_standard" in req or "visual_standard" in doc:
        check(
            req.get("visual_standard") == doc.get("visual_standard") == study.STANDARD,
            "Visual standard changed",
        )
        quality = visual.assess(p, decision["critique"])
        check(
            quality["passed"] and quality == decision["quality"],
            "Invalid visual sign-off",
        )
        result = visual.qualification(p, req, quality)
        if req["mode"] == "create":
            check(result["passed"], "Invalid base visual evidence")
    else:
        # Historical signed results retain their original criteria. No new approvals here.
        from . import historical

        if "art" in read(p / "request.json") or "critique" in decision:
            check(
                "critique" in decision
                and not decision["critique"]["blockers"]
                and decision["quality"] == historical.critique(p, decision["critique"]),
                "Missing valid visual assessment",
            )
        # Re-assess the signed evidence without rewriting historical scene receipts.
        result = historical.baseline(
            p,
            decision.get("critique", {}),
            decision.get("quality", {}).get("points", 0),
        )
    check(
        not require_baseline or result["passed"],
        "Baseline review failed: " + ", ".join(result["reasons"]),
    )
    summary = (
        {
            "candidates": row["pick"]["eligible"],
            "inventory": str(p / "pick_inventory.json"),
        }
        if "pick" in row
        else {"arm": row["ik"]["side"]}
    )
    return dict(
        through="scene",
        ready=str(p / "scene/ready.usdc"),
        baseline=result,
        asset_sourcing=read(p / "request.json").get("sourcing"),
        pixels=row["pixels"],
        peak_mm=row["peak_mm"],
        support=row["min_support"],
        **({"visual": decision["quality"]} if "quality" in decision else {}),
        **summary,
        mount=read(p / "support.json")["rig"]["height_m"],
    )
