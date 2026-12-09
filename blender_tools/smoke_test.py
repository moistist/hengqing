"""Blender headless 冒烟测试：确认 glTF 导出器可用、能产出嵌入 PBR 的单文件 GLB。
兼容 Blender 4.x，不导入任何需要窗口上下文的模块。
"""
import bpy, sys, os, json, addon_utils

# --- 1. 确保 glTF 导出器已启用 ---
try:
    import io_scene_gltf2  # noqa: F401
    print("[OK] io_scene_gltf2 已在内置模块路径")
except ImportError:
    addon_utils.enable("io_scene_gltf2", default_set=True, persistent=True)
    print("[OK] 已 enable io_scene_gltf2")

print("[INFO] glTF ops 存在:", hasattr(bpy.ops.export_scene, "gltf"))
print("[INFO] numpy:", end=" ")
try:
    import numpy as np
    print(np.__version__)
except Exception as e:
    print("FAIL", e)

# --- 2. 清场 ---
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# --- 3. 造一个测试物体：斜面屋顶房子（带三角面）+ PBR 材质 ---
mesh = bpy.data.meshes.new("SmokeHouse")
verts = [
    (-5, 0, -5), (5, 0, -5), (5, 0, 5), (-5, 0, 5),   # 底
    (-5, 3, -5), (5, 3, -5), (5, 3, 5), (-5, 3, 5),   # 檐口
    (0, 6, -5), (0, 6, 5),                            # 屋脊
]
faces = [
    (0, 1, 2), (0, 2, 3),          # 底
    (0, 1, 5), (0, 5, 4),          # 北墙
    (2, 3, 7), (2, 7, 6),          # 南墙
    (1, 2, 6), (1, 6, 5),          # 东墙
    (3, 0, 4), (3, 4, 7),          # 西墙
    (4, 5, 9), (4, 9, 8),          # 北坡
    (6, 7, 8), (6, 8, 9),          # 南坡
]
mesh.from_pydata(verts, [], faces)
mesh.update()

obj = bpy.data.objects.new("SmokeHouse", mesh)
bpy.context.collection.objects.link(obj)

mat = bpy.data.materials.new("WarmBrick")
mat.use_nodes = True
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.62, 0.28, 0.18, 1.0)
bsdf.inputs["Roughness"].default_value = 0.72
bsdf.inputs["Metallic"].default_value = 0.0
obj.data.materials.append(mat)

# --- 4. 导出 GLB（单文件嵌入） ---
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_smoke.glb")
bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    use_selection=False,
    export_apply=True,       # 应用变换
    export_yup=True,         # Three.js 友好的 Y-up
    export_materials="EXPORT",
    export_normals=True,
    export_tangents=True,
    export_texcoords=True,
    export_cameras=False,
    export_lights=False,
)
print("[INFO] GLB size:", os.path.getsize(out), "bytes")

# --- 5. 校验 GLB 结构（JSON chunk） ---
with open(out, "rb") as f:
    data = f.read()
magic, ver, length = data[:4], int.from_bytes(data[4:8], "little"), int.from_bytes(data[8:12], "little")
assert magic == b"glTF", "magic 错误"
assert length == len(data), "长度字段不匹配"
off = 12
chunks = []
while off < len(data):
    clen = int.from_bytes(data[off:off + 4], "little")
    ctype = data[off + 4:off + 8].decode("ascii")
    chunks.append((ctype, clen))
    off += 8 + clen
js = json.loads(data[chunks[0][1] + 20:chunks[0][1] + 20 + chunks[0][1]].decode("utf-8")
                 if False else
                 data[12 + 8:12 + 8 + chunks[0][1]].decode("utf-8"))
print("[OK] GLB magic/version/len:", magic, ver, length, "==", len(data))
print("[OK] chunks:", chunks)
print("[OK] meshes:", len(js.get("meshes", [])), "materials:", len(js.get("materials", [])),
      "nodes:", len(js.get("nodes", [])), "images:", len(js.get("images", [])))
for m in js.get("materials", []):
    p = m.get("pbrMetallicRoughness", {})
    print("[OK] material:", m.get("name"), "baseColor:", p.get("baseColorFactor"),
          "rough:", p.get("roughnessFactor"), "metal:", p.get("metallicFactor"))

print("[DONE] smoke test passed")
