"""campus_builders —— 澳琴大学城第一期校区建筑几何工厂（Blender 4.x headless）

设计基准：5 张实拍/效果图 + v1.42 网站既有体量方案
  · 塔楼：8 边「帆形」平面（4 条外凸主立面 + 4 个倒角转角），顶部内收 + 顶边下凹
    —— 与网站 buildTowerSail 的平面方案一致，但把贴图细节升级为**真几何**：
    竖向窗棂鳍片、逐层实体层间板、女儿墙、屋顶花园（草地+乔木+灌木）、
    屋顶设备房、桅杆。
  · 低层：英式学院风 —— 抹灰白墙 + 砖砌勒脚 + 陡坡瓦顶（陶土红 / 青灰石板）
    + 成排老虎窗 + 砖烟囱 + 半木构山墙 + 拱廊木柱 + 窗套窗台窗楣。

坐标系：Blender Z-up。站点约定 +X=东 / −Z=北 / +Y=上，
故站点 (x, z) → Blender (x, −z, 0)，且站点 rotY → Blender rotZ（符号同向）。
"""

import math
import bpy
import bmesh
from mathutils import Vector

TAU = math.pi * 2.0


def site_to_blender(v):
    """站点系 (X, 水平, 高度) → Blender (X, −水平, 高度)。

    站点约定：+X=东、−Z=北、+Y=上；Blender 是 Z-up 且 X 向东，
    所以站点 +Z（南）对应 Blender −Y。
    """
    return (v[0], -v[1], v[2])


# ---------------------------------------------------------------------------
# 颜色：与 index.html 的 C.* / MAT.* 对齐（sRGB hex → 线性 RGB）
# ---------------------------------------------------------------------------

def srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hexcol(h):
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b))


# 站点调色板（十六进制，与 index.html 一致）
PAL = {
    "wallWhite":   "eceae2",
    "wallGray":    "dcd8ce",
    "brick":       "9c5b43",
    "brickDark":   "7d4634",
    "timber":      "4a382a",
    "timberLight": "6b5138",
    "concrete":    "8b8d8a",
    "stone":       "c6c2b6",
    "roofOrange":  "bc4f2e",
    "roofWine":    "7c332c",
    "roofSlate":   "655f58",
    "roofSlateB":  "8497ad",
    "roofSlateD":  "5c6570",
    "roofGreen":   "66794a",
    "roofGray":    "756d63",
    "roofGrayD":   "605a51",
    "roofBlue":    "eef4f8",
    "roofPurple":  "7c332c",
    "mullion":     "9d988c",
    "slab":        "c9cfd4",
    "spandrel":    "78838b",
    "spandrelWarm": "a8503a",
    "glassBlue":   "4a6e80",
    "glassTeal":   "3c7294",
    "glassDeep":   "4c6d78",
    "glassGray":   "6e858e",
    "windowDark":  "33454e",
    "lawn":        "6f8f3f",
    "leafA":       "4f7f3a",
    "leafB":       "3f6b32",
    "trunk":       "6a5240",
    "metal":       "8d9298",
    "gold":        "c8a558",
}

# 四塔立面方案（依据实拍 + 实体沙盘 + 官网效果图）
TOWER_SCHEME = {
    # id : (玻璃色, 层间板色, 暖色腰板层间隔层(0=无), 竖梃色)
    "6#": ("glassBlue", "spandrel", 0, "mullion"),
    "3#": ("glassTeal", "spandrel", 0, "mullion"),
    "1#": ("glassGray", "spandrel", 4, "mullion"),
    "7#": ("glassDeep", "spandrel", 4, "mullion"),
}


# 每个材质的贴图重复密度（米）。1.0 = 一个贴图覆盖 1 m。
UV_SCALE = {
    "wallWhite": 2.5, "wallGray": 2.5,
    "roofOrange": 3.0, "roofWine": 3.0, "roofSlate": 3.0, "roofSlateB": 3.0,
    "roofSlateD": 3.0, "roofGreen": 3.0, "roofGray": 3.0, "roofGrayD": 3.0,
    "roofBlue": 3.0, "roofPurple": 3.0,
    "brick": 1.6, "brickDark": 1.6, "stone": 2.0, "concrete": 2.0,
    "timber": 1.2, "timberLight": 1.2,
}


# ---------------------------------------------------------------------------
# 低层几何工厂
# ---------------------------------------------------------------------------

def _planar_uv(verts, faces, scale=1.0):
    """按面主法线轴做世界平面投影 UV（scale = 一个贴图重复覆盖的米数）。"""
    import mathutils
    uvs = []
    for f in faces:
        p0 = mathutils.Vector(verts[f[0]])
        p1 = mathutils.Vector(verts[f[1]])
        p2 = mathutils.Vector(verts[f[2]])
        n = (p1 - p0).cross(p2 - p0)
        if n.length < 1e-12:
            uvs.append([(0.0, 0.0)] * len(f))
            continue
        n.normalize()
        ax = max(range(3), key=lambda i: abs(n[i]))
        out = []
        for vi in f:
            x, y, z = verts[vi]
            if ax == 0:
                u, w = y, z
            elif ax == 1:
                u, w = x, z
            else:
                u, w = x, y
            out.append((u / scale, w / scale))
        uvs.append(out)
    return uvs


