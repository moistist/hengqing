from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import trimesh


def configure_threads(threads: int) -> dict[str, str]:
    threads = max(1, int(threads))
    env = os.environ.copy()
    env.update(
        {
            "OMP_NUM_THREADS": str(threads),
            "OPENBLAS_NUM_THREADS": str(threads),
            "MKL_NUM_THREADS": str(threads),
            "NUMEXPR_NUM_THREADS": str(threads),
            "VECLIB_MAXIMUM_THREADS": str(threads),
        }
    )
    os.environ.update(env)
    try:
        import cv2

        cv2.setNumThreads(threads)
    except ImportError:
        pass
    return env


COLMAP_TO_GLTF_ROTATION = np.diag([1.0, -1.0, -1.0])


def colmap_to_gltf_transform() -> np.ndarray:
    transform = np.eye(4, dtype=np.float64)
    transform[:3, :3] = COLMAP_TO_GLTF_ROTATION
    return transform


def transform_points_and_normals(points: np.ndarray, normals: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray | None]:
    points = np.asarray(points, dtype=np.float32) @ COLMAP_TO_GLTF_ROTATION.T
    if normals is None:
        return points, None
    normals = np.asarray(normals, dtype=np.float32) @ COLMAP_TO_GLTF_ROTATION.T
    return points, normals


def scene_world_vertices(scene: trimesh.Scene) -> np.ndarray:
    blocks: list[np.ndarray] = []
    for node in scene.graph.nodes_geometry:
        transform, geometry_name = scene.graph[node]
        geometry = scene.geometry[geometry_name]
        vertices = np.asarray(geometry.vertices, dtype=np.float64)
        matrix = np.asarray(transform, dtype=np.float64)
        blocks.append(vertices @ matrix[:3, :3].T + matrix[:3, 3])
    if not blocks:
        return np.empty((0, 3), dtype=np.float64)
    return np.concatenate(blocks)


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value.resolve())
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, (set, tuple)):
        return list(value)
    raise TypeError(f"Cannot serialize {type(value)!r}")


def write_json(path: str | Path, data: Any) -> Path:
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False, default=_json_default)
        handle.write("\n")
    temporary.replace(path)
    return path


def read_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_glb_scene(path: str | Path) -> trimesh.Scene:
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    scene = trimesh.load(path, force="scene", process=False)
    if not isinstance(scene, trimesh.Scene) or not scene.geometry:
        raise ValueError(f"No mesh geometry found in {path}")
    return scene


def prepare_scene_for_glb(scene: trimesh.Scene) -> None:
    for geometry in scene.geometry.values():
        visual = geometry.visual
        attributes = getattr(visual, "vertex_attributes", None)
        if attributes is not None and "color" in attributes:
            colors = np.asarray(attributes["color"])
            if len(colors) != len(geometry.vertices):
                attributes.pop("color", None)
            elif colors.ndim == 2 and colors.shape[1] == 3:
                alpha = np.full((len(colors), 1), 255, dtype=colors.dtype)
                attributes["color"] = np.column_stack((colors, alpha))
        if getattr(visual, "kind", None) in ("vertex", "face"):
            colors = np.asarray(visual.vertex_colors)
            if len(colors) == len(geometry.vertices) and colors.ndim == 2 and colors.shape[1] == 3:
                alpha = np.full((len(colors), 1), 255, dtype=colors.dtype)
                geometry.visual = trimesh.visual.ColorVisuals(
                    geometry, vertex_colors=np.column_stack((colors, alpha))
                )


def scene_metrics(scene: trimesh.Scene) -> dict[str, Any]:
    vertices = 0
    faces = 0
    meshes = 0
    finite_vertices = True
    for geometry in scene.geometry.values():
        if not isinstance(geometry, trimesh.Trimesh):
            continue
        meshes += 1
        vertices += len(geometry.vertices)
        faces += len(geometry.faces)
        finite_vertices = finite_vertices and bool(np.isfinite(geometry.vertices).all())
    bounds = np.asarray(scene.bounds, dtype=np.float64)
    if bounds.shape != (2, 3) or not np.isfinite(bounds).all():
        raise ValueError("Scene has invalid bounds")
    return {
        "mesh_count": int(meshes),
        "vertex_count": int(vertices),
        "face_count": int(faces),
        "bounds_min": bounds[0],
        "bounds_max": bounds[1],
        "bounds_extent": bounds[1] - bounds[0],
        "finite_vertices": finite_vertices,
    }


def bounds_record(bounds: np.ndarray) -> dict[str, Any]:
    bounds = np.asarray(bounds, dtype=np.float64)
    return {
        "min": bounds[0],
        "max": bounds[1],
        "extent": bounds[1] - bounds[0],
        "center": (bounds[0] + bounds[1]) * 0.5,
        "diagonal": float(np.linalg.norm(bounds[1] - bounds[0])),
    }


def safe_stem(path: str | Path) -> str:
    return Path(path).stem
