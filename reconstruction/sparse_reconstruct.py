#!/usr/bin/env python3
from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pycolmap

from common import configure_threads, read_json, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sparse COLMAP reconstruction through pycolmap 4.1 APIs.")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--frames", type=Path, required=True, help="Frame directory or selection JSON")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", default="video")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--matching", choices=("auto", "exhaustive", "sequential"), default="auto")
    parser.add_argument("--resume", action="store_true", help="Reuse a valid model and database when present")
    return parser.parse_args()


def selection_location(path: Path) -> tuple[Path, Path]:
    if path.is_dir():
        return path.resolve(), path.resolve() / "selection.json"
    selection_path = path.resolve()
    return selection_path.parent, selection_path


def database_counts(path: Path) -> dict[str, int]:
    database = pycolmap.Database.open(str(path))
    try:
        return {
            "images": int(database.num_images()),
            "keypoints": int(database.num_keypoints()),
            "matches": int(database.num_matches()),
            "matched_image_pairs": int(database.num_matched_image_pairs()),
            "verified_image_pairs": int(database.num_verified_image_pairs()),
        }
    finally:
        database.close()


def reconstruction_summary(reconstruction: pycolmap.Reconstruction) -> dict[str, Any]:
    points = np.asarray([point.xyz for point in reconstruction.points3D.values()], dtype=np.float64)
    bounds = None
    if len(points):
        bounds = {"min": points.min(axis=0), "max": points.max(axis=0)}
    try:
        mean_reprojection_error = float(reconstruction.compute_mean_reprojection_error())
    except Exception:
        mean_reprojection_error = None
    try:
        mean_track_length = float(reconstruction.compute_mean_track_length())
    except Exception:
        mean_track_length = None
    return {
        "registered_images": int(reconstruction.num_reg_images()),
        "images": int(reconstruction.num_images()),
        "points3D": int(reconstruction.num_points3D()),
        "observations": int(reconstruction.compute_num_observations()),
        "mean_reprojection_error_px": mean_reprojection_error,
        "mean_track_length": mean_track_length,
        "bounds": bounds,
        "registered_image_names": sorted(image.name for image in reconstruction.images.values() if image.has_pose),
    }


def model_is_usable(path: Path, minimum_points: int = 20) -> bool:
    try:
        reconstruction = pycolmap.Reconstruction(str(path))
        return reconstruction.num_reg_images() >= 2 and reconstruction.num_points3D() >= minimum_points
    except Exception:
        return False


def configure_mapping(threads: int, relaxed: bool, multiple_models: bool = True) -> pycolmap.IncrementalPipelineOptions:
    options = pycolmap.IncrementalPipelineOptions()
    options.num_threads = threads
    options.min_num_matches = 15
    options.multiple_models = multiple_models
    options.max_num_models = 3 if multiple_models else 1
    options.min_model_size = 3
    options.random_seed = 0
    options.extract_colors = True
    options.image_path = Path(".")
    options.mapper.num_threads = threads
    options.mapper.random_seed = 0
    options.mapper.init_min_num_inliers = 30
    options.mapper.abs_pose_min_num_inliers = 20
    options.mapper.max_reg_trials = 3
    if relaxed:
        options.mapper.init_min_num_inliers = 15
        options.mapper.abs_pose_min_num_inliers = 15
        options.mapper.abs_pose_min_inlier_ratio = 0.15
        options.mapper.max_reg_trials = 8
        options.min_model_size = 2
    return options


def run_mapping(
    database_path: Path,
    frames_dir: Path,
    output_path: Path,
    threads: int,
    relaxed: bool,
    multiple_models: bool = True,
    initial_pair: tuple[int, int] | None = None,
) -> tuple[dict[int, pycolmap.Reconstruction], dict[str, Any]]:
    options = configure_mapping(threads, relaxed, multiple_models=multiple_models)
    if initial_pair is not None:
        options.init_image_id1 = int(initial_pair[0])
        options.init_image_id2 = int(initial_pair[1])
        options.init_num_trials = 1
    options.image_path = frames_dir
    models = pycolmap.incremental_mapping(str(database_path), str(frames_dir), str(output_path), options)
    summaries = {int(model_id): reconstruction_summary(model) for model_id, model in models.items()}
    return models, summaries