def _new_mesh(name, verts, faces, mats=None, face_mats=None, collection=None, uvs=None):
    # 防线：小于 3 顶点的面是非法多边形，会让三角化 / 焊接算子死循环
    bad = sum(1 for f in faces if len(f) < 3)
    if bad:
        print(f"    [WARN] {name}: 丢弃 {bad} 个非法面(<3 顶点)")
        faces = [f for f in faces if len(f) >= 3]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()

    # ⚠️ UV 必须在这里（from_pydata 之后、bmesh 归一化之前）赋值。
    # bmesh.ops.recalc_face_normals 可能翻转面的环绕从而改变面/环的顺序，
    # 若在 bmesh 之后才按 polygons 顺序写 UV，会整体错位（实测 v 被翻成 1-v）。
    if uvs:
        uv_layer = me.uv_layers.new(name="UVMap")
        for fi, poly in enumerate(me.polygons):
            fu = uvs[fi] if fi < len(uvs) else [(0.0, 0.0)] * len(poly.loop_indices)
            for k, li in enumerate(poly.loop_indices):
                if k < len(fu):
                    uv_layer.data[li].uv = fu[k]

    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    if mats:
        for m in mats:
            me.materials.append(m)
    if face_mats:
        for poly, mi in zip(me.polygons, face_mats):
            poly.material_index = mi
    me.update()
    obj = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(obj)
    return obj


def _box_verts(cx, cy, cz, sx, sy, sz):
    hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
    v = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, f


