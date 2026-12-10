#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from common import configure_threads, load_glb_scene, scene_metrics, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate a binary glTF mesh without OpenGL or Blender.")
    parser.add_argument("glb", type=Path)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--reference", type=Path, default=None, help="Optional reference GLB for scale checks")
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


def inspect_glb_container(path: Path, errors: list[str]) -> dict:
    info: dict[str, Any] = {}
    with path.open("rb") as handle:
        header = handle.read(12)
        if len(header) != 12:
            errors.append("File is shorter than the 12-byte GLB header")
            return info
        magic, version, declared_length = struct.unpack("<4sII", header)
        info.update({"magic": magic.decode("ascii", errors="replace"), "version": version, "declared_length": declared_length})
        if magic != b"glTF":
            errors.append("Invalid GLB magic; expected b'glTF'")
        if version != 2:
            errors.append(f"Unsupported GLB version: {version}")
        actual_length = path.stat().st_size
        info["actual_length"] = actual_length
        if declared_length != actual_length:
            errors.append(f"GLB length mismatch: header={declared_length}, actual={actual_length}")
        offset = 12
        chunk_index = 0
        while offset < actual_length:
            if offset + 8 > actual_length:
                errors.append(f"Truncated chunk header at byte {offset}")
                break
            chunk_length, chunk_type = struct.unpack("<II", handle.read(8))
            offset += 8
            if offset + chunk_length > actual_length:
                errors.append(f"Chunk {chunk_index} extends beyond end of file")
                break
            payload = handle.read(chunk_length)
            offset += chunk_length
            if chunk_index == 0:
                info["json_chunk_type"] = chunk_type
                if chunk_type != 0x4E4F534A:
                    errors.append("First GLB chunk is not JSON")
                try:
                    document = json.loads(payload.decode("utf-8").rstrip(" \t\r\n\0"))
                    info["asset"] = document.get("asset", {})
                    info["mesh_count"] = len(document.get("meshes", []))
                    info["accessor_count"] = len(document.get("accessors", []))
                except Exception as exc:
                    errors.append(f"Invalid GLB JSON chunk: {exc}")
            elif chunk_index == 1:
                info["bin_chunk_type"] = chunk_type
                if chunk_type != 0x004E4942:
                    errors.append("Second GLB chunk is not BIN")
                info["bin_chunk_length"] = chunk_length
            chunk_index += 1
        info["chunk_count"] = chunk_index
        if chunk_index != 2:
            errors.append(f"Expected 2 GLB chunks, found {chunk_index}")
    return info


