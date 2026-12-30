"""Fit a calibrated, three-link visual arm chain to Codex-read RGB anchors.

All points are in the authored scene. There is no identification of physical
joint axes, wrist roll, or encoder offsets. This representation is for Blender.
"""

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares

from real2sim.engine import read, write
from real2sim.inputs.video import verify_packet
from real2sim.schemas.scene import check

from . import study
from .demo_fit import residuals, vector


def chain(shoulder, lengths, degrees):
    yaw, upper, lower, azimuth, tool = np.radians(degrees)
    headings = np.array([yaw, yaw, azimuth])
    pitches = np.array([upper, lower, tool])
    directions = np.column_stack(
        (
            np.sin(headings) * np.cos(pitches),
            np.cos(headings) * np.cos(pitches),
            np.sin(pitches),
        )
    )
    return np.vstack(
        (shoulder, shoulder + np.cumsum(directions * lengths[:, None], axis=0))
    )


def camera(spec):
    k = vector(spec["intrinsics"], 4)
    c = vector(spec["center_m"], 3)
    r = np.array([vector(x, 3) for x in spec["world_to_camera"]])
    check(
        (k[:2] > 0).all()
        and r.shape == (3, 3)
        and np.allclose(r @ r.T, np.eye(3), atol=1e-5)
        and np.isclose(np.linalg.det(r), 1),
        "Invalid camera calibration",
    )

    def project(points):
        xyz = (points - c) @ r.T
        check(np.all(xyz[..., 2] > 0), "Point behind camera")
        return k[2:] + xyz[..., :2] / xyz[..., 2:] * k[:2]

    return project


def registered_positions(source, profile):
    """Convert explicitly registered TCP data. Never infer its clock or camera frame."""
    idx = profile["annotation_index"]
    check(
        type(idx) is int and 0 <= idx < len(source["annotations"]), "Unknown annotation"
    )
    transform = np.asarray([vector(row, 4) for row in profile["world_from_base"]])
    r = transform[:3, :3]
    check(
        transform.shape == (4, 4)
        and np.allclose(transform[3], [0, 0, 0, 1])
        and np.allclose(r.T @ r, np.eye(3), atol=1e-5)
        and np.isclose(np.linalg.det(r), 1),
        "Expected a rigid base-to-world transform",
    )
    shift, scale = vector([profile["start_s"], profile["seconds_per_video_second"]], 2)
    check(scale > 0, "Invalid source clock scale")
    query = shift + scale * np.asarray(source["clock"]["time_s"])
    with np.load(source["annotations"][idx], allow_pickle=False) as signals:
        t = np.asarray(signals["t"], dtype=float)
        poses = np.asarray(signals["eef_base"], dtype=float)
    check(
        t.ndim == 1
        and len(t) > 1
        and np.isfinite(t).all()
        and np.all(np.diff(t) > 0)
        and t[0] <= query[0] + 1e-6
        and query[-1] <= t[-1] + 1e-6,
        "TCP times do not cover the demonstration",
    )
    check(
        poses.shape == (len(t), 2, 7)
        and np.isfinite(poses).all()
        and np.allclose(np.linalg.norm(poses[:, :, 3:], axis=2), 1, atol=1e-4),
        "Expected paired XYZ + WXYZ TCP samples",
    )
    xyz = poses[:, :, :3] @ r.T + transform[:3, 3]
    aligned = np.stack(
        [np.interp(query, t, c) for c in xyz.reshape(len(t), 6).T], axis=-1
    )
    return dict(zip(("left", "right"), np.moveaxis(aligned.reshape(-1, 2, 3), 1, 0)))


