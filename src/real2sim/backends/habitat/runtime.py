"""Habitat-Sim runtime. Executed in the dedicated navigation environment."""

import argparse
import json
import math
from pathlib import Path

import habitat_sim as hs
import magnum as mn
import numpy as np
from PIL import Image
from habitat_sim.utils.common import (
    quat_from_angle_axis,
    quat_rotate_vector,
    quat_to_coeffs,
)

from real2sim.navigation.config import (
    DEFAULT_NAVMESH_MARGIN_M,
    HEIGHT_TOLERANCE_M,
    ROUTE_TOLERANCE_M,
    validate,
)


def open_scene(stage, config, gpu):
    sim = hs.SimulatorConfiguration()
    sim.scene_id = str(stage)
    sim.gpu_device_id = gpu
    sim.enable_physics = False
    sim.load_semantic_mesh = False
    sim.allow_sliding = False
    sensor = hs.CameraSensorSpec()
    sensor.uuid = "rgb"
    sensor.sensor_type = hs.SensorType.COLOR
    sensor.resolution = mn.Vector2i(*config["resolution"])
    sensor.position = mn.Vector3(0, config["sensor_height_m"], 0)
    sensor.hfov = mn.Deg(config["hfov_deg"])
    agent = hs.AgentConfiguration()
    agent.height = config["agent_height_m"]
    agent.radius = config["agent_radius_m"]
    agent.sensor_specifications = [sensor]
    agent.action_space = {
        name: hs.agent.ActionSpec(name, hs.agent.ActuationSpec(amount=amount))
        for name, amount in (
            ("move_forward", config["forward_step_m"]),
            ("turn_left", config["turn_deg"]),
            ("turn_right", config["turn_deg"]),
        )
    }
    return hs.Simulator(hs.Configuration(sim, [agent]))


def position(value):
    return np.asarray(value, dtype=float).tolist()


def snap(pathfinder, point, tolerance):
    actual = np.asarray(pathfinder.snap_point(mn.Vector3(*point)), dtype=float)
    if not np.isfinite(actual).all() or np.linalg.norm(actual - point) > tolerance:
        raise ValueError(f"No navigable floor within {tolerance} m of {point}")
    if not pathfinder.is_navigable(mn.Vector3(*actual)):
        raise ValueError(f"Snapped point is not navigable: {point}")
    return actual


def pose(agent):
    state = agent.get_state()
    return {
        "position": position(state.position),
        "rotation_xyzw": position(quat_to_coeffs(state.rotation)),
    }


def face(agent, point, direction):
    delta = np.asarray(direction)
    yaw = np.arctan2(-delta[0], -delta[2])
    state = hs.AgentState()
    state.position = point
    state.rotation = quat_from_angle_axis(float(yaw), np.array([0.0, 1.0, 0.0]))
    agent.set_state(state)


def save_rgb(observations, output, config):
    rgba = np.asarray(observations["rgb"])
    if (
        rgba.shape[:2] != tuple(config["resolution"])
        or rgba.ndim != 3
        or rgba.shape[2] not in (3, 4)
        or rgba.dtype != np.uint8
    ):
        raise ValueError(f"Invalid RGB observation: {rgba.shape} {rgba.dtype}")
    rgb = rgba[:, :, :3]
    # A nearby untextured surface can fill the entire view. Preserve the
    # observation for independent visual review even when its pixels match.
    Image.fromarray(rgb).save(output)


def yaw_error(agent, direction):
    forward = quat_rotate_vector(agent.get_state().rotation, np.array([0.0, 0.0, -1.0]))
    current = math.atan2(-forward[0], -forward[2])
    target = math.atan2(-direction[0], -direction[2])
    return math.degrees((target - current + math.pi) % (2 * math.pi) - math.pi)


def act(agent, action, amount, replay):
    # Agent.act uses the same native movement filter as Simulator.step. The
    # static scene needs RGB only at the inspection views, not at every step.
    spec = agent.agent_config.action_space[action].actuation
    original = spec.amount
    before = pose(agent)
    try:
        spec.amount = float(amount)
        collided = bool(agent.act(action))
    finally:
        spec.amount = original
    measured = pose(agent)
    replay.append(
        {
            "action": action,
            "amount": float(amount),
            "before": before,
            "after": measured,
            "collided": collided,
        }
    )
    if collided:
        raise ValueError(f"Collision during {action} at {measured['position']}")
    return before, measured


def orient(agent, direction, config, replay):
    error = yaw_error(agent, direction)
    for _ in range(math.ceil(abs(error) / config["turn_deg"]) + 1):
        error = yaw_error(agent, direction)
        if abs(error) <= 0.01:
            return
        action = "turn_left" if error > 0 else "turn_right"
        before, after = act(agent, action, min(abs(error), config["turn_deg"]), replay)
        if math.dist(before["position"], after["position"]) > ROUTE_TOLERANCE_M:
            raise ValueError("Turn translated the agent")
    raise ValueError("Native turns did not achieve the route heading")