def component_statistics(scene: trimesh.Scene) -> dict[str, Any]:
    total_faces = 0
    largest_component = 0
    component_sizes: list[int] = []
    degenerate_faces = 0
    for geometry in scene.geometry.values():
        faces = np.asarray(geometry.faces)
        if len(faces) == 0:
            continue
        total_faces += len(faces)
        degenerate_faces += int((~geometry.nondegenerate_faces()).sum())
        components = trimesh.graph.connected_components(
            geometry.face_adjacency,
            nodes=np.arange(len(faces), dtype=np.int64),
            min_len=1,
        )
        sizes = sorted((len(component) for component in components), reverse=True)
        component_sizes.extend(sizes)
        if sizes:
            largest_component = max(largest_component, sizes[0])
    if total_faces == 0:
        return {
            "total_faces": 0,
            "largest_component_faces": 0,
            "main_component_ratio": 0.0,
            "component_count": 0,
            "small_component_count": 0,
            "small_component_faces": 0,
            "small_component_face_ratio": 1.0,
            "degenerate_faces": degenerate_faces,
            "degenerate_face_ratio": 1.0,
        }
    small_threshold = max(100, int(total_faces * 0.001))
    small_sizes = [size for size in component_sizes if size < small_threshold]
    small_faces = int(sum(small_sizes))
    return {
        "total_faces": int(total_faces),
        "largest_component_faces": int(largest_component),
        "main_component_ratio": float(largest_component / total_faces),
        "component_count": len(component_sizes),
        "small_component_threshold_faces": int(small_threshold),
        "small_component_count": len(small_sizes),
        "small_component_faces": small_faces,
        "small_component_face_ratio": float(small_faces / total_faces),
        "degenerate_faces": int(degenerate_faces),
        "degenerate_face_ratio": float(degenerate_faces / total_faces),
    }


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    path = args.glb.resolve()
    errors: list[str] = []
    report: dict[str, Any] = {"schema_version": 1, "file": path, "checks": {}}
    try:
        if not path.is_file():
            raise FileNotFoundError(path)
        report["size_bytes"] = path.stat().st_size
        report["sha256"] = sha256_file(path)
        report["container"] = inspect_glb_container(path, errors)
        scene = load_glb_scene(path)
        metrics = scene_metrics(scene)
        report["metrics"] = metrics
        if metrics["vertex_count"] <= 0:
            errors.append("Mesh has no vertices")
        if metrics["face_count"] <= 0:
            errors.append("Mesh has no faces")
        if not metrics["finite_vertices"]:
            errors.append("Mesh contains non-finite vertex coordinates")
        if not np.isfinite(metrics["bounds_extent"]).all() or np.any(metrics["bounds_extent"] <= 0):
            errors.append("Mesh bounds are non-finite or have zero extent")
        invalid_faces = 0
        for geometry in scene.geometry.values():
            faces = np.asarray(geometry.faces)
            if faces.size and (faces.min() < 0 or faces.max() >= len(geometry.vertices)):
                invalid_faces += 1
        if invalid_faces:
            errors.append(f"{invalid_faces} mesh(es) contain out-of-range face indices")

        components = component_statistics(scene)
        report["components"] = components
        if components["main_component_ratio"] < 0.95:
            errors.append(f"Main connected component is too small: {components['main_component_ratio']:.3f}")
        if components["small_component_face_ratio"] > 0.01 or components["small_component_count"] > 20:
            errors.append(
                f"Too much floating debris: {components['small_component_count']} small components, "
                f"{components['small_component_face_ratio']:.4f} of faces"
            )
        if components["degenerate_face_ratio"] > 0.001:
            errors.append(f"Too many degenerate faces: {components['degenerate_face_ratio']:.4f}")

        diagonal = float(np.linalg.norm(metrics["bounds_extent"]))
        ground_tolerance = max(diagonal * 0.002, 1e-4)
        grounded = abs(float(metrics["bounds_min"][1])) <= ground_tolerance
        report["grounding"] = {
            "minimum_y": float(metrics["bounds_min"][1]),
            "tolerance": ground_tolerance,
        }
        if not grounded:
            errors.append(f"Mesh is not grounded at y=0: min_y={metrics['bounds_min'][1]:.6f}")

        if args.reference is not None:
            reference = load_glb_scene(args.reference.resolve())
            reference_metrics = scene_metrics(reference)
            reference_extent = np.asarray(reference_metrics["bounds_extent"], dtype=np.float64)
            extent = np.asarray(metrics["bounds_extent"], dtype=np.float64)
            deviation = np.abs(extent / np.maximum(reference_extent, 1e-9) - 1.0)
            thresholds = np.asarray([0.70, 0.35, 0.70], dtype=np.float64)
            report["reference_scale"] = {
                "reference": args.reference.resolve(),
                "reference_extent": reference_extent,
                "extent": extent,
                "relative_deviation": deviation,
                "thresholds": thresholds,
            }
            if np.any(deviation > thresholds):
                errors.append(f"Model dimensions deviate too much from reference: {deviation.tolist()}")

        report["checks"].update(
            {
                "glb_header": not any("GLB" in error or "glTF" in error or "chunk" in error.lower() for error in errors),
                "mesh_counts": metrics["vertex_count"] > 0 and metrics["face_count"] > 0,
                "finite_vertices": metrics["finite_vertices"],
                "valid_bounds": bool(np.isfinite(metrics["bounds_extent"]).all() and np.all(metrics["bounds_extent"] > 0)),
                "face_indices": invalid_faces == 0,
                "sha256_computed": bool(report.get("sha256")),
                "main_component": components["main_component_ratio"] >= 0.95,
                "floating_debris": components["small_component_face_ratio"] <= 0.01 and components["small_component_count"] <= 20,
                "nondegenerate_faces": components["degenerate_face_ratio"] <= 0.001,
                "grounded": grounded,
            }
        )
    except Exception as exc:
        errors.append(str(exc))
        report["checks"]["load"] = False
    report["status"] = "success" if not errors else "failed"
    report["errors"] = errors
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, indent=2, default=lambda value: value.tolist() if isinstance(value, np.ndarray) else str(value)))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
