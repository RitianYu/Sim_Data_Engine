"""Collect verified Pick evidence, seal scenes, then promote the complete library."""

import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write
from real2sim.pick_library import (
    COLLECTION,
    FORMAT,
    promote,
    public_root,
    resolve_library,
)
from real2sim.pick_library import root as library_root

from .batch import catalog, cohort, source_state, validate_inputs
from .certify import CAMERAS, contact_gate, require, sha


def tree(p):
    files = {}
    for f in sorted(p.rglob("*")):
        require(not f.is_symlink(), "linked asset " + str(f))
        if f.is_file() and f != p / "release.json":
            files[str(f.relative_to(p))] = sha(f)
    return files


def coverage(meta, inv, build, poses):
    expected = meta["expected"]
    eligible = {k for k, v in expected.items() if v}
    require(
        eligible
        and eligible == set(inv["eligible"]) == set(poses)
        and len(inv["eligible"]) == len(eligible)
        and set(expected) == set(inv["objects"]) == set(build["objects"]),
        "missing or changed inventory",
    )
    for k, v in build["objects"].items():
        require(v["candidate"] == expected[k] and not v["issues"], "invalid instance")
        if k in eligible:
            require(
                poses[k]
                and all(
                    x["object"] == k
                    and x["version"] == v["version"]
                    and x["scene"] == meta["id"]
                    for x in poses[k]
                ),
                "stale pose",
            )


def check_proof(place, pose, full):
    proof = read(place / "proof.json")
    score = proof["score"]
    require(
        proof["pose"]
        == {k: v for k, v in pose.items() if k not in ("proof", "proof_sha256")}
        and proof["exact_replay"]
        and sha(place / "proof.json") == pose["proof_sha256"]
        and score["object"] == pose["object"]
        and score["arm"] == pose["arm"]
        and score["status"] == "passed",
        "changed proof",
    )
    if full:
        require(
            sha(place / "contact.csv") == proof["contact_sha256"],
            "changed contact trace",
        )
        a = np.loadtxt(place / "contact.csv", delimiter=",", skiprows=1)
        keys = {v["index"]: v for v in proof["timeline"]}
        n = score["steps"]
        require(
            list(keys)
            == [f"step_{i}" for i in range(n + 1)]
            + ["hold_125", "hold_250", "hold_1250"],
            "missing frames",
        )
        contact_gate(
            dict(
                proof,
                keyframes=keys,
                geometry_and_task_pass=True,
                close_step=proof["close"],
                stopped=score["stopped"],
            ),
            score,
            a,
        )
        for i, t in enumerate(proof["timeline"]):
            require(
                all(sha(place / f"{i}_{c}.png") == t["images"][c] for c in CAMERAS),
                "changed image",
            )
    return score


def same_request(a, b):
    from scipy.spatial.transform import Rotation

    from .replan import equivalent
    from .stock import matrix

    def canonical(req):
        goals = []
        for item in req["goals"]:
            q = np.asarray(item["wxyz"])
            require(
                q.shape == (4,) and abs(np.linalg.norm(q) - 1) < 1e-6,
                "invalid orientation",
            )
            goals.append(
                dict(item, wxyz=Rotation.from_quat(np.roll(q, -1)).as_matrix().tolist())
            )
        grasp = dict(req["grasp"])
        grasp["transform"] = matrix(grasp).tolist()
        del grasp["yaw_rad"], grasp["tilt_rad"]
        return dict(req, goals=goals, grasp=grasp)

    return equivalent(canonical(a), canonical(b))


def verify_scene(folder, full=False, staged=False):
    folder = folder.resolve(strict=True)
    lib = folder.parent.parent
    rec = read(folder / "release.json")
    require(
        rec["format"] == FORMAT
        and rec["through"] == "scene"
        and rec["files"] == tree(folder),
        "changed asset or missing proof",
    )
    if not staged:
        manifest = read(lib / "RELEASE.json")
        require(
            manifest["format"] == FORMAT
            and manifest["status"] == "released"
            and manifest["scenes"][folder.name] == sha(folder / "release.json"),
            "unpublished or altered scene",
        )
    meta = rec["source"]
    poses = read(folder / "grasps.json")
    build = read(folder / "build.json")
    inv = read(folder / "pick_inventory.json")
    coverage(meta, inv, build, poses)
    static = read(folder / "static.json")
    require(
        static["reopened"]
        and static["summary"]["status"] == "static_ok"
        and not static["summary"]["issues"]
        and static["settle"]["status"] == "settled"
        and static["settle"]["steps"] == 1500,
        "unverified scene",
    )
    require(
        read(folder / "support.json")["parent"] == str(lib / "rig/parent")
        and read(folder / "support.json")["rig"]["locked"],
        "wrong rig",
    )
    for obj, rows in poses.items():
        for i, row in enumerate(rows):
            place = lib / "proofs" / meta["id"] / obj
            require(str(place.relative_to(lib)) == row["proof"], "bad proof path")
            score = check_proof(place, row, full)
            require(inv["objects"][obj]["verified_arm"] == score["arm"], "wrong arm")
            if full:
                from real2sim.grasp.planning import plan

                req = plan(
                    folder,
                    read(folder / "scene/calibration.json"),
                    {"kind": "pick", "target": obj, "stored_grasp": i},
                    0,
                )
                trial = Path(read(place / "proof.json")["raw"])
                require(
                    same_request(req, read(trial / "run/work/planning.json")),
                    "stored grasp failed round trip",
                )
    return {
        "through": "scene",
        "ready": str(folder / "scene/ready.usdc"),
        "baseline": {"passed": True, "protocol": "verified_pick"},
        "asset_sourcing": dict(
            read(folder / "request.json")["sourcing"], collection=COLLECTION
        ),
        "candidates": inv["eligible"],
        "inventory": str(folder / "pick_inventory.json"),
        "peak_mm": static["settle"]["max_mm"],
        "support": static["support"],
        "pixels": {k: v["pixels"] for k, v in inv["objects"].items() if k in poses},
    }


