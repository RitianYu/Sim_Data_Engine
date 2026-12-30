"""Geometric screening of individual X5 layouts in prepared ARKitScenes scans.

All positions are Blender-local metres. Each station would need its own fixed
base and a collision/IK check. Scan holes are unknown, never evidence of support.
"""

import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy.ndimage import maximum_filter, minimum_filter, uniform_filter

from real2sim.inputs.arkit import catalog
from real2sim.robots.stand import design

STEP = 0.02
HEIGHT = 0.10
RADII = (0.035, 0.045, 0.055, 0.065)
PROFILE = design(0.729, [{"polygon": [[0, 0]]}])["parts"]
PLATE = next(p for p in PROFILE if p["name"] == "plate")
FEET = [
    (p["center"][0], p["center"][1] - PLATE["center"][1], *p["size"][:2])
    for p in PROFILE
    if p["name"].endswith("_foot")
]


def _points(root, info):
    v = np.load(root / "work" / "points.npy", allow_pickle=False)
    if v.ndim != 2 or v.shape[1] != 3 or not len(v) or not np.isfinite(v).all():
        raise ValueError("Invalid point geometry")
    if len(v) != info["point_count"] or info["geometry_source"] != "depth_samples_only":
        raise ValueError("Capture and geometry disagree")
    return v[(v[:, 2] > -0.16) & (v[:, 2] < 1.8)], "depth_samples_only"


def _raster(x, y, z, xx, yy):
    size = (len(yy), len(xx))
    ix = np.rint((x - xx[0]) / STEP).astype(int)
    iy = np.rint((y - yy[0]) / STEP).astype(int)
    keep = (ix >= 0) & (ix < size[1]) & (iy >= 0) & (iy < size[0])
    out = np.full(size, -np.inf)
    np.maximum.at(out, (iy[keep], ix[keep]), z[keep])
    return out


def _options(x, y, z, width, depth, nominal):
    """Sample the upper skin of the worktop. Test a box enclosing each disk."""
    gx = np.arange(-width / 2 + 0.01, width / 2, STEP)
    gy = np.arange(0.01, min(depth, 0.58), STEP)
    k = (z >= nominal - 0.11) & (z <= nominal + HEIGHT + 0.23)
    h = _raster(x[k], y[k], z[k], gx, gy)
    # Evidence must lie within a sensor cell. Unknown bands cannot be bridged.
    known = np.isfinite(h)
    h = np.where(known, h, maximum_filter(h, size=3, mode="constant", cval=-np.inf))
    options = {}
    for radius in RADII:
        n = 2 * int(np.ceil(radius / STEP)) + 1
        lo = minimum_filter(h, n, mode="constant", cval=-np.inf)
        hi = maximum_filter(h, n, mode="constant", cval=np.inf)
        coverage = uniform_filter(known.astype(float), n, mode="constant", cval=0.0)
        flat = (
            (coverage >= 0.75)
            & (lo > nominal - 0.09)
            & (hi < nominal + 0.09)
            & (hi <= lo + 0.015)
        )
        iy, ix = np.nonzero(flat & (gy[:, None] >= 0.09) & (gy[:, None] <= 0.40))
        for j, i in zip(iy, ix):
            options[j, i] = (
                gx[i],
                gy[j],
                float((lo[j, i] + hi[j, i]) / 2),
                radius,
                float(hi[j, i] - lo[j, i]),
                coverage[j, i],
            )
    return np.asarray(list(options.values()))


def _floor(x, y, z, shift, gap):
    """Both rectangular feet need observed near-coplanar ground."""
    floors = []
    for fx, fy, w, d in FEET:
        cx, cy = shift + fx, fy - gap
        k = (abs(x - cx) < w / 2 + 0.015) & (abs(y - cy) < d / 2 + 0.015) & (z < 0.14)
        gx = np.arange(-w / 2 + 0.01, w / 2, STEP) + cx
        gy = np.arange(-d / 2 + 0.01, d / 2, STEP) + cy
        grid = _raster(x[k], y[k], z[k], gx, gy)
        if np.isfinite(grid).mean() < 0.75:
            return
        top = np.median(grid[np.isfinite(grid)])
        if (abs(grid - top) < 0.018).mean() < 0.70 or not np.isfinite(
            maximum_filter(grid, 3)
        ).all():
            return
        floors.append((float(top), float(np.isfinite(grid).mean())))
    if abs(floors[0][0] - floors[1][0]) > 0.022:
        return
    return float(np.mean([f[0] for f in floors])), [f[1] for f in floors]


