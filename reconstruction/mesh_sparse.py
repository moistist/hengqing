#!/usr/bin/env python3
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

import numpy as np
import pycolmap
import trimesh
from scipy.spatial import cKDTree

from common import configure_threads, prepare_scene_for_glb, scene_metrics, sha256_file, write_json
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


def main() -> None:
    args = parse_args()
    if not 6 <= args.depth <= 13:
        raise ValueError("--depth must be between 6 and 13")
    if args.neighbors < 3:
        raise ValueError("--neighbors must be at least 3")
    configure_threads(args.threads)
    model_dir = args.model.resolve()
    reconstruction = pycolmap.Reconstruction(str(model_dir))
    points = np.asarray([point.xyz for point in reconstruction.points3D.values()], dtype=np.float32)
    colors = np.asarray([point.color for point in reconstruction.points3D.values()], dtype=np.uint8)
    if len(points) < 100:
        raise RuntimeError("Sparse model has too few points to mesh")

    center = np.median(points, axis=0)
    distances = np.linalg.norm(points - center, axis=1)
    threshold = float(np.percentile(distances, 99.5)) * 1.10
    keep = distances <= threshold
    removed_outliers = int((~keep).sum())
    points = points[keep]
    colors = colors[keep]
    print(f"Sparse points: {len(points)}; removed outliers: {removed_outliers}", flush=True)
    normals = local_normals(points, args.neighbors, args.threads)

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
        options.trim = 0.0
        pycolmap.poisson_meshing(str(points_ply), str(mesh_ply), options)
        mesh = trimesh.load_mesh(mesh_ply, process=False)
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
            "normal_neighbors": args.neighbors,
            "outlier_distance_percentile": 99.5,
            "outlier_distance_multiplier": 1.10,
        },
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