def seal(root, k, d):
    meta = read(root / "input.json")[k]
    old = Path(meta["source"])
    lib = Path(read(root / "destination.json")["root"])
    folder = lib / "scenes" / old.name
    require(
        not (lib / "RELEASE.json").exists()
        and read(lib / "building.json")["run"] == str(root),
        "already published",
    )
    require(
        source_state(old) == read(Path(meta["record"]))["inputs"],
        "source assets changed",
    )
    build = read(folder / "build.json")
    inv = read(folder / "pick_inventory.json")
    certs = {}
    for obj in inv["eligible"]:
        place = lib / "proofs" / k / obj
        proof = read(place / "proof.json")
        require(
            read(Path(proof["raw"]) / "origin.json")["path"]
            == read(folder / "source.json")["build"],
            "different scene",
        )
        pose = dict(
            proof["pose"],
            proof=str(place.relative_to(lib)),
            proof_sha256=sha(place / "proof.json"),
        )
        check_proof(place, pose, False)
        certs[obj] = [pose]
        inv["objects"][obj]["verified_arm"] = pose["arm"]
    coverage(meta, inv, build, certs)
    # Preserve historical static screens for diagnosis. Only verified_arm and
    # grasps.json represent the dynamic approvals for the current scene.
    inv.update(stage="verified_pick", task_verified=True)
    request = read(old / "request.json")
    request = {
        key: value
        for key, value in request.items()
        if key
        not in (
            "art",
            "evidence",
            "sourcing",
            "visual_manifest",
            "reviewed_source",
            "skills",
            "reference",
            "x5",
            "world",
        )
    }
    request.update(
        world=str(folder / "world/author.py"),
        reference=str(lib / "rig/parent"),
        x5=str(lib / "rig/x5.json"),
        evidence={},
        sourcing={
            "collection": meta["collection"],
            "source": old.name,
            "mode": "recommissioned",
        },
    )
    if not (folder / "release.json").exists():
        write(folder / "pick_inventory.json", inv)
        write(folder / "request.json", request)
        write(folder / "grasps.json", certs)
        write(folder / "status.json", {"stage": "scene", "format": FORMAT})
        write(
            folder / "release.json",
            {
                "format": FORMAT,
                "through": "scene",
                "source": {key: meta[key] for key in ("id", "title", "expected")},
                "files": tree(folder),
            },
            exclusive=True,
        )
    verify_scene(folder, full=True, staged=True)
    write(
        d / "seal.json",
        {
            "status": "sealed",
            "id": k,
            "targets": len(certs),
            "folder": str(folder),
            "digest": sha(folder / "release.json"),
        },
        exclusive=True,
    )


def tab(path, rows):
    with path.open("x", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)


def verify_all(lib, full=True, staged=False):
    from real2sim.scenes.support_batch import verify_parent

    lib = resolve_library(lib)
    verify_parent(lib / "rig/parent", read(lib / "rig/x5.json"))
    ids = catalog(lib, [COLLECTION], [])
    totals = cohort(ids)
    header = read(lib / "collections" / COLLECTION / "catalog.json")
    require(
        header["verified_targets"] == totals["targets"], "inconsistent verified count"
    )
    registry = read(lib / "grasps.json")
    release = read(lib / "RELEASE.json")
    require(
        release["format"] == FORMAT
        and release["collection"] == COLLECTION
        and (
            release["status"] == "released"
            or (staged and release["status"] == "checking")
        )
        and set(release["scenes"])
        == {Path(item["source"]).name for item in ids.values()}
        and set(release["scenes"]) == {p.name for p in (lib / "scenes").iterdir()}
        and release["grasp_sha256"] == sha(lib / "grasps.json")
        and release["catalog_sha256"]
        == sha(lib / "collections" / COLLECTION / "catalog.json"),
        "changed index",
    )

    def verify(item):
        scene = Path(item["source"])
        verify_scene(scene, full=full, staged=staged)
        require(
            release["scenes"][scene.name] == sha(scene / "release.json"),
            "unsealed scene",
        )
        require(
            item["expected"] == read(scene / "release.json")["source"]["expected"],
            "changed candidates",
        )
        for poses in read(scene / "grasps.json").values():
            for p in poses:
                require(p in registry[p["version"]], "unindexed grasp")

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(verify, ids.values()))
    require(
        sum(map(len, registry.values())) == totals["targets"], "incorrect grasp count"
    )
    return {**totals, "verified": True}


