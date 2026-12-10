"""自检器的反向测试：故意造几种典型坏几何，确认检查器能抓到。
（一个从不报警的自检器等于没有自检器。）
"""
import bpy, bmesh, sys, os, json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpylib as L

L.reset_scene()

print("=" * 60)
print("[NEG-1] 孤立顶点：正常盒子 + 一个没连任何面的悬空点")
b = L.box("GoodBox", size=(2, 2, 2), material=L.new_material("m", (0.5, 0.5, 0.5)))
L.triangulate(b)
# 手工塞一个孤立顶点
bm = bmesh.new(); bm.from_mesh(b.data)
bm.verts.new((10, 10, 10))
bm.to_mesh(b.data); bm.free()
r1 = L.check_geometry([b], verbose=True)
print("  -> loose_verts =", r1["loose_verts"], "| 期望 >0 =>",
      "PASS" if r1["loose_verts"] > 0 else "FAIL")
print("  -> ok =", r1["ok"], "| 期望 False =>", "PASS" if r1["ok"] is False else "FAIL")

print("=" * 60)
print("[NEG-2] 反转法线：把盒子的面全部翻向内")
b2 = L.box("InvertedBox", size=(2, 2, 2), material=L.new_material("m", (0.5, 0.5, 0.5)))
L.triangulate(b2)
bm = bmesh.new(); bm.from_mesh(b2.data)
bmesh.ops.reverse_faces(bm, faces=bm.faces[:])   # 整体翻法线
bm.to_mesh(b2.data); bm.free()
r2 = L.check_geometry([b2], verbose=True)
print("  -> inverted_components =", r2["inverted_components"], "| 期望 >0 =>",
      "PASS" if r2["inverted_components"] > 0 else "FAIL")

print("=" * 60)
print("[NEG-3] 非流形：三个面共一条边（共享顶点索引）")
me = bpy.data.meshes.new("NonManifold")
me.from_pydata(
    [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
    [], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
me.update()
nf = bpy.data.objects.new("NonManifold", me)
bpy.context.scene.collection.objects.link(nf)
r3 = L.check_geometry([nf], verbose=True)
print("  -> non_manifold_edges =", r3["non_manifold_edges"], "| 期望 >0 =>",
      "PASS" if r3["non_manifold_edges"] > 0 else "FAIL")

print("=" * 60)
print("[NEG-3b] 非流形：坐标重合但索引不同 —— 焊接后才暴露")
me_b = bpy.data.meshes.new("NonManifoldCoincident")
me_b.from_pydata(
    [(0, 0, 0), (1, 0, 0), (0, 1, 0),
     (0, 0, 0), (1, 0, 0), (0, -1, 0),
     (0, 0, 0), (1, 0, 0), (0, 0, 1)],
    [], [(0, 1, 2), (3, 4, 5), (6, 7, 8)])
me_b.update()
nf_b = bpy.data.objects.new("NonManifoldCoincident", me_b)
bpy.context.scene.collection.objects.link(nf_b)
before = L.check_geometry([nf_b], verbose=True)
L.merge_doubles(nf_b, dist=0.0005)
after = L.check_geometry([nf_b], verbose=True)
print(f"  -> 焊接前 nm_edge={before['non_manifold_edges']} 焊接后 nm_edge={after['non_manifold_edges']}")
print("  -> 期望 焊接后 >0 =>", "PASS" if after["non_manifold_edges"] > 0 else "FAIL")
r3b_ok = after["non_manifold_edges"] > 0

print("=" * 60)
print("[NEG-4] 退化面：零面积三角形")
me2 = bpy.data.meshes.new("Degenerate")
me2.from_pydata([(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0)],
                [], [(0, 1, 2), (0, 1, 3)])
me2.update()
dg = bpy.data.objects.new("Degenerate", me2)
bpy.context.scene.collection.objects.link(dg)
r4 = L.check_geometry([dg], verbose=True)
print("  -> zero_area_faces =", r4["zero_area_faces"], "| 期望 >0 =>",
      "PASS" if r4["zero_area_faces"] > 0 else "FAIL")

print("=" * 60)
print("[NEG-5] 重复面")
me3 = bpy.data.meshes.new("DupFace")
me3.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                [], [(0, 1, 2), (0, 1, 2)])
me3.update()
dp = bpy.data.objects.new("DupFace", me3)
bpy.context.scene.collection.objects.link(dp)
r5 = L.check_geometry([dp], verbose=True)
print("  -> duplicate_faces =", r5["duplicate_faces"], "| 期望 >0 =>",
      "PASS" if r5["duplicate_faces"] > 0 else "FAIL")

print("=" * 60)
print("[NEG-6] 正常体必须不报警（假阳性检查）")
b3 = L.box("CleanBox", size=(3, 3, 3), material=L.new_material("m", (0.5, 0.5, 0.5)))
L.triangulate(b3)
r6 = L.check_geometry([b3], verbose=True)
print("  -> ok =", r6["ok"], "| 期望 True =>", "PASS" if r6["ok"] else "FAIL")

print("=" * 60)
print("[NEG-SUMMARY]")
results = {
    "孤立顶点": r1["loose_verts"] > 0,
    "反转法线": r2["inverted_components"] > 0,
    "非流形边": r3["non_manifold_edges"] > 0,
    "非流形边(焊接暴露)": r3b_ok,
    "退化面": r4["zero_area_faces"] > 0,
    "重复面": r5["duplicate_faces"] > 0,
    "正常体不误报": r6["ok"] is True,
}
for k, v in results.items():
    print(f"  {k}: {'PASS' if v else 'FAIL'}")
print("  ALL:", "PASS" if all(results.values()) else "FAIL")
