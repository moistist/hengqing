"""端到端管线验证：建一个小型测试场景，跑完整流程，确认脚手架可靠。
（正式场景到来前先把地基砸实。）
"""
import bpy, sys, os, json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpylib as L

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test")
os.makedirs(OUT_DIR, exist_ok=True)

print("=" * 60)
print("[1] 场景初始化")
L.reset_scene()
scene = bpy.context.scene
print("    unit system:", scene.unit_settings.system, "scale:", scene.unit_settings.scale_length)

print("=" * 60)
print("[2] 材质库")
m_wall = L.new_material("Wall_Warm",  (0.86, 0.80, 0.70), 0.75, 0.0)
m_roof = L.new_material("Roof_Terracotta", (0.62, 0.26, 0.16), 0.68, 0.0)
m_glass = L.new_material("Glass_Blue", (0.28, 0.38, 0.46), 0.18, 0.15)
m_ground = L.new_material("Ground_Grey", (0.42, 0.44, 0.40), 0.92, 0.0)
m_metal = L.new_material("Metal_Steel", (0.62, 0.64, 0.66), 0.32, 0.85)
m_emit = L.new_material("Lamp_Warm", (1.0, 0.92, 0.75), 0.4, 0.0,
                        emission=(1.0, 0.88, 0.68), emission_strength=3.0)
print("    6 materials created")

print("=" * 60)
print("[3] 几何构建")
objs = []

# 地面
g = L.plane("Ground", size=(60, 60), loc=(0, 0, 0), material=m_ground)
objs.append(g)

# 主体建筑（盒）
b1 = L.box("Tower_A", size=(14, 14, 30), loc=(0, 0, 0), material=m_glass, pivot="bottom")
objs.append(b1)

# 人字屋顶（ridge along X）
r1 = L.gable_roof("Roof_A", width=15.0, depth=15.0, eave_z=30.0, rise=4.0,
                  loc=(0, 0, 0), material=m_roof, ridge_axis="x", overhang=(0.6, 0.6))
objs.append(r1)

# 四坡顶
r2 = L.hip_roof("Roof_B", width=18.0, depth=12.0, eave_z=0.0, rise=3.5,
                loc=(20, 8, 0), material=m_roof)
objs.append(r2)

# L 形平面（多边形拉伸）
foot = [(-10, -6), (4, -6), (4, 0), (10, 0), (10, 8), (-10, 8)]
p1 = L.poly_prism("Wing_L", foot, height=8.0, loc=(-18, -6, 0), material=m_wall)
objs.append(p1)

# 圆柱 + 球（树）
for i, (x, y) in enumerate([(-12, 12), (-6, 14), (2, 12), (12, 18)]):
    tr = L.cylinder(f"Trunk_{i}", radius=0.35, height=3.0, segments=12,
                    loc=(x, y, 0), material=m_metal)
    cr = L.sphere(f"Crown_{i}", radius=2.4, segments=16, rings=10,
                  loc=(x, y, 4.6), material=m_wall)
    objs += [tr, cr]

# 灯杆
for i, (x, y) in enumerate([(-4, 6), (8, 6), (-4, -2)]):
    po = L.cylinder(f"Pole_{i}", radius=0.12, height=6.0, segments=10,
                    loc=(x, y, 0), material=m_metal)
    hd = L.box(f"LampHead_{i}", size=(0.9, 0.9, 0.25), loc=(x, y, 6.0), material=m_emit)
    objs += [po, hd]

print(f"    {len(objs)} objects built")

print("=" * 60)
print("[4] 几何清理（焊接 + 三角化）")
for ob in objs:
    L.merge_doubles(ob, dist=0.0005)
    L.triangulate(ob)
print("    merged + triangulated")

print("=" * 60)
print("[5) 几何自检")
report = L.check_geometry(objs)
print("-" * 40)
print(json.dumps(report, ensure_ascii=False, indent=2))

print("=" * 60)
print("[6] 导出 GLB")
path = os.path.join(OUT_DIR, "test_scene.glb")
L.export_glb(objs, path, name="TestScene")
info = L.inspect_glb(path)
print("    JSON dump:", json.dumps(info, ensure_ascii=False))

print("=" * 60)
print("[DONE] 管线验证结束")
