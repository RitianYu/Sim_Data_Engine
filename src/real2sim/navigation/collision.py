"""Independent static mesh and swept agent collision audit in metric GLB space."""

from dataclasses import dataclass
from pathlib import Path
import math

import fcl
import numpy as np
import rtree
from scipy.spatial import ConvexHull
import trimesh

from .config import CYLINDER_SIDES, SOLE_CLEARANCE_M

CONTACT_TOLERANCE_M = 0.001
VOLUME_TOLERANCE_M3 = 1e-9


@dataclass
class Mesh:
    name: str
    geometry: trimesh.Trimesh
    collision: fcl.CollisionObject


def collision_object(mesh):
    model = fcl.BVHModel()
    model.beginModel(len(mesh.vertices), len(mesh.faces))
    model.addSubModel(np.asarray(mesh.vertices), np.asarray(mesh.faces, dtype=np.int32))
    model.endModel()
    return fcl.CollisionObject(model)


def contact(a, b):
    result = fcl.CollisionResult()
    if fcl.collide(
        a, b, fcl.CollisionRequest(num_max_contacts=1, enable_contact=True), result
    ):
        point = result.contacts[0].pos if result.contacts else None
        return {
            "kind": "surface_intersection",
            "point_m": (
                point.tolist()
                if point is not None and np.isfinite(point).all()
                else None
            ),
        }
    return None


def contains_vertex(container, points):
    """Containment is defined only for closed, consistently oriented solids."""
    if not container.is_volume:
        return None
    bounds = container.bounds
    points = points[np.all((points > bounds[0]) & (points < bounds[1]), axis=1)]
    for offset in range(0, len(points), 2048):
        batch = points[offset : offset + 2048]
        hits = container.contains(batch)
        if hits.any():
            return batch[np.flatnonzero(hits)[0]].tolist()
    return None


def interior_bounds_overlap(a, b):
    """Ignore mere axis-aligned contact, including an open sheet on a surface."""
    low = np.maximum(a[0], b[0])
    high = np.minimum(a[1], b[1])
    for axis in range(3):
        if high[axis] - low[axis] > CONTACT_TOLERANCE_M:
            continue
        # An open sheet can penetrate a solid even with zero AABB thickness.
        if a[1, axis] - a[0, axis] <= CONTACT_TOLERANCE_M and (
            b[0, axis] + CONTACT_TOLERANCE_M
            < a[0, axis]
            <= a[1, axis]
            < b[1, axis] - CONTACT_TOLERANCE_M
        ):
            continue
        if b[1, axis] - b[0, axis] <= CONTACT_TOLERANCE_M and (
            a[0, axis] + CONTACT_TOLERANCE_M
            < b[0, axis]
            <= b[1, axis]
            < a[1, axis] - CONTACT_TOLERANCE_M
        ):
            continue
        return False
    return True