def _sites(options, shift, gap):
    x, y = abs(options[:, 0] - shift), options[:, 1] + gap
    nearby = options[(x < 0.445) & (y > 0.215) & (y < 0.535)]
    if len(nearby) < 2 or np.linalg.norm(np.ptp(nearby[:, :2], axis=0)) < 0.155:
        return []
    distance = abs(abs(nearby[:, 0] - shift) - 0.20) + abs(nearby[:, 1] + gap - 0.34)
    nearby = nearby[np.lexsort((distance, nearby[:, 4], -nearby[:, 3]))]
    for start in nearby:
        chosen = [start]
        keep = abs(nearby[:, 2] - start[2]) <= 0.008
        while len(chosen) < 5:
            p = chosen[-1]
            keep &= (
                (p[0] - nearby[:, 0]) ** 2 + (p[1] - nearby[:, 1]) ** 2
            ) >= 0.155**2
            if not keep.any():
                break
            chosen.append(nearby[keep.argmax()])
        if len(chosen) >= 2:
            return chosen
    return []


def _face(v, zone, approach, origin, *, alternatives=None):
    f = np.array(approach["forward"], dtype=float)
    c = np.array(zone["center_m"], dtype=float)
    plate = np.array(approach["plate_xy_m"], dtype=float)
    if (
        f.shape != (2,)
        or c.shape != (3,)
        or plate.shape != (2,)
        or not np.isclose(np.linalg.norm(f), 1, atol=1e-5)
        or not np.isfinite(c).all()
        or not np.isfinite(plate).all()
    ):
        raise ValueError("Malformed approach")
    c -= origin
    plate -= origin[:2]
    right = np.array([f[1], -f[0]])
    width, depth = zone["width_m"], zone["depth_m"]
    delta = float((c[:2] - plate) @ f)
    if abs(delta - 0.145 - width / 2) < abs(delta - 0.145 - depth / 2):
        width, depth = depth, width
    gap = delta - depth / 2
    if (
        not np.isclose(gap, 0.145, atol=0.01)
        or not 0.25 <= min(width, depth) <= max(width, depth) < 20
    ):
        raise ValueError("Invalid approach geometry")
    edge = c[:2] - f * depth / 2
    # Work on only the region in front of this face.
    xy = (v[:, :2] - edge.astype("f")) @ np.array([right, f], dtype="f").T
    keep = (abs(xy[:, 0]) < width / 2 + 0.60) & (xy[:, 1] > -0.80) & (xy[:, 1] < 0.57)
    x, y = xy[keep].T
    z = v[keep, 2]
    opts = _options(x, y, z, width, depth, c[2])
    if len(opts) < 2:
        return None, "worktop_missing_cluttered_or_uneven"
    front = y < 0.01
    x, y, z = x[front], y[front], z[front]
    candidates = []
    failures = Counter()
    # Try central locations first, then seek clearance either side or
    # further from the furniture. The same geometric tests apply throughout.
    near = max(0, width / 2 - 0.26)
    broad = width / 2 + 0.06
    schedule = [
        (near, 0.11, (gap, gap + 0.065)),
        (broad, 0.07, (0.105, gap, 0.18, 0.225, 0.27, 0.32)),
    ]
    if alternatives is not None:
        schedule.append((broad, 0.038, np.arange(0.105, 0.327, 0.022)))
    for limit, step, gaps in schedule:
        for shift in np.linspace(-limit, limit, 1 + 2 * int(np.ceil(limit / step))):
            for distance in gaps:
                sites = _sites(opts, shift, distance)
                if not sites:
                    failures["insufficient_separate_contacts"] += 1
                    continue
                floor = _floor(x, y, z, shift, distance)
                if floor is None:
                    failures["insufficient_floor_evidence"] += 1
                    continue
                floor_z, coverage = floor
                top = float(np.median([p[2] for p in sites]))
                if not 0.54 <= top - floor_z <= 1.04:
                    failures["measured_height_outside_catalog"] += 1
                    continue
                h = float(np.clip(top - floor_z - 0.03, 0.62, 0.90))
                # Envelope includes stand columns, plate and space above both mounts.
                # Moving a chair is a different layout, not a free-space observation.
                block = (
                    (abs(x - shift) < 0.43)
                    & (y > -distance - 0.415)
                    & (y < -distance + 0.075)
                    & (z > floor_z + 0.03)
                    & (z < floor_z + h + 0.40)
                )
                if np.any(block):
                    failures["occupied_stand_envelope"] += 1
                    continue
                xy_plate = edge + right * shift - f * distance
                placements = [
                    [*list(edge + right * p[0] + f * p[1]), top] for p in sites
                ]
                rank = (
                    len(sites),
                    min(p[3] for p in sites),
                    min(coverage),
                    -abs(shift),
                    -distance,
                )
                result = {
                    "kind": zone["kind"],
                    "box_index": zone["index"],
                    "plate_m": [*xy_plate, floor_z + h],
                    "forward": f.tolist(),
                    "floor_z_m": floor_z,
                    "worktop_z_m": top,
                    "worktop_center_m": [*c[:2], top],
                    "worktop_size_m": [width, depth],
                    "placements_m": placements,
                    "max_radius_m": [p[3] for p in sites],
                    "height_clearance_m": HEIGHT,
                    "move_seats": [],
                    "evidence": {
                        "foot_coverage": coverage,
                        "patch_coverage": [min(1.0, p[5]) for p in sites],
                        "patch_relief_m": [p[4] for p in sites],
                        "patch_mid_z_m": [p[2] for p in sites],
                        "edge_gap_m": distance,
                        "seat_boxes_nearby": approach["move_seats"],
                        "shift_m": shift,
                    },
                }
                candidates.append((rank, result))
        if candidates and alternatives is None:
            break
    if alternatives is not None:
        alternatives.extend(candidates)
    if not candidates:
        return None, failures.most_common(1)[0][0]
    return max(candidates, key=lambda p: p[0])[1], None


