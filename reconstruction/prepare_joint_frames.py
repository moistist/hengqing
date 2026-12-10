#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path
from typing import Any

from common import configure_threads, read_json, sha256_file, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare a uniquely named joint frame set for multi-video COLMAP.")
    parser.add_argument("--source", action="append", required=True, help="Source label; repeat for each selection")
    parser.add_argument("--selection", action="append", required=True, type=Path, help="Per-source selection JSON; repeat in source order")
    parser.add_argument("--out", type=Path, required=True, help="Joint frame directory")
    parser.add_argument("--manifest", type=Path, default=None, help="Manifest path; defaults to OUT/manifest.json")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--force", action="store_true", help="Rebuild the joint frame set even when it is valid")
    return parser.parse_args()


def source_record(label: str, selection_path: Path) -> dict[str, Any]:
    selection_path = selection_path.resolve()
    selection = read_json(selection_path)
    frames = selection.get("frames", [])
    if not frames:
        raise ValueError(f"Selection has no frames: {selection_path}")
    missing = [entry["image"] for entry in frames if not (selection_path.parent / entry["image"]).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing frames for {label}: {missing[:5]}")
    return {
        "source": label,
        "selection": selection_path,
        "selection_sha256": sha256_file(selection_path),
        "frames_dir": selection_path.parent,
        "video": selection.get("video"),
        "video_sha256": selection.get("video_sha256"),
        "video_properties": selection.get("video_properties", {}),
        "sampling": selection.get("sampling", {}),
        "frame_count": len(frames),
        "frames": frames,
    }


def main() -> None:
    args = parse_args()
    configure_threads(args.threads)
    if len(args.source) != len(args.selection) or len(args.source) < 2:
        raise ValueError("Provide at least two matching --source and --selection values")
    if len(set(args.source)) != len(args.source):
        raise ValueError("Source labels must be unique")

    out = args.out.resolve()
    manifest_path = args.manifest.resolve() if args.manifest else out / "manifest.json"
    records = [source_record(label, path) for label, path in zip(args.source, args.selection)]
    expected_selection = out / "selection.json"
    if not args.force and manifest_path.is_file() and expected_selection.is_file():
        try:
            previous = read_json(manifest_path)
            previous_sources = previous.get("sources", [])
            if (
                previous.get("selection_sha256") == sha256_file(expected_selection)
                and len(previous_sources) == len(records)
                and all(
                    old.get("source") == new["source"]
                    and old.get("selection_sha256") == new["selection_sha256"]
                    for old, new in zip(previous_sources, records)
                )
                and all((out / entry["image"]).is_file() for entry in read_json(expected_selection).get("frames", []))
            ):
                print(f"Resuming valid joint frame set: {out}")
                return
        except Exception:
            pass

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    joint_frames: list[dict[str, Any]] = []
    for record in records:
        label = record["source"]
        for entry in record["frames"]:
            source_path = record["frames_dir"] / entry["image"]
            joint_name = f"{label}__{Path(entry['image']).name}"
            destination = out / joint_name
            try:
                os.link(source_path, destination)
            except OSError:
                shutil.copy2(source_path, destination)
            joint_frames.append(
                {
                    **entry,
                    "image": joint_name,
                    "source": label,
                    "original_image": entry["image"],
                    "sha256": sha256_file(destination),
                }
            )

    selection = {
        "schema_version": 2,
        "source": "joint",
        "sampling": {
            "method": "joint_multi_video",
            "selected_frame_count": len(joint_frames),
            "max_dimension": max(int(record["sampling"].get("max_dimension", 0)) for record in records),
        },
        "sources": [
            {
                key: value
                for key, value in record.items()
                if key not in {"frames", "frames_dir", "selection"}
            }
            | {"selection": record["selection"]}
            for record in records
        ],
        "frames": joint_frames,
    }
    write_json(expected_selection, selection)
    manifest = {
        "schema_version": 2,
        "status": "success",
        "frames_dir": out,
        "selection": expected_selection,
        "selection_sha256": sha256_file(expected_selection),
        "sources": [
            {
                key: value
                for key, value in record.items()
                if key not in {"frames", "frames_dir"}
            }
            for record in records
        ],
        "frame_count": len(joint_frames),
    }
    write_json(manifest_path, manifest)
    print(f"Prepared {len(joint_frames)} joint frames in {out}")
    print(f"Selection: {expected_selection}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
