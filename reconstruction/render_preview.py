#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFont

from common import configure_threads, load_glb_scene


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render a deterministic CPU-only orthographic GLB preview.")
    parser.add_argument("--input", type=Path, default=Path("/workspace/campus_reconstructed.glb"))
    parser.add_argument("--out", type=Path, default=Path("/workspace/campus_preview.png"))
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--view", choices=("isometric", "front", "side", "top"), default="isometric")
    parser.add_argument("--threads", type=int, default=2)
    return parser.parse_args()


def normalized(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    if length < 1e-12:
        raise ValueError("Cannot normalize a zero vector")
    return vector / length


def material_color(geometry: trimesh.Trimesh) -> np.ndarray:
    visual = geometry.visual
    try:
        converted = visual.to_color()
        colors = np.asarray(converted.vertex_colors)
        if len(colors):
            return colors[:, :3].astype(np.float32).mean(axis=0) / 255.0
    except Exception:
        pass
    try:
        factor = np.asarray(visual.material.baseColorFactor, dtype=np.float32)
        return factor[:3]
    except Exception:
        return np.asarray([0.62, 0.68, 0.74], dtype=np.float32)


def gather_geometry(scene: trimesh.Scene) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    vertex_blocks: list[np.ndarray] = []
    face_blocks: list[np.ndarray] = []
    color_blocks: list[np.ndarray] = []
    offset = 0
    for node in scene.graph.nodes_geometry:
        transform, geometry_name = scene.graph[node]
        geometry = scene.geometry[geometry_name]
        vertices = np.asarray(geometry.vertices, dtype=np.float64)
        vertices = vertices @ np.asarray(transform, dtype=np.float64)[:3, :3].T + np.asarray(transform)[:3, 3]
        faces = np.asarray(geometry.faces, dtype=np.int64)
        if len(faces) == 0:
            continue
        face_colors = np.tile(material_color(geometry), (len(faces), 1))
        if geometry.visual.kind == "vertex":
            colors = np.asarray(geometry.visual.vertex_colors)
            if len(colors) == len(vertices):
                face_colors = colors[faces, :3].astype(np.float32).mean(axis=1) / 255.0
        elif geometry.visual.kind == "face":
            colors = np.asarray(geometry.visual.face_colors)
            if len(colors) == len(faces):
                face_colors = colors[:, :3].astype(np.float32) / 255.0
        vertex_blocks.append(vertices)
        face_blocks.append(faces + offset)
        color_blocks.append(face_colors.astype(np.float32))
        offset += len(vertices)
    if not vertex_blocks:
        raise RuntimeError("Scene has no renderable triangles")
    return np.concatenate(vertex_blocks), np.concatenate(face_blocks), np.concatenate(color_blocks)


def view_basis(view: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if view == "top":
        return (
            np.asarray([0.0, 1.0, 0.0], dtype=np.float64),
            np.asarray([1.0, 0.0, 0.0], dtype=np.float64),
            np.asarray([0.0, 0.0, -1.0], dtype=np.float64),
        )
    azimuth, elevation = {
        "isometric": (45.0, 28.0),
        "front": (0.0, 10.0),
        "side": (90.0, 10.0),
    }[view]
    azimuth = np.deg2rad(azimuth)
    elevation = np.deg2rad(elevation)
    eye = np.asarray(
        [np.cos(elevation) * np.sin(azimuth), np.sin(elevation), np.cos(elevation) * np.cos(azimuth)],
        dtype=np.float64,
    )
    right = normalized(np.cross(np.asarray([0.0, 1.0, 0.0]), eye))
    up = normalized(np.cross(eye, right))
    return eye, right, up


def render(vertices: np.ndarray, faces: np.ndarray, colors: np.ndarray, width: int, height: int, view: str) -> np.ndarray:
    eye, right, up = view_basis(view)
    projected_x = vertices @ right
    projected_y = vertices @ up
    projected_depth = vertices @ eye
    center_x = float((projected_x.min() + projected_x.max()) * 0.5)
    center_y = float((projected_y.min() + projected_y.max()) * 0.5)
    margin = 48
    scale = min((width - 2 * margin) / max(projected_x.max() - projected_x.min(), 1e-9), (height - 2 * margin) / max(projected_y.max() - projected_y.min(), 1e-9))
    screen_x = (projected_x - center_x) * scale + width * 0.5
    screen_y = (center_y - projected_y) * scale + height * 0.5
    screen = np.column_stack((screen_x, screen_y))

    top = np.asarray([0.91, 0.94, 0.97], dtype=np.float32)
    bottom = np.asarray([0.76, 0.82, 0.87], dtype=np.float32)
    blend = np.linspace(0, 1, height, dtype=np.float32)[:, None, None]
    image = np.broadcast_to(top[None, None, :] * (1 - blend) + bottom[None, None, :] * blend, (height, width, 3)).copy()
    depth_buffer = np.full((height, width), -np.inf, dtype=np.float32)
    light = normalized(np.asarray([-0.35, 0.82, 0.45], dtype=np.float64))

    for face, base_color in zip(faces, colors):
        points = screen[face]
        x0 = max(0, int(np.floor(points[:, 0].min())))
        x1 = min(width, int(np.ceil(points[:, 0].max())) + 1)
        y0 = max(0, int(np.floor(points[:, 1].min())))
        y1 = min(height, int(np.ceil(points[:, 1].max())) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        x_a, y_a = points[0]
        x_b, y_b = points[1]
        x_c, y_c = points[2]
        denominator = (y_b - y_c) * (x_a - x_c) + (x_c - x_b) * (y_a - y_c)
        if abs(denominator) < 1e-8:
            continue
        grid_y, grid_x = np.mgrid[y0:y1, x0:x1]
        weight_a = ((y_b - y_c) * (grid_x - x_c) + (x_c - x_b) * (grid_y - y_c)) / denominator
        weight_b = ((y_c - y_a) * (grid_x - x_c) + (x_a - x_c) * (grid_y - y_c)) / denominator
        weight_c = 1.0 - weight_a - weight_b
        mask = (weight_a >= -1e-6) & (weight_b >= -1e-6) & (weight_c >= -1e-6)
        if not mask.any():
            continue
        depth = (
            weight_a * projected_depth[face[0]]
            + weight_b * projected_depth[face[1]]
            + weight_c * projected_depth[face[2]]
        )
        mask &= depth > depth_buffer[y0:y1, x0:x1]
        if not mask.any():
            continue
        world_triangle = vertices[face]
        normal = np.cross(world_triangle[1] - world_triangle[0], world_triangle[2] - world_triangle[0])
        normal_length = float(np.linalg.norm(normal))
        shading = 0.72 if normal_length < 1e-12 else 0.46 + 0.54 * abs(float(np.dot(normal / normal_length, light)))
        shaded = np.clip(base_color * shading, 0, 1)
        region = image[y0:y1, x0:x1]
        region[mask] = shaded
        depth_buffer[y0:y1, x0:x1][mask] = depth[mask]
    return np.clip(image * 255.0, 0, 255).astype(np.uint8)


def main() -> None:
    args = parse_args()
    if args.width < 64 or args.height < 64:
        raise ValueError("Preview dimensions must be at least 64 pixels")
    configure_threads(args.threads)
    scene = load_glb_scene(args.input)
    vertices, faces, colors = gather_geometry(scene)
    image = render(vertices, faces, colors, args.width, args.height, args.view)
    pil_image = Image.fromarray(image, mode="RGB")
    draw = ImageDraw.Draw(pil_image, "RGBA")
    draw.rounded_rectangle((24, 22, 430, 94), radius=10, fill=(20, 34, 48, 190))
    try:
        title_font = ImageFont.load_default(size=25)
        detail_font = ImageFont.load_default(size=16)
    except TypeError:
        title_font = ImageFont.load_default()
        detail_font = title_font
    draw.text((40, 34), "Reconstructed campus", font=title_font, fill=(245, 249, 252, 255))
    draw.text(
        (40, 67),
        f"{len(scene.geometry)} meshes | {len(faces):,} triangles | CPU {args.view}",
        font=detail_font,
        fill=(203, 218, 229, 255),
    )
    draw.rounded_rectangle((24, args.height - 54, 430, args.height - 22), radius=8, fill=(20, 34, 48, 165))
    draw.text((40, args.height - 46), "Deterministic software rasterizer - no OpenGL/Blender", font=detail_font, fill=(220, 231, 239, 255))
    output_path = args.out.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    pil_image.save(output_path, format="PNG", optimize=False)
    print(f"Preview: {output_path} ({args.width}x{args.height})")


if __name__ == "__main__":
    main()
