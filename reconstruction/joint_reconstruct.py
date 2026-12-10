#!/usr/bin/env python3
from __future__ import annotations

import argparse
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pycolmap

from common import configure_threads, read_json, sha256_file, write_json
from sparse_reconstruct import (
    choose_model,
    database_counts,
    model_is_usable,
    reconstruction_summary,
    run_mapping,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one joint COLMAP reconstruction over multiple videos.")
    parser.add_argument("--frames", type=Path, required=True, help="Joint frame directory or selection JSON")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--matching", choices=("exhaustive",), default="exhaustive")
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args()


def selection_location(path: Path) -> tuple[Path, Path]:
    path = path.resolve()
    if path.is_dir():
        return path, path / "selection.json"
    return path.parent, path


def image_source(name: str) -> str:
    return name.split("__", 1)[0]


def cross_source_statistics(
    database_path: Path,
    reconstruction: pycolmap.Reconstruction,
    expected_by_source: dict[str, int],
) -> dict[str, Any]:
    registered_by_source = Counter(image_source(image.name) for image in reconstruction.images.values() if image.has_pose)
    cross_tracks = 0
    for point in reconstruction.points3D.values():
        sources = {image_source(reconstruction.images[element.image_id].name) for element in point.track.elements}
        if len(sources) > 1:
            cross_tracks += 1

    database = pycolmap.Database.open(str(database_path))
    try:
        image_names = {image.image_id: image.name for image in database.read_all_images()}
        pairs, matches = database.read_all_matches()
        cross_pairs = 0
        cross_matches = 0
        for pair, pair_matches in zip(pairs, matches):
            first = image_names.get(int(pair[0]))
            second = image_names.get(int(pair[1]))
            if first is None or second is None:
                continue
            if image_source(first) != image_source(second) and len(pair_matches):
                cross_pairs += 1
                cross_matches += int(len(pair_matches))
    finally:
        database.close()

    return {
        "expected_frames_by_source": expected_by_source,
        "registered_frames_by_source": dict(sorted(registered_by_source.items())),
        "cross_source_verified_pairs": int(cross_pairs),
        "cross_source_matches": int(cross_matches),
        "cross_source_tracks": int(cross_tracks),
    }


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    frames_dir, selection_path = selection_location(args.frames)
    selection = read_json(selection_path)
    frames = selection.get("frames", [])
    if len(frames) < 4:
        raise ValueError("Joint reconstruction requires at least four selected frames")
    missing = [entry["image"] for entry in frames if not (frames_dir / entry["image"]).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing joint frames: {missing[:5]}")
    sources = sorted({entry.get("source", image_source(entry["image"])) for entry in frames})
    if len(sources) < 2:
        raise ValueError("Joint selection must contain at least two sources")
    expected_by_source = Counter(entry.get("source", image_source(entry["image"])) for entry in frames)

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "report.json"
    canonical = out / "sparse" / "0"
    manifest_path = frames_dir / "manifest.json"
    manifest_sha256 = sha256_file(manifest_path) if manifest_path.is_file() else None
    if args.resume and model_is_usable(canonical) and report_path.is_file():
        try:
            previous = read_json(report_path)
            if (
                previous.get("selection_sha256") == sha256_file(selection_path)
                and previous.get("manifest_sha256") == manifest_sha256
                and previous.get("status") == "success"
            ):
                print(f"Resuming valid joint sparse model: {canonical}")
                return
        except Exception:
            pass

    database_path = out / "database.db"
    attempt_root = out / "attempts"
    if attempt_root.exists():
        shutil.rmtree(attempt_root)
    attempt_root.mkdir(parents=True, exist_ok=True)

    database_ready = False
    if args.resume and database_path.is_file():
        try:
            counts = database_counts(database_path)
            database_ready = counts["images"] == len(frames) and counts["keypoints"] > 0
        except Exception:
            database_ready = False
    if not database_ready:
        if database_path.exists():
            database_path.unlink()
        extraction = pycolmap.FeatureExtractionOptions()
        extraction.num_threads = args.threads
        extraction.use_gpu = False
        extraction.max_image_size = int(selection.get("sampling", {}).get("max_dimension", 1920))
        extraction.sift.max_num_features = 4000
        pycolmap.extract_features(
            str(database_path),
            str(frames_dir),
            image_names=[entry["image"] for entry in frames],
            extraction_options=extraction,
        )

    matching = pycolmap.FeatureMatchingOptions()
    matching.num_threads = 1
    matching.use_gpu = False
    matching.guided_matching = True
    matching.sift.max_ratio = 0.8
    matching.sift.max_distance = 0.7
    matching.sift.cross_check = True
    geometry = pycolmap.TwoViewGeometryOptions()
    geometry.min_num_inliers = 15
    geometry.ransac.max_error = 4.0
    geometry.ransac.confidence = 0.999
    geometry.ransac.num_threads = 1
    pairing = pycolmap.ExhaustivePairingOptions()
    pairing.block_size = 50
    pycolmap.match_exhaustive(
        str(database_path),
        matching_options=matching,
        pairing_options=pairing,
        verification_options=geometry,
    )

    attempts: list[dict[str, Any]] = []
    best: tuple[int, pycolmap.Reconstruction] | None = None
    best_path: Path | None = None
    best_attempt_name: str | None = None
    for name, relaxed in (("initial", False), ("relaxed", True)):
        mapping_path = attempt_root / name / "sparse"
        mapping_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            models, summaries = run_mapping(
                database_path,
                frames_dir,
                mapping_path,
                args.threads,
                relaxed,
                multiple_models=False,
            )
            attempts.append({"stage": name, "status": "ok", "relaxed_mapping": relaxed, "models": summaries})
            candidate = choose_model(models)
            if candidate is not None:
                model_id, reconstruction = candidate
                score = (reconstruction.num_reg_images(), reconstruction.num_points3D())
                if best is None or score > (best[1].num_reg_images(), best[1].num_points3D()):
                    best = candidate
                    best_path = mapping_path / str(model_id)
                    best_attempt_name = name
        except Exception as exc:
            attempts.append({"stage": name, "status": "error", "relaxed_mapping": relaxed, "error": str(exc)})
        if best is not None and best[1].num_reg_images() >= max(2, int(len(frames) * 0.7)):
            break

    if best is None or best_path is None:
        report = {
            "schema_version": 2,
            "status": "failed",
            "frames_dir": frames_dir,
            "selection_json": selection_path,
            "selection_sha256": sha256_file(selection_path),
            "manifest_sha256": manifest_sha256,
            "attempts": attempts,
            "database": database_counts(database_path),
        }
        write_json(report_path, report)
        raise RuntimeError(f"Joint sparse mapping failed; see {report_path}")

    reconstruction = best[1]
    statistics = cross_source_statistics(database_path, reconstruction, dict(expected_by_source))
    coverage_ok = all(
        statistics["registered_frames_by_source"].get(source, 0) >= max(2, int(count * 0.7))
        for source, count in expected_by_source.items()
    )
    if not coverage_ok or statistics["cross_source_verified_pairs"] < 10 or statistics["cross_source_tracks"] < 50:
        report = {
            "schema_version": 2,
            "status": "failed",
            "reason": "Joint model does not connect both sources with sufficient cross-source evidence",
            "frames_dir": frames_dir,
            "selection_json": selection_path,
            "selection_sha256": sha256_file(selection_path),
            "manifest_sha256": manifest_sha256,
            "attempts": attempts,
            "database": database_counts(database_path),
            "joint_statistics": statistics,
            "metrics": reconstruction_summary(reconstruction),
        }
        write_json(report_path, report)
        raise RuntimeError(f"Joint model failed cross-source gates; see {report_path}")

    if canonical.parent.exists():
        shutil.rmtree(canonical.parent)
    canonical.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(best_path, canonical)
    local_selection = out / "selection.json"
    if selection_path.resolve() != local_selection.resolve():
        shutil.copy2(selection_path, local_selection)
    if manifest_path.is_file():
        shutil.copy2(manifest_path, out / "manifest.json")

    report = {
        "schema_version": 2,
        "status": "success",
        "source": "joint",
        "frames_dir": frames_dir,
        "selection_json": local_selection,
        "selection_sha256": sha256_file(selection_path),
        "manifest_sha256": manifest_sha256,
        "model": canonical,
        "model_sha256": {
            name: sha256_file(canonical / name)
            for name in ("cameras.bin", "images.bin", "points3D.bin")
            if (canonical / name).is_file()
        },
        "database": database_counts(database_path),
        "requested_matching": args.matching,
        "selected_attempt": best_attempt_name,
        "attempts": attempts,
        "joint_statistics": statistics,
        "metrics": reconstruction_summary(reconstruction),
        "api": {
            "pycolmap_version": pycolmap.__version__,
            "functions": ["extract_features", "match_exhaustive", "incremental_mapping"],
        },
    }
    write_json(report_path, report)
    print(f"Joint sparse model: {canonical}")
    print(f"Registered frames: {statistics['registered_frames_by_source']}")
    print(f"Cross-source pairs/tracks: {statistics['cross_source_verified_pairs']}/{statistics['cross_source_tracks']}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
