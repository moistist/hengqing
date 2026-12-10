#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import trimesh

from common import bounds_record, configure_threads, load_glb_scene, prepare_scene_for_glb, scene_metrics, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Align a reconstructed GLB to reference bounds without rotation.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--reference", type=Path, default=Path("/workspace/campus_v150.glb"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", required=True, help="Source label or source video path")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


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
    input_metrics = scene_metrics(scene)
    reference_metrics = scene_metrics(reference)
    input_bounds = np.asarray(scene.bounds, dtype=np.float64)
    reference_bounds = np.asarray(reference.bounds, dtype=np.float64)
    input_diagonal = float(np.linalg.norm(input_bounds[1] - input_bounds[0]))
    reference_diagonal = float(np.linalg.norm(reference_bounds[1] - reference_bounds[0]))
    if input_diagonal <= 0 or reference_diagonal <= 0:
        raise ValueError("Cannot align models with zero bounds")
    scale = reference_diagonal / input_diagonal
    input_center = (input_bounds[0] + input_bounds[1]) * 0.5
    reference_center = (reference_bounds[0] + reference_bounds[1]) * 0.5
    translation = np.asarray(
        [
            reference_center[0] - scale * input_center[0],
            reference_bounds[0, 1] - scale * input_bounds[0, 1],
            reference_center[2] - scale * input_center[2],
        ],
        dtype=np.float64,
    )
    transform = np.eye(4)
    transform[:3, :3] *= scale
    transform[:3, 3] = translation
    scene.apply_transform(transform)

    corrected_bounds = np.asarray(scene.bounds, dtype=np.float64)
    correction = np.asarray(
        [
            reference_center[0] - (corrected_bounds[0, 0] + corrected_bounds[1, 0]) * 0.5,
            reference_bounds[0, 1] - corrected_bounds[0, 1],
            reference_center[2] - (corrected_bounds[0, 2] + corrected_bounds[1, 2]) * 0.5,
        ],
        dtype=np.float64,
    )
    residual_transform = np.eye(4)
    residual_transform[:3, 3] = correction
    scene.apply_transform(residual_transform)
    translation += correction
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prepare_scene_for_glb(scene)
    scene.export(output_path, file_type="glb")

    source_path = Path(args.source)
    source_record: dict[str, str] = {"label": args.source}
    if source_path.is_file():
        source_record["path"] = str(source_path.resolve())
        source_record["sha256"] = sha256_file(source_path)
    output_metrics = scene_metrics(scene)
    report = {
        "schema_version": 1,
        "status": "success",
        "source": source_record,
        "input": input_path,
        "input_sha256": sha256_file(input_path),
        "reference": reference_path,
        "reference_sha256": sha256_file(reference_path),
        "output": output_path,
        "output_sha256": sha256_file(output_path),
        "method": {
            "rotation": "identity",
            "scale_basis": "full bounding-box diagonal",
            "center_constraints": ["x", "z"],
            "ground_constraint": "minimum y equals reference minimum y",
        },
        "scale": float(scale),
        "translation": translation,
        "input_bounds": bounds_record(input_bounds),
        "reference_bounds": bounds_record(reference_bounds),
        "output_bounds": bounds_record(np.vstack((output_metrics["bounds_min"], output_metrics["bounds_max"]))),
        "input_metrics": input_metrics,
        "reference_metrics": reference_metrics,
        "output_metrics": output_metrics,
        "residual_correction": correction,
    }
    report_path = args.report.resolve() if args.report else output_path.with_name(output_path.stem + "_alignment.json")
    write_json(report_path, report)
    print(f"Aligned GLB: {output_path}")
    print(f"Scale: {scale:.8f}; bounds: {output_metrics['bounds_min']} .. {output_metrics['bounds_max']}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
