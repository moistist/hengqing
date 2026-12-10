#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
import shutil
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort
import pycolmap
import trimesh
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

from common import (
    bounds_record,
    configure_threads,
    read_json,
    scene_metrics,
    sha256_file,
    transform_points_and_normals,
    write_json,
)

MODEL_NAME = "depth_anything_v2_small.onnx"
MODEL_URLS = (
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx",
    "https://hf-mirror.com/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx",
)
MODEL_SHA256_EXPECTED = "afb6a5c28f3b6bf1618c6e43f02073ef9dfdc70e937502d51603e57b0a1df10c"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Relative-depth dense reconstruction and Poisson meshing.")
    parser.add_argument("--dense", type=Path, required=True, help="COLMAP sparse model directory, or its parent")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", required=True, help="Source label or source video path")
    parser.add_argument("--views", type=Path, help="Extracted frame directory or selection JSON")
    parser.add_argument("--model", type=Path, default=Path("/tmp/campus_recon/models") / MODEL_NAME)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--sample-stride", type=int, default=6)
    parser.add_argument("--max-points-per-view", type=int, default=20000)
    parser.add_argument("--max-points", type=int, default=1200000)
    parser.add_argument("--voxel-size", type=float, default=None, help="Automatic when omitted")
    parser.add_argument("--poisson-depth", type=int, default=11)
    parser.add_argument("--depth-size", type=int, default=518)
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args()


def resolve_sparse(path: Path) -> Path:
    path = path.resolve()
    if (path / "points3D.bin").is_file() or (path / "points3D.txt").is_file():
        return path
    if (path / "sparse" / "0" / "points3D.bin").is_file():
        return path / "sparse" / "0"
    candidates = sorted(path.glob("sparse/*/points3D.bin"))
    if candidates:
        return candidates[0].parent
    raise FileNotFoundError(f"No COLMAP sparse model found under {path}")


def sparse_model_hashes(model_dir: Path) -> dict[str, str]:
    return {
        name: sha256_file(model_dir / name)
        for name in ("cameras.bin", "images.bin", "points3D.bin")
        if (model_dir / name).is_file()
    }


def resolve_views(path: Path | None, model_dir: Path) -> tuple[Path, Path]:
    if path is not None:
        path = path.resolve()
        if path.is_dir():
            return path, path / "selection.json"
        return path.parent, path
    candidates = [
        model_dir.parent.parent / "report.json",
        model_dir.parents[1] / "frames" / "selection.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            if candidate.name == "report.json":
                selection = Path(read_json(candidate).get("selection_json", ""))
                if selection.is_file():
                    return selection.parent, selection
            else:
                return candidate.parent, candidate
    raise FileNotFoundError("Cannot infer --views; pass the extracted frame directory or selection JSON")


def ensure_model(path: Path) -> dict[str, Any]:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path = path.with_suffix(".json")
    errors: list[str] = []
    downloaded_from = None
    if not path.is_file() or path.stat().st_size < 1024 * 1024:
        temporary = path.with_name(path.name + ".part")
        for url in MODEL_URLS:
            try:
                print(f"Downloading depth model: {url}", flush=True)
                with urllib.request.urlopen(url, timeout=90) as response, temporary.open("wb") as handle:
                    total = int(response.headers.get("Content-Length", "0"))
                    written = 0
                    next_report = 20 * 1024 * 1024
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        written += len(chunk)
                        if written >= next_report:
                            print(f"  {written / (1024 * 1024):.0f} MiB", flush=True)
                            next_report += 20 * 1024 * 1024
                    if total and written != total:
                        raise RuntimeError(f"Incomplete download: {written} of {total} bytes")
                temporary.replace(path)
                downloaded_from = url
                break
            except Exception as exc:
                errors.append(f"{url}: {exc}")
                if temporary.exists():
                    temporary.unlink()
        if not path.is_file():
            raise RuntimeError("Depth model download failed: " + "; ".join(errors))

    digest = sha256_file(path)
    if MODEL_SHA256_EXPECTED and digest != MODEL_SHA256_EXPECTED:
        raise RuntimeError(f"Depth model SHA256 mismatch: {digest}")
    metadata = {
        "name": MODEL_NAME,
        "architecture": "Depth Anything V2 ViT-S small",
        "source_url": MODEL_URLS[0],
        "download_url": downloaded_from,
        "local_path": path,
        "size_bytes": path.stat().st_size,
        "sha256": digest,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    if metadata_path.is_file():
        try:
            previous = read_json(metadata_path)
            if previous.get("sha256") == digest:
                metadata["download_url"] = previous.get("download_url", downloaded_from)
        except Exception:
            pass
    write_json(metadata_path, metadata)
    return metadata


def create_session(model_path: Path, threads: int) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return ort.InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])