class PartBuilder:
    """按材质分组累积几何，最后每种材质合并成一个 mesh（控制 draw call）。

    内部统一使用**站点系**分量顺序 (X, 水平偏移, 高度)；
    conv 负责把它转到 Blender 坐标系 (X, −水平, 高度)。
    """

    def __init__(self, conv=None):
        self.groups = {}   # mat_name -> [verts, faces, uvs, has_uv]
        self.conv = conv

    def add(self, mat_name, verts, faces, uvs=None):
        if self.conv is not None:
            verts = [self.conv(v) for v in verts]
        g = self.groups.get(mat_name)
        if g is None:
            g = [[], [], [], False]
            self.groups[mat_name] = g
        base = len(g[0])
        g[0].extend(verts)
        g[1].extend([tuple(base + i for i in f) for f in faces])
        if uvs is not None:
            g[3] = True
            g[2].extend(uvs)
        else:
            g[2].extend([[(0.0, 0.0)] * len(f) for f in faces])

    def add_box(self, mat_name, cx, cy, cz, sx, sy, sz):
        v, f = _box_verts(cx, cy, cz, sx, sy, sz)
        self.add(mat_name, v, f)

    def add_prism(self, mat_name, footprint, z0, z1):
        """footprint: [(x,y), ...] 逆时针；沿 Z 从 z0 拉到 z1。"""
        n = len(footprint)
        verts = [(p[0], p[1], z0) for p in footprint] + [(p[0], p[1], z1) for p in footprint]
        faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, j + n, i + n))
        self.add(mat_name, verts, faces)

    def add_gable_roof(self, mat_name, cx, cy, z_eave, w, d, rise, ridge_axis="x", overhang=0.6):
        hw, hd = w / 2.0 + overhang, d / 2.0 + overhang
        if ridge_axis == "x":
            verts = [
                (cx - hw, cy - hd, z_eave), (cx + hw, cy - hd, z_eave),
                (cx + hw, cy + hd, z_eave), (cx - hw, cy + hd, z_eave),
                (cx - hw, cy, z_eave + rise), (cx + hw, cy, z_eave + rise),
            ]
            faces = [(0, 3, 2, 1), (0, 1, 5, 4), (3, 4, 5, 2), (0, 3, 4), (1, 5, 2)]
        else:
            verts = [
                (cx - hw, cy - hd, z_eave), (cx + hw, cy - hd, z_eave),
                (cx + hw, cy + hd, z_eave), (cx - hw, cy + hd, z_eave),
                (cx, cy - hd, z_eave + rise), (cx, cy + hd, z_eave + rise),
            ]
            faces = [(0, 3, 2, 1), (0, 1, 4), (3, 5, 2), (0, 4, 5, 3), (1, 2, 5, 4)]
        self.add(mat_name, verts, faces)

    def add_hip_roof(self, mat_name, cx, cy, z_eave, w, d, rise, overhang=0.5, ridge_ratio=0.45):
        hw, hd = w / 2.0 + overhang, d / 2.0 + overhang
        rw, rd = hw * ridge_ratio, hd * ridge_ratio
        verts = [
            (cx - hw, cy - hd, z_eave), (cx + hw, cy - hd, z_eave),
            (cx + hw, cy + hd, z_eave), (cx - hw, cy + hd, z_eave),
            (cx - rw, cy - rd, z_eave + rise), (cx + rw, cy - rd, z_eave + rise),
            (cx + rw, cy + rd, z_eave + rise), (cx - rw, cy + rd, z_eave + rise),
        ]
        faces = [(0, 3, 2, 1), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
        self.add(mat_name, verts, faces)

    def build(self, name, material_lookup, collection=None, uv_scale=None):
        objs = []
        for mat_name, g in self.groups.items():
            verts, faces, uvs, has_uv = g
            if not faces:
                continue
            mat = material_lookup(mat_name)
            if not has_uv:
                sc = UV_SCALE.get(mat_name, uv_scale or 1.0)
                uvs = _planar_uv(verts, faces, sc)
            objs.append(_new_mesh(f"{name}_{mat_name}", verts, faces, [mat], None,
                                  collection, uvs))
        return objs


# ---------------------------------------------------------------------------
# 塔楼：帆形平面 + 真几何窗棂 / 层间板 / 屋顶花园
# ---------------------------------------------------------------------------

def _tower_ring(w, d, h, corner=2.2, bow=0.052, seg=8, taper=0.968, sag=0.085):
    """生成 8 边帆形环。返回 (points, faces_meta)。

    points: [{x, z, nx, nz, ty}]  ty = 该点顶边高度（主立面中部下凹）
    """
    ax, az = w / 2.0 - corner, d / 2.0 - corner
    bowZ = (w - 2 * corner) * bow
    bowX = (d - 2 * corner) * bow
    faces = []

    def mk(x0, z0, x1, z1, nx, nz, b, main):
        dx, dz = x1 - x0, z1 - z0
        L = math.hypot(dx, dz)
        s = L * sag if main else 0.0
        pts = []
        for i in range(seg + 1 if main else 2):
            u = i / (seg if main else 1)
            off = b * 4 * u * (1 - u)
            pts.append({
                "x": x0 + dx * u + nx * off, "z": z0 + dz * u + nz * off,
                "nx": nx, "nz": nz, "u": u, "s": L * u,
                "ty": (h - s * math.sin(math.pi * u)) if main else h,
                "main": main,
            })
        faces.append(pts)

    mk(w / 2, -az, w / 2, az, 1, 0, bowX, True)
    mk(w / 2, az, ax, d / 2, 0.70711, 0.70711, 0, False)
    mk(ax, d / 2, -ax, d / 2, 0, 1, bowZ, True)
    mk(-ax, d / 2, -w / 2, az, -0.70711, 0.70711, 0, False)
    mk(-w / 2, az, -w / 2, -az, -1, 0, bowX, True)
    mk(-w / 2, -az, -ax, -d / 2, -0.70711, -0.70711, 0, False)
    mk(-ax, -d / 2, ax, -d / 2, 0, -1, bowZ, True)
    mk(ax, -d / 2, w / 2, -az, 0.70711, -0.70711, 0, False)

    ring = []
    for fi, f in enumerate(faces):
        start = 0 if fi == 0 else len(ring) - 1
        for i in range(0 if fi == 0 else 1, len(f)):
            ring.append(f[i])
    return ring, faces


def _ring_point(ring, i, hgt, h, taper):
    """环上第 i 点在高度 hgt 处的位置。

    返回站点系分量 (X, 水平偏移, 高度)，即 x=东西、z=南北、y=高。
    顶部收分 taper 按该点自身顶边高度 ty 线性插值。
    """
    p = ring[i]
    ty = max(p["ty"], 0.1)
    f = min(max(hgt / ty, 0.0), 1.0)
    x = p["x"] + (p["x"] * taper - p["x"]) * f
    z = p["z"] + (p["z"] * taper - p["z"]) * f
    return (x, z, hgt)


def build_tower(spec, mats, collection=None, seed=0, conv=None):
    """生成一栋塔楼（帆形平面 + 真几何窗棂 + 层间板 + 屋顶花园）。

    内部坐标约定：站点系 (X, 水平, 高度)。conv 转到 Blender (X, −水平, 高度)。
    """
    import random
    w, d, h = spec["w"], spec["d"], spec["h"]
    scheme = TOWER_SCHEME.get(spec["id"], TOWER_SCHEME["6#"])
    glass_key, spandrel_key, warm_every, mullion_key = scheme

    CORNER, BOW, SEG = 2.2, 0.052, 8
    TAPER, SAG = 0.968, 0.085
    INSET, MOUT = 0.30, 0.14
    MW = 0.26          # 竖梃宽
    PH = 1.25          # 女儿墙高
    FLOOR_H = 3.6

    ring, _faces = _tower_ring(w, d, h, CORNER, BOW, SEG, TAPER, SAG)
    n = len(ring)

    # 环向累计弧长 → 幕墙贴图 U 方向（一个 tile = 一个开间 BAY）
    BAY = 5.0
    arc = [0.0]
    for i in range(1, n):
        p0, p1 = ring[i - 1], ring[i]
        arc.append(arc[-1] + math.hypot(p1["x"] - p0["x"], p1["z"] - p0["z"]))
    p0, p1 = ring[n - 1], ring[0]
    arc_total = arc[-1] + math.hypot(p1["x"] - p0["x"], p1["z"] - p0["z"])

    glass = PartBuilder(conv)
    mull = PartBuilder(conv)
    band = PartBuilder(conv)
    warm = PartBuilder(conv)
    roof = PartBuilder(conv)
    green = PartBuilder(conv)

    def off(p, nx, nz, dx, dz):
        """在站点系里沿法线偏移水平分量。"""
        return (p[0] + nx * dx, p[1] + nz * dz, p[2])

    # ---------- 玻璃幕（内凹面） ----------
    for i in range(n):
        a, b = i, (i + 1) % n
        pa = _ring_point(ring, a, 0.0, h, TAPER)
        pb = _ring_point(ring, b, 0.0, h, TAPER)
        ta = _ring_point(ring, a, ring[a]["ty"], h, TAPER)
        tb = _ring_point(ring, b, ring[b]["ty"], h, TAPER)
        na, nb = ring[a]["nx"], ring[b]["nx"]
        za, zb = ring[a]["nz"], ring[b]["nz"]
        ga = off(pa, na, za, -INSET, -INSET)
        gb = off(pb, nb, zb, -INSET, -INSET)
        ta2 = off(ta, na, za, -INSET, -INSET)
        tb2 = off(tb, nb, zb, -INSET, -INSET)
        u_a = arc[i] / BAY
        u_b = (arc[i + 1] if i + 1 < n else arc_total) / BAY
        v_a = ta[2] / FLOOR_H
        v_b = tb[2] / FLOOR_H
        glass.add(glass_key, [ga, ta2, tb2, gb], [(0, 1, 2, 3)],
                  [[(u_a, 0.0), (u_a, v_a), (u_b, v_b), (u_b, 0.0)]])

    # ---------- 竖向窗棂鳍片（真几何，凸出立面） ----------
    for i in range(n):
        p = ring[i]
        prev = ring[(i - 1) % n]
        nxt = ring[(i + 1) % n]
        tx, tz = nxt["x"] - prev["x"], nxt["z"] - prev["z"]
        L = math.hypot(tx, tz) or 1.0
        tx, tz = tx / L, tz / L
        nx, nz = p["nx"], p["nz"]
        bot = _ring_point(ring, i, 0.0, h, TAPER)
        top = _ring_point(ring, i, p["ty"], h, TAPER)
        # 内侧面四点：底(-t) 底(+t) 顶(+t) 顶(-t)
        c0 = (bot[0] - nx * INSET - tx * MW / 2, bot[1] - nz * INSET - tz * MW / 2, bot[2])
        c1 = (bot[0] - nx * INSET + tx * MW / 2, bot[1] - nz * INSET + tz * MW / 2, bot[2])
        c2 = (top[0] - nx * INSET + tx * MW / 2, top[1] - nz * INSET + tz * MW / 2, top[2])
        c3 = (top[0] - nx * INSET - tx * MW / 2, top[1] - nz * INSET - tz * MW / 2, top[2])
        o0 = (c0[0] + nx * MOUT, c0[1] + nz * MOUT, c0[2])
        o1 = (c1[0] + nx * MOUT, c1[1] + nz * MOUT, c1[2])
        o2 = (c2[0] + nx * MOUT, c2[1] + nz * MOUT, c2[2])
        o3 = (c3[0] + nx * MOUT, c3[1] + nz * MOUT, c3[2])
        # 顶点数序 0..3 = 内侧面；4..7 = 外侧面。侧面按 (底边, 外边) 环绕，
        # 保证拓扑一致，recalc_face_normals 能把法线统一朝外。
        mull.add(mullion_key,
                 [c0, c1, c2, c3, o0, o1, o2, o3],
                 [(0, 3, 2, 1), (4, 5, 6, 7),
                  (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])

    # ---------- 层间板（逐层横带）+ 暖色腰板 ----------
    floors = max(6, int(round(h / FLOOR_H)))
    for k in range(1, floors):
        y0 = k * FLOOR_H
        y1 = y0 + 0.85
        if y1 >= h - 0.4:
            continue
        is_warm = bool(warm_every) and (k % warm_every == 0)
        target = warm if is_warm else band
        key = "spandrelWarm" if is_warm else spandrel_key
        for i in range(n):
            a, b = i, (i + 1) % n
            pa = _ring_point(ring, a, y0, h, TAPER)
            pb = _ring_point(ring, b, y0, h, TAPER)
            qa = _ring_point(ring, a, y1, h, TAPER)
            qb = _ring_point(ring, b, y1, h, TAPER)
            na, nb = ring[a]["nx"], ring[b]["nx"]
            za, zb = ring[a]["nz"], ring[b]["nz"]
            ia = off(pa, na, za, -INSET + 0.02, -INSET + 0.02)
            ib = off(pb, nb, zb, -INSET + 0.02, -INSET + 0.02)
            oa = off(qa, na, za, -INSET + MOUT * 0.55, -INSET + MOUT * 0.55)
            ob = off(qb, nb, zb, -INSET + MOUT * 0.55, -INSET + MOUT * 0.55)
            target.add(key, [ia, ib, ob, oa], [(0, 1, 2, 3)])

    # ---------- 底部基座（深色石材，微微外凸） ----------
    for i in range(n):
        a, b = i, (i + 1) % n
        pa = _ring_point(ring, a, 0.0, h, TAPER)
        pb = _ring_point(ring, b, 0.0, h, TAPER)
        na, nb = ring[a]["nx"], ring[b]["nx"]
        za, zb = ring[a]["nz"], ring[b]["nz"]
        oa = off(pa, na, za, 0.45, 0.45)
        ob = off(pb, nb, zb, 0.45, 0.45)
        oa2 = (oa[0], oa[1], 3.2)
        ob2 = (ob[0], ob[1], 3.2)
        band.add("concrete", [pa, pb, ob2, oa2], [(0, 1, 2, 3)])

    # ---------- 女儿墙 + 屋面 ----------
    roof_ring = []
    for i in range(n):
        p = ring[i]
        top = _ring_point(ring, i, p["ty"], h, TAPER)
        roof_ring.append((top, p))
    for i in range(n):
        a, b = i, (i + 1) % n
        (pa, ma), (pb, mb) = roof_ring[a], roof_ring[b]
        na, nb = ma["nx"], mb["nx"]
        za, zb = ma["nz"], mb["nz"]
        ia = off(pa, na, za, -INSET, -INSET)
        ib = off(pb, nb, zb, -INSET, -INSET)
        oa = off(pa, na, za, 0.30, 0.30)
        ob = off(pb, nb, zb, 0.30, 0.30)
        oa2 = (oa[0], oa[1], oa[2] + PH)
        ob2 = (ob[0], ob[1], ob[2] + PH)
        roof.add("concrete", [ia, ib, ob, oa], [(0, 1, 2, 3)])
        roof.add("concrete", [oa, ob, ob2, oa2], [(0, 1, 2, 3)])

    # 屋顶面（草坪）—— 顶边下凹的非平面环，用三角扇从形心铺
    inner = []
    for (pa, ma) in roof_ring:
        inner.append(off(pa, ma["nx"], ma["nz"], -INSET, -INSET))
    gx = sum(p[0] for p in inner) / n
    gz = sum(p[1] for p in inner) / n
    gy = sum(p[2] for p in inner) / n
    fan_v = [(gx, gz, gy)] + inner
    fan_f = [(0, i + 1, (i + 1) % n + 1) for i in range(n)]
    green.add("lawn", fan_v, fan_f)

    # ---------- 屋顶设备房 + 桅杆 ----------
    cx = sum(rp[0][0] for rp in roof_ring) / n
    cz = sum(rp[0][1] for rp in roof_ring) / n
    base_y = sum(rp[0][2] for rp in roof_ring) / n
    roof.add_box("concrete", cx, cz, base_y + 1.6, w * 0.26, d * 0.22, 3.2)
    roof.add_box("metal", cx, cz, base_y + 3.6, w * 0.28, d * 0.24, 0.35)
    mast_x = cx + w * 0.22
    roof.add_box("metal", mast_x, cz, base_y + 4.2, 0.20, 0.20, 8.4)
    roof.add_box("gold", mast_x, cz, base_y + 8.6, 1.4, 0.10, 0.8)

    # ---------- 屋顶花园乔木 / 灌木 ----------
    rnd = random.Random(seed + hash(spec["id"]) % 9973)
    n_tree = 7
    for t in range(n_tree):
        ang = TAU * t / n_tree + rnd.uniform(-0.2, 0.2)
        rr = min(w, d) * 0.30 * (0.55 + rnd.random() * 0.45)
        tx = cx + math.cos(ang) * rr
        tz = cz + math.sin(ang) * rr
        th = rnd.uniform(2.4, 3.6)
        green.add_box("trunk", tx, tz, base_y + th / 2, 0.22, 0.22, th)
        cr = rnd.uniform(1.0, 1.7)
        green.add_box("leafA" if t % 2 else "leafB", tx, tz, base_y + th + cr * 0.55,
                      cr * 1.7, cr * 1.7, cr * 1.5)
    for t in range(10):
        ang = TAU * t / 10 + 0.3
        rr = min(w, d) * 0.42 * rnd.uniform(0.8, 1.0)
        sx = cx + math.cos(ang) * rr
        sz = cz + math.sin(ang) * rr
        green.add_box("leafB", sx, sz, base_y + 0.5, 2.0, 2.0, 1.0)

    objs = []
    objs += glass.build(spec["id"], mats, collection)
    objs += mull.build(spec["id"], mats, collection)
    objs += band.build(spec["id"], mats, collection)
    objs += warm.build(spec["id"], mats, collection)
    objs += roof.build(spec["id"], mats, collection)
    objs += green.build(spec["id"], mats, collection)
    return objs


# ---------------------------------------------------------------------------
# 低层：英式学院风
# ---------------------------------------------------------------------------

ROOF_KEY = {
    "dark": "roofSlate", "wine": "roofWine", "orange": "roofOrange",
    "green": "roofGreen", "blue": "roofBlue", "gray": "roofGray",
    "grayD": "roofGrayD", "slateB": "roofSlateB", "slateD": "roofSlateD",
}
KIND_FALLBACK = {
    "purple": ("wallWhite", "roofWine"), "orange": ("wallWhite", "roofOrange"),
    "green": ("wallWhite", "roofGreen"), "white": ("wallWhite", "roofSlate"),
    "gray": ("wallGray", "roofGray"), "grayD": ("wallGray", "roofGrayD"),
    "blue": ("wallBlue", "roofBlue"),
}


def resolve_colors(spec):
    wall = spec.get("wall")
    roof = spec.get("roof")
    kind = spec.get("kind", "white")
    fw = KIND_FALLBACK.get(kind, KIND_FALLBACK["white"])
    if not wall:
        wall = "wallGray" if kind in ("gray", "grayD") else "wallWhite"
    if not roof:
        roof = fw[1]
    return wall, ROOF_KEY.get(roof, "roofSlate")


def _window_set(bld, cx, cy, cz, w, h, along_x, wall_y=None):
    """一扇窗：深色玻璃 + 白窗套 + 挑出窗台 + 出挑窗楣。"""
    if along_x:
        bld.add_box("windowDark", cx, cy, cz, w, 0.28, h)
        bld.add_box("wallWhite", cx, cy + h / 2 + 0.22, cz, w + 0.5, 0.34, 0.24)
        bld.add_box("wallWhite", cx, cy - h / 2 - 0.22, cz, w + 0.5, 0.34, 0.24)
        bld.add_box("wallWhite", cx + w / 2 + 0.22, cy, cz, 0.34, h + 0.9, 0.34)
        bld.add_box("wallWhite", cx - w / 2 - 0.22, cy, cz, 0.34, h + 0.9, 0.34)
        bld.add_box("stone", cx, cy - h / 2 - 0.55, cz, w + 0.9, 0.22, 0.52)
    else:
        bld.add_box("windowDark", cx, cy, cz, 0.28, w, h)
        bld.add_box("wallWhite", cx, cy + h / 2 + 0.22, cz, 0.34, w + 0.5, 0.24)
        bld.add_box("wallWhite", cx, cy - h / 2 - 0.22, cz, 0.34, w + 0.5, 0.24)
        bld.add_box("wallWhite", cx, cy + w / 2 + 0.22, cz, 0.34, 0.34, h + 0.9)
        bld.add_box("wallWhite", cx, cy - w / 2 - 0.22, cz, 0.34, 0.34, h + 0.9)
        bld.add_box("stone", cx, cy - h / 2 - 0.55, cz, 0.52, 0.22, w + 0.9)


def _dormer(bld, cx, cy, z_base, w=1.9, d=1.75, h=2.05, roof_key="roofSlate",
            rise=0.85, window=True):
    """老虎窗：白盒体 + 迷你人字坡顶 + 深色小窗 + 白色窗套（屋脊与主屋脊平行）。"""
    bld.add_box("wallWhite", cx, cy, z_base + h / 2, w, d, h)
    bld.add_gable_roof(roof_key, cx, cy, z_base + h, w, d, rise, ridge_axis="x", overhang=0.32)
    if window:
        bld.add_box("windowDark", cx, cy + d / 2 + 0.03, z_base + h * 0.52, w * 0.46, 0.18, h * 0.56)
        bld.add_box("wallWhite", cx, cy + d / 2 + 0.11, z_base + h * 0.52,
                    w * 0.46 + 0.26, 0.16, h * 0.56 + 0.26)


def build_lowrise(spec, mats, collection=None, seed=0, conv=None):
    """通用低层：白抹灰墙 + 砖勒脚 + 陡坡瓦顶 + 老虎窗 + 烟囱 + 半木构山墙。

    支持 `wings`：把平面拆成多块，每块独立出坡（8# 的 L 形拆两翼），
    避免一整块巨型屋面盖住整个平面。
    """
    import random
    w, d, h = spec["w"], spec["d"], spec["h"]
    gables = spec.get("gables", 0)
    hip = spec.get("hip", False)
    fachwerk = spec.get("fachwerk", False)
    arcade = spec.get("arcade", False)
    wall_key, roof_key = resolve_colors(spec)
    rnd = random.Random(seed + (hash(spec["id"]) % 9973))

    bld = PartBuilder(conv)

    # ---------- 平面分块 ----------
    wings = spec.get("wings")
    if wings:
        blocks = [tuple(wg) for wg in wings]
    else:
        blocks = [(-w / 2.0, w / 2.0, -d / 2.0, d / 2.0)]
    x0 = min(b[0] for b in blocks); x1 = max(b[1] for b in blocks)
    y0 = min(b[2] for b in blocks); y1 = max(b[3] for b in blocks)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    pw, pd = x1 - x0, y1 - y0
    plinth_h = min(1.5, h * 0.14)

    for (bx0, bx1, by0, by1) in blocks:
        bwid, bdep = bx1 - bx0, by1 - by0
        bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        fp = [(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)]
        rise = min(bdep * 0.52, h * 0.55)

        # 砖勒脚（外扩 0.25）
        bld.add_prism("brick",
                      [(bx0 - 0.25, by0 - 0.25), (bx1 + 0.25, by0 - 0.25),
                       (bx1 + 0.25, by1 + 0.25), (bx0 - 0.25, by1 + 0.25)],
                      0.0, plinth_h)
        # 墙身
        bld.add_prism(wall_key, fp, plinth_h, h)

        # 屋顶
        if hip:
            bld.add_hip_roof(roof_key, bcx, bcy, h, bwid, bdep, min(bdep * 0.4, h * 0.4))
        else:
            bld.add_gable_roof(roof_key, bcx, bcy, h, bwid, bdep, rise,
                               ridge_axis="x", overhang=0.7)
            bld.add_box(roof_key, bcx, bcy, h + rise + 0.12, bwid + 1.2, 0.5, 0.35)

        # 老虎窗（南坡为主，北坡减量）
        n_dorm = max(0, min(gables, 8))
        if n_dorm >= 1:
            hd = bdep / 2.0 + 0.7
            for side in (1, -1):
                cnt = n_dorm if side == 1 else max(0, n_dorm - 3)
                if cnt <= 0:
                    continue
                for i in range(cnt):
                    u = (i + 0.5) / cnt
                    dx = bx0 + bwid * u
                    slope_y = bcy + side * hd * 0.52
                    z_roof = h + rise * (1.0 - abs(slope_y - bcy) / hd)
                    _dormer(bld, dx, slope_y, z_roof - 0.5, roof_key=roof_key)

        # 砖烟囱
        n_ch = 1 if bwid < 26 else 2
        for i in range(n_ch):
            u = (i + 0.5) / n_ch
            chx = bx0 + bwid * u
            chy = bcy + rnd.uniform(-bdep * 0.10, bdep * 0.10)
            bld.add_box("brick", chx, chy, h + rise + 0.9, 1.30, 1.05, 2.2)
            bld.add_box("stone", chx, chy, h + rise + 2.10, 1.50, 1.25, 0.22)
            bld.add_box("brickDark", chx, chy, h + rise + 2.42, 0.55, 0.55, 0.55)

    # ---------- 窗（两层，四周） ----------
    row_y = [h * 0.38, h * 0.70]
    if h < 12:
        row_y = [h * 0.55]
    win_w, win_h = 1.5, 2.0
    for ry in row_y:
        for (bx0, bx1, by0, by1) in blocks:
            bwid, bdep = bx1 - bx0, by1 - by0
            for yy, sgn in ((by1, 1), (by0, -1)):
                n = max(1, int((bwid - 4.0) / 4.2))
                for i in range(n):
                    xx = bx0 + bwid * (i + 0.5) / n
                    _window_set(bld, xx, yy + sgn * 0.02, ry, win_w, win_h, True)
            for xx, sgn in ((bx1, 1), (bx0, -1)):
                n = max(1, int((bdep - 4.0) / 4.2))
                for i in range(n):
                    yy = by0 + bdep * (i + 0.5) / n
                    _window_set(bld, xx + sgn * 0.02, yy, ry, win_w, win_h, False)

    # ---------- 半木构山墙（9#/11#：白墙深木架） ----------
    if fachwerk:
        for sgn in (-1, 1):
            gx = cx + sgn * pw / 2.0
            for i in range(5):
                t = (i + 0.5) / 5
                gz = y0 + pd * t
                bld.add_box("timber", gx + sgn * 0.08, gz, h * 0.5, 0.22, 0.34, h)
            for f in (0.34, 0.66):
                bld.add_box("timber", gx + sgn * 0.08, cy, h * f, 0.22, pd, 0.34)
            for s in (-1, 1):
                for k in range(3):
                    t0 = 0.18 + k * 0.26
                    bld.add_box("timber", gx + sgn * 0.08, cy + s * pd * (0.5 - t0 * 0.5),
                                h + pd * 0.1 * t0, 0.2, pd * 0.34, 0.3)

    # ---------- 木柱外廊（8# 实景深褐木柱 + 酒红坡顶） ----------
    if arcade:
        n_col = max(3, int(pw / 6.5))
        for i in range(n_col):
            xx = x0 + pw * (i + 0.5) / n_col
            bld.add_box("timber", xx, y1 + 1.6, h * 0.5, 0.42, 0.42, h)
        bld.add_box("timber", cx, y1 + 1.6, h + 0.35, pw + 1.0, 0.9, 0.55)
        bld.add_gable_roof("roofWine", cx, y1 + 1.6, h + 0.6, pw + 1.0, 4.2, 1.3,
                            ridge_axis="x", overhang=0.4)

    return bld.build(spec["id"], mats, collection)


def build_gallery(spec, mats, collection=None, conv=None):
    """16# 校史馆：白抹灰墙身 + 两层横窗带 + 深灰平顶 + 女儿墙压顶。"""
    w, d, h = spec["w"], spec["d"], spec["h"]
    bld = PartBuilder(conv)
    bld.add_box("wallWhite", 0, 0, h / 2, w, d, h)
    fh = 3.4
    nr = max(2, int((h - 2) / fh))
    for r in range(nr):
        y = 1.8 + r * fh
        bld.add_box("windowDark", 0, d / 2 + 0.12, y, w - 3.0, 0.3, 1.7)
        bld.add_box("windowDark", 0, -d / 2 - 0.12, y, w - 3.0, 0.3, 1.7)
        bld.add_box("windowDark", w / 2 + 0.12, 0, y, 0.3, d - 3.0, 1.7)
        bld.add_box("windowDark", -w / 2 - 0.12, 0, y, 0.3, d - 3.0, 1.7)
        bld.add_box("wallWhite", 0, d / 2 + 0.06, y, w - 2.4, 0.22, 2.0)
        bld.add_box("wallWhite", 0, -d / 2 - 0.06, y, w - 2.4, 0.22, 2.0)
        bld.add_box("stone", 0, d / 2 + 0.2, y - 1.06, w - 2.2, 0.22, 0.55)
        bld.add_box("stone", 0, -d / 2 - 0.2, y - 1.06, w - 2.2, 0.22, 0.55)
        bld.add_box("stone", w / 2 + 0.2, 0, y - 1.06, 0.55, d - 2.2, 0.22)
        bld.add_box("stone", -w / 2 - 0.2, 0, y - 1.06, 0.55, d - 2.2, 0.22)
        bld.add_box("concrete", 0, 0, y + 1.3, w + 0.3, d + 0.3, 0.26)
    bld.add_box("roofGrayD", 0, 0, h + 0.45, w + 0.5, d + 0.5, 0.9)
    bld.add_box("concrete", 0, d / 2 + 0.05, h + 0.92, w + 0.7, 0.55, 0.36)
    bld.add_box("concrete", 0, -d / 2 - 0.05, h + 0.92, w + 0.7, 0.55, 0.36)
    bld.add_box("concrete", w / 2 + 0.05, 0, h + 0.92, 0.55, d + 0.2, 0.36)
    bld.add_box("concrete", -w / 2 - 0.05, 0, h + 0.92, 0.55, d + 0.2, 0.36)
    return bld.build(spec["id"], mats, collection)


def build_courtyard(spec, mats, collection=None, conv=None):
    """17# 女生公寓：白墙围合院落 + 橙红瓦坡顶 + 深色砖勒脚。"""
    w, d, h = spec["w"], spec["d"], spec["h"]
    ring = spec.get("ring", 10)
    bld = PartBuilder(conv)
    ph = h * 0.18
    # 四翼墙身
    bld.add_box("wallWhite", 0, -d / 2 + ring / 2, h / 2, w, ring, h)
    bld.add_box("wallWhite", 0, d / 2 - ring / 2, h / 2, w, ring, h)
    bld.add_box("wallWhite", -w / 2 + ring / 2, 0, h / 2, ring, d - ring * 2 - 0.06, h)
    bld.add_box("wallWhite", w / 2 - ring / 2, 0, h / 2, ring, d - ring * 2 - 0.06, h)
    # 砖勒脚（外扩）
    bld.add_box("brick", 0, -d / 2 + ring / 2, ph / 2, w + 0.5, ring + 0.5, ph)
    bld.add_box("brick", 0, d / 2 - ring / 2, ph / 2, w + 0.5, ring + 0.5, ph)
    bld.add_box("brick", -w / 2 + ring / 2, 0, ph / 2, ring + 0.5, d - ring * 2 - 0.06, ph)
    bld.add_box("brick", w / 2 - ring / 2, 0, ph / 2, ring + 0.5, d - ring * 2 - 0.06, ph)
    # 橙红瓦坡顶（四翼）
    rh = h * 0.42
    bld.add_gable_roof("roofOrange", 0, -d / 2 + ring / 2, h, w + 1.4, ring + 1.6, rh,
                        ridge_axis="x", overhang=0.5)
    bld.add_gable_roof("roofOrange", 0, d / 2 - ring / 2, h, w + 1.4, ring + 1.6, rh,
                        ridge_axis="x", overhang=0.5)
    bld.add_gable_roof("roofOrange", -w / 2 + ring / 2, 0, h, ring + 1.6, d - ring * 2 + 1.4, rh,
                        ridge_axis="y", overhang=0.5)
    bld.add_gable_roof("roofOrange", w / 2 - ring / 2, 0, h, ring + 1.6, d - ring * 2 + 1.4, rh,
                        ridge_axis="y", overhang=0.5)
    # 老虎窗
    for i in range(5):
        u = (i + 0.5) / 5
        dx = -w / 2 + w * u
        _dormer(bld, dx, d / 2 - ring / 2 + (ring + 1.6) / 2 * 0.55,
                h + rh * 0.5 - 0.6, roof_key="roofOrange")
    # 窗
    for ry in (h * 0.40, h * 0.72):
        for i in range(6):
            xx = -w / 2 + w * (i + 0.5) / 6
            _window_set(bld, xx, d / 2 - 0.02, ry, 1.5, 2.0, True)
            _window_set(bld, xx, -d / 2 + 0.02, ry, 1.5, 2.0, True)
    return bld.build(spec["id"], mats, collection)
