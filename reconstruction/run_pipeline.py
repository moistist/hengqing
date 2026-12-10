#!/usr/bin/env python3
from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

from common import configure_threads, read_json, sha256_file, write_json

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REFERENCE = Path("/workspace/campus_v150.glb")
SOURCES = (
    ("v1", Path("/workspace/source_videos/VID20261129175931.mp4")),
    ("v2", Path("/workspace/source_videos/VID20261203175322.mp4")),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the two-video campus reconstruction pipeline sequentially.")
    parser.add_argument("--work-root", type=Path, default=Path("/tmp/campus_recon"))
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--force", action="store_true", help="Disable resume and recompute stages")
    parser.add_argument("--smoke", action="store_true", help="Use six views and small mesh settings under /tmp/campus_recon/smoke")
    parser.add_argument("--mesh-source", choices=("sparse", "dense"), default="sparse", help="Mesh source used for final alignment")
    return parser.parse_args()


def valid_selection(frames_dir: Path) -> bool:
    selection_path = frames_dir / "selection.json"
    if not selection_path.is_file():
        return False
    try:
        selection = read_json(selection_path)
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


def main() -> None:
    args = parse_args()
    if args.threads < 1:
        raise ValueError("--threads must be positive")
    env = configure_threads(args.threads)
    resume = args.resume and not args.force
    smoke = args.smoke
    work_root = (args.work_root.resolve() / "smoke") if smoke else args.work_root.resolve()
    output_dir = (work_root / "final") if smoke else Path("/workspace")
    final_glb = output_dir / "campus_reconstructed.glb"
    final_report = output_dir / "reconstruction_report.json"
    final_preview = output_dir / "campus_preview.png"
    validation_report = output_dir / "validation.json"
    model_path = args.work_root.resolve() / "models" / "depth_anything_v2_small.onnx"
    max_frames = 6 if smoke else 60
    max_points = 60000 if smoke else 1200000
    poisson_depth = 9 if smoke else 10
    preview_size = (800, 500) if smoke else (1280, 800)
    commands: list[dict[str, str]] = []
    if resume and final_report.is_file():
        try:
            commands = read_json(final_report).get("pipeline", {}).get("commands", [])
        except Exception:
            commands = []
    stage_reports: dict[str, str] = {}

    def remember_command(stage: str, command: list[str]) -> None:
        commands[:] = [entry for entry in commands if entry.get("stage") != stage]
        commands.append({"stage": stage, "command": shlex.join(command)})

    for source, video in SOURCES:
        if not video.is_file():
            raise FileNotFoundError(video)
        source_root = work_root / source
        frames_dir = source_root / "frames"
        selection_path = frames_dir / "selection.json"
        sparse_dir = source_root / "sparse"
        dense_dir = source_root / "dense"
        sparse_mesh_dir = source_root / "sparse_mesh"
        aligned_glb = source_root / "aligned.glb"
        alignment_report = source_root / "alignment.json"
        dense_glb = dense_dir / "reconstructed.glb"
        sparse_mesh_glb = sparse_mesh_dir / "reconstructed.glb"
        mesh_glb = sparse_mesh_glb if args.mesh_source == "sparse" else dense_glb
        mesh_report = (sparse_mesh_dir if args.mesh_source == "sparse" else dense_dir) / "report.json"

        command = [
            sys.executable, str(SCRIPT_DIR / "extract_frames.py"),
            "--video", str(video), "--out", str(frames_dir), "--source", source,
            "--max-frames", str(max_frames), "--max-dim", "1920", "--threads", str(args.threads),
        ]
        if not (resume and valid_selection(frames_dir)):
            run_stage(f"{source} extract", command, source_root / "extract.log", env)
        remember_command(f"{source}_extract", command)

        sparse_report = sparse_dir / "report.json"
        sparse_ready = (
            (sparse_dir / "sparse" / "0" / "points3D.bin").is_file()
            and sparse_report.is_file()
            and selection_path.is_file()
            and sparse_report.stat().st_mtime >= selection_path.stat().st_mtime
        )
        command = [
            sys.executable, str(SCRIPT_DIR / "sparse_reconstruct.py"),
            "--video", str(video), "--frames", str(frames_dir), "--out", str(sparse_dir),
            "--source", source, "--matching", "auto", "--threads", str(args.threads),
        ]
        if resume:
            command.append("--resume")
        if not (resume and sparse_ready):
            run_stage(f"{source} sparse", command, source_root / "sparse.log", env)
        remember_command(f"{source}_sparse", command)
        stage_reports[f"{source}_frames"] = str(selection_path)
        stage_reports[f"{source}_sparse"] = str(sparse_report)

        if args.mesh_source == "sparse":
            mesh_inputs = [
                selection_path,
                sparse_dir / "sparse" / "0" / "points3D.bin",
                sparse_dir / "sparse" / "0" / "images.bin",
                sparse_dir / "sparse" / "0" / "cameras.bin",
            ]
            command = [
                sys.executable, str(SCRIPT_DIR / "mesh_sparse.py"),
                "--model", str(sparse_dir / "sparse" / "0"), "--out", str(sparse_mesh_glb),
                "--report", str(mesh_report), "--source", source,
                "--depth", str(poisson_depth), "--threads", str(args.threads),
            ]
            stage_name = f"{source} sparse mesh"
            log_name = "sparse_mesh.log"
        else:
            mesh_inputs = [
                selection_path,
                sparse_dir / "sparse" / "0" / "points3D.bin",
                sparse_dir / "sparse" / "0" / "images.bin",
                sparse_dir / "sparse" / "0" / "cameras.bin",
            ]
            command = [
                sys.executable, str(SCRIPT_DIR / "run_dense.py"),
                "--dense", str(sparse_dir / "sparse" / "0"), "--out", str(dense_dir),
                "--source", source, "--views", str(frames_dir), "--model", str(model_path),
                "--max-points", str(max_points), "--poisson-depth", str(poisson_depth),
                "--threads", str(args.threads),
            ]
            if resume:
                command.append("--resume")
            stage_name = f"{source} dense"
            log_name = "dense.log"
        mesh_ready = (
            mesh_glb.is_file()
            and mesh_report.is_file()
            and all(path.is_file() for path in mesh_inputs)
            and mesh_glb.stat().st_mtime >= max(path.stat().st_mtime for path in mesh_inputs)
        )
        if not (resume and mesh_ready):
            run_stage(stage_name, command, source_root / log_name, env)
        remember_command(f"{source}_mesh", command)
        stage_reports[f"{source}_mesh"] = str(mesh_report)

        aligned_ready = (
            aligned_glb.is_file()
            and alignment_report.is_file()
            and mesh_glb.is_file()
            and aligned_glb.stat().st_mtime >= mesh_glb.stat().st_mtime
            and alignment_report.stat().st_mtime >= mesh_glb.stat().st_mtime
        )
        command = [
            sys.executable, str(SCRIPT_DIR / "align_models.py"),
            "--input", str(mesh_glb), "--reference", str(DEFAULT_REFERENCE),
            "--out", str(aligned_glb), "--source", source, "--report", str(alignment_report),
            "--threads", str(args.threads),
        ]
        if not (resume and aligned_ready):
            run_stage(f"{source} align", command, source_root / "align.log", env)
        remember_command(f"{source}_align", command)
        stage_reports[f"{source}_alignment"] = str(alignment_report)

    aligned_inputs = [str(work_root / source / "aligned.glb") for source, _ in SOURCES]
    combine_ready = (
        final_glb.is_file()
        and final_report.is_file()
        and all(Path(path).is_file() and Path(path).stat().st_mtime <= final_glb.stat().st_mtime for path in aligned_inputs)
    )
    command = [
        sys.executable, str(SCRIPT_DIR / "combine_reconstruction.py"),
        "--inputs", *aligned_inputs, "--sources", "v1", "v2",
        "--reference", str(DEFAULT_REFERENCE), "--out", str(final_glb),
        "--report", str(final_report), "--threads", str(args.threads),
    ]
    if not (resume and combine_ready):
        run_stage("combine", command, output_dir / "combine.log", env)
    remember_command("combine", command)

    command = [
        sys.executable, str(SCRIPT_DIR / "validate_output.py"), str(final_glb),
        "--report", str(validation_report), "--threads", str(args.threads),
    ]
    run_stage("validate", command, output_dir / "validate.log", env)
    remember_command("validate", command)

    preview_ready = final_preview.is_file() and final_preview.stat().st_mtime >= final_glb.stat().st_mtime
    command = [
        sys.executable, str(SCRIPT_DIR / "render_preview.py"),
        "--input", str(final_glb), "--out", str(final_preview),
        "--width", str(preview_size[0]), "--height", str(preview_size[1]),
        "--view", "isometric", "--threads", str(args.threads),
    ]
    if not (resume and preview_ready):
        run_stage("preview", command, output_dir / "preview.log", env)
    remember_command("preview", command)

    report = read_json(final_report)
    validation = read_json(validation_report)
    source_videos = []
    for source, video in SOURCES:
        sparse_report = read_json(work_root / source / "sparse" / "report.json")
        source_videos.append(
            {
                "source": source,
                "video": video,
                "sha256": sparse_report.get("video_sha256"),
                "selection": work_root / source / "frames" / "selection.json",
            }
        )
    report["pipeline"] = {
        "mode": "smoke" if smoke else "full",
        "threads": args.threads,
        "resume_enabled": resume,
        "max_frames_per_video": max_frames,
        "mesh_source": args.mesh_source,
        "max_dense_points": max_points,
        "poisson_depth": poisson_depth,
        "stage_reports": stage_reports,
        "source_videos": source_videos,
        "commands": commands,
        "validation": {
            "status": validation.get("status"),
            "report": validation_report,
            "sha256": validation.get("sha256"),
        },
        "preview": {
            "path": final_preview,
            "sha256": sha256_file(final_preview),
            "width": preview_size[0],
            "height": preview_size[1],
        },
    }
    write_json(final_report, report)
    print(f"\nPipeline complete: {final_glb}")
    print(f"Report: {final_report}")
    print(f"Preview: {final_preview}")


if __name__ == "__main__":
    main()