def model_input_size(session: ort.InferenceSession, requested: int) -> tuple[int, int]:
    shape = session.get_inputs()[0].shape
    height = shape[2] if len(shape) > 2 and isinstance(shape[2], int) else requested
    width = shape[3] if len(shape) > 3 and isinstance(shape[3], int) else requested
    return max(56, int(height) - int(height) % 14), max(56, int(width) - int(width) % 14)


def predict_relative_depth(
    session: ort.InferenceSession,
    image_rgb: np.ndarray,
    input_size: tuple[int, int],
) -> np.ndarray:
    width, height = input_size
    resized = cv2.resize(image_rgb, (width, height), interpolation=cv2.INTER_CUBIC)
    tensor = resized.astype(np.float32) / 255.0
    tensor = (tensor - np.asarray([0.485, 0.456, 0.406], dtype=np.float32)) / np.asarray(
        [0.229, 0.224, 0.225], dtype=np.float32
    )
    tensor = np.transpose(tensor, (2, 0, 1))[None]
    output = session.run(["predicted_depth"], {session.get_inputs()[0].name: tensor})[0]
    output = np.asarray(output, dtype=np.float32).squeeze()
    if output.ndim != 2:
        raise RuntimeError(f"Unexpected depth output shape: {output.shape}")
    if output.shape != image_rgb.shape[:2]:
        output = cv2.resize(output, (image_rgb.shape[1], image_rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    return output


def sample_bilinear(image: np.ndarray, coordinates: np.ndarray) -> np.ndarray:
    coordinates = np.asarray(coordinates, dtype=np.float64)
    x = np.clip(coordinates[:, 0], 0, image.shape[1] - 1)
    y = np.clip(coordinates[:, 1], 0, image.shape[0] - 1)
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    x1 = np.minimum(x0 + 1, image.shape[1] - 1)
    y1 = np.minimum(y0 + 1, image.shape[0] - 1)
    wx = (x - x0)[:, None]
    wy = (y - y0)[:, None]
    return (
        image[y0, x0] * (1 - wx) * (1 - wy)
        + image[y0, x1] * wx * (1 - wy)
        + image[y1, x0] * (1 - wx) * wy
        + image[y1, x1] * wx * wy
    )


def sparse_observations(
    reconstruction: pycolmap.Reconstruction,
    image: pycolmap.Image,
    depth: np.ndarray,
    rng: np.random.Generator,
    limit: int = 12000,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    coordinates: list[np.ndarray] = []
    inverse_depths: list[float] = []
    camera_depths: list[float] = []
    pose = np.asarray(image.cam_from_world().matrix(), dtype=np.float64)
    for point2d in image.points2D:
        if not point2d.has_point3D():
            continue
        xyz = np.asarray(reconstruction.point3D(point2d.point3D_id).xyz, dtype=np.float64).reshape(3)
        camera_point = pose[:, :3] @ xyz + pose[:, 3]
        if camera_point[2] <= 0.05 or not np.isfinite(camera_point).all():
            continue
        coordinates.append(np.asarray(point2d.xy, dtype=np.float64).reshape(2))
        inverse_depths.append(1.0 / camera_point[2])
        camera_depths.append(camera_point[2])
    if not coordinates:
        return np.empty((0, 2)), np.empty(0), np.empty(0), np.empty((0, 2))
    coordinates = np.asarray(coordinates)
    inverse_depths = np.asarray(inverse_depths)
    camera_depths = np.asarray(camera_depths)
    if len(coordinates) > limit:
        indices = rng.choice(len(coordinates), limit, replace=False)
        coordinates = coordinates[indices]
        inverse_depths = inverse_depths[indices]
        camera_depths = camera_depths[indices]
    sampled_depth = sample_bilinear(depth, coordinates)[:, 0]
    valid = np.isfinite(sampled_depth) & np.isfinite(inverse_depths)
    return sampled_depth[valid], inverse_depths[valid], camera_depths[valid], coordinates[valid]


def fit_inverse_depth(
    relative_depth: np.ndarray,
    inverse_depth: np.ndarray,
    rng: np.random.Generator,
) -> dict[str, Any] | None:
    valid = np.isfinite(relative_depth) & np.isfinite(inverse_depth) & (inverse_depth > 0)
    x = relative_depth[valid].astype(np.float64)
    y = inverse_depth[valid].astype(np.float64)
    if len(x) < 8:
        return None
    x_low, x_high = np.percentile(x, [1, 99])
    y_low, y_high = np.percentile(y, [1, 99])
    keep = (x >= x_low) & (x <= x_high) & (y >= y_low) & (y <= y_high)
    x, y = x[keep], y[keep]
    if len(x) < 8 or np.std(x) < 1e-8:
        return None
    x_center = float(np.median(x))
    y_center = float(np.median(y))
    x_scale = float(np.std(x))
    y_scale = float(np.std(y))
    if y_scale < 1e-10:
        return None
    xn = (x - x_center) / x_scale
    yn = (y - y_center) / y_scale

    best_mask = np.zeros(len(x), dtype=bool)
    best_score = (-1, -float("inf"))
    for _ in range(250):
        first, second = rng.choice(len(x), 2, replace=False)
        denominator = xn[second] - xn[first]
        if abs(denominator) < 1e-6:
            continue
        slope = (yn[second] - yn[first]) / denominator
        if slope <= 0:
            continue
        intercept = yn[first] - slope * xn[first]
        residual = np.abs(yn - (slope * xn + intercept))
        mask = residual <= 0.08
        score = (int(mask.sum()), -float(np.median(residual[mask])) if mask.any() else -float("inf"))
        if score > best_score:
            best_score = score
            best_mask = mask

    if best_mask.sum() < max(6, int(0.1 * len(x))):
        return None
    mask = best_mask
    for _ in range(3):
        design = np.column_stack((xn[mask], np.ones(int(mask.sum()))))
        slope, intercept = np.linalg.lstsq(design, yn[mask], rcond=None)[0]
        residual = yn - (slope * xn + intercept)
        center = float(np.median(residual[mask]))
        mad = float(np.median(np.abs(residual[mask] - center)))
        threshold = float(np.clip(3.0 * 1.4826 * mad, 0.03, 0.25))
        mask = np.abs(residual - center) <= threshold
        if mask.sum() < 6 or slope <= 0:
            return None

    design = np.column_stack((xn[mask], np.ones(int(mask.sum()))))
    slope, intercept = np.linalg.lstsq(design, yn[mask], rcond=None)[0]
    residual = yn - (slope * xn + intercept)
    return {
        "method": "ransac_inverse_depth",
        "relative_depth_center": x_center,
        "relative_depth_scale": x_scale,
        "inverse_depth_center": y_center,
        "inverse_depth_scale": y_scale,
        "normalized_slope": float(slope),
        "normalized_intercept": float(intercept),
        "samples": int(len(x)),
        "inliers": int(mask.sum()),
        "inlier_ratio": float(mask.mean()),
        "normalized_rmse": float(np.sqrt(np.mean(residual[mask] ** 2))),
    }


def apply_depth_fit(relative_depth: np.ndarray, fit: dict[str, Any]) -> np.ndarray:
    normalized = (relative_depth - fit["relative_depth_center"]) / max(fit["relative_depth_scale"], 1e-8)
    return fit["inverse_depth_center"] + fit["inverse_depth_scale"] * (
        fit["normalized_slope"] * normalized + fit["normalized_intercept"]
    )


def sky_like_mask(image_rgb: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2HSV)
    red = image_rgb[:, :, 0].astype(np.float32)
    green = image_rgb[:, :, 1].astype(np.float32)
    blue = image_rgb[:, :, 2].astype(np.float32)
    sky = np.zeros(image_rgb.shape[:2], dtype=bool)
    upper = max(1, int(image_rgb.shape[0] * 0.6))
    sky[:upper] = (
        (blue[:upper] >= red[:upper] * 1.03)
        & (blue[:upper] >= green[:upper] * 0.98)
        & (hsv[:upper, :, 1] < 100)
        & (hsv[:upper, :, 2] > 130)
    )
    return sky


def conservative_valid_mask(
    image_rgb: np.ndarray,
    metric_depth: np.ndarray,
    camera_depths: np.ndarray,
) -> tuple[np.ndarray, dict[str, int]]:
    valid = np.isfinite(metric_depth) & (metric_depth > 0)
    if len(camera_depths):
        near = max(0.05, float(np.percentile(camera_depths, 1)) * 0.2)
        far = max(near * 2.0, float(np.percentile(camera_depths, 99)) * 8.0)
        valid &= (metric_depth >= near) & (metric_depth <= far)
    sky = sky_like_mask(image_rgb)
    valid &= ~sky
    border = 2
    valid[:border, :] = False
    valid[-border:, :] = False
    valid[:, :border] = False
    valid[:, -border:] = False
    return valid, {"invalid_or_range": int((~np.isfinite(metric_depth)).sum()), "sky_like": int(sky.sum())}


def sparse_guided_samples(
    image_rgb: np.ndarray,
    coordinates: np.ndarray,
    camera_depths: np.ndarray,
    camera: pycolmap.Camera,
    max_points_per_view: int,
    rng: np.random.Generator,
    base_stride: int = 6,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, int]]:
    height, width = image_rgb.shape[:2]
    empty = (
        np.empty(0, dtype=np.int64),
        np.empty(0, dtype=np.int64),
        np.empty(0, dtype=np.float64),
        np.empty((0, 3), dtype=np.float32),
    )
    valid_observations = np.isfinite(camera_depths) & (camera_depths > 0.05)
    coordinates = coordinates[valid_observations]
    camera_depths = camera_depths[valid_observations]
    if len(coordinates) < 4:
        return (*empty, {"sparse_observations": int(len(coordinates)), "valid_pixels": 0})

    stride = max(base_stride, int(math.ceil(math.sqrt(height * width / max_points_per_view))))
    grid_rows = np.arange(0, height, stride, dtype=np.int64)
    grid_columns = np.arange(0, width, stride, dtype=np.int64)
    rows_grid, columns_grid = np.meshgrid(grid_rows, grid_columns, indexing="ij")
    rows = rows_grid.ravel()
    columns = columns_grid.ravel()
    pixels = np.column_stack((columns, rows))
    neighbors = min(4, len(coordinates))
    distances, indices = cKDTree(coordinates).query(pixels, k=neighbors, workers=1)
    if neighbors == 1:
        distances = distances[:, None]
        indices = indices[:, None]
    weights = 1.0 / (distances + 1.0)
    depths = np.sum(weights * camera_depths[indices], axis=1) / np.sum(weights, axis=1)
    sky = sky_like_mask(image_rgb)[rows, columns]
    max_distance = max(24.0, 0.08 * math.hypot(width, height))
    valid = (
        np.isfinite(depths)
        & (depths > 0.05)
        & (distances[:, 0] <= max_distance)
        & ~sky
    )
    rows = rows[valid]
    columns = columns[valid]
    depths = depths[valid]
    if len(rows) > max_points_per_view:
        chosen = rng.choice(len(rows), max_points_per_view, replace=False)
        rows = rows[chosen]
        columns = columns[chosen]
        depths = depths[chosen]
    counts = {
        "sparse_observations": int(len(coordinates)),
        "valid_pixels": int(len(rows)),
        "sky_like": int(sky.sum()),
        "far_from_sparse": int((distances[:, 0] > max_distance).sum()),
        "sample_stride": int(stride),
        "max_sparse_distance_px": float(max_distance),
    }
    if len(rows) < 20:
        return (*empty, counts)

    unique_rows, row_inverse = np.unique(rows, return_inverse=True)
    unique_columns, column_inverse = np.unique(columns, return_inverse=True)
    depth_grid = np.full((len(unique_rows), len(unique_columns)), np.nan, dtype=np.float32)
    depth_grid[row_inverse, column_inverse] = depths
    if np.isnan(depth_grid).any():
        nearest = distance_transform_edt(np.isnan(depth_grid), return_distances=False, return_indices=True)
        depth_grid = depth_grid[tuple(nearest)]
    if depth_grid.shape[0] >= 2 and depth_grid.shape[1] >= 2:
        gradient_y, gradient_x = np.gradient(depth_grid)
        calibration = np.asarray(camera.calibration_matrix(), dtype=np.float64)
        fx, fy = calibration[0, 0], calibration[1, 1]
        normals = np.column_stack(
            (
                -gradient_x[row_inverse, column_inverse] / fx,
                -gradient_y[row_inverse, column_inverse] / fy,
                np.ones(len(rows)),
            )
        )
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)
    else:
        normals = np.tile(np.asarray([0.0, 0.0, 1.0]), (len(rows), 1))
    return rows, columns, depths.astype(np.float64), normals.astype(np.float32), counts


def depth_normals(depth: np.ndarray, valid: np.ndarray) -> np.ndarray:
    normals = np.zeros((*depth.shape, 3), dtype=np.float32)
    normals[:, :, 2] = 1.0
    normal_valid = valid.copy()
    if depth.shape[1] > 2:
        dx = (depth[:, 2:] - depth[:, :-2]) * 0.5
        pair_valid = valid[:, 2:] & valid[:, :-2] & np.isfinite(dx)
        normals[:, 1:-1, 0] = np.where(pair_valid, -dx, 0.0)
        normal_valid[:, 1:-1] &= pair_valid
    if depth.shape[0] > 2:
        dy = (depth[2:, :] - depth[:-2, :]) * 0.5
        pair_valid = valid[2:, :] & valid[:-2, :] & np.isfinite(dy)
        normals[1:-1, :, 1] = np.where(pair_valid, -dy, 0.0)
        normal_valid[1:-1, :] &= pair_valid
    lengths = np.linalg.norm(normals, axis=2)
    normals /= np.maximum(lengths[:, :, None], 1e-8)
    normals[~normal_valid] = np.asarray([0.0, 0.0, 1.0], dtype=np.float32)
    return normals


def voxel_downsample(
    points: np.ndarray,
    colors: np.ndarray,
    normals: np.ndarray,
    voxel_size: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    low, high = np.percentile(points, [0.2, 99.8], axis=0)
    origin = low - voxel_size
    keys = np.floor((points - origin) / voxel_size).astype(np.int64)
    _, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    count = len(counts)
    summed_points = np.column_stack([np.bincount(inverse, weights=points[:, axis], minlength=count) for axis in range(3)])
    summed_colors = np.column_stack([np.bincount(inverse, weights=colors[:, axis], minlength=count) for axis in range(3)])
    summed_normals = np.column_stack([np.bincount(inverse, weights=normals[:, axis], minlength=count) for axis in range(3)])
    divisor = counts[:, None]
    points_out = (summed_points / divisor).astype(np.float32)
    colors_out = np.clip(summed_colors / divisor, 0, 255).astype(np.uint8)
    normals_out = summed_normals / divisor
    lengths = np.linalg.norm(normals_out, axis=1)
    keep = lengths > 1e-4
    normals_out = normals_out[keep] / lengths[keep, None]
    return points_out[keep], colors_out[keep], normals_out.astype(np.float32), {
        "input_points": int(len(points)),
        "voxel_size": float(voxel_size),
        "occupied_voxels": int(count),
        "voxel_points": int(keep.sum()),
    }


def remove_outliers(points: np.ndarray, colors: np.ndarray, normals: np.ndarray, threads: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    if len(points) < 50:
        return points, colors, normals, {"input_points": len(points), "output_points": len(points), "removed": 0}
    k = min(13, len(points))
    distances = cKDTree(points).query(points, k=k, workers=threads)[0]
    mean_distance = distances[:, 1:].mean(axis=1)
    median = float(np.median(mean_distance))
    mad = float(np.median(np.abs(mean_distance - median)))
    threshold = median + max(4.0 * 1.4826 * mad, median * 0.75, 1e-9)
    keep = mean_distance <= threshold
    if keep.sum() < min(50, len(points)):
        keep[np.argsort(mean_distance)[: min(50, len(points))]] = True
    return points[keep], colors[keep], normals[keep], {
        "input_points": int(len(points)),
        "output_points": int(keep.sum()),
        "removed": int((~keep).sum()),
        "neighbors": int(k),
        "median_neighbor_distance": median,
        "threshold": threshold,
    }


def write_ply(path: Path, points: np.ndarray, colors: np.ndarray, normals: np.ndarray) -> None:
    records = np.empty(len(points), dtype=np.dtype([
        ("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
        ("nx", "<f4"), ("ny", "<f4"), ("nz", "<f4"),
        ("red", "u1"), ("green", "u1"), ("blue", "u1"),
    ]))
    for index, name in enumerate(("x", "y", "z")):
        records[name] = points[:, index]
    for index, name in enumerate(("nx", "ny", "nz")):
        records[name] = normals[:, index]
    for index, name in enumerate(("red", "green", "blue")):
        records[name] = colors[:, index]
    header = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        f"element vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property float nx\nproperty float ny\nproperty float nz\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    )
    with path.open("wb") as handle:
        handle.write(header.encode("ascii"))
        records.tofile(handle)


def find_image(frames_dir: Path, selection: dict[str, Any], image_name: str) -> Path | None:
    direct = frames_dir / image_name
    if direct.is_file():
        return direct
    basename = Path(image_name).name
    for entry in selection.get("frames", []):
        if Path(entry["image"]).name == basename:
            candidate = frames_dir / entry["image"]
            if candidate.is_file():
                return candidate
    return None


def main() -> None:
    args = parse_args()
    if args.max_points < 100 or args.max_points_per_view < 100:
        raise ValueError("Point limits must be at least 100")
    if not 6 <= args.poisson_depth <= 13:
        raise ValueError("--poisson-depth must be between 6 and 13")
    configure_threads(args.threads)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    glb_path = out / "reconstructed.glb"
    report_path = out / "report.json"

    model_dir = resolve_sparse(args.dense)
    frames_dir, selection_path = resolve_views(args.views, model_dir)
    selection = read_json(selection_path)
    reconstruction = pycolmap.Reconstruction(str(model_dir))
    if reconstruction.num_reg_images() < 2 or reconstruction.num_points3D() < 4:
        raise RuntimeError("Sparse model is too small for dense reconstruction")
    settings = {
        "sample_stride": args.sample_stride,
        "max_points_per_view": args.max_points_per_view,
        "max_points": args.max_points,
        "voxel_size": args.voxel_size,
        "poisson_depth": args.poisson_depth,
        "depth_size": args.depth_size,
    }
    if args.resume and glb_path.is_file() and report_path.is_file():
        try:
            previous = read_json(report_path)
            if (
                previous.get("status") == "success"
                and previous.get("settings") == settings
                and previous.get("selection_sha256") == sha256_file(selection_path)
                and previous.get("sparse_model_sha256") == sparse_model_hashes(model_dir)
            ):
                print(f"Resuming dense result: {glb_path}")
                return
        except Exception:
            pass
    model_metadata = ensure_model(args.model)
    session = create_session(args.model.resolve(), args.threads)
    input_size = model_input_size(session, args.depth_size)
    print(f"Depth model input: {input_size}; output is interpreted as relative inverse depth", flush=True)

    source_path = Path(args.source)
    source_record: dict[str, Any] = {"label": args.source}
    if source_path.is_file():
        source_record.update({"path": source_path.resolve(), "sha256": sha256_file(source_path)})

    rng = np.random.default_rng(0)
    point_blocks: list[np.ndarray] = []
    color_blocks: list[np.ndarray] = []
    normal_blocks: list[np.ndarray] = []
    view_reports: list[dict[str, Any]] = []
    started = time.time()

    registered = [image for image in reconstruction.images.values() if image.has_pose]
    registered.sort(key=lambda image: image.name)
    for view_index, image in enumerate(registered):
        image_path = find_image(frames_dir, selection, image.name)
        if image_path is None:
            view_reports.append({"image": image.name, "status": "missing_image"})
            continue
        bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if bgr is None:
            view_reports.append({"image": image.name, "status": "unreadable_image"})
            continue
        image_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        camera = image.camera
        if image_rgb.shape[1] != camera.width or image_rgb.shape[0] != camera.height:
            image_rgb = cv2.resize(image_rgb, (camera.width, camera.height), interpolation=cv2.INTER_AREA)
        relative_depth = predict_relative_depth(session, image_rgb, input_size)
        samples_x, samples_y, camera_depths, coordinates = sparse_observations(reconstruction, image, relative_depth, rng)
        fit = fit_inverse_depth(samples_x, samples_y, rng)
        if fit is None:
            rows, columns, sampled_depth, normals_cam, mask_counts = sparse_guided_samples(
                image_rgb,
                coordinates,
                camera_depths,
                camera,
                args.max_points_per_view,
                rng,
                args.sample_stride,
            )
            method = "sparse_guided_nearest_depth"
            if len(rows) < 20:
                view_reports.append(
                    {
                        "image": image.name,
                        "status": "insufficient_sparse_guidance",
                        "method": method,
                        "samples": int(len(samples_x)),
                        **mask_counts,
                    }
                )
                continue
        else:
            inverse_depth = apply_depth_fit(relative_depth, fit)
            with np.errstate(divide="ignore", invalid="ignore"):
                metric_depth = 1.0 / inverse_depth
            valid, mask_counts = conservative_valid_mask(image_rgb, metric_depth, camera_depths)
            stride = max(args.sample_stride, int(math.ceil(math.sqrt(max(1, int(valid.sum())) / args.max_points_per_view))))
            rows, columns = np.nonzero(valid[::stride, ::stride])
            rows = rows * stride
            columns = columns * stride
            if len(rows) > args.max_points_per_view:
                chosen = rng.choice(len(rows), args.max_points_per_view, replace=False)
                rows = rows[chosen]
                columns = columns[chosen]
            if len(rows) < 20:
                view_reports.append({"image": image.name, "status": "too_few_valid_pixels", **mask_counts})
                continue
            sampled_depth = metric_depth[rows, columns].astype(np.float64)
            normals_cam = depth_normals(metric_depth, valid)[rows, columns]
            method = "relative_depth_ransac"

        calibration = np.asarray(camera.calibration_matrix(), dtype=np.float64)
        fx, fy = calibration[0, 0], calibration[1, 1]
        cx, cy = calibration[0, 2], calibration[1, 2]
        rays = np.column_stack(((columns - cx) / fx, (rows - cy) / fy, np.ones(len(rows))))
        camera_points = rays * sampled_depth[:, None]
        pose = np.asarray(image.cam_from_world().matrix(), dtype=np.float64)
        world_points = (camera_points - pose[:, 3]) @ pose[:, :3]
        world_normals = normals_cam @ pose[:, :3]
        normal_lengths = np.linalg.norm(world_normals, axis=1)
        world_normals /= np.maximum(normal_lengths[:, None], 1e-8)
        point_blocks.append(world_points.astype(np.float32))
        color_blocks.append(image_rgb[rows, columns].copy())
        normal_blocks.append(world_normals.astype(np.float32))
        view_reports.append(
            {
                "image": image.name,
                "status": "ok",
                "method": method,
                "fit": fit,
                "sample_stride": mask_counts.get("sample_stride"),
                "backprojected_points": int(len(rows)),
                "mask": mask_counts,
                "observed_depth_min": float(camera_depths.min()) if len(camera_depths) else None,
                "observed_depth_max": float(camera_depths.max()) if len(camera_depths) else None,
            }
        )
        print(f"[{view_index + 1}/{len(registered)}] {image.name}: {len(rows)} points ({method})", flush=True)

    successful_views = sum(report["status"] == "ok" for report in view_reports)
    if not point_blocks:
        raise RuntimeError("No views produced dense points; see sparse coverage and depth fits")
    points = np.concatenate(point_blocks)
    colors = np.concatenate(color_blocks)
    normals = np.concatenate(normal_blocks)
    raw_point_count = int(len(points))
    del point_blocks, color_blocks, normal_blocks
    finite = np.isfinite(points).all(axis=1) & np.isfinite(normals).all(axis=1)
    points, colors, normals = points[finite], colors[finite], normals[finite]
    points, normals = transform_points_and_normals(points, normals)
    finite_point_count = int(len(points))
    if len(points) > args.max_points:
        chosen = rng.choice(len(points), args.max_points, replace=False)
        points, colors, normals = points[chosen], colors[chosen], normals[chosen]

    robust_low, robust_high = np.percentile(points, [0.2, 99.8], axis=0)
    robust_diagonal = float(np.linalg.norm(robust_high - robust_low))
    voxel_size = args.voxel_size if args.voxel_size is not None else max(robust_diagonal / 220.0, 1e-6)
    points, colors, normals, voxel_report = voxel_downsample(points, colors, normals, voxel_size)
    points, colors, normals, outlier_report = remove_outliers(points, colors, normals, args.threads)
    if len(points) < 100:
        raise RuntimeError(f"Only {len(points)} points remain after filtering")
    points_ply = out / "points.ply"
    write_ply(points_ply, points, colors, normals)
    print(f"Filtered dense cloud: {len(points)} points; running Poisson meshing", flush=True)

    mesh_ply = out / "mesh.ply"
    if mesh_ply.exists():
        mesh_ply.unlink()
    poisson_options = pycolmap.PoissonMeshingOptions()
    poisson_options.depth = args.poisson_depth
    poisson_options.num_threads = args.threads
    poisson_options.color = True
    poisson_options.point_weight = 1.0
    poisson_options.trim = 0.0
    poisson_error = None
    try:
        pycolmap.poisson_meshing(str(points_ply), str(mesh_ply), poisson_options)
        if not mesh_ply.is_file() or mesh_ply.stat().st_size == 0:
            raise RuntimeError("pycolmap.poisson_meshing did not create a mesh")
    except Exception as exc:
        poisson_error = str(exc)
        raise RuntimeError(
            "pycolmap.poisson_meshing failed with a PLY point input. "
            f"No Open3D/Blender fallback is installed. Original error: {exc}"
        ) from exc

    mesh = trimesh.load(mesh_ply, force="mesh", process=False)
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise RuntimeError("Poisson output contains no faces")
    finite_vertices = np.isfinite(mesh.vertices).all(axis=1)
    nonfinite_faces = int((~finite_vertices[mesh.faces]).any(axis=1).sum())
    mesh.update_faces(finite_vertices[mesh.faces].all(axis=1))
    mesh.remove_unreferenced_vertices()
    input_low, input_high = np.percentile(points, [0.1, 99.9], axis=0)
    input_diagonal = float(np.linalg.norm(input_high - input_low))
    margin = max(input_diagonal * 0.2, voxel_size * 4.0, 1e-6)
    inside = np.isfinite(mesh.vertices).all(axis=1)
    inside &= (mesh.vertices >= input_low - margin).all(axis=1)
    inside &= (mesh.vertices <= input_high + margin).all(axis=1)
    outlier_faces = int((~inside[mesh.faces]).any(axis=1).sum())
    mesh.update_faces(inside[mesh.faces].all(axis=1))
    mesh.remove_unreferenced_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    if len(mesh.faces) == 0:
        raise RuntimeError("Poisson output has no finite faces inside the dense point bounds")
    if mesh.visual.kind != "vertex" or len(getattr(mesh.visual, "vertex_colors", [])) != len(mesh.vertices):
        mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=np.tile(colors.mean(axis=0), (len(mesh.vertices), 1)))
    vertex_colors = np.asarray(mesh.visual.vertex_colors)
    if vertex_colors.ndim == 2 and vertex_colors.shape[1] == 3:
        alpha = np.full((len(vertex_colors), 1), 255, dtype=vertex_colors.dtype)
        mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=np.column_stack((vertex_colors, alpha)))
    mesh.export(glb_path, file_type="glb")

    elapsed = time.time() - started
    report = {
        "schema_version": 1,
        "status": "success",
        "source": source_record,
        "sparse_model": model_dir,
        "sparse_model_sha256": sparse_model_hashes(model_dir),
        "settings": settings,
        "views": selection_path,
        "selection_sha256": sha256_file(selection_path),
        "depth_model": model_metadata,
        "depth_input_size": input_size,
        "depth_interpretation": "relative inverse depth; larger values are nearer",
        "coordinate_convention": "COLMAP X-right/Y-down/Z-forward converted to glTF Y-up with diag(1,-1,-1)",
        "successful_views": successful_views,
        "view_reports": view_reports,
        "raw_point_count": raw_point_count,
        "finite_point_count": finite_point_count,
        "points_after_global_cap": int(voxel_report["input_points"]),
        "voxel_filter": voxel_report,
        "outlier_filter": outlier_report,
        "point_cloud": points_ply,
        "point_cloud_sha256": sha256_file(points_ply),
        "poisson": {
            "implementation": "pycolmap.poisson_meshing",
            "input_format": "binary PLY points with normals and RGB",
            "depth": args.poisson_depth,
            "trim": poisson_options.trim,
            "nonfinite_faces_removed": nonfinite_faces,
            "out_of_bounds_faces_removed": outlier_faces,
            "error": poisson_error,
        },
        "mesh": scene_metrics(trimesh.Scene(mesh)),
        "glb": glb_path,
        "glb_sha256": sha256_file(glb_path),
        "elapsed_seconds": elapsed,
        "limitations": [
            "Dense rays use the pinhole calibration matrix; radial distortion is not explicitly removed per pixel.",
            "Sky masking is deliberately conservative and may remove some bright low-saturation surfaces.",
            "Relative depth scale is anchored independently per view by sparse inverse-depth RANSAC.",
        ],
    }
    write_json(report_path, report)
    print(f"Dense GLB: {glb_path}")
    print(f"Faces: {len(mesh.faces)}; elapsed: {elapsed:.1f}s")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