def follow_segment(sim, target, config, replay, first_view):
    agent = sim.get_agent(0)
    start = np.asarray(agent.get_state().position)
    horizontal = np.linalg.norm((target - start)[[0, 2]])
    for _ in range(math.ceil(horizontal / config["forward_step_m"]) + 2):
        current = np.asarray(agent.get_state().position)
        delta = target - current
        remaining = np.linalg.norm(delta[[0, 2]])
        if remaining <= ROUTE_TOLERANCE_M:
            if abs(delta[1]) > HEIGHT_TOLERANCE_M:
                raise ValueError("Agent did not reach the route surface height")
            return
        orient(agent, delta, config, replay)
        amount = min(float(remaining), config["forward_step_m"])
        before, after = act(agent, "move_forward", amount, replay)
        expected = current[[0, 2]] + delta[[0, 2]] * (amount / remaining)
        actual = np.asarray(after["position"])
        if np.linalg.norm(
            actual[[0, 2]] - expected
        ) > ROUTE_TOLERANCE_M or not sim.pathfinder.is_navigable(mn.Vector3(*actual)):
            raise ValueError(
                f"Native movement deviated from route at {after['position']}"
            )
        if not first_view.is_file():
            save_rgb(sim.get_sensor_observations(), first_view, config)
    raise ValueError("Agent did not reach the route waypoint")


def interior_path(pf, points):
    """Keep funnel corner waypoints slightly inside the NavMesh boundary.

    Native forward filtering can stop at a corner lying exactly on the
    polygon boundary. Choose connected inset waypoints without state resets.
    """
    island = pf.get_island(mn.Vector3(*points[0]))
    options = [(0.0, [points[0]])]
    for i, point in enumerate(points[1:], 1):
        if (
            i == len(points) - 1
            or pf.distance_to_closest_obstacle(mn.Vector3(*point), 0.05)
            >= ROUTE_TOLERANCE_M
        ):
            candidates = [point]
        else:
            candidates = []
            for radius in (0.025, 0.05):
                for angle in np.arange(16) * (2 * math.pi / 16):
                    requested = point + radius * np.array(
                        [math.cos(angle), 0, math.sin(angle)]
                    )
                    candidate = np.asarray(
                        pf.snap_point(mn.Vector3(*requested), island), dtype=float
                    )
                    if (
                        np.isfinite(candidate).all()
                        and np.linalg.norm(candidate[[0, 2]] - requested[[0, 2]])
                        <= 0.005
                        and abs(candidate[1] - point[1]) <= HEIGHT_TOLERANCE_M
                        and pf.distance_to_closest_obstacle(
                            mn.Vector3(*candidate), 0.05
                        )
                        >= ROUTE_TOLERANCE_M
                    ):
                        candidates.append(candidate)
        reachable = []
        for candidate in candidates:
            best = None
            for cost, path in options:
                end = np.asarray(
                    pf.try_step_no_sliding(
                        mn.Vector3(*path[-1]), mn.Vector3(*candidate)
                    ),
                    dtype=float,
                )
                if np.linalg.norm(end - candidate) > 0.005:
                    continue
                length = cost + math.dist(path[-1], candidate)
                if best is None or length < best[0]:
                    best = (length, [*path, candidate])
            if best is not None:
                reachable.append(best)
        if not reachable:
            raise ValueError(
                f"Could not find a native-filtered interior path through waypoint {i}"
            )
        options = reachable
    return np.asarray(min(options, key=lambda option: option[0])[1])


def probe_route(sim, route, config, output, index, record=None):
    if record is None:
        record = {}
    record.update(requested=route, replay=[])
    pf = sim.pathfinder
    start, goal = [
        snap(pf, route[key], config["snap_tolerance_m"]) for key in ("start", "goal")
    ]
    path = hs.ShortestPath()
    path.requested_start, path.requested_end = mn.Vector3(*start), mn.Vector3(*goal)
    if (
        not pf.find_path(path)
        or not np.isfinite(path.geodesic_distance)
        or path.geodesic_distance < config["forward_step_m"]
    ):
        raise ValueError(f"Route {index} has no usable geodesic path")
    geodesic = np.asarray(path.points)
    record.update(
        geodesic_m=float(path.geodesic_distance), geodesic_path=geodesic.tolist()
    )
    points = interior_path(pf, geodesic)
    delta = points[1] - points[0]
    if np.linalg.norm(delta[[0, 2]]) < 1e-6:
        raise ValueError(f"Route {index} has no horizontal initial heading")
    agent = sim.get_agent(0)
    face(agent, start, delta)
    before = pose(agent)
    views = [f"route_{index:03d}_{name}.png" for name in ("start", "step", "goal")]
    record.update(
        path=points.tolist(),
        planned_distance_m=sum(math.dist(a, b) for a, b in zip(points, points[1:])),
        start=before,
        images=views,
    )
    save_rgb(sim.get_sensor_observations(), output / views[0], config)
    for target in points[1:]:
        follow_segment(sim, target, config, record["replay"], output / views[1])
    # Inspect the other direction at the measured destination, using native
    # turn actions. No state reset is performed after the initial spawn.
    orient(agent, points[-2] - points[-1], config, record["replay"])
    goal_pose = pose(agent)
    save_rgb(sim.get_sensor_observations(), output / views[2], config)
    moves = [step for step in record["replay"] if step["action"] == "move_forward"]
    if not moves:
        raise ValueError("Route did not execute a forward action")
    record.update(
        after_step=moves[0]["after"],
        goal=goal_pose,
        action="move_forward",
        step_distance_m=math.dist(
            moves[0]["before"]["position"], moves[0]["after"]["position"]
        ),
        execution_distance_m=sum(
            math.dist(step["before"]["position"], step["after"]["position"])
            for step in moves
        ),
        goal_error_m=math.dist(goal, goal_pose["position"]),
        collided=False,
        replay_passed=True,
    )
    return record


