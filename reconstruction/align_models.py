#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import trimesh

from common import (
    bounds_record,
    configure_threads,
    load_glb_scene,
    prepare_scene_for_glb,
    scene_metrics,
    scene_world_vertices,
    sha256_file,
    write_json,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ground a reconstructed GLB and align its base footprint to a reference with one similarity transform.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=Path("/workspace/campus_v150.glb"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", required=True, help="Source label or source video path")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


def normalized(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    if length < 1e-12:
        raise ValueError("Cannot normalize a zero vector")
    return vector / length


def rotation_between_vectors(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    first = normalized(np.asarray(first, dtype=np.float64))
    second = normalized(np.asarray(second, dtype=np.float64))
    cross = np.cross(first, second)
    dot = float(np.dot(first, second))
    if dot < -0.999999:
        axis = normalized(np.cross(first, np.asarray([1.0, 0.0, 0.0])))
        if np.linalg.norm(axis) < 1e-8:
            axis = normalized(np.cross(first, np.asarray([0.0, 0.0, 1.0])))
        return trimesh.transformations.rotation_matrix(np.pi, axis)[:3, :3]
    skew = np.asarray(
        [
            [0.0, -cross[2], cross[1]],
            [cross[2], 0.0, -cross[0]],
            [-cross[1], cross[0], 0.0],
        ],
        dtype=np.float64,
    )
    return np.eye(3) + skew + skew @ skew * ((1.0 - dot) / max(float(np.dot(cross, cross)), 1e-12))


def estimate_ground_plane(vertices: np.ndarray, rng: np.random.Generator) -> dict[str, object]:
    if len(vertices) > 25000:
        sample_indices = rng.choice(len(vertices), 25000, replace=False)
        sample = vertices[sample_indices]
    else:
        sample = vertices
    low, high = np.percentile(sample, [0.1, 99.9], axis=0)
    diagonal = float(np.linalg.norm(high - low))
    threshold = max(diagonal * 0.01, 1e-6)
    best_count = -1
    best_normal = None
    best_point = None
    for _ in range(1200):
        indices = rng.choice(len(sample), 3, replace=False)
        triangle = sample[indices]
        normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
        if float(np.linalg.norm(normal)) < diagonal * 1e-5:
            continue
        normal = normalized(normal)
        distances = np.abs((sample - triangle[0]) @ normal)
        count = int((distances <= threshold).sum())
        if count > best_count:
            best_count = count
            best_normal = normal
            best_point = triangle[0]
    if best_normal is None or best_point is None or best_count < max(30, int(len(sample) * 0.03)):
        raise RuntimeError("Cannot estimate a reliable ground plane")

    distances = np.abs((sample - best_point) @ best_normal)
    inliers = sample[distances <= threshold]
    centered = inliers - inliers.mean(axis=0)
    _, _, vectors = np.linalg.svd(centered, full_matrices=False)
    normal = normalized(vectors[-1])
    signed = (sample - inliers.mean(axis=0)) @ normal
    negative_extent, positive_extent = np.quantile(signed, [0.01, 0.99])
    if float(positive_extent) < -float(negative_extent):
        normal *= -1.0
    all_distances = (vertices - inliers.mean(axis=0)) @ normal
    inlier_mask = np.abs(all_distances) <= threshold * 1.5
    return {
        "normal": normal,
        "point": inliers.mean(axis=0),
        "threshold": threshold,
        "inlier_ratio": float(inlier_mask.mean()),
        "inlier_mask": inlier_mask,
        "sample_inliers": int(best_count),
        "sample_size": int(len(sample)),
    }


def minimum_rectangle(points: np.ndarray) -> dict[str, object]:
    if len(points) < 20:
        raise RuntimeError("Too few footprint points for a minimum-area rectangle")
    if len(points) > 12000:
        points = points[np.linspace(0, len(points) - 1, 12000, dtype=np.int64)]
    rectangle = cv2.minAreaRect(np.asarray(points, dtype=np.float32))
    (center_x, center_z), (width, height), angle = rectangle
    box = cv2.boxPoints(rectangle).astype(np.float64)
    edge_first = box[1] - box[0]
    edge_second = box[2] - box[1]
    length_first = float(np.linalg.norm(edge_first))
    length_second = float(np.linalg.norm(edge_second))
    angle_first = float(np.arctan2(edge_first[1], edge_first[0]))
    angle_second = float(np.arctan2(edge_second[1], edge_second[0]))
    return {
        "center": np.asarray([center_x, center_z], dtype=np.float64),
        "size": np.asarray([width, height], dtype=np.float64),
        "angle": float(angle),
        "angles": [angle_first, angle_second],
        "lengths": [length_first, length_second],
        "points": int(len(points)),
    }


def footprint_candidates(recon: dict[str, object], reference: dict[str, object]) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    for swap in (False, True):
        recon_lengths = list(recon["lengths"])
        reference_lengths = list(reference["lengths"])
        if swap:
            recon_lengths.reverse()
        ratios = [
            reference_lengths[index] / max(recon_lengths[index], 1e-9)
            for index in range(2)
        ]
        scale = float(np.mean(ratios))
        spread = float(abs(ratios[0] - ratios[1]) / max(scale, 1e-9))
        recon_angle = float(recon["angles"][1 if swap else 0])
        reference_angle = float(reference["angles"][0])
        yaw = recon_angle - reference_angle
        candidates.append(
            {
                "swap": swap,
                "scale": scale,
                "scale_spread": spread,
                "yaw": yaw,
                "ratios": ratios,
            }
        )
    return candidates


def yaw_matrix(yaw: float) -> np.ndarray:
    cosine = float(np.cos(yaw))
    sine = float(np.sin(yaw))
    return np.asarray(
        [
            [cosine, 0.0, sine],
            [0.0, 1.0, 0.0],
            [-sine, 0.0, cosine],
        ],
        dtype=np.float64,
    )


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    input_path = args.input.resolve()
    reference_path = args.reference.resolve()
    output_path = args.out.resolve()
    if not reference_path.is_file():
        raise FileNotFoundError(reference_path)
    scene = load_glb_scene(input_path)
    reference = load_glb_scene(reference_path)
    vertices = scene_world_vertices(scene)
    reference_vertices = scene_world_vertices(reference)
    if len(vertices) < 100 or len(reference_vertices) < 100:
        raise RuntimeError("Input and reference need at least 100 vertices")

    rng = np.random.default_rng(0)
    ground = estimate_ground_plane(vertices, rng)
    ground_normal = np.asarray(ground["normal"], dtype=np.float64)
    ground_angle = float(np.arccos(np.clip(abs(float(np.dot(ground_normal, np.asarray([0.0, 1.0, 0.0])))), 0.0, 1.0)))
    apply_ground_rotation = ground_angle <= np.deg2rad(25.0)
    ground_rotation = (
        rotation_between_vectors(ground_normal, np.asarray([0.0, 1.0, 0.0]))
        if apply_ground_rotation
        else np.eye(3)
    )
    ground_transform = np.eye(4)
    ground_transform[:3, :3] = ground_rotation
    rotated_vertices = vertices @ ground_rotation.T
    bottom_y = float(np.min(rotated_vertices[:, 1]))
    ground_transform[1, 3] = -bottom_y
    scene.apply_transform(ground_transform)
    grounded_vertices = scene_world_vertices(scene)
    if apply_ground_rotation:
        footprint_points = grounded_vertices[np.asarray(ground["inlier_mask"])][:, [0, 2]]
    else:
        grounded_height = float(np.max(grounded_vertices[:, 1]) - np.min(grounded_vertices[:, 1]))
        footprint_mask = grounded_vertices[:, 1] <= np.min(grounded_vertices[:, 1]) + max(grounded_height * 0.05, 1e-6)
        footprint_points = grounded_vertices[footprint_mask][:, [0, 2]]

    reference_low, reference_high = np.percentile(reference_vertices, [0.1, 99.9], axis=0)
    reference_height = float(reference_high[1] - reference_low[1])
    reference_mask = reference_vertices[:, 1] <= reference_low[1] + max(reference_height * 0.01, 1e-6)
    if int(reference_mask.sum()) < 100:
        reference_mask = reference_vertices[:, 1] <= np.percentile(reference_vertices[:, 1], 5)
    reference_footprint = reference_vertices[reference_mask][:, [0, 2]]
    recon_rectangle = minimum_rectangle(footprint_points)
    reference_rectangle = minimum_rectangle(reference_footprint)
    candidates = footprint_candidates(recon_rectangle, reference_rectangle)
    candidate = min(candidates, key=lambda item: (item["scale_spread"], abs(np.log(max(item["scale"], 1e-9)))))
    if float(ground["inlier_ratio"]) < 0.03:
        raise RuntimeError(f"Ground plane has too few inliers: {float(ground['inlier_ratio']):.3f}")

    recon_height = float(np.max(grounded_vertices[:, 1]) - np.min(grounded_vertices[:, 1]))
    reference_model_height = float(np.max(reference_vertices[:, 1]) - np.min(reference_vertices[:, 1]))
    if recon_height <= 0 or reference_model_height <= 0:
        raise RuntimeError("Cannot compute a positive model height ratio")
    scale = reference_model_height / recon_height
    yaw = float(candidate["yaw"])
    rotation = yaw_matrix(yaw)
    recon_center = np.asarray(recon_rectangle["center"], dtype=np.float64)
    reference_center = np.asarray(reference_rectangle["center"], dtype=np.float64)
    rotated_center = rotation[:2, :2] @ recon_center
    translation_xz = reference_center - scale * rotated_center
    alignment = np.eye(4)
    alignment[:3, :3] = rotation * scale
    alignment[0, 3] = translation_xz[0]
    alignment[2, 3] = translation_xz[1]
    scene.apply_transform(alignment)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prepare_scene_for_glb(scene)
    scene.export(output_path, file_type="glb")
    output_metrics = scene_metrics(scene)
    reference_metrics = scene_metrics(reference)
    source_path = Path(args.source)
    source_record: dict[str, str] = {"label": args.source}
    if source_path.is_file():
        source_record["path"] = str(source_path.resolve())
        source_record["sha256"] = sha256_file(source_path)
    report = {
        "schema_version": 2,
        "status": "success",
        "source": source_record,
        "input": input_path,
        "input_sha256": sha256_file(input_path),
        "reference": reference_path,
        "reference_sha256": sha256_file(reference_path),
        "output": output_path,
        "output_sha256": sha256_file(output_path),
        "method": {
            "ground_plane": "RANSAC plane refined by SVD; rotation applied only when normal is within 25 degrees of Y",
            "ground_rotation_applied": apply_ground_rotation,
            "ground_normal_angle_degrees": float(np.rad2deg(ground_angle)),
            "ground_rotation": ground_rotation,
            "base_y": bottom_y,
            "footprint": "minimum-area rectangle of ground-plane inliers",
            "scale_basis": "robust full-model height ratio; reference footprint includes surrounding context",
            "alignment": "one uniform-scale yaw rotation and translation; no per-axis scaling or reflection",
            "yaw": yaw,
            "scale": scale,
            "translation_xz": translation_xz,
            "scale_spread": candidate["scale_spread"],
            "footprint_swap": candidate["swap"],
        },
        "ground": {
            "normal": ground["normal"],
            "point": ground["point"],
            "threshold": ground["threshold"],
            "inlier_ratio": ground["inlier_ratio"],
            "sample_inliers": ground["sample_inliers"],
            "sample_size": ground["sample_size"],
        },
        "recon_footprint": recon_rectangle,
        "reference_footprint": reference_rectangle,
        "input_metrics": scene_metrics(load_glb_scene(input_path)),
        "reference_metrics": reference_metrics,
        "output_metrics": output_metrics,
        "output_bounds": bounds_record(np.vstack((output_metrics["bounds_min"], output_metrics["bounds_max"]))),
    }
    report_path = args.report.resolve() if args.report else output_path.with_name(output_path.stem + "_alignment.json")
    write_json(report_path, report)
    print(f"Grounded and aligned GLB: {output_path}")
    print(f"Scale: {scale:.8f}; yaw: {yaw:.8f}; ground inliers: {float(ground['inlier_ratio']):.3f}")
    print(f"Bounds: {output_metrics['bounds_min']} .. {output_metrics['bounds_max']}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
