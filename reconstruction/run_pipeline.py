#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from common import configure_threads, read_json, sha256_file, write_json

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REFERENCE = Path("/workspace/campus_v150.glb")
SOURCES = (
    ("v1", Path("/workspace/source_videos/VID20261129175931.mp4")),
    ("v2", Path("/workspace/source_videos/VID20261203175322.mp4")),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the joint two-video campus reconstruction pipeline.")
    parser.add_argument("--work-root", type=Path, default=Path("/workspace/reconstruction_work"))
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--force", action="store_true", help="Disable resume and recompute stages")
    parser.add_argument("--smoke", action="store_true", help="Use six frames per video and small mesh settings")
    parser.add_argument("--mesh-source", choices=("sparse", "dense"), default="sparse")
    parser.add_argument("--publish", action="store_true", help="Atomically replace /workspace outputs after validation and previews")
    return parser.parse_args()


def valid_selection(frames_dir: Path, video: Path | None = None) -> bool:
    selection_path = frames_dir / "selection.json"
    if not selection_path.is_file():
        return False
    try:
        selection = read_json(selection_path)
        if video is not None and selection.get("video_sha256") != sha256_file(video):
            return False
        return bool(selection.get("frames")) and all((frames_dir / entry["image"]).is_file() for entry in selection["frames"])
    except Exception:
        return False


def run_stage(name: str, command: list[str], log_path: Path, env: dict[str, str]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    printable = shlex.join(command)
    print(f"\n=== {name} ===\n$ {printable}", flush=True)
    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"$ {printable}\n\n")
        log.flush()
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=env, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"Stage {name} failed with exit code {result.returncode}; see {log_path}")


def mesh_checkpoint_matches(mesh_glb: Path, mesh_report: Path, model_dir: Path) -> bool:
    if not mesh_glb.is_file() or not mesh_report.is_file():
        return False
    try:
        report = read_json(mesh_report)
        hashes = report.get("model_sha256", {})
        return (
            bool(hashes)
            and report.get("output_sha256") == sha256_file(mesh_glb)
            and all(
                (model_dir / name).is_file() and hashes.get(name) == sha256_file(model_dir / name)
                for name in ("cameras.bin", "images.bin", "points3D.bin")
            )
        )
    except Exception:
        return False


def alignment_checkpoint_matches(aligned_glb: Path, alignment_report: Path, mesh_glb: Path, reference_glb: Path) -> bool:
    if not aligned_glb.is_file() or not alignment_report.is_file() or not mesh_glb.is_file() or not reference_glb.is_file():
        return False
    try:
        report = read_json(alignment_report)
        return (
            report.get("input_sha256") == sha256_file(mesh_glb)
            and report.get("reference_sha256") == sha256_file(reference_glb)
            and report.get("output_sha256") == sha256_file(aligned_glb)
            and report.get("status") == "success"
        )
    except Exception:
        return False


def atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    shutil.copy2(source, temporary)
    os.replace(temporary, destination)