def solve_arm(arm, times, project, prior=None):
    lengths = vector(arm["lengths_m"], 3)
    check(np.all(lengths > 0), "Invalid link length")
    samples = arm["anchors"]
    check(
        samples and samples[0]["frame"] == 0 and samples[-1]["frame"] == len(times) - 1,
        "Cover both ends of the video; flag hidden estimates",
    )
    observations, angles, bases, stamps = {}, [], [], []
    plane = arm.get("min_z_m")
    wall = arm.get("max_y_m")
    if plane is not None:
        plane = vector(plane, 3)
    if wall is not None:
        wall = vector([wall], 1)[0]
    for row in samples:
        i = row["frame"]
        check(
            type(i) is int
            and 0 <= i < len(times)
            and (not stamps or times[i] > stamps[-1]),
            "Duplicate or invalid anchor",
        )
        shoulder = vector(row.get("base_m", arm.get("base_m")), 3)
        uv = vector(row["pixels"], 6).reshape(3, 2)
        h, sigma, width = vector(
            [row["tip_z_m"], row["sigma_z_m"], row["opening_m"]], 3
        )
        check(
            sigma > 0 and width >= 0 and type(row["visible"]) is bool, "Bad arm anchor"
        )
        if row["visible"]:
            observations[i] = uv[-1].tolist()
        init = vector(row["initial_deg"], 5)

        def cost(q, shoulder, uv, h, sigma, init, i):
            p = chain(shoulder, lengths, q)[1:]
            terms = [
                ((project(p) - uv) / np.array([10, 13, 3])[:, None]).ravel(),
                [(p[-1, 2] - h) / sigma],
                (q - init) / [20, 15, 18, 36, 19],
            ]
            if prior is not None:
                terms.append((p[-1] - prior[i]) / 0.005)
            if plane is not None:
                terms.append(np.minimum(0, p[:, 2] - plane) * [500, 350, 3000])
            if wall is not None:
                terms.append([max(0, p[-1, 1] - wall) * 900])
            return np.concatenate(terms)

        result = least_squares(
            cost, init, args=(shoulder, uv, h, sigma, init, i), max_nfev=150
        )
        check(
            result.success and np.isfinite(result.x).all(),
            f"Unresolved arm fit at frame {i}",
        )
        angles.append([*result.x, width])
        bases.append(shoulder)
        stamps.append(times[i])
    # Inputs are continuous angles, including turns through +/-180.
    q = PchipInterpolator(stamps, angles)(times)
    q = gaussian_filter1d(q, 0.32, axis=0)
    bases = PchipInterpolator(stamps, bases)(times)
    joints = np.stack([chain(b, lengths, v[:5]) for b, v in zip(bases, q)])
    uv = project(joints[:, -1])
    return [
        {
            "xyz": xyz[-1].tolist(),
            "uv": pt.tolist(),
            "observed": observations.get(i),
            "joints_m": xyz.tolist(),
            "angles_deg": v[:5].tolist(),
            "opening_m": float(v[5]),
        }
        for i, (xyz, pt, v) in enumerate(zip(joints, uv, q))
    ]


def solve(packet, design, output):
    study.fresh(output)
    source = verify_packet(packet)
    spec = read(design)
    check(
        spec["video_sha256"] == source["evidence"][source["video"]],
        "Wrong video for arm fit",
    )
    check(source["demonstrator"] == "robot", "This visual chain is for robots only")
    project = camera(spec["camera"])
    times = source["clock"]["time_s"]
    priors = (
        registered_positions(source, spec["registration"])
        if "registration" in spec
        else {}
    )
    check(
        not priors or set(spec["arms"]) <= priors.keys(),
        "Map TCP labels to left or right",
    )
    arms = {
        k: solve_arm(v, times, project, priors.get(k)) for k, v in spec["arms"].items()
    }
    result = {
        "tcp_prior": bool(priors),
        "video_sha256": spec["video_sha256"],
        "method": spec["method"],
        "limitations": spec["limitations"],
        "events": spec["events"],
        "labels": {k: v["label"] for k, v in spec["arms"].items()},
        "frames": [
            {"frame": i, "points": {k: v[i] for k, v in arms.items()}}
            for i in range(len(times))
        ],
    }
    stats = residuals(result, source["clock"])
    output.mkdir(parents=True)
    write(output / "rig.json", spec)
    write(output / "tracks.json", result)
    return {"fit_px": stats, "task_verified": False}