class SceneGeometry:
    def __init__(self, path: Path):
        if "manifold" not in trimesh.boolean.engines_available:
            raise ValueError(
                "Install requirements-navigation.txt for static collision checks"
            )
        scene = trimesh.load_scene(path, process=False, merge_primitives=True)
        self.meshes = []
        self.index = rtree.index.Index(properties=rtree.index.Property(dimension=3))
        for name in sorted(scene.graph.nodes_geometry):
            transform, geometry = scene.graph[name]
            mesh = scene.geometry[geometry].copy()
            if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
                raise ValueError(
                    f"Scene node {name!r} has unsupported or empty geometry"
                )
            mesh.apply_transform(transform)
            if not np.isfinite(mesh.vertices).all():
                raise ValueError(f"Nonfinite scene geometry: {name}")
            # glTF duplicates vertices at material, normal and UV seams. Merge
            # those seams solely for solid containment checks, retaining faces.
            mesh.merge_vertices(merge_tex=True, merge_norm=True)
            mesh.update_faces(mesh.nondegenerate_faces())
            mesh.remove_unreferenced_vertices()
            if not len(mesh.faces):
                raise ValueError(f"No nondegenerate triangles: {name}")
            self.index.insert(len(self.meshes), mesh.bounds.ravel())
            self.meshes.append(Mesh(name, mesh, collision_object(mesh)))
        if not self.meshes:
            raise ValueError("Scene GLB contains no triangle meshes")

    def static_audit(self, config):
        allowed = {
            tuple(sorted(item["objects"])): item["reason"]
            for item in config.get("allowed_overlaps", [])
        }
        names = {item.name for item in self.meshes}
        unknown = sorted({name for pair in allowed for name in pair} - names)
        if unknown:
            raise ValueError(f"Unknown overlap allowance objects: {unknown}")
        checked = 0
        hits = []
        for i, a in enumerate(self.meshes):
            for j in self.index.intersection(a.geometry.bounds.ravel()):
                if j <= i:
                    continue
                b = self.meshes[j]
                if not interior_bounds_overlap(a.geometry.bounds, b.geometry.bounds):
                    continue
                checked += 1
                hit = contact(a.collision, b.collision)
                if hit is None:
                    for outer, inner in ((a, b), (b, a)):
                        point = contains_vertex(outer.geometry, inner.geometry.vertices)
                        if point is not None:
                            hit = {"kind": "solid_containment", "point_m": point}
                            break
                if hit is not None:
                    if a.geometry.is_volume and b.geometry.is_volume:
                        # Surface queries also report touching faces. For closed
                        # solids distinguish positive intersection volume.
                        try:
                            intersection = trimesh.boolean.intersection(
                                [a.geometry, b.geometry], engine="manifold"
                            )
                            volume = abs(float(intersection.volume))
                            if not math.isfinite(volume):
                                raise ValueError("Nonfinite intersection volume")
                        except Exception as exc:
                            hit["volume_check_error"] = str(exc)
                        else:
                            if volume <= VOLUME_TOLERANCE_M3:
                                continue
                            hit["intersection_volume_m3"] = volume
                    pair = tuple(sorted((a.name, b.name)))
                    bounds = [
                        np.maximum(a.geometry.bounds[0], b.geometry.bounds[0]).tolist(),
                        np.minimum(a.geometry.bounds[1], b.geometry.bounds[1]).tolist(),
                    ]
                    hits.append(
                        dict(
                            hit,
                            objects=list(pair),
                            allowed_reason=allowed.get(pair),
                            overlap_bounds_m=bounds,
                        )
                    )
        return {
            "passed": all(hit["allowed_reason"] for hit in hits),
            "mesh_nodes": [
                {
                    "name": m.name,
                    "triangles": len(m.geometry.faces),
                    "closed_solid": bool(m.geometry.is_volume),
                }
                for m in self.meshes
            ],
            "candidate_pairs_checked": checked,
            "contact_tolerance_m": CONTACT_TOLERANCE_M,
            "volume_tolerance_m3": VOLUME_TOLERANCE_M3,
            "intersections": hits,
        }

    def sweep(self, start, end, config):
        return self.clearance([start, end], config)

    def clearance(self, positions, config):
        positions = np.asarray(positions, dtype=float)
        radius = config["agent_radius_m"] / math.cos(math.pi / CYLINDER_SIDES)
        bounds = np.stack(
            (
                positions.min(axis=0) + [-radius, SOLE_CLEARANCE_M, -radius],
                positions.max(axis=0) + [radius, config["agent_height_m"], radius],
            )
        )
        candidates = list(self.index.intersection(bounds.ravel()))
        if not candidates:
            return []
        points, volume = swept_body(positions, config)
        hits = []
        for i in candidates:
            item = self.meshes[i]
            hit = contact(volume, item.collision)
            if hit is None:
                # The agent could be completely enclosed by a closed object.
                point = contains_vertex(item.geometry, points.mean(axis=0)[None, :])
                if point is not None:
                    hit = {"kind": "solid_containment", "point_m": point}
            if hit is not None:
                hits.append(dict(hit, object=item.name))
        return hits

    def navmesh_audit(self, vertices, triangles, config):
        """Cover every foot position on every NavMesh triangle by a convex sweep."""
        hits = []
        for index, triangle in enumerate(triangles):
            positions = vertices[triangle]
            for hit in self.clearance(positions, config):
                hits.append(dict(hit, triangle=index, vertices_m=positions.tolist()))
        return {
            "passed": bool(len(triangles) and not hits),
            "triangles_checked": len(triangles),
            "intersections": hits,
        }

    def route_audit(self, routes, config):
        results = []
        for index, route in enumerate(routes):
            planned = list(zip(route["path"], route["path"][1:]))
            executed = [
                (step["before"]["position"], step["after"]["position"])
                for step in route["replay"]
                if step["action"] == "move_forward"
                or math.dist(step["before"]["position"], step["after"]["position"])
                > 1e-6
            ]
            hits = []
            for kind, segments in (("planned", planned), ("executed", executed)):
                for segment, (start, end) in enumerate(segments):
                    for hit in self.sweep(start, end, config):
                        hits.append(
                            dict(hit, path=kind, segment=segment, start=start, end=end)
                        )
            results.append(
                {
                    "route": index,
                    "passed": bool(planned and executed and not hits),
                    "planned_segments_checked": len(planned),
                    "executed_segments_checked": len(executed),
                    "intersections": hits,
                }
            )
        return {
            "passed": bool(results) and all(result["passed"] for result in results),
            "body": {
                "radius_m": config["agent_radius_m"],
                "height_m": config["agent_height_m"],
                "sole_clearance_m": SOLE_CLEARANCE_M,
                "circumscribed_polygon_sides": CYLINDER_SIDES,
            },
            "routes": results,
        }


def swept_body(positions, config):
    """Convex hull of a circumscribed vertical cylinder over a segment or triangle.

    This is a conservative continuous translational sweep, not sampled poses.
    """
    angles = np.arange(CYLINDER_SIDES) * (2 * math.pi / CYLINDER_SIDES)
    radius = config["agent_radius_m"] / math.cos(math.pi / CYLINDER_SIDES)
    circle = np.column_stack(
        (np.cos(angles) * radius, np.zeros(CYLINDER_SIDES), np.sin(angles) * radius)
    )
    points = np.concatenate(
        [
            circle + np.asarray(point) + [0, height, 0]
            for point in positions
            for height in (SOLE_CLEARANCE_M, config["agent_height_m"])
        ]
    )
    hull = ConvexHull(points)
    # FCL expects outward-facing face winding and indices into the input array.
    faces = hull.simplices.copy()
    triangles = points[faces]
    normals = np.cross(
        triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    )
    reverse = np.einsum("ij,ij->i", normals, hull.equations[:, :3]) < 0
    faces[reverse] = faces[reverse][:, ::-1]
    # Remove duplicates and interior points from the convex geometry.
    indices = np.full(len(points), -1, dtype=np.int32)
    indices[hull.vertices] = np.arange(len(hull.vertices), dtype=np.int32)
    encoded = (
        np.column_stack((np.full(len(faces), 3), indices[faces]))
        .ravel()
        .astype(np.int32)
    )
    return points, fcl.CollisionObject(
        fcl.Convex(points[hull.vertices], len(faces), encoded)
    )
