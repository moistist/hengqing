"""bpylib —— 面向 Three.js 的程序化建模工具库（Blender 4.x headless）

设计约束（与交付规则一致）：
  * 只用 bpy / bmesh / mathutils，不 import 任何需要窗口上下文的模块
  * 所有几何自建并手动生成 UV（不依赖 bpy.ops.uv.smart_project 这类编辑模式操作）
  * 材质走 Principled BSDF，PBR 参数直接进 glTF
  * 导出单文件 GLB，贴图内嵌
"""

import bpy
import bmesh
import math
import os
from mathutils import Vector, Matrix

TAU = math.pi * 2.0


# ----------------------------------------------------------------------------
# 场景 / 资产管理
# ----------------------------------------------------------------------------

def reset_scene():
    """清空场景到干净状态。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = 'METRIC'
    sc.unit_settings.scale_length = 1.0
    sc.unit_settings.length_unit = 'METERS'
    return sc


def new_collection(name, parent=None):
    col = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(col)
    return col


def link(obj, collection=None):
    (collection or bpy.context.scene.collection).objects.link(obj)
    return obj


# ----------------------------------------------------------------------------
# 材质
# ----------------------------------------------------------------------------

def new_material(name, base_color=(0.8, 0.8, 0.8), roughness=0.6, metallic=0.0,
                 emission=None, emission_strength=0.0, alpha=1.0, ior=1.45,
                 specular=0.5):
    """创建 PBR 材质。base_color 为线性 RGB（0-1）。"""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.get("Material Output") or nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    def setv(key, val):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = val

    setv("Base Color", (*base_color, 1.0))
    setv("Roughness", roughness)
    setv("Metallic", metallic)
    setv("IOR", ior)
    setv("Alpha", alpha)
    # Blender 4.x 里 "Specular" 改名 "Specular IOR Level"
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular
    elif "Specular" in bsdf.inputs:
        bsdf.inputs["Specular"].default_value = specular

    if emission is not None:
        setv("Emission Color", (*emission, 1.0))
        setv("Emission Strength", emission_strength)
    if alpha < 1.0:
        mat.blend_method = 'BLEND' if hasattr(mat, "blend_method") else mat.blend_method

    mat.use_backface_culling = False
    return mat


def assign(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return obj


def new_pbr_material(name, base_color=(0.8, 0.8, 0.8), roughness=0.6, metallic=0.0,
                     bc_path=None, nrm_path=None, rgh_path=None,
                     uv_scale=1.0, normal_strength=1.0):
    """PBR 材质三件套：baseColor 贴图 + 法线贴图 + 粗糙度贴图（glTF 标准）。

    uv_scale
        UV 缩放。本项目的 UV 是「世界米」的平面投影，所以 uv_scale = 1/贴图覆盖米数，
        即一张贴图铺满 tile_m 米。
    normal_strength
        法线强度。贴图存的是**归一化高度的坡度**（dx/dpixel），要还原成真实斜率需乘
        真实起伏高度(米) ÷ 每像素米数 ≈ height_m × res / tile_m。
        这里直接传该系数，节点上不再二次缩放。
    """
    mat = new_material(name, base_color, roughness, metallic)
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return mat

    def _img(path, cs, loc):
        if not path or not os.path.exists(path):
            return None
        img = bpy.data.images.load(path, check_existing=True)
        img.colorspace_settings.name = cs
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        n.extension = 'REPEAT'
        n.interpolation = 'Linear'
        n.location = loc
        return n

    need_uv = nrm_path or rgh_path
    vec_out = None
    if need_uv and uv_scale != 1.0:
        # UV Map → Mapping(scale) → 各贴图。glTF 导出会写成 KHR_texture_transform，
        # Three.js 侧映射为 texture.repeat / offset，天然对齐。
        uvn = nt.nodes.new("ShaderNodeUVMap")
        uvn.uv_map = "UVMap"
        uvn.location = (-1080, -140)
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs['Scale'].default_value = (uv_scale, uv_scale, 1.0)
        mp.location = (-880, -140)
        nt.links.new(uvn.outputs['UV'], mp.inputs['Vector'])
        vec_out = mp.outputs['Vector']

    bc = _img(bc_path, 'sRGB', (-600, 320))
    if bc:
        nt.links.new(bc.outputs['Color'], bsdf.inputs["Base Color"])
        # 贴图已含颜色，基础色保持白色以免二次相乘
        bsdf.inputs["Base Color"].default_value = (1, 1, 1, 1)
        if vec_out is not None:
            nt.links.new(vec_out, bc.inputs['Vector'])

    nrm = _img(nrm_path, 'Non-Color', (-600, 20))
    if nrm:
        if vec_out is not None:
            nt.links.new(vec_out, nrm.inputs['Vector'])
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.space = 'TANGENT'
        nm.uv_map = "UVMap"
        nm.inputs['Strength'].default_value = normal_strength
        nm.location = (-360, 20)
        nt.links.new(nrm.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])

    rgh = _img(rgh_path, 'Non-Color', (-600, -300))
    if rgh:
        if vec_out is not None:
            nt.links.new(vec_out, rgh.inputs['Vector'])
        nt.links.new(rgh.outputs['Color'], bsdf.inputs['Roughness'])
    return mat


def enable_vertex_color(mat, base_color=(0.8, 0.8, 0.8), layer="Col"):
    """把顶点色（脏化）接进材质，导出为 glTF COLOR_0。

    glTF 的合成规则：baseColor = baseColorFactor × baseColorTexture × COLOR_0。
    Blender 导出器认这个模式：Base Color ← Mix(MULTIPLY) ← {贴图, VertexColor}。
    若材质里根本没用 Vertex Color 节点，导出器会直接丢弃 COLOR_0（并给出警告）。
    """
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        return mat
    existing = [n for n in nt.nodes if n.type == 'VERTEX_COLOR' and n.layer_name == layer]
    if existing:
        return mat
    vc = nt.nodes.new("ShaderNodeVertexColor")
    vc.layer_name = layer
    vc.location = (-360, 460)

    src = bsdf.inputs["Base Color"]
    if src.is_linked:
        tex_out = src.links[0].from_socket
    else:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*base_color, 1.0)
        rgb.location = (-620, 460)
        tex_out = rgb.outputs[0]

    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = 'RGBA'
    mix.blend_type = 'MULTIPLY'
    mix.location = (-180, 430)
    # 找到 RGBA 通道的 A / B 输入与 Result 输出（按类型而非硬编码索引）
    rgba_in = [x for x in mix.inputs if x.type == 'RGBA']
    rgba_out = [x for x in mix.outputs if x.type == 'RGBA']
    if len(rgba_in) < 2 or not rgba_out:
        return mat
    fac_in = [x for x in mix.inputs if x.name == 'Factor' and x.type == 'VALUE']
    if fac_in:
        fac_in[0].default_value = 1.0
    nt.links.new(tex_out, rgba_in[0])
    nt.links.new(vc.outputs['Color'], rgba_in[1])
    nt.links.new(rgba_out[0], src)
    return mat


def bake_world_uv(objs, origin=None):
    """按**世界坐标**重算平面投影 UV（单位＝米）。

    为什么必须这么做：网格对象可能带非 1 的缩放（屋顶 scale=3、墙 2.5…），
    而 UV 是在网格创建时按**局部**坐标生成的。结果是同一个材质的贴图密度
    在不同建筑上完全不同——屋顶瓦片会细到 11cm 一道，看着像瓦楞板而不是瓦。

    以世界坐标重算后，全场统一「1 UV 单位 = 1 米」，
    材质的贴图密度就只由 uv_scale(=1/tile_m) 决定，可控且可复现。

    origin：UV 的零点（通常用建筑自身原点），避免大数值带来的浮点精度损失。
    """
    import math
    ox, oy, oz = (origin if origin else (0.0, 0.0, 0.0))
    # ⚠️ headless 下 matrix_world 是脏缓存：make_group() 重置过 location/scale，
    # 但依赖图没刷新，直接读会拿到旧矩阵（带旧缩放），导致 UV 密度全错。
    bpy.context.view_layer.update()
    total = 0
    for ob in objs:
        if ob.type != 'MESH' or not ob.data.polygons:
            continue
        me = ob.data
        if not me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv = me.uv_layers[0]
        mw = ob.matrix_world
        # 世界法线（用于选投影轴）
        nm3 = mw.to_3x3().inverted_safe().transposed()
        for poly in me.polygons:
            n = nm3 @ poly.normal
            ax = max(range(3), key=lambda i: abs(n[i]))
            for li in poly.loop_indices:
                v = mw @ me.vertices[me.loops[li].vertex_index].co
                wx, wy, wz = v.x - ox, v.y - oy, v.z - oz
                if ax == 0:
                    u, w = wy, wz
                elif ax == 1:
                    u, w = wx, wz
                else:
                    u, w = wx, wy
                uv.data[li].uv = (u, w)
        total += len(me.polygons)
    return total


def bake_vertex_dirt(objs, ground_z=0.0, base_strength=0.50, base_h=3.2,
                     roof_boost=0.12, soffit=0.25, freq=0.33, seed=0.0):
    """GTA 式**顶点脏化**（baked dirt / vertex painting）。

    把「墙根积灰、挑檐底积污、屋面日晒发白、低频不均匀」直接烘进顶点色，
    导出为 glTF 的 COLOR_0。Three.js 会把它与 baseColor 相乘。

    这是 AAA 管线里最省力的真实感手段之一：脏化随几何走，
    不受贴图平铺周期限制，墙根的渐变是连续的而不是"贴上去的"。

    返回 (顶点数, 脏化强度统计)
    """
    import math
    total = 0
    stats = []
    for ob in objs:
        if ob.type != 'MESH' or not ob.data.vertices:
            continue
        me = ob.data
        cols = me.color_attributes
        old = cols.get("Col")
        if old is not None:
            cols.remove(old)
        ca = cols.new(name="Col", type='FLOAT_COLOR', domain='POINT')
        try:
            cols.active_color_index = list(cols).index(ca)
            cols.render_color_index = list(cols).index(ca)
        except Exception:
            pass
        mw = ob.matrix_world
        nm3 = mw.to_3x3().inverted_safe().transposed()
        acc = 0.0
        for i, v in enumerate(me.vertices):
            w = mw @ v.co
            hgt = max(0.0, w.z - ground_z)
            # 墙根：越靠近地面越脏
            d = base_strength * math.exp(-hgt / base_h)
            n = (nm3 @ v.normal)
            nz = n.z
            if nz < -0.30:                       # 朝下的面（挑檐底 / 雨棚底）更暗更脏
                d += soffit * (-nz - 0.30) / 0.70
            elif nz > 0.55:                     # 朝上的面（屋面 / 露台）被晒得更白
                d -= roof_boost * (nz - 0.55) / 0.45
            # 低频不均匀，避免"整栋一个梯度"
            d += 0.055 * math.sin(w.x * freq + w.y * freq * 0.7 + seed) \
               + 0.035 * math.sin(w.z * freq * 1.9 + seed * 1.7)
            f = max(0.0, min(1.25, 1.0 - d))
            # 积灰偏暖（灰尘是黄褐色的，不是纯黑）
            ca.data[i].color = (f, f * 0.994, f * 0.982, 1.0)
            acc += d
            total += 1
        stats.append((ob.name, round(acc / max(1, len(me.vertices)), 4)))
    return total, stats


# ----------------------------------------------------------------------------
# 网格基础
# ----------------------------------------------------------------------------

def mesh_from_pydata(name, verts, faces, material=None, collection=None,
                     smooth=False, auto_smooth_angle=None):
    """用 pydata 建网格，并生成按主法线轴的平面投影 UV（确定性，无 ops 依赖）。"""
    faces = [f for f in faces if len(f) >= 3]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()

    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()

    _generate_planar_uv(me)

    if smooth:
        for p in me.polygons:
            p.use_smooth = True
        if auto_smooth_angle is not None:
            me.set_sharp_from_angle(angle=math.radians(auto_smooth_angle))
    me.update()

    obj = bpy.data.objects.new(name, me)
    link(obj, collection)
    if material:
        assign(obj, material)
    return obj


def _generate_planar_uv(me, scale=1.0):
    """按每个面主法线轴做平面投影 UV，保证 glTF 里有 TEXCOORD_0。"""
    uv = me.uv_layers.new(name="UVMap")
    if not uv:
        return
    for poly in me.polygons:
        n = poly.normal
        ax = max(range(3), key=lambda i: abs(n[i]))
        for li in poly.loop_indices:
            v = me.vertices[me.loops[li].vertex_index].co
            if ax == 0:
                u, w = v.y, v.z
            elif ax == 1:
                u, w = v.x, v.z
            else:
                u, w = v.x, v.y
            uv.data[li].uv = (u * scale, w * scale)


def box(name, size=(1, 1, 1), loc=(0, 0, 0), rot=(0, 0, 0), material=None,
        collection=None, pivot="center"):
    """轴对齐长方体。size=(x,y,z) 全尺寸。pivot='bottom' 时以底面中心为锚点。"""
    sx, sy, sz = size[0] / 2.0, size[1] / 2.0, size[2] / 2.0
    verts = [
        (-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
        (-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz),
    ]
    faces = [
        (0, 3, 2, 1),  # bottom -Z
        (4, 5, 6, 7),  # top +Z
        (0, 1, 5, 4),  # -Y
        (1, 2, 6, 5),  # +X
        (2, 3, 7, 6),  # +Y
        (3, 0, 4, 7),  # -X
    ]
    obj = mesh_from_pydata(name, verts, faces, material, collection)
    if pivot == "bottom":
        obj.location = (loc[0], loc[1], loc[2] + size[2] / 2.0)
    else:
        obj.location = loc
    obj.rotation_euler = rot
    return obj


def poly_prism(name, footprint, height, loc=(0, 0, 0), rot=(0, 0, 0), material=None,
               collection=None, pivot="bottom"):
    """把 2D 轮廓（XY 平面，逆时针）沿 +Z 拉伸成柱体。"""
    n = len(footprint)
    verts = [(p[0], p[1], 0.0) for p in footprint] + [(p[0], p[1], height) for p in footprint]
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, j + n, i + n))
    obj = mesh_from_pydata(name, verts, faces, material, collection)
    if pivot == "bottom":
        obj.location = loc
    else:
        obj.location = (loc[0], loc[1], loc[2] - height / 2.0)
    obj.rotation_euler = rot
    return obj


def gable_roof(name, width, depth, eave_z=0.0, rise=2.0, loc=(0, 0, 0), rot=(0, 0, 0),
               material=None, collection=None, ridge_axis="x", overhang=(0, 0)):
    """双坡人字屋顶（封闭五面体：底 + 双坡 + 两端山墙）。

    ridge_axis='x' → 屋脊沿 X 延伸；'y' → 屋脊沿 Y 延伸。
    eave_z = 檐口离 loc[2] 的高度；rise = 屋脊高出檐口的高度。
    """
    ow, od = overhang
    hw = width / 2.0 + ow
    hd = depth / 2.0 + od
    if ridge_axis == "x":
        verts = [
            (-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0),      # 0-3 檐口
            (-hw, 0, rise), (hw, 0, rise),                               # 4-5 屋脊
        ]
        faces = [(0, 3, 2, 1), (0, 1, 5, 4), (3, 4, 5, 2), (0, 3, 4), (1, 5, 2)]
    else:
        verts = [
            (-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0),
            (0, -hd, rise), (0, hd, rise),
        ]
        faces = [(0, 3, 2, 1), (0, 1, 4), (3, 5, 2), (0, 4, 5, 3), (1, 2, 5, 4)]
    obj = mesh_from_pydata(name, verts, faces, material, collection)
    obj.location = (loc[0], loc[1], loc[2] + eave_z)
    obj.rotation_euler = rot
    return obj


def hip_roof(name, width, depth, eave_z=0.0, rise=2.0, loc=(0, 0, 0),
             material=None, collection=None, ridge_ratio=0.5):
    """四坡顶（封闭五面体）：底 + 四坡 + 顶面。"""
    hw, hd = width / 2.0, depth / 2.0
    rw, rd = hw * ridge_ratio, hd * ridge_ratio
    verts = [
        (-hw, -hd, 0), (hw, -hd, 0), (hw, hd, 0), (-hw, hd, 0),
        (-rw, -rd, rise), (rw, -rd, rise), (rw, rd, rise), (-rw, rd, rise),
    ]
    faces = [
        (0, 3, 2, 1),          # 底
        (0, 1, 5, 4),          # 南坡
        (1, 2, 6, 5),          # 东坡
        (2, 3, 7, 6),          # 北坡
        (3, 0, 4, 7),          # 西坡
        (4, 5, 6, 7),          # 顶
    ]
    obj = mesh_from_pydata(name, verts, faces, material, collection)
    obj.location = (loc[0], loc[1], loc[2] + eave_z)
    return obj


def set_obj_z(obj, z):
    for v in obj.data.vertices:
        v.co.z += z
    obj.data.update()
    return obj


def cylinder(name, radius=1.0, height=1.0, segments=24, loc=(0, 0, 0),
             material=None, collection=None, radius_top=None, pivot="bottom",
             smooth=True):
    rt = radius if radius_top is None else radius_top
    verts, faces = [], []
    for i in range(segments):
        a = TAU * i / segments
        verts.append((math.cos(a) * radius, math.sin(a) * radius, 0.0))
    for i in range(segments):
        a = TAU * i / segments
        verts.append((math.cos(a) * rt, math.sin(a) * rt, height))
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((i, j, j + segments, i + segments))
    faces.append(tuple(range(segments - 1, -1, -1)))
    faces.append(tuple(range(segments, 2 * segments)))
    obj = mesh_from_pydata(name, verts, faces, material, collection, smooth=smooth)
    if pivot == "bottom":
        obj.location = loc
    else:
        obj.location = (loc[0], loc[1], loc[2] - height / 2.0)
    return obj


def sphere(name, radius=1.0, segments=24, rings=12, loc=(0, 0, 0), material=None,
           collection=None, smooth=True):
    verts, faces = [], []
    verts.append((0, 0, radius))
    for r in range(1, rings):
        phi = math.pi * r / rings
        z = radius * math.cos(phi)
        rr = radius * math.sin(phi)
        for i in range(segments):
            a = TAU * i / segments
            verts.append((math.cos(a) * rr, math.sin(a) * rr, z))
    verts.append((0, 0, -radius))
    last = len(verts) - 1
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((0, 1 + i, 1 + j))
    for r in range(rings - 2):
        b0 = 1 + r * segments
        b1 = b0 + segments
        for i in range(segments):
            j = (i + 1) % segments
            faces.append((b0 + i, b1 + i, b1 + j, b0 + j))
    b = 1 + (rings - 2) * segments
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((last, b + j, b + i))
    obj = mesh_from_pydata(name, verts, faces, material, collection, smooth=smooth)
    obj.location = loc
    return obj


def plane(name, size=(10, 10), loc=(0, 0, 0), material=None, collection=None):
    sx, sy = size[0] / 2.0, size[1] / 2.0
    verts = [(-sx, -sy, 0), (sx, -sy, 0), (sx, sy, 0), (-sx, sy, 0)]
    obj = mesh_from_pydata(name, verts, [(0, 1, 2, 3)], material, collection)
    obj.location = loc
    return obj


def join_objects(objs, name="Joined"):
    """不依赖 ops 的合并：把多个 object 的网格世界坐标烘焙进一个 mesh，并保留材质索引。

    合并后各源对象的材质槽会被重新编号映射到合并对象上。
    """
    objs = [o for o in objs if o and o.type == 'MESH']
    if not objs:
        return None
    if len(objs) == 1:
        objs[0].name = name
        return objs[0]

    verts, faces, face_mats = [], [], []
    mats = []
    for ob in objs:
        mw = ob.matrix_world
        base = len(verts)
        src_mats = list(ob.data.materials)
        local_to_global = []
        for m in src_mats:
            if m not in mats:
                mats.append(m)
            local_to_global.append(mats.index(m))
        for poly in ob.data.polygons:
            faces.append(tuple(base + i for i in poly.vertices))
            mi = poly.material_index
            face_mats.append(local_to_global[mi] if mi < len(local_to_global) else 0)
        verts.extend([tuple(mw @ v.co) for v in ob.data.vertices])

    obj = mesh_from_pydata(name, verts, faces)
    for m in mats:
        obj.data.materials.append(m)
    for poly, mi in zip(obj.data.polygons, face_mats):
        poly.material_index = mi
    obj.matrix_world = Matrix.Identity(4)
    return obj


def set_material_index_per_face(obj, assignments):
    """兼容旧接口：assignments = [(obj, [mat_idx_per_face...]), ...]"""
    idx = 0
    for _, mat_idxs in assignments:
        for mi in mat_idxs:
            if idx < len(obj.data.polygons):
                obj.data.polygons[idx].material_index = mi
            idx += 1
    return obj


# ----------------------------------------------------------------------------
# 几何清理 / 自检
# ----------------------------------------------------------------------------

def merge_doubles(obj, dist=0.0005):
    """焊接重合顶点（distance 极小时才触发，避免误合并）。"""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    verts_before = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bmesh.ops.dissolve_degenerate(bm, dist=dist, edges=bm.edges)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return verts_before - len(obj.data.vertices)


def triangulate(obj, quad_method="BEAUTY", ngon_method="BEAUTY"):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:],
                          quad_method=quad_method, ngon_method=ngon_method)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


def decimate(obj, ratio=0.6, angle_limit=math.radians(1.0)):
    """可选的三角面精简。用 bmesh 的 decimate op（无 modifier、无 UI 依赖）。"""
    if ratio >= 1.0:
        return obj
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.decimate(bm, faces=bm.faces[:], ratio=ratio)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


def _signed_volume(faces_verts):
    """散度定理算有向体积；负数 => 法线整体朝内（反转）。"""
    vol = 0.0
    for f in faces_verts:
        if len(f) < 3:
            continue
        a, b, c = f[0], f[1], f[2]
        vol += a.dot(b.cross(c)) / 6.0
    return vol


def check_geometry(objects, verbose=True):
    """几何自检：孤立顶点 / 反转法线 / 非流形几何 / 退化面 / 重复面。

    区分「开放边界」（如地面平板，属正常）与「真非流形」（>2 面共边，属坏面）。
    """
    report = {
        "objects": len(objects),
        "total_verts": 0,
        "total_tris": 0,
        "loose_verts": 0,
        "zero_area_faces": 0,
        "boundary_edges": 0,       # 开放边界（信息项，非错误）
        "non_manifold_edges": 0,   # >2 面共边 = 真非流形
        "non_manifold_verts": 0,
        "inverted_components": 0,
        "duplicate_faces": 0,
        "open_shells": 0,
        "issues": [],
    }
    for ob in objects:
        if ob is None or ob.type != 'MESH':
            continue
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.faces.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()

        tag = ob.name
        report["total_verts"] += len(bm.verts)
        report["total_tris"] += len(bm.faces)

        loose = sum(1 for v in bm.verts if not v.link_faces)
        nm_e = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        boundary_e = sum(1 for e in bm.edges if len(e.link_faces) == 1)

        # 顶点流形性：闭合流形顶点满足 link_edges == link_faces；
        #             边界顶点满足 link_edges == link_faces + 1；其余为非流形
        nm_v = 0
        for v in bm.verts:
            e, f = len(v.link_edges), len(v.link_faces)
            if f == 0:
                continue
            if e == f or e == f + 1:
                continue
            nm_v += 1

        zero_area = 0
        for f in bm.faces:
            try:
                if f.calc_area() < 1e-9:
                    zero_area += 1
            except ValueError:
                zero_area += 1

        # 重复面检测
        dup = 0
        seen = set()
        for f in bm.faces:
            key = tuple(sorted(f.verts[i].index for i in range(len(f.verts))))
            if key in seen:
                dup += 1
            else:
                seen.add(key)

        # 连通分量 + 有向体积（判断法线是否朝外）
        inverted = 0
        open_shell = 0
        visited = set()
        for f in bm.faces:
            if f.index in visited:
                continue
            stack = [f]
            comp_faces = []
            comp_edges = set()
            while stack:
                cf = stack.pop()
                if cf.index in visited:
                    continue
                visited.add(cf.index)
                comp_faces.append(cf)
                for e in cf.edges:
                    comp_edges.add(e.index)
                    for nf in e.link_faces:
                        if nf.index not in visited:
                            stack.append(nf)
            tri_verts = []
            for cf in comp_faces:
                vs = list(cf.verts)
                for k in range(1, len(vs) - 1):
                    tri_verts.append((vs[0].co, vs[k].co, vs[k + 1].co))
            is_closed = all(len(bm.edges[e].link_faces) == 2 for e in comp_edges)
            if not is_closed:
                open_shell += 1
                continue
            vol = _signed_volume(tri_verts)
            if vol < -1e-6:
                inverted += 1

        report["loose_verts"] += loose
        report["zero_area_faces"] += zero_area
        report["boundary_edges"] += boundary_e
        report["non_manifold_edges"] += nm_e
        report["non_manifold_verts"] += nm_v
        report["inverted_components"] += inverted
        report["duplicate_faces"] += dup
        report["open_shells"] += open_shell

        if loose or nm_e or nm_v or zero_area or inverted or dup:
            report["issues"].append({
                "object": tag,
                "loose_verts": loose,
                "non_manifold_edges": nm_e,
                "non_manifold_verts": nm_v,
                "zero_area_faces": zero_area,
                "inverted_components": inverted,
                "duplicate_faces": dup,
            })

        if verbose:
            print(f"  [CHK] {tag}: verts={len(bm.verts)} tris={len(bm.faces)} "
                  f"loose={loose} nm_edge={nm_e} nm_vert={nm_v} "
                  f"boundary={boundary_e} zero_area={zero_area} "
                  f"inverted={inverted} dup_face={dup} open_shell={open_shell}")

        bm.free()

    report["ok"] = (report["loose_verts"] == 0 and report["non_manifold_edges"] == 0
                    and report["non_manifold_verts"] == 0
                    and report["zero_area_faces"] == 0 and report["inverted_components"] == 0
                    and report["duplicate_faces"] == 0)
    return report


def export_glb(objects, filepath, name="Model", apply_modifiers=True):
    """导出单文件 GLB（PBR 内嵌，Y-up 适配 Three.js）。

    kwargs 按当前 Blender 版本的 operator 属性自适应，避免 4.x 小版本之间
    参数改名导致 TypeError。
    """
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    for ob in bpy.context.scene.objects:
        ob.select_set(False)
    # 注意：**必须把 Empty 父节点也选中**。
    # use_selection=True 时未选中的父级会被跳过，层级被拍平，
    # 子网格虽然还在，但父节点（承载建筑编号与整体位移）会整个丢失。
    for ob in objects:
        if ob:
            ob.select_set(True)
    active = None
    for ob in objects:
        if ob and ob.type == 'MESH':
            active = ob
            break
    bpy.context.view_layer.objects.active = active

    want = {
        "filepath": filepath,
        "export_format": "GLB",
        "use_selection": True,
        "export_apply": apply_modifiers,
        "export_yup": True,
        "export_materials": "EXPORT",
        "export_normals": True,
        "export_tangents": True,
        "export_texcoords": True,
        "export_cameras": False,
        "export_lights": False,
        "export_extras": True,
        "export_image_format": "AUTO",
        "export_keep_originals": False,
        "export_animations": False,
        "export_skins": False,
    }
    # 只保留当前版本支持的参数
    supported = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
    kwargs = {k: v for k, v in want.items() if k in supported}
    dropped = sorted(set(want) - set(kwargs))
    if dropped:
        print("[EXPORT] 跳过当前版本不支持的参数:", dropped)

    bpy.ops.export_scene.gltf(**kwargs)
    size = os.path.getsize(filepath)
    print(f"[EXPORT] {filepath}  ({size/1024/1024:.2f} MB)")
    return filepath


def inspect_glb(filepath):
    """解析 GLB 头与 JSON chunk，输出结构摘要（不渲染，纯结构校验）。"""
    import json
    with open(filepath, "rb") as f:
        data = f.read()
    magic = data[:4]
    ver = int.from_bytes(data[4:8], "little")
    length = int.from_bytes(data[8:12], "little")
    chunks = []
    off = 12
    while off < len(data):
        clen = int.from_bytes(data[off:off + 4], "little")
        ctype = data[off + 4:off + 8].decode("ascii", "replace").strip("\x00")
        chunks.append((ctype, clen))
        off += 8 + clen
    js_len = chunks[0][1]
    js = json.loads(data[20:20 + js_len].decode("utf-8"))
    tris = 0
    verts = 0
    for m in js.get("meshes", []):
        for p in m.get("primitives", []):
            acc = js["accessors"][p["attributes"]["POSITION"]]
            verts += acc["count"]
            if "indices" in p:
                tris += js["accessors"][p["indices"]]["count"] // 3
            else:
                tris += acc["count"] // 3
    info = {
        "file": os.path.basename(filepath),
        "size_bytes": len(data),
        "magic_ok": magic == b"glTF",
        "version": ver,
        "length_field_ok": length == len(data),
        "chunks": chunks,
        "nodes": len(js.get("nodes", [])),
        "meshes": len(js.get("meshes", [])),
        "materials": len(js.get("materials", [])),
        "images": len(js.get("images", [])),
        "total_verts": verts,
        "total_tris": tris,
    }
    print("[GLB]", info)
    return info