def _approaches(zone, obj):
    """Include a face if a shifted stand might avoid a blocked middle."""
    yield from enumerate(zone["approaches"])
    for axis in (0, 1):
        if obj["size"][1 - axis] < 0.50:
            continue
        for sign in (-1, 1):
            f = sign * obj["axes"][axis, :2]
            f = f / np.linalg.norm(f)
            if any(np.allclose(f, a["forward"]) for a in zone["approaches"]):
                continue
            plate = obj["center"][:2] - f * (obj["size"][axis] / 2 + 0.145)
            yield (
                None,
                {"forward": f.tolist(), "plate_xy_m": plate.tolist(), "move_seats": []},
            )


def _extra_stations(row, v, origin, archives):
    """Recheck the actual shifted stand against all nearby annotated furniture."""
    with ZipFile(Path(archives) / (row["video_id"] + ".zip")) as z:
        objects = catalog.boxes(
            json.loads(z.read(row["video_id"] + "_3dod_annotation.json"))
        )
    size, off = catalog.stand_size()
    low, high = catalog.limits(objects)
    for i, zone in enumerate(row["zones"]):
        obj = objects[zone["index"]]
        center = [*obj["center"][:2], obj["center"][2] + obj["size"][2] / 2]
        if (
            obj["kind"] != zone["kind"]
            or not np.allclose(center, zone["center_m"], atol=0.002)
            or not np.allclose(
                sorted(obj["size"][:2]),
                sorted([zone["width_m"], zone["depth_m"]]),
                atol=0.002,
            )
        ):
            raise ValueError("Work surface and annotation disagree")
        nearby = [
            p
            for p in objects
            if p["index"] != obj["index"]
            and p["center"][2] - p["size"][2] / 2 < row["floor_prior_m"] + 0.98
        ]
        for j, a in _approaches(zone, obj):
            f = a["forward"]
            axes = np.array([[f[1], -f[0]], f])
            layouts = []
            _face(v, zone, a, origin, alternatives=layouts)
            unique = {}
            for rank, station in layouts:
                p = origin[:2] + station["plate_m"][:2] + off @ axes
                if np.any(p < low - 0.72) or np.any(p > high + 0.72):
                    continue
                if any(catalog.overlaps(p, axes, size, b) for b in nearby):
                    continue
                key = tuple(
                    sorted(
                        (round(x, 4), round(y, 4))
                        for x, y, _ in station["placements_m"]
                    )
                )
                if key in unique and unique[key][0] >= rank:
                    continue
                station.update(
                    zone_index=i,
                    approach_index=j,
                    source="shifted" if j is not None else "alternate_face",
                )
                station["evidence"]["shifted_obb_clear"] = True
                unique[key] = (rank, station)
            for _, station in sorted(unique.values(), key=lambda p: p[0], reverse=True):
                yield station


def _disjoint_stands(a, b):
    """Test the same conservative rectangles as the stand obstruction check."""

    def rect(s):
        f = np.asarray(s["forward"])
        return np.asarray(s["plate_m"][:2]) - 0.17 * f, np.array([[f[1], -f[0]], f])

    p, A = rect(a)
    q, B = rect(b)
    axes = np.vstack([A, B]).T
    half = np.array([0.43, 0.245])
    return bool(
        np.any(
            abs((p - q) @ axes) > half @ abs(A @ axes) + half @ abs(B @ axes) + 0.015
        )
    )


