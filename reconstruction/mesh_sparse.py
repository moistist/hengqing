#!/usr/bin/env python3
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

import numpy as np
import pycolmap
import trimesh
from scipy.spatial import cKDTree

from common import (
    COLMAP_TO_GLTF_ROTATION,
    configure_threads,
    prepare_scene_for_glb,
    scene_metrics,
    sha256_file,
    transform_points_and_normals,
    write_json,
)
from run_dense import write_ply


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a colored Poisson mesh directly from a COLMAP sparse model.")
    parser.add_argument("--model", type=Path, required=True, help="COLMAP sparse model directory")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--source", default="sparse")
    parser.add_argument("--depth", type=int, default=10)
    parser.add_argument("--neighbors", type=int, default=20)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--trim", type=float, default=0.0)
    return parser.parse_args()


def local_normals(points: np.ndarray, neighbors: int, threads: int, batch_size: int = 4000) -> np.ndarray:
    count = len(points)
    k = min(neighbors, count)
    if k < 3:
        return np.tile(np.asarray([0.0, 1.0, 0.0], dtype=np.float32), (count, 1))
    tree = cKDTree(points)
    normals = np.empty((count, 3), dtype=np.float32)
    for start in range(0, count, batch_size):
        stop = min(count, start + batch_size)
        _, indices = tree.query(points[start:stop], k=k, workers=threads)
        local = points[indices]
        local = local - local.mean(axis=1, keepdims=True)
        covariance = np.einsum("nki,nkj->nij", local, local) / max(1, k - 1)
        _, vectors = np.linalg.eigh(covariance)
        batch_normals = vectors[:, :, 0]
        lengths = np.linalg.norm(batch_normals, axis=1, keepdims=True)
        normals[start:stop] = batch_normals / np.maximum(lengths, 1e-8)
    return normals


def orient_normals_to_cameras(
    reconstruction: pycolmap.Reconstruction,
    point_ids: list[int],
    points: np.ndarray,
    normals: np.ndarray,
) -> np.ndarray:
    camera_centers = {
        image_id: np.asarray(image.projection_center(), dtype=np.float32) @ COLMAP_TO_GLTF_ROTATION.T
        for image_id, image in reconstruction.images.items()
        if image.has_pose
    }
    oriented = normals.copy()
    for index, point_id in enumerate(point_ids):
        point = reconstruction.point3D(point_id)
        directions = [
            camera_centers[element.image_id] - points[index]
            for element in point.track.elements
            if element.image_id in camera_centers
        ]
        if not directions:
            continue
        view_direction = np.mean(directions, axis=0)
        if float(np.dot(oriented[index], view_direction)) < 0:
            oriented[index] *= -1.0
    return oriented


def keep_significant_components(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, dict[str, object]]:
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    components = mesh.split(only_watertight=False)
    if len(components) <= 1:
        return mesh, {"components_before": len(components), "components_kept": len(components), "faces_removed": 0}
    sizes = sorted((len(component.faces) for component in components), reverse=True)
    largest = sizes[0]
    threshold = max(250, int(largest * 0.01))
    kept = [component for component in components if len(component.faces) >= threshold]
    removed = int(sum(len(component.faces) for component in components) - sum(len(component.faces) for component in kept))
    if not kept:
        raise RuntimeError("All Poisson components were removed")
    combined = trimesh.util.concatenate(kept) if len(kept) > 1 else kept[0]
    return combined, {
        "components_before": len(components),
        "components_kept": len(kept),
        "largest_component_faces": int(largest),
        "minimum_component_faces": int(threshold),
        "faces_removed": removed,
    }


def main() -> None:
    args = parse_args()
    if not 6 <= args.depth <= 13:
        raise ValueError("--depth must be between 6 and 13")
    if args.neighbors < 3:
        raise ValueError("--neighbors must be at least 3")
    configure_threads(args.threads)
    model_dir = args.model.resolve()
    reconstruction = pycolmap.Reconstruction(str(model_dir))
    point_ids = list(reconstruction.points3D.keys())
    points = np.asarray([reconstruction.point3D(point_id).xyz for point_id in point_ids], dtype=np.float32)
    colors = np.asarray([reconstruction.point3D(point_id).color for point_id in point_ids], dtype=np.uint8)
    if len(points) < 100:
        raise RuntimeError("Sparse model has too few points to mesh")

    center = np.median(points, axis=0)
    distances = np.linalg.norm(points - center, axis=1)
    threshold = float(np.percentile(distances, 99.5)) * 1.10
    keep = distances <= threshold
    removed_outliers = int((~keep).sum())
    points = points[keep]
    colors = colors[keep]
    point_ids = [point_id for point_id, retained in zip(point_ids, keep) if retained]
    points, _ = transform_points_and_normals(points)
    print(f"Sparse points: {len(points)}; removed outliers: {removed_outliers}", flush=True)
    normals = local_normals(points, args.neighbors, args.threads)
    normals = orient_normals_to_cameras(reconstruction, point_ids, points, normals)

    output_path = args.out.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="campus_sparse_mesh_") as temporary:
        points_ply = Path(temporary) / "points.ply"
        mesh_ply = Path(temporary) / "mesh.ply"
        write_ply(points_ply, points, colors, normals)
        options = pycolmap.PoissonMeshingOptions()
        options.depth = args.depth
        options.num_threads = args.threads
        options.color = True
        options.point_weight = 1.0
        options.trim = args.trim
        pycolmap.poisson_meshing(str(points_ply), str(mesh_ply), options)
        mesh = trimesh.load_mesh(mesh_ply, process=False)
        if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
            raise RuntimeError("Poisson output contains no faces")
        mesh, component_report = keep_significant_components(mesh)
        scene = trimesh.Scene()
        scene.add_geometry(mesh, geom_name="sparse_mesh", node_name="sparse_mesh")
        prepare_scene_for_glb(scene)
        scene.export(output_path, file_type="glb")

    metrics = scene_metrics(scene)
    report = {
        "schema_version": 1,
        "status": "success",
        "source": args.source,
        "model": model_dir,
        "model_sha256": {
            name: sha256_file(model_dir / name)
            for name in ("cameras.bin", "images.bin", "points3D.bin")
            if (model_dir / name).is_file()
        },
        "output": output_path,
        "output_sha256": sha256_file(output_path),
        "size_bytes": output_path.stat().st_size,
        "settings": {
            "poisson_depth": args.depth,
            "poisson_trim": args.trim,
            "normal_neighbors": args.neighbors,
            "outlier_distance_percentile": 99.5,
            "outlier_distance_multiplier": 1.10,
            "coordinate_convention": "COLMAP X-right/Y-down/Z-forward converted to glTF Y-up with diag(1,-1,-1)",
            "normal_orientation": "local PCA normals flipped toward observed camera centers",
        },
        "component_filter": component_report,
        "input_points": int(len(points) + removed_outliers),
        "removed_outliers": removed_outliers,
        "mesh_points": int(len(points)),
        "metrics": metrics,
    }
    report_path = args.report.resolve() if args.report else output_path.with_name(output_path.stem + "_report.json")
    write_json(report_path, report)
    print(f"Sparse mesh GLB: {output_path}")
    print(f"Vertices: {metrics['vertex_count']}; faces: {metrics['face_count']}")
    print(f"SHA256: {report['output_sha256']}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