def publish(root):
    from real2sim.scenes.support_batch import verify_parent

    root = root.resolve(strict=True)
    lib = Path(read(root / "destination.json")["root"])
    old = library_root()
    public = public_root()
    require(
        lib.parent == public / "builds"
        and lib.resolve(strict=True) == lib
        and lib != old
        and old.parent == lib.parent
        and read(lib / "building.json")["run"] == str(root),
        "invalid promotion",
    )
    verify_parent(lib / "rig/parent", read(lib / "rig/x5.json"))
    meta = read(root / "input.json")
    totals = validate_inputs(old, meta)
    rows = []
    objects = []
    releases = {}
    library = {}
    validated = {}
    for f in root.glob("*/S*/seal.json"):
        r = read(f)
        if (f.parent / "outcome.json").exists() and read(f.parent / "outcome.json")[
            "status"
        ] == "sealed":
            validated[r["id"]] = r
    require(
        set(meta) == set(validated),
        "all input scenes must be sealed",
    )
    require(
        {p.name for p in (lib / "scenes").iterdir()}
        == {Path(m["source"]).name for m in meta.values()},
        "untracked scene",
    )
    for k, m in sorted(meta.items()):
        src = Path(m["source"])
        require(
            src.parent.parent == old
            and source_state(src) == read(Path(m["record"]))["inputs"],
            "source assets changed",
        )
        folder = lib / "scenes" / src.name
        require(
            str(folder) == validated[k]["folder"]
            and sha(folder / "release.json") == validated[k]["digest"],
            "unsealed scene",
        )
        releases[src.name] = validated[k]["digest"]
        inv = read(folder / "pick_inventory.json")
        b = read(folder / "build.json")
        grasps = read(folder / "grasps.json")
        coverage(m, inv, b, grasps)
        rows.append(
            {
                "id": k,
                "title": m["title"],
                "library_id": "library:" + src.name,
                "ready_usdc": str(folder / "scene/ready.usdc"),
                "object_count": len(m["expected"]),
                "eligible_count": len(grasps),
            }
        )
        for name, v in b["objects"].items():
            for pose in grasps.get(name, []):
                library.setdefault(v["version"], []).append(pose)
            objects.append(
                {
                    "scene": k,
                    "object_id": name,
                    "static_candidate": v["candidate"],
                    "version": v["version"],
                    "method": v["method"],
                    "status": "pick_verified" if name in grasps else "static_only",
                    "arm": inv["objects"][name].get("verified_arm", ""),
                }
            )
    require(
        len(rows) == totals["scenes"]
        and len(objects) == totals["objects"]
        and sum(len(x) for x in library.values()) == totals["targets"],
        "missing coverage",
    )
    folder = lib / "collections" / COLLECTION
    if not (lib / "RELEASE.json").exists():
        folder.mkdir(parents=True, exist_ok=True)
        for name, table in [("scenes.tsv", rows), ("objects.tsv", objects)]:
            if not (folder / name).exists():
                tab(folder / name, table)
        h = {
            "collection": COLLECTION,
            "through": "scene",
            "base_policy": "frozen",
            "scene_count": len(rows),
            "objects": len(objects),
            "static_candidates": totals["targets"],
            "verified_targets": totals["targets"],
            "file_sha256": {f: sha(folder / f) for f in ("scenes.tsv", "objects.tsv")},
        }
        write(folder / "catalog.json", h)
        write(lib / "grasps.json", library)
        write(
            lib / "RELEASE.json",
            {
                "format": FORMAT,
                "status": "checking",
                "scenes": releases,
                "grasp_sha256": sha(lib / "grasps.json"),
                "catalog_sha256": sha(folder / "catalog.json"),
                "collection": COLLECTION,
                "robot": "robodojo_dual_x5",
                "source": old.name,
            },
            exclusive=True,
        )
    candidate = read(lib / "RELEASE.json")
    require(candidate["scenes"] == releases, "different scene list")
    verify_all(lib, full=True, staged=True)
    write(lib / "RELEASE.json", dict(candidate, status="released"))
    verify_all(lib, full=False)
    promote(public, old, lib)
    print(
        str(public),
        len(rows),
        len(objects),
        sum(map(len, library.values())),
        flush=True,
    )