def choose_model(models: dict[int, pycolmap.Reconstruction]) -> tuple[int, pycolmap.Reconstruction] | None:
    if not models:
        return None
    return max(models.items(), key=lambda item: (item[1].num_reg_images(), item[1].num_points3D()))


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    video = args.video.resolve()
    if not video.is_file():
        raise FileNotFoundError(video)
    frames_dir, selection_path = selection_location(args.frames)
    selection = read_json(selection_path)
    frames = selection.get("frames", [])
    if len(frames) < 2:
        raise ValueError("At least two selected frames are required")
    missing_images = [entry["image"] for entry in frames if not (frames_dir / entry["image"]).is_file()]
    if missing_images:
        raise FileNotFoundError(f"Missing selected images: {missing_images[:5]}")

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "report.json"
    canonical = out / "sparse" / "0"
    if args.resume and model_is_usable(canonical) and report_path.is_file():
        try:
            previous = read_json(report_path)
            if previous.get("selection_sha256") == sha256_file(selection_path):
                print(f"Resuming valid sparse model: {canonical}")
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

    attempts: list[dict[str, Any]] = []
    best: tuple[int, pycolmap.Reconstruction] | None = None
    best_path: Path | None = None
    best_attempt_name: str | None = None

    initial_mode = (
        "exhaustive"
        if args.matching == "exhaustive" or (args.matching == "auto" and len(frames) <= 12)
        else "sequential"
    )
    if not (args.resume and database_counts(database_path)["matched_image_pairs"] > 0):
        try:
            if initial_mode == "sequential":
                pairing = pycolmap.SequentialPairingOptions()
                pairing.overlap = min(10, max(1, len(frames) // 3))
                pairing.quadratic_overlap = True
                pairing.loop_detection = False
                pairing.num_threads = args.threads
                pycolmap.match_sequential(
                    str(database_path),
                    matching_options=matching,
                    pairing_options=pairing,
                    verification_options=geometry,
                )
            else:
                pairing = pycolmap.ExhaustivePairingOptions()
                pairing.block_size = 50
                pycolmap.match_exhaustive(
                    str(database_path),
                    matching_options=matching,
                    pairing_options=pairing,
                    verification_options=geometry,
                )
        except Exception as exc:
            attempts.append({"stage": initial_mode, "status": "error", "error": str(exc)})
            if initial_mode != "sequential":
                try:
                    pairing = pycolmap.SequentialPairingOptions()
                    pairing.overlap = min(10, max(1, len(frames) // 3))
                    pairing.quadratic_overlap = True
                    pairing.loop_detection = False
                    pairing.num_threads = args.threads
                    pycolmap.match_sequential(
                        str(database_path),
                        matching_options=matching,
                        pairing_options=pairing,
                        verification_options=geometry,
                    )
                except Exception as sequential_exc:
                    attempts.append(
                        {"stage": "sequential_fallback", "status": "error", "error": str(sequential_exc)}
                    )

    def attempt_mapping(name: str, relaxed: bool) -> None:
        nonlocal best, best_path, best_attempt_name
        mapping_path = attempt_root / name / "sparse"
        mapping_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            models, summaries = run_mapping(database_path, frames_dir, mapping_path, args.threads, relaxed)
            candidate = choose_model(models)
            attempts.append(
                {
                    "stage": name,
                    "status": "ok",
                    "relaxed_mapping": relaxed,
                    "models": summaries,
                }
            )
            if candidate is not None:
                model_id, reconstruction = candidate
                score = (reconstruction.num_reg_images(), reconstruction.num_points3D())
                if best is None or score > (best[1].num_reg_images(), best[1].num_points3D()):
                    best = candidate
                    best_path = mapping_path / str(model_id)
                    best_attempt_name = name
        except Exception as exc:
            attempts.append({"stage": name, "status": "error", "error": str(exc)})

    attempt_mapping("initial", relaxed=False)
    best_is_weak = best is None or best[1].num_reg_images() < 2 or best[1].num_points3D() < 100
    if best_is_weak and initial_mode == "exhaustive":
        try:
            pairing = pycolmap.SequentialPairingOptions()
            pairing.overlap = min(10, max(1, len(frames) // 3))
            pairing.quadratic_overlap = True
            pairing.loop_detection = False
            pairing.num_threads = args.threads
            pycolmap.match_sequential(
                str(database_path),
                matching_options=matching,
                pairing_options=pairing,
                verification_options=geometry,
            )
            attempts.append({"stage": "sequential_fallback", "status": "ok"})
        except Exception as exc:
            attempts.append({"stage": "sequential_fallback", "status": "error", "error": str(exc)})
    if best_is_weak:
        attempt_mapping("relaxed", relaxed=True)

    if best is None or best_path is None:
        report = {
            "schema_version": 1,
            "status": "failed",
            "source": args.source,
            "video": video,
            "video_sha256": sha256_file(video),
            "frames_dir": frames_dir,
            "selection_json": selection_path,
            "selection_sha256": sha256_file(selection_path),
            "attempts": attempts,
            "database": database_counts(database_path),
        }
        write_json(report_path, report)
        raise RuntimeError(f"Sparse mapping failed; see {report_path}")

    if canonical.parent.exists():
        shutil.rmtree(canonical.parent)
    canonical.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(best_path, canonical)

    undistorted = out / "undistorted"
    undistort_error = None
    try:
        if undistorted.exists():
            shutil.rmtree(undistorted)
        pycolmap.undistort_images(
            str(undistorted),
            str(canonical),
            str(frames_dir),
            num_threads=args.threads,
        )
    except Exception as exc:
        undistort_error = str(exc)

    local_selection = out / "selection.json"
    if selection_path.resolve() != local_selection.resolve():
        shutil.copy2(selection_path, local_selection)
    reconstruction = pycolmap.Reconstruction(str(canonical))
    report = {
        "schema_version": 1,
        "status": "success",
        "source": args.source,
        "video": video,
        "video_sha256": sha256_file(video),
        "frames_dir": frames_dir,
        "selection_json": local_selection,
        "selection_sha256": sha256_file(selection_path),
        "model": canonical,
        "model_sha256": {
            name: sha256_file(canonical / name)
            for name in ("cameras.bin", "images.bin", "points3D.bin")
            if (canonical / name).is_file()
        },
        "database": database_counts(database_path),
        "requested_matching": args.matching,
        "initial_matching": initial_mode,
        "selected_attempt": best_attempt_name,
        "attempts": attempts,
        "metrics": reconstruction_summary(reconstruction),
        "undistorted_images": undistorted,
        "undistort_error": undistort_error,
        "api": {
            "pycolmap_version": pycolmap.__version__,
            "functions": ["extract_features", "match_exhaustive", "match_sequential", "incremental_mapping", "undistort_images"],
        },
    }
    write_json(report_path, report)
    print(f"Sparse model: {canonical}")
    print(f"Registered images: {reconstruction.num_reg_images()}; points: {reconstruction.num_points3D()}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