def main() -> None:
    args = parse_args()
    if args.threads < 1:
        raise ValueError("--threads must be positive")
    env = configure_threads(args.threads)
    resume = args.resume and not args.force
    smoke = args.smoke
    base_work_root = args.work_root.resolve()
    work_root = (base_work_root / "smoke") if smoke else base_work_root
    joint_root = work_root / "joint"
    output_dir = (work_root / "final") if smoke else Path("/workspace")
    candidate_dir = joint_root / "final"
    candidate_glb = candidate_dir / "campus_reconstructed.glb"
    candidate_report = candidate_dir / "reconstruction_report.json"
    candidate_validation = candidate_dir / "validation.json"
    final_glb = output_dir / "campus_reconstructed.glb"
    final_report = output_dir / "reconstruction_report.json"
    final_preview = output_dir / "campus_preview.png"
    validation_report = output_dir / "validation.json"
    model_path = base_work_root / "models" / "depth_anything_v2_small.onnx"
    max_frames = 6 if smoke else 60
    max_points = 60000 if smoke else 1200000
    poisson_depth = 9 if smoke else 10
    preview_size = (800, 500) if smoke else (1280, 800)
    commands: list[dict[str, str]] = []
    if resume and candidate_report.is_file():
        try:
            commands = read_json(candidate_report).get("pipeline", {}).get("commands", [])
        except Exception:
            commands = []
    stage_reports: dict[str, str] = {}

    def remember_command(stage: str, command: list[str]) -> None:
        commands[:] = [entry for entry in commands if entry.get("stage") != stage]
        commands.append({"stage": stage, "command": shlex.join(command)})

    selections: list[tuple[str, Path, Path]] = []
    for source, video in SOURCES:
        if not video.is_file():
            raise FileNotFoundError(video)
        source_root = joint_root / "sources" / source
        frames_dir = source_root / "frames"
        selection_path = frames_dir / "selection.json"
        command = [
            sys.executable, str(SCRIPT_DIR / "extract_frames.py"),
            "--video", str(video), "--out", str(frames_dir), "--source", source,
            "--max-frames", str(max_frames), "--max-dim", "1920", "--threads", str(args.threads),
        ]
        if not (resume and valid_selection(frames_dir, video)):
            run_stage(f"{source} extract", command, joint_root / "logs" / f"{source}_extract.log", env)
        remember_command(f"{source}_extract", command)
        selections.append((source, frames_dir, selection_path))
        stage_reports[f"{source}_frames"] = str(selection_path)

    joint_frames = joint_root / "frames"
    joint_manifest = joint_frames / "manifest.json"
    command = [
        sys.executable, str(SCRIPT_DIR / "prepare_joint_frames.py"),
        "--out", str(joint_frames), "--manifest", str(joint_manifest),
        "--threads", str(args.threads),
    ]
    for source, _, selection_path in selections:
        command.extend(["--source", source, "--selection", str(selection_path)])
    if not resume:
        command.append("--force")
    run_stage("joint frames", command, joint_root / "logs" / "joint_frames.log", env)
    remember_command("joint_frames", command)

    sparse_dir = joint_root / "sparse"
    sparse_report = sparse_dir / "report.json"
    command = [
        sys.executable, str(SCRIPT_DIR / "joint_reconstruct.py"),
        "--frames", str(joint_frames), "--out", str(sparse_dir),
        "--matching", "exhaustive", "--threads", str(args.threads),
    ]
    if resume:
        command.append("--resume")
    if smoke:
        command.append("--relaxed-gates")
    run_stage("joint sparse", command, joint_root / "logs" / "joint_sparse.log", env)
    remember_command("joint_sparse", command)
    stage_reports["joint_sparse"] = str(sparse_report)

    model_dir = sparse_dir / "sparse" / "0"
    if args.mesh_source == "sparse":
        mesh_dir = joint_root / "mesh"
        mesh_glb = mesh_dir / "reconstructed.glb"
        mesh_report = mesh_dir / "report.json"
        command = [
            sys.executable, str(SCRIPT_DIR / "mesh_sparse.py"),
            "--model", str(model_dir), "--out", str(mesh_glb),
            "--report", str(mesh_report), "--source", "joint",
            "--depth", str(poisson_depth), "--threads", str(args.threads),
        ]
        stage_name = "joint sparse mesh"
        log_name = "joint_sparse_mesh.log"
        mesh_ready = mesh_checkpoint_matches(mesh_glb, mesh_report, model_dir)
    else:
        mesh_dir = joint_root / "dense"
        mesh_glb = mesh_dir / "reconstructed.glb"
        mesh_report = mesh_dir / "report.json"
        command = [
            sys.executable, str(SCRIPT_DIR / "run_dense.py"),
            "--dense", str(model_dir), "--out", str(mesh_dir),
            "--source", "joint", "--views", str(joint_frames), "--model", str(model_path),
            "--max-points", str(max_points), "--poisson-depth", str(poisson_depth),
            "--threads", str(args.threads),
        ]
        if resume:
            command.append("--resume")
        stage_name = "joint dense"
        log_name = "joint_dense.log"
        mesh_ready = mesh_glb.is_file() and mesh_report.is_file() and mesh_glb.stat().st_mtime >= model_dir.joinpath("points3D.bin").stat().st_mtime
    if not (resume and mesh_ready):
        run_stage(stage_name, command, joint_root / "logs" / log_name, env)
    remember_command("joint_mesh", command)
    stage_reports["joint_mesh"] = str(mesh_report)

    aligned_glb = joint_root / "aligned.glb"
    alignment_report = joint_root / "alignment.json"
    command = [
        sys.executable, str(SCRIPT_DIR / "align_models.py"),
        "--input", str(mesh_glb), "--reference", str(DEFAULT_REFERENCE),
        "--out", str(aligned_glb), "--source", "joint", "--report", str(alignment_report),
        "--threads", str(args.threads),
    ]
    if not (resume and alignment_checkpoint_matches(aligned_glb, alignment_report, mesh_glb, DEFAULT_REFERENCE)):
        run_stage("joint align", command, joint_root / "logs" / "joint_align.log", env)
    remember_command("joint_align", command)
    stage_reports["joint_alignment"] = str(alignment_report)

    candidate_dir.mkdir(parents=True, exist_ok=True)
    atomic_copy(aligned_glb, candidate_glb)
    command = [
        sys.executable, str(SCRIPT_DIR / "validate_output.py"), str(candidate_glb),
        "--reference", str(DEFAULT_REFERENCE), "--report", str(candidate_validation),
        "--threads", str(args.threads),
    ]
    run_stage("validate", command, joint_root / "logs" / "validate.log", env)
    remember_command("validate", command)
    stage_reports["validation"] = str(candidate_validation)

    preview_dir = joint_root / "previews"
    preview_paths: dict[str, Path] = {}
    for view in ("isometric", "front", "side", "top"):
        preview_path = preview_dir / f"{view}.png"
        command = [
            sys.executable, str(SCRIPT_DIR / "render_preview.py"),
            "--input", str(candidate_glb), "--out", str(preview_path),
            "--width", str(preview_size[0]), "--height", str(preview_size[1]),
            "--view", view, "--threads", str(args.threads),
        ]
        if not (resume and preview_path.is_file() and preview_path.stat().st_mtime >= candidate_glb.stat().st_mtime):
            run_stage(f"preview {view}", command, joint_root / "logs" / f"preview_{view}.log", env)
        remember_command(f"preview_{view}", command)
        preview_paths[view] = preview_path

    sparse = read_json(sparse_report)
    mesh = read_json(mesh_report)
    alignment = read_json(alignment_report)
    validation = read_json(candidate_validation)
    source_videos = []
    for source, _, selection_path in selections:
        selection = read_json(selection_path)
        source_videos.append(
            {
                "source": source,
                "video": selection.get("video"),
                "sha256": selection.get("video_sha256"),
                "selection": selection_path,
            }
        )
    report = {
        "schema_version": 2,
        "status": "success",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "output": candidate_glb,
        "sha256": sha256_file(candidate_glb),
        "size_bytes": candidate_glb.stat().st_size,
        "source_count": len(SOURCES),
        "source_videos": source_videos,
        "sparse": sparse,
        "mesh": mesh,
        "alignment": alignment,
        "validation": validation,
        "pipeline": {
            "mode": "smoke" if smoke else "full",
            "threads": args.threads,
            "resume_enabled": resume,
            "max_frames_per_video": max_frames,
            "mesh_source": args.mesh_source,
            "max_dense_points": max_points,
            "poisson_depth": poisson_depth,
            "stage_reports": stage_reports,
            "commands": commands,
            "previews": {view: {"path": path, "sha256": sha256_file(path)} for view, path in preview_paths.items()},
            "published": False,
        },
    }
    write_json(candidate_report, report)

    if args.publish:
        rollback_dir = joint_root / "rollback" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        rollback_dir.mkdir(parents=True, exist_ok=True)
        destinations = (final_glb, final_report, final_preview, validation_report)
        previous = {destination: rollback_dir / destination.name for destination in destinations if destination.is_file()}
        for destination, rollback in previous.items():
            atomic_copy(destination, rollback)
        try:
            atomic_copy(candidate_glb, final_glb)
            published_validation = read_json(candidate_validation)
            published_validation["file"] = final_glb
            write_json(validation_report, published_validation)
            atomic_copy(preview_paths["isometric"], final_preview)
            report["output"] = final_glb
            report["validation"] = published_validation
            report["pipeline"]["published"] = True
            report["pipeline"]["previews"]["isometric"]["path"] = final_preview
            write_json(final_report, report)
        except Exception:
            for destination in destinations:
                rollback = previous.get(destination)
                if rollback is not None and rollback.is_file():
                    atomic_copy(rollback, destination)
                elif destination.is_file():
                    destination.unlink()
            raise
        print(f"\nPublished: {final_glb}")
        print(f"Report: {final_report}")
        print(f"Preview: {final_preview}")
    else:
        print(f"\nCandidate complete: {candidate_glb}")
        print(f"Report: {candidate_report}")
        print("Re-run with --publish after visual approval to replace the website model.")


if __name__ == "__main__":
    main()