def build(folder, gpu):
    report = {"passed": False, "habitat_sim_version": hs.__version__, "routes": []}
    try:
        run(folder, gpu, report)
        report["passed"] = True
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (folder / "navigation_checks.json").write_text(
            json.dumps(report, indent=2, allow_nan=False)
        )


def run(folder, gpu, report):
    config = validate(json.loads((folder / "config.json").read_text()))
    stage = folder / "scene.stage_config.json"
    navmesh = folder / "scene.navmesh"
    # Bare GLBs are interpreted as legacy Z-up MP3D assets by Habitat 0.3.3.
    # Blender's glTF export is already Y-up, so bind the stage frame explicitly.
    stage.write_text(
        json.dumps(
            {
                "render_asset": "scene.glb",
                "collision_asset": "scene.glb",
                "nav_asset": "scene.navmesh",
                "up": [0, 1, 0],
                "front": [0, 0, -1],
                "units_to_meters": 1.0,
            },
            indent=2,
        )
    )
    settings = hs.NavMeshSettings()
    settings.set_defaults()
    settings.agent_height = config["agent_height_m"]
    settings.agent_radius = config["agent_radius_m"] + config.get(
        "navmesh_clearance_margin_m", DEFAULT_NAVMESH_MARGIN_M
    )
    settings.agent_max_climb = config["max_climb_m"]
    settings.agent_max_slope = config["max_slope_deg"]
    settings.cell_height = 0.05
    settings.cell_size = 0.05
    # Keep the polygon contour close to the eroded voxel region. Coarse
    # contour simplification can expose unsafe slivers around door corners.
    settings.edge_max_error = 0.25
    with open_scene(stage, config, gpu) as sim:
        template = sim.get_stage_initialization_template()
        if (
            position(template.orient_up) != [0, 1, 0]
            or position(template.orient_front) != [0, 0, -1]
            or template.units_to_meters != 1.0
        ):
            raise ValueError("Habitat stage frame is not metric Y-up")
        if not sim.recompute_navmesh(sim.pathfinder, settings):
            raise ValueError("Habitat could not build navigation mesh")
        if not sim.pathfinder.save_nav_mesh(str(navmesh)):
            raise ValueError("Failed to save NavMesh")
    # New simulator loads the serialized artifact before checking actual controls and RGB.
    with open_scene(stage, config, gpu) as sim:
        pf = sim.pathfinder
        if (
            not pf.is_loaded
            or not pf.load_nav_mesh(str(navmesh))
            or pf.navigable_area <= 0
        ):
            raise ValueError("Saved NavMesh is invalid or empty")
        measured_settings = {
            name: getattr(pf.nav_mesh_settings, name)
            for name in (
                "agent_height",
                "agent_radius",
                "agent_max_climb",
                "agent_max_slope",
                "cell_height",
                "cell_size",
                "edge_max_error",
            )
        }
        if any(
            not math.isclose(value, getattr(settings, name), rel_tol=1e-6, abs_tol=1e-6)
            for name, value in measured_settings.items()
        ):
            raise ValueError(
                "Reloaded NavMesh settings differ from requested agent settings"
            )
        vertices = np.asarray(pf.build_navmesh_vertices(), dtype=float)
        indices = np.asarray(pf.build_navmesh_vertex_indices(), dtype=np.int64).reshape(
            -1, 3
        )
        if (
            vertices.ndim != 2
            or vertices.shape[1] != 3
            or not len(indices)
            or not np.isfinite(vertices).all()
            or indices.min() < 0
            or indices.max() >= len(vertices)
        ):
            raise ValueError("Invalid triangulated NavMesh geometry")
        np.savez_compressed(
            folder / "navmesh_geometry.npz", vertices=vertices, triangles=indices
        )
        sim.seed(0)
        report.update(
            navigable_area_m2=float(pf.navigable_area),
            bounds=[position(p) for p in pf.get_bounds()],
            navmesh_settings=measured_settings,
            navmesh_geometry={
                "vertices": len(vertices),
                "triangles": len(indices),
                "islands": int(pf.num_islands),
            },
        )
        for i, route in enumerate(config["routes"]):
            record = {}
            report["routes"].append(record)
            probe_route(sim, route, config, folder / "rgb", i, record)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--gpu", type=int, required=True)
    args = parser.parse_args()
    build(args.folder, args.gpu)


if __name__ == "__main__":
    main()
