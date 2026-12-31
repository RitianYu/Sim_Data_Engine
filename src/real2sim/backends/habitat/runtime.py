"""Habitat-Sim runtime. Executed in the dedicated navigation environment."""

import argparse
import json
import math
from pathlib import Path

import habitat_sim as hs
import magnum as mn
import numpy as np
from PIL import Image
from habitat_sim.utils.common import quat_from_angle_axis, quat_to_coeffs

from real2sim.navigation.config import validate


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


def probe_route(sim, route, config, output, index):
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
    points = np.asarray(path.points)
    delta = points[1] - points[0]
    if np.linalg.norm(delta[[0, 2]]) < 1e-6:
        raise ValueError(f"Route {index} has no horizontal initial heading")
    agent = sim.get_agent(0)
    face(agent, start, delta)
    before = pose(agent)
    views = [f"route_{index:03d}_{name}.png" for name in ("start", "step", "goal")]
    save_rgb(sim.get_sensor_observations(), output / views[0], config)
    observations = sim.step("move_forward")
    after = pose(agent)
    collided = bool(observations["collided"])
    distance = np.linalg.norm(np.asarray(after["position"]) - before["position"])
    if (
        collided
        or not pf.is_navigable(mn.Vector3(*after["position"]))
        or not 0.5 * config["forward_step_m"]
        <= distance
        <= 1.5 * config["forward_step_m"]
    ):
        raise ValueError(
            f"Route {index} forward probe failed: distance={distance}, collided={collided}"
        )
    save_rgb(observations, output / views[1], config)
    face(agent, goal, points[-2] - points[-1])
    goal_pose = pose(agent)
    save_rgb(sim.get_sensor_observations(), output / views[2], config)
    return {
        "requested": route,
        "geodesic_m": float(path.geodesic_distance),
        "path": points.tolist(),
        "start": before,
        "after_step": after,
        "goal": goal_pose,
        "action": "move_forward",
        "step_distance_m": float(distance),
        "collided": collided,
        "images": views,
    }


def build(folder, gpu):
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
    settings.agent_radius = config["agent_radius_m"]
    settings.agent_max_climb = config["max_climb_m"]
    settings.agent_max_slope = config["max_slope_deg"]
    settings.cell_height = 0.05
    settings.cell_size = 0.05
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
            )
        }
        if any(
            not math.isclose(value, getattr(settings, name), rel_tol=1e-6, abs_tol=1e-6)
            for name, value in measured_settings.items()
        ):
            raise ValueError(
                "Reloaded NavMesh settings differ from requested agent settings"
            )
        sim.seed(0)
        routes = [
            probe_route(sim, route, config, folder / "rgb", i)
            for i, route in enumerate(config["routes"])
        ]
        report = {
            "passed": True,
            "habitat_sim_version": hs.__version__,
            "navigable_area_m2": float(pf.navigable_area),
            "bounds": [position(p) for p in pf.get_bounds()],
            "routes": routes,
            "navmesh_settings": measured_settings,
        }
    (folder / "navigation_checks.json").write_text(
        json.dumps(report, indent=2, allow_nan=False)
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--gpu", type=int, required=True)
    args = parser.parse_args()
    build(args.folder, args.gpu)


if __name__ == "__main__":
    main()
