"""Static hold probe. Check measured support, drift and settling, not task success."""

import json

import numpy as np

from real2sim.schemas.scene import check


def validate_probes(spec, probes):
    expected = spec["cavities"]
    check(set(probes["cavities"]) == set(expected), "Missing cavity test")
    for name, c in expected.items():
        row = probes["cavities"][name]
        check(
            abs(row["bottom_m"] - c["floor_m"]) < 0.002
            and row["drop_m"] > c["height_m"] - 0.005
            and row["tail_range_m"] < 0.001
            and row["side_m"] < c["radius_m"] - row["radius_m"],
            "Sealed or leaking cavity " + name,
        )
    check(set(probes["joints"]) == {"left", "right"}, "Missing joint probe")
    for k, r in probes["joints"].items():
        check(
            abs(r["travel_rad"] - 0.024) < 0.003 and abs(r["return_error_rad"]) < 0.002,
            "Joint drive failed " + k,
        )


def validate_drawer(drawer, probe):
    positions = np.asarray(probe.get("samples_m", []))
    span = drawer["travel_m"]
    check(
        positions.shape == (900, 3)
        and np.isfinite(positions).all()
        and abs(positions[449, 1] - span) < 0.002
        and abs(positions[-1, 1]) < 0.002
        and abs(positions[:, [0, 2]]).max() < 0.001
        and positions[:, 1].min() > -0.001
        and positions[:, 1].max() < span + 0.001
        and abs(np.diff(positions[:, 1])).max() < 0.004
        and probe.get("travel_m") == span
        and probe.get("lateral_m") == float(abs(positions[:, [0, 2]]).max())
        and probe["closed_m"] == positions[449, 1]
        and probe["reopened_m"] == positions[-1, 1],
        "Drawer failed close and reopen test",
    )


def evaluate(folder, bundle, *, hz=500):
    check(hz in (250, 500), "Unsupported physics frequency")
    tail_count = hz // 5
    scene = folder / "scene"
    names = json.loads((scene / "bodies.json").read_text())
    with np.load(scene / "initial.npz") as initial:
        home = initial["qpos"]
        positions = initial["xpos"][0]
    with np.load(scene / "settle/raw.npz") as a:
        n = (1500 if hz == 250 else bundle.spec.get("settle_steps", 1500)) + 1
        check(1501 <= n <= 10001, "Invalid settle duration")
        check(
            a["t"].shape == (n,)
            and np.allclose(a["t"], np.arange(n) / hz, rtol=0, atol=1e-9),
            "Incomplete settle probe",
        )
        check(
            np.isfinite(a["xpos"]).all() and np.isfinite(a["xquat"]).all(),
            "Nonfinite static pose",
        )
        check(np.array_equal(a["ctrl"], np.tile(home, (n, 1))), "Not a static hold")
        check(abs(a["qpos"] - home).max() < 0.002, "Unexpected joint motion")
        xyz = a["xpos"]
        quats = a["xquat"]
    for key in ["x5_base", "left_base_link", "right_base_link"]:
        idx = names.index(key)
        check(abs(xyz[:, idx] - positions[idx]).max() < 1e-6, "Base moved")
    tail = slice(-tail_count, None)
    rows = {}
    allowed = set()
    probes = {}
    cavities = bundle.spec.get("cavities", {})
    if (
        cavities
        or (scene / "settle/probes.json").exists()
        and (folder / "support.json").exists()
    ):
        probes = json.loads((scene / "settle/probes.json").read_text())
        validate_probes(bundle.spec, probes)
        if (folder / "support.json").exists():
            fixture = json.loads((folder / "support.json").read_text()).get(
                "fixture", {}
            )
            if "drawer" in fixture:
                drawer = fixture["drawer"]
                evidence = probes.get("drawer", {})
                validate_drawer(drawer, evidence)
                payload = {
                    key
                    for key, item in bundle.instances.items()
                    if item.get("panel") == drawer["panel"]
                }
                drift = evidence.get("payload_drift_m", {})
                check(
                    set(drift) == payload
                    and all(0 <= x < 0.02 for x in drift.values()),
                    "Missing or slipping payload on moving drawer",
                )
    with np.load(scene / "settle/contacts.npz") as contacts:
        for name in bundle.instances:
            if bundle.body(name)["body"] != "dynamic":
                continue
            parent = bundle.instances[name].get("support", "table")
            stacked=bundle.instances[name].get("relation")=="stack"
            check(
                parent == "table" or parent in cavities or
                (stacked and bundle.body(parent)["body"]=="dynamic" and bundle.instances[parent].get("support")=="table"),
                "Undeclared support " + parent,
            )
            pair = "|".join(sorted((name, parent)))
            allowed.add(pair)
            check(
                pair in contacts and contacts[pair].shape == (n,),
                f"{name}: no contact with {parent}",
            )
            j = names.index(name)
            points = xyz[:, j]
            q = quats[tail, j]
            support = float(np.mean(contacts[pair][tail] > 0))
            drift = float(np.linalg.norm(points - positions[j], axis=1).max())
            speed = float(
                np.linalg.norm(np.diff(points[tail], axis=0), axis=1).max() * hz
            )
            turn = float(
                np.linalg.norm(
                    np.diff(q * np.where((q @ q[0])[:, None] < 0, -1, 1), axis=0),
                    axis=1,
                ).max()
                * (2 * hz)
            )
            if stacked:
                base=names.index(parent)
                delta=points-xyz[:,base]
                check(np.min(delta[:,2])>0 and np.linalg.norm(delta[:,:2]-delta[0,:2],axis=1).max()<.008,
                      "Unstable stack "+name)
            if parent in cavities:
                from scipy.spatial.transform import Rotation

                idx = names.index(parent)
                local = (
                    Rotation.from_quat(np.roll(quats[:, idx], -1, axis=1))
                    .inv()
                    .apply(points - xyz[:, idx])
                )
                check(
                    (
                        np.linalg.norm(local[:, :2], axis=1)
                        < cavities[parent]["radius_m"]
                    ).all()
                    and local[:, 2].min() > -0.001
                    and local[:, 2].max() < cavities[parent]["height_m"],
                    "Escaped container " + name,
                )
            rows[name] = dict(
                contact_fraction=support,
                peak_displacement_m=drift,
                tail_speed_m_s=speed,
                tail_angular_rad_s=turn,
            )
        for key in contacts.files:
            if key not in allowed and contacts[key].any():
                members = key.split("|")
                supports = [bundle.instances.get(n, {}).get("support") for n in members]
                check(
                    len(members) == 2
                    and supports[0] in cavities
                    and supports[0] == supports[1],
                    f"Unexpected resting contact {key}",
                )
    return dict(
        steps=n - 1,
        dt_s=1 / hz,
        tail_steps=tail_count,
        objects=rows,
        **(dict(probes=probes) if probes else {}),
        passed=bool(rows)
        and all(
            r["contact_fraction"] >= 0.9
            and r["peak_displacement_m"] < 0.02
            and r["tail_speed_m_s"] < 0.02
            and r["tail_angular_rad_s"] < 0.5
            for r in rows.values()
        ),
    )
