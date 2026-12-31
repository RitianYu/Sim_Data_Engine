"""Metric navigation scene contract, in Habitat's Y-up coordinates."""

import math

COLLISION_CONTRACT = 1
SOLE_CLEARANCE_M = 0.005
CYLINDER_SIDES = 32
ROUTE_TOLERANCE_M = 0.01
HEIGHT_TOLERANCE_M = 0.05
DEFAULT_NAVMESH_MARGIN_M = 0.05


def number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def validate(config):
    fields = {
        "agent_height_m": (0.1, 5),
        "agent_radius_m": (0.01, 2),
        "sensor_height_m": (0.05, 5),
        "hfov_deg": (1, 179),
        "forward_step_m": (0.01, 1),
        "turn_deg": (1, 180),
        "max_climb_m": (0, 1),
        "max_slope_deg": (0, 60),
        "snap_tolerance_m": (0.001, 0.5),
    }
    required = set(fields) | {"resolution", "routes"}
    if not isinstance(config, dict) or not required <= set(config) <= required | {
        "allowed_overlaps",
        "navmesh_clearance_margin_m",
    }:
        raise ValueError(
            "Specify all navigation config fields (see examples/navigation.json)"
        )
    for key, (low, high) in fields.items():
        if not number(config[key], low, high):
            raise ValueError(f"Invalid {key}")
    if config["sensor_height_m"] > config["agent_height_m"]:
        raise ValueError("Camera must fit inside the agent height")
    if not number(
        config.get("navmesh_clearance_margin_m", DEFAULT_NAVMESH_MARGIN_M), 0, 0.5
    ):
        raise ValueError("Invalid navmesh_clearance_margin_m")
    resolution = config["resolution"]
    if (
        not isinstance(resolution, list)
        or len(resolution) != 2
        or not all(type(v) is int and 16 <= v <= 4096 for v in resolution)
    ):
        raise ValueError("resolution must be [height, width]")
    routes = config["routes"]
    if not isinstance(routes, list) or not routes:
        raise ValueError("Specify at least one required start/goal route")
    for route in routes:
        if not isinstance(route, dict) or set(route) != {"start", "goal"}:
            raise ValueError("Each route needs start and goal positions")
        for point in route.values():
            if (
                not isinstance(point, list)
                or len(point) != 3
                or not all(number(v, -10000, 10000) for v in point)
            ):
                raise ValueError("Route positions must be finite metric XYZ vectors")
        if math.dist(route["start"], route["goal"]) < config["forward_step_m"]:
            raise ValueError("Route must span at least one forward step")
    allowances = config.get("allowed_overlaps", [])
    if not isinstance(allowances, list):
        raise ValueError("allowed_overlaps must be a list of reviewed object pairs")
    seen = set()
    for item in allowances:
        if not isinstance(item, dict) or set(item) != {"objects", "reason"}:
            raise ValueError("Each overlap allowance needs objects and reason")
        objects = item["objects"]
        if (
            not isinstance(objects, list)
            or len(objects) != 2
            or not all(isinstance(name, str) and name.strip() for name in objects)
            or objects[0] == objects[1]
            or not isinstance(item["reason"], str)
            or not item["reason"].strip()
        ):
            raise ValueError(
                "Each overlap allowance needs two distinct object names and a reason"
            )
        pair = tuple(sorted(objects))
        if pair in seen:
            raise ValueError("Duplicate overlap allowance")
        seen.add(pair)
    return config