def _region_pair(stations):
    """Compare complete placement groups, not furniture or camera centres."""
    if len(stations) < 2:
        return None
    groups = [np.asarray(s["placements_m"])[:, :2] for s in stations]
    centers = np.array([g.mean(axis=0) for g in groups])
    i, j = np.triu_indices(len(stations), 1)
    distance = np.linalg.norm(centers[i] - centers[j], axis=1)
    furniture = np.array([s["box_index"] for s in stations])
    # Prefer the original first station, then different pieces of furniture.
    order = np.lexsort((-distance, furniture[i] == furniture[j], i != 0))
    fallback = None
    for k in order:
        if distance[k] < 0.75:
            continue
        a, b = int(i[k]), int(j[k])
        cross = np.linalg.norm(groups[a][:, None, :] - groups[b][None, :, :], axis=2)
        if cross.min() < 0.155:
            continue
        separate = _disjoint_stands(stations[a], stations[b])
        result = {
            "station_indices": [a, b],
            "centers_xy_m": centers[[a, b]].tolist(),
            "distance_m": float(distance[k]),
            "nearest_sites_m": float(cross.min()),
            "different_furniture": bool(furniture[a] != furniture[b]),
            "stand_envelopes_disjoint": separate,
        }
        if separate:
            return result
        if fallback is None:
            fallback = result
    return fallback


def _expand(row, v, origin, stations, archives):
    """Retain the complete original ordering and append only useful alternatives."""
    if archives is None:
        raise ValueError("Expanded search needs the ARKitScenes archives directory")
    pair = _region_pair(stations)
    if pair:
        return pair
    candidates = stations + list(_extra_stations(row, v, origin, archives))
    pair = _region_pair(candidates)
    if pair:
        original_count = len(stations)
        for k, i in enumerate(pair["station_indices"]):
            if i >= original_count:
                pair["station_indices"][k] = len(stations)
                stations.append(candidates[i])
    elif not stations and candidates:
        stations.append(
            max(
                candidates,
                key=lambda s: (
                    len(s["placements_m"]),
                    min(s["max_radius_m"]),
                    min(s["evidence"]["foot_coverage"]),
                ),
            )
        )
    return pair


def plan(root: Path, *, expand=False, archives=None):
    """Propose independent alternatives in the Blender frame.

    A placement is the bottom centre of an upright cylinder. max_radius_m
    is the largest tested radius at each site, limited to the tested sizes.
    The plate is located by its top centre. No motion or IK is certified.

    Set expand=True with the capture archives directory to search for two
    disjoint groups at least 75 cm apart. Existing stations retain their
    order. An added approach_index of None means a newly screened side.
    """
    root = Path(root)
    info = json.loads((root / "capture.json").read_text())
    row = info["candidate"]
    if any(row[k] != info["source"][k] for k in ("video_id", "visit_id")):
        raise ValueError("Capture identity mismatch")
    origin = np.asarray(info["origin_in_scan_m"], dtype=float)
    if origin.shape != (3,) or not np.isfinite(origin).all():
        raise ValueError("Bad scan origin")
    v, geometry = _points(root, info)
    stations = []
    rejected = []
    for i, zone in enumerate(row["zones"]):
        for j, a in enumerate(zone["approaches"]):
            station, reason = _face(v, zone, a, origin)
            if station is None:
                rejected.append(
                    {"zone_index": i, "approach_index": j, "reason": reason}
                )
            else:
                stations.append(dict(zone_index=i, approach_index=j, **station))
    stations.sort(
        key=lambda s: (
            -len(s["placements_m"]),
            -min(s["max_radius_m"]),
            -min(s["evidence"]["foot_coverage"]),
        )
    )
    details = {}
    if expand:
        details["original_station_count"] = len(stations)
        details["region_pair"] = _expand(row, v, origin, stations, archives)
    return {
        **details,
        "video_id": row["video_id"],
        "visit_id": row["visit_id"],
        "frame": "blender_local_m",
        "origin_in_scan_m": origin.tolist(),
        "geometry": geometry,
        "stations": stations,
        "rejections": rejected,
        "status": "geometry_candidate" if stations else "needs_layout_review",
        "physics_verified": False,
        "uncertainties": [
            "Scan gaps and furniture labels require inspection.",
            "Positions require an authored planar support. No arm sweep, grip, IK or contact was tested.",
        ],
    }
