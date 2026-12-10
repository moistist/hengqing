#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import numpy as np
import trimesh

from common import bounds_record, configure_threads, load_glb_scene, prepare_scene_for_glb, read_json, scene_metrics, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Merge aligned reconstruction GLBs and write a comprehensive report.")
    parser.add_argument("--inputs", type=Path, nargs="+", required=True)
    parser.add_argument("--sources", nargs="+", default=None, help="Optional source labels matching --inputs")
    parser.add_argument("--reference", type=Path, default=Path("/workspace/campus_v150.glb"))
    parser.add_argument("--out", type=Path, default=Path("/workspace/campus_reconstructed.glb"))
    parser.add_argument("--report", type=Path, default=Path("/workspace/reconstruction_report.json"))
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


def alignment_report_for(path: Path) -> Path | None:
    candidates = [
        path.with_name(path.stem + "_alignment.json"),
        path.with_name("alignment.json"),
        path.parent / "report.json",
    ]
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    if args.sources is not None and len(args.sources) != len(args.inputs):
        raise ValueError("--sources must have the same length as --inputs")
    reference_path = args.reference.resolve()
    reference = load_glb_scene(reference_path)
    combined = trimesh.Scene()
    model_reports: list[dict] = []

    for index, input_value in enumerate(args.inputs):
        input_path = input_value.resolve()
        label = args.sources[index] if args.sources else f"model_{index + 1}"
        scene = load_glb_scene(input_path)
        alignment_path = alignment_report_for(input_path)
        alignment = read_json(alignment_path) if alignment_path else {}
        if not args.sources:
            source = alignment.get("source", {})
            label = source.get("label", label) if isinstance(source, dict) else label
        for node in scene.graph.nodes_geometry:
            transform, geometry_name = scene.graph[node]
            combined.add_geometry(
                scene.geometry[geometry_name],
                geom_name=f"{label}_{geometry_name}",
                node_name=f"{label}_{node}",
                transform=transform,
            )
        metrics = scene_metrics(scene)
        model_reports.append(
            {
                "source": label,
                "input": input_path,
                "input_sha256": sha256_file(input_path),
                "alignment_report": alignment_path,
                "alignment": alignment,
                "metrics": metrics,
                "bounds": bounds_record(np.vstack((metrics["bounds_min"], metrics["bounds_max"]))),
            }
        )

    if not combined.geometry:
        raise RuntimeError("No geometry to combine")
    output_path = args.out.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prepare_scene_for_glb(combined)
    combined.export(output_path, file_type="glb")
    final_metrics = scene_metrics(combined)
    final_bounds = np.vstack((final_metrics["bounds_min"], final_metrics["bounds_max"]))
    reference_metrics = scene_metrics(reference)
    packages = {}
    for package in ("numpy", "opencv-python-headless", "onnxruntime", "Pillow", "scipy", "pycolmap", "trimesh"):
        try:
            packages[package] = version(package)
        except Exception:
            packages[package] = None
    report = {
        "schema_version": 1,
        "status": "success",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "output": output_path,
        "sha256": sha256_file(output_path),
        "size_bytes": output_path.stat().st_size,
        "source_count": len(model_reports),
        "models": model_reports,
        "reference": {
            "path": reference_path,
            "sha256": sha256_file(reference_path),
            "metrics": reference_metrics,
            "bounds": bounds_record(np.vstack((reference_metrics["bounds_min"], reference_metrics["bounds_max"]))),
        },
        "combined": {
            "metrics": final_metrics,
            "bounds": bounds_record(final_bounds),
            "alignment": "Each input was independently aligned to reference full bounds; meshes were merged without another transform.",
        },
        "environment": {
            "python_packages": packages,
            "threads": args.threads,
        },
    }
    report_path = args.report.resolve()
    write_json(report_path, report)
    print(f"Combined GLB: {output_path}")
    print(f"Vertices: {final_metrics['vertex_count']}; faces: {final_metrics['face_count']}")
    print(f"SHA256: {report['sha256']}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
