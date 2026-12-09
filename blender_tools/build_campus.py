"""build_campus —— 澳琴大学城第一期校区：Blender 建模 → 自检 → 导出 GLB。

用法：
  blender --background --factory-startup --python build_campus.py

产出：
  output/hengqin_campus_v150.glb   单文件 GLB，17 栋建筑各为一个顶层节点
"""
import bpy
import bmesh
import math
import os
import sys
import json
import random
import faulthandler
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_PROGRESS = os.path.join(HERE, "progress.log")


def _log(*a):
    """打印 + 立即 flush + 落盘进度文件（headless 下 stdout 会被缓冲，必须显式 flush）。"""
    msg = " ".join(str(x) for x in a)
    print(msg)
    sys.stdout.flush()
    try:
        with open(_PROGRESS, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
            f.flush()
    except Exception:
        pass

import bpylib as L
import campus_builders as CB
from campus_builders import PartBuilder, _new_mesh, hexcol, PAL

OUT_DIR = os.path.join(HERE, "output")
GLB_PATH = os.path.join(OUT_DIR, "hengqin_campus_v150.glb")
REPORT_PATH = os.path.join(OUT_DIR, "build_report.json")

# ---------------------------------------------------------------------------
# 建筑参数表 —— 与 index.html 的 PARAMS 逐项一致（唯一真源）
# ---------------------------------------------------------------------------
K = 0.414
def WX(px): return (px - 512) * K
def WZ(py): return (py - 563) * K
def WN(s):  return s * K

TOWERS = [
    dict(id="6#", x=WX(211), z=WZ(474), w=WN(110), d=WN(140), h=80, style="pixel"),
    dict(id="3#", x=WX(450), z=WZ(400), w=WN(104), d=WN(76),  h=90, style="glass"),
    dict(id="1#", x=WX(759), z=WZ(402), w=WN(98),  d=WN(84),  h=72, style="pixel"),
    dict(id="7#", x=WX(242), z=WZ(639), w=WN(116), d=WN(146), h=88, style="pixel"),
]

LOWS = [
    dict(id="8#", x=-34.6, z=45.5, w=80.4, d=46.0, h=13, kind="purple", gables=5, arcade=True,
         wall="white", roof="wine",
         poly=[[-40.2, -13.5], [7.8, -13.5], [7.8, -34.5], [40.2, -34.5], [40.2, 21.5], [-40.2, 21.5]],
         # L 形拆两翼，各自独立出坡（否则会盖出一整块巨型屋面）
         wings=[(-40.2, 40.2, -13.5, 21.5), (7.8, 40.2, -34.5, -13.56)]),
    dict(id="9#", x=-45.2, z=16.7, w=49.7, d=20.7, h=13, kind="purple", gables=4, arcade=False,
         rotY=math.pi / 2, wall="white", roof="slateB", fachwerk=True, gableFront=True),
    dict(id="13#", x=65.8, z=-19.6, w=71.2, d=24.8, h=14, kind="grayD", gables=4, arcade=False,
         wall="white", roof="slateD"),
    dict(id="15#", x=45.6, z=4.1, w=20.7, d=28.2, h=13, kind="gray", gables=0, arcade=False,
         wall="white", roof="gray", hip=True),
    dict(id="14#", x=100.8, z=4.1, w=21.5, d=28.2, h=13, kind="green", gables=0, arcade=False,
         roof="green", hip=True),
    dict(id="10#", x=-43.6, z=-8.7, w=48.8, d=24.0, h=17, kind="orange", gables=4, arcade=False,
         wall="white", roof="orange"),
    dict(id="11#", x=-44.8, z=-36.9, w=51.3, d=20.7, h=15, kind="green", gables=4, arcade=False,
         wall="white", roof="slateB", fachwerk=True, gableFront=True),
    dict(id="12#", x=8.2, z=-39.0, w=38.1, d=26.5, h=13, kind="orange", gables=2, arcade=False,
         wall="white", roof="orange"),
    dict(id="5#", x=-105.1, z=-81.7, w=31.5, d=29.8, h=10, kind="gray", gables=1, arcade=False,
         wall="white", roof="dark"),
    dict(id="4#", x=-74.0, z=-67.6, w=14.9, d=14.9, h=14, kind="white", gables=0, arcade=False),
    dict(id="2#", x=17.7, z=-64.6, w=62.9, d=14.9, h=10, kind="blue", gables=0, arcade=False,
         wall="white", roof="blue", hip=True),
]

GALLERY = dict(id="16#", x=17.7, z=42.9, w=19.9, d=30.6, h=12)
COURTYARD = dict(id="17#", x=82.6, z=42.9, w=71.2, d=33.9, h=14, ring=10)


# ---------------------------------------------------------------------------
# 材质库
# ---------------------------------------------------------------------------
MATERIALS = {}

# 材质粗糙度/金属度表：贴合实景观感
MAT_SPEC = {
    "wallWhite":    dict(rough=0.82, metal=0.0),
    "wallGray":     dict(rough=0.85, metal=0.0),
    "wallBlue":     dict(rough=0.80, metal=0.0),
    "brick":        dict(rough=0.90, metal=0.0),
    "brickDark":    dict(rough=0.92, metal=0.0),
    "timber":       dict(rough=0.88, metal=0.0),
    "timberLight":  dict(rough=0.88, metal=0.0),
    "concrete":     dict(rough=0.88, metal=0.0),
    "stone":        dict(rough=0.86, metal=0.0),
    "roofOrange":   dict(rough=0.84, metal=0.0),
    "roofWine":     dict(rough=0.84, metal=0.0),
    "roofSlate":    dict(rough=0.78, metal=0.0),
    "roofSlateB":   dict(rough=0.76, metal=0.0),
    "roofSlateD":   dict(rough=0.80, metal=0.0),
    "roofGreen":    dict(rough=0.82, metal=0.0),
    "roofGray":     dict(rough=0.82, metal=0.0),
    "roofGrayD":    dict(rough=0.82, metal=0.0),
    "roofBlue":     dict(rough=0.74, metal=0.0),
    "roofPurple":   dict(rough=0.84, metal=0.0),
    "mullion":      dict(rough=0.48, metal=0.10),
    "slab":         dict(rough=0.72, metal=0.0),
    "spandrel":     dict(rough=0.55, metal=0.05),
    "spandrelWarm": dict(rough=0.68, metal=0.0),
    "glassBlue":    dict(rough=0.24, metal=0.10),
    "glassTeal":    dict(rough=0.22, metal=0.10),
    "glassDeep":    dict(rough=0.26, metal=0.10),
    "glassGray":    dict(rough=0.25, metal=0.10),
    "windowDark":   dict(rough=0.25, metal=0.15),
    "lawn":         dict(rough=0.95, metal=0.0),
    "leafA":        dict(rough=0.95, metal=0.0),
    "leafB":        dict(rough=0.95, metal=0.0),
    "trunk":        dict(rough=0.95, metal=0.0),
    "metal":        dict(rough=0.34, metal=0.85),
    "gold":         dict(rough=0.38, metal=0.80),
}


TEX_DIR = os.path.join(HERE, "textures")

# 材质 → (baseColor 图名, 法线/粗糙度族, 贴图覆盖米数, 起伏高度米)
#
# 贴图覆盖米数决定「贴图密度」：一张 1024px 的图铺多少米，直接决定了砖是 20cm 还是 2m。
# 起伏高度米 × 分辨率 / 覆盖米数 = 法线强度（把归一化坡度还原成真实斜率）。
TEX_PBR = {
    "wallWhite":   ("stucco",     "stucco",  3.5, 0.010),
    "white":       ("white",      "stucco",  2.4, 0.008),
    "wallGray":    ("wallGray",   "stucco",  3.5, 0.010),
    "wallBlue":    ("wallBlue",   "stucco",  3.5, 0.010),
    "brick":       ("brick",      "brick",   1.8, 0.022),
    "brickDark":   ("brickDark",  "brick",   1.8, 0.022),
    "timber":      ("timber",     "timber",  1.2, 0.008),
    "timberLight": ("timberLight", "timber", 1.2, 0.008),
    "concrete":    ("concrete",   "stone",   2.0, 0.014),
    "stone":       ("stone",      "stone",   2.0, 0.014),
    "slab":        ("concrete",   "stone",   2.4, 0.010),
    "roofOrange":  ("roofOrange", "roofTile", 3.0, 0.030),
    "roofWine":    ("roofWine",   "roofTile", 3.0, 0.030),
    "roofSlate":   ("roofSlate",  "roofTile", 3.0, 0.030),
    "roofSlateB":  ("roofSlateB", "roofTile", 3.0, 0.030),
    "roofSlateD":  ("roofSlateD", "roofTile", 3.0, 0.030),
    "roofGreen":   ("roofGreen",  "roofTile", 3.0, 0.030),
    "roofGray":    ("roofGray",   "roofTile", 3.0, 0.030),
    "roofGrayD":   ("roofGrayD",  "roofTile", 3.0, 0.030),
    "roofBlue":    ("roofBlue",   "roofTile", 3.0, 0.030),
    "roofPurple":  ("roofPurple", "roofTile", 3.0, 0.030),
    "mullion":     ("mullion",    "metal",   1.0, 0.003),
    "spandrel":    ("spandrel",   "metal",   1.2, 0.003),
    "spandrelWarm":("spandrelWarm","metal",  1.2, 0.003),
    "metal":       ("metal",      "metal",   1.0, 0.003),
    "gold":        ("gold",       "metal",   1.0, 0.003),
    "glassBlue":   ("glassBlue",  "glass",   6.0, 0.010),
    "glassTeal":   ("glassTeal",  "glass",   6.0, 0.010),
    "glassDeep":   ("glassDeep",  "glass",   6.0, 0.010),
    "glassGray":   ("glassGray",  "glass",   6.0, 0.010),
    "windowDark":  ("window",     "window",  2.4, 0.006),
    "lawn":        ("lawn",       "lawn",    3.0, 0.022),
    "leafA":       ("leafA",      "foliage", 1.0, 0.030),
    "leafB":       ("leafB",      "foliage", 1.0, 0.030),
    "trunk":       ("bark",       "bark",    0.8, 0.015),
}

# 贴图族 → 分辨率（用于算法线强度）
FAM_RES = {
    "stucco": 1024, "brick": 512, "roofTile": 1024, "glass": 1024,
    "window": 512, "timber": 512, "stone": 512, "lawn": 512,
    "paving": 1024, "asphalt": 512, "metal": 512, "foliage": 512,
    "bark": 512, "water": 512,
}

PBR_DIR = os.path.join(HERE, "textures_pbr")


def mats(key):
    """按需创建并缓存材质；命中 PBR 贴图表则挂上 baseColor / 法线 / 粗糙度三件套。"""
    if key in MATERIALS:
        return MATERIALS[key]
    hexv = PAL.get(key, "cccccc")
    sp = MAT_SPEC.get(key, dict(rough=0.85, metal=0.0))
    spec = TEX_PBR.get(key)
    if spec:
        bc_name, fam, tile_m, height_m = spec
        res = FAM_RES.get(fam, 512)
        # 法线强度：起伏高度(米) ÷ 每像素米数
        nstr = height_m * res / max(tile_m, 0.01)
        m = L.new_pbr_material(
            key, hexcol(hexv), sp["rough"], sp["metal"],
            bc_path=os.path.join(PBR_DIR, f"{bc_name}_bc.jpg"),
            nrm_path=os.path.join(PBR_DIR, f"{fam}_nrm.png"),
            rgh_path=os.path.join(PBR_DIR, f"{fam}_rgh.png"),
            uv_scale=1.0 / max(tile_m, 0.01),
            normal_strength=nstr,
        )
    else:
        m = L.new_material(key, hexcol(hexv), sp["rough"], sp["metal"])
    # 顶点脏化（COLOR_0）：导出器要求材质真正引用了 Vertex Color 节点，否则会丢弃
    L.enable_vertex_color(m, hexcol(hexv))
    MATERIALS[key] = m
    return m


# ---------------------------------------------------------------------------
# 装配
# ---------------------------------------------------------------------------
def make_group(bid, objs, x, z, rot_y=0.0):
    """把一栋建筑的所有网格挂到一个名为 BLD_<id> 的空物体下。

    站点 (x, z) → Blender (x, −z, 0)；站点 rotY → Blender rotZ（符号同向）。
    """
    empty = bpy.data.objects.new(f"BLD_{bid}", None)
    empty["bid"] = bid          # 写进 glTF extras，Three.js 侧按 userData.bid 识别
    empty.empty_display_type = 'PLAIN_AXES'
    empty.empty_display_size = 3.0
    bpy.context.scene.collection.objects.link(empty)
    empty.location = (x, -z, 0.0)
    # 旋转**不烘进 GLB**：站点 applyTransform 会在运行时写 obj.rotation.y = param.rotY，
    # 若这里再烘一次，9# 会被转两遍。几何按未旋转的局部坐标系导出。
    empty.rotation_euler = (0.0, 0.0, 0.0)
    for o in objs:
        o.parent = empty
        o.matrix_parent_inverse.identity()
        o.location = (0, 0, 0)
        o.rotation_euler = (0, 0, 0)
        o.scale = (1, 1, 1)
    return empty


def main():
    faulthandler.dump_traceback_later(420, exit=True)
    _T0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    L.reset_scene()
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.length_unit = 'METERS'

    groups = []
    all_meshes = []

    _log("=" * 70)
    _log("[1/6] 建模：4 栋塔楼")
    for i, t in enumerate(TOWERS):
        _t = time.time()
        objs = CB.build_tower(t, mats, None, seed=100 + i, conv=CB.site_to_blender)
        _log(f"      build {t['id']} {time.time()-_t:.2f}s")
        g = make_group(t["id"], objs, t["x"], t["z"], t.get("rotY", 0.0))
        groups.append(g); all_meshes += objs
        _log(f"    {t['id']}  w={t['w']:.1f} d={t['d']:.1f} h={t['h']:.0f}  "
              f"pos=({t['x']:.1f}, {t['z']:.1f})  parts={len(objs)}")

    _log("=" * 70)
    _log("[2/6] 建模：低层建筑群")
    for i, b in enumerate(LOWS):
        _t = time.time()
        objs = CB.build_lowrise(b, mats, None, seed=200 + i, conv=CB.site_to_blender)
        _log(f"      build {b['id']} {time.time()-_t:.2f}s")
        g = make_group(b["id"], objs, b["x"], b["z"], b.get("rotY", 0.0))
        groups.append(g); all_meshes += objs
        _log(f"    {b['id']}  {b['w']:.1f}×{b['d']:.1f}×{b['h']:.0f}  "
              f"roof={b.get('roof', b.get('kind'))}  parts={len(objs)}")

    _log("=" * 70)
    _log("[3/6] 建模：16# 校史馆 / 17# 围合院落")
    objs = CB.build_gallery(GALLERY, mats, None, conv=CB.site_to_blender)
    groups.append(make_group(GALLERY["id"], objs, GALLERY["x"], GALLERY["z"]))
    all_meshes += objs
    _log(f"    16#  parts={len(objs)}")

    objs = CB.build_courtyard(COURTYARD, mats, None, conv=CB.site_to_blender)
    groups.append(make_group(COURTYARD["id"], objs, COURTYARD["x"], COURTYARD["z"]))
    all_meshes += objs
    _log(f"    17#  parts={len(objs)}")

    assert len(groups) == 17, f"期望 17 栋，实际 {len(groups)}"

    _log("=" * 70)
    _log("[4/6] 几何清理（焊接 + 三角化）")
    for ob in all_meshes:
        _t = time.time()
        L.merge_doubles(ob, dist=0.0008)
        L.triangulate(ob)
        _log(f"      clean {ob.name} {time.time()-_t:.2f}s")

    _log("=" * 70)
    _log("[4b/6] 顶点脏化烘焙（GTA 式 baked dirt → COLOR_0）")
    _nv, _st = L.bake_vertex_dirt(all_meshes, ground_z=0.0,
                                  base_strength=0.46, base_h=3.4,
                                  roof_boost=0.13, soffit=0.24)
    _log(f"    顶点 { _nv } 个，脏化强度样本 {_st[:5]}")

    _log("=" * 70)
    _log("[4c/6] 世界尺度 UV 重算（1 UV 单位 = 1 米）")
    _nuv = 0
    _sample = []
    for g in groups:
        _nuv += L.bake_world_uv(list(g.children), origin=(g.location.x, g.location.y, g.location.z))
        for ch in g.children:
            if len(_sample) < 6 and ch.type == 'MESH' and ch.name.startswith(('10#_roof', '8#_roof', '10#_wall')):
                _sample.append((ch.name, [round(v, 3) for v in ch.scale],
                                round(ch.matrix_world.to_scale().x, 3)))
    _log(f"    重算面数 {_nuv}")
    _log(f"    缩放样本 { _sample }")

    _log("=" * 70)
    _log("[5/6] 几何自检")
    report = L.check_geometry(all_meshes)
    _log("-" * 60)
    _log(json.dumps({k: v for k, v in report.items() if k != "issues"},
                    ensure_ascii=False, indent=2))
    if report["issues"]:
        _log("  问题对象：")
        for it in report["issues"]:
            _log("   " + json.dumps(it, ensure_ascii=False))

    _log("=" * 70)
    _log("[UV 探针] Blender 内存里的 UV 实际值")
    for ob in all_meshes:
        if ob.name in ("6#_glassBlue", "6#_mullion", "10#_roofOrange"):
            if not ob.data.uv_layers:
                _log(f"    {ob.name}: 无 UV 层")
                continue
            vals = [d.uv for d in ob.data.uv_layers[0].data]
            us = [v[0] for v in vals]; vs = [v[1] for v in vals]
            _log(f"    {ob.name}: n={len(vals)} u[{min(us):8.3f},{max(us):8.3f}] "
                 f"v[{min(vs):8.3f},{max(vs):8.3f}] 前4={vals[:4]}")

    _log("=" * 70)
    _log("[6/6] 导出 GLB")
    # 只导出建筑组（空物体 + 其子网格）
    export_objs = list(groups)
    for g in groups:
        export_objs += list(g.children)
    L.export_glb(export_objs, GLB_PATH, name="HengqinCampus")
    info = L.inspect_glb(GLB_PATH)

    # 每个建筑组的包围盒（校验落地 + 定位异常）
    group_boxes = {}
    for g in groups:
        xs, ys, zs = [], [], []
        for ch in g.children:
            if ch.type != "MESH":
                continue
            for v in ch.data.vertices:
                wv = ch.matrix_world @ v.co
                xs.append(wv.x); ys.append(wv.y); zs.append(wv.z)
        if xs:
            group_boxes[g.name] = {
                "x": [round(min(xs), 2), round(max(xs), 2)],
                "y": [round(min(ys), 2), round(max(ys), 2)],
                "z": [round(min(zs), 2), round(max(zs), 2)],
            }
    for k, v in sorted(group_boxes.items()):
        _log(f"    bbox {k:8s} x={v['x']} y={v['y']} z={v['z']}")

    summary = {
        "buildings": len(groups),
        "meshes": len(all_meshes),
        "materials": len(MATERIALS),
        "geometry_check": {k: v for k, v in report.items() if k != "issues"},
        "geometry_issues": report["issues"],
        "glb": info,
        "group_boxes": group_boxes,
    }
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    _log("[REPORT] " + REPORT_PATH)
    _log("=" * 70)
    _log("[DONE] 建模完成")


main()
