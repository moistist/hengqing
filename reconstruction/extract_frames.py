#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
from pathlib import Path

import cv2
import numpy as np

from common import configure_threads, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Deterministically sample and resize video frames.")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="Output frame directory")
    parser.add_argument("--source", default="video", help="Source label, for example v1 or v2")
    parser.add_argument("--max-frames", type=int, default=60)
    parser.add_argument("--max-dim", type=int, default=1920)
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 1 <= args.max_frames <= 60:
        raise ValueError("--max-frames must be between 1 and 60")
    if not 64 <= args.max_dim <= 1920:
        raise ValueError("--max-dim must be between 64 and 1920")
    configure_threads(args.threads)
    video = args.video.resolve()
    if not video.is_file():
        raise FileNotFoundError(video)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"Cannot open video: {video}")
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    reported_count = int(round(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    if width <= 0 or height <= 0:
        capture.release()
        raise RuntimeError("Video has invalid dimensions")
    if not math.isfinite(fps) or fps <= 0:
        fps = 60.0

    if reported_count <= 0:
        reported_count = 0
        while True:
            ok, _ = capture.read()
            if not ok:
                break
            reported_count += 1
        capture.set(cv2.CAP_PROP_POS_FRAMES, 0)

    count = min(args.max_frames, reported_count)
    if count <= 0:
        capture.release()
        raise RuntimeError("Video contains no decodable frames")
    frame_indices = np.linspace(0, reported_count - 1, count, dtype=np.int64)
    selected = set(int(index) for index in frame_indices)
    scale = min(1.0, args.max_dim / float(max(width, height)))
    output_width = max(1, int(round(width * scale)))
    output_height = max(1, int(round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR

    entries: list[dict] = []
    seen: set[int] = set()
    frame_index = 0
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_index in selected:
                resized = frame
                if frame.shape[1] != output_width or frame.shape[0] != output_height:
                    resized = cv2.resize(frame, (output_width, output_height), interpolation=interpolation)
                name = f"frame_{frame_index:06d}.png"
                if not cv2.imwrite(str(out / name), resized, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
                    raise RuntimeError(f"Failed to write {out / name}")
                entries.append(
                    {
                        "frame_index": frame_index,
                        "timestamp_seconds": frame_index / fps,
                        "timestamp_ms": int(round(frame_index * 1000.0 / fps)),
                        "image": name,
                        "width": output_width,
                        "height": output_height,
                    }
                )
                seen.add(frame_index)
            frame_index += 1
    finally:
        capture.release()

    if seen != selected:
        missing = sorted(selected - seen)
        raise RuntimeError(f"Video ended before selected frames were decoded; missing indices: {missing}")

    selection = {
        "schema_version": 1,
        "source": args.source,
        "video": video,
        "video_sha256": sha256_file(video),
        "video_properties": {
            "width": width,
            "height": height,
            "fps": fps,
            "reported_frame_count": reported_count,
            "duration_seconds": reported_count / fps,
        },
        "sampling": {
            "method": "uniform_inclusive",
            "requested_max_frames": args.max_frames,
            "selected_frame_count": len(entries),
            "max_dimension": args.max_dim,
            "resize_scale": scale,
            "output_width": output_width,
            "output_height": output_height,
            "interpolation": "INTER_AREA" if scale < 1.0 else "INTER_LINEAR",
        },
        "frames": entries,
    }
    selection_path = write_json(out / "selection.json", selection)
    print(f"Extracted {len(entries)} frames to {out}")
    print(f"Selection: {selection_path}")


if __name__ == "__main__":
    main()
