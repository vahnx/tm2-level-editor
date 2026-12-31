import bpy, sys, tempfile, struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad

ad.register()
ctx = bpy.context
s = ctx.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
ad.course(s)
b = ad.car(s)
b.location = s["ad_spawn"]
ctx.view_layer.update()
m = ad.Motion(b, ad.collision(ctx))
m.keys.add("W")
high = 0
for i in range(720):
    m.step(1 / 120)
    high = max(high, b.location.z)
print("height, end", high, b.location)
assert high > 3.2 and 50 < b.location.y < 52
b.location = s["ad_spawn"]
ad.box("wall", (0, -26, 1), (7, 1, 2), s.collection, "Concrete")
ctx.view_layer.update()
m = ad.Motion(b, ad.collision(ctx))
m.keys.add("W")
for i in range(240):
    m.step(1 / 120)
print("wall", b.location)
assert -29 < b.location.y < -28
pos = b.location.copy()
bpy.data.objects.remove(bpy.data.objects["wall"], do_unlink=True)
ctx.view_layer.update()
m = ad.Motion(b, ad.collision(ctx))
assert b.location == pos
m.keys.add("W")
for i in range(150):
    m.step(1 / 120)
assert b.location.y > -24
with tempfile.TemporaryDirectory() as d:
    folder = Path(d)
    for ext in ("tms", "rmp", "grp"):
        (folder / ("arena." + ext)).write_bytes(b"")
    data = bytearray(128)
    data[:4] = b"DXSP"
    struct.pack_into("<5I", data, 12, 1024, 3, 1048, 1, 1056)
    struct.pack_into("<4I", data, 36, 1088, 0, 1112, 1)
    for i, v in enumerate([(0, 0, 0), (100, 0, 0), (0, 100, 0)]):
        struct.pack_into("<3h", data, 64 + 8 * i, *v)
    struct.pack_into("<BBBx3hxxI", data, 88, 0, 0, 4, 0, 1, 2, 3 << 16)
    (folder / "arena.dmd").write_bytes(data)
    (folder / "arena.ini").write_text(
        "[arena]\npoints=2\nstarts=0\nwarp1=0,0,0,1,2,3,0\n"
    )
    orig = struct.pack("<iih4h4bBB", 10, 20, 30, 1, 0, 0, 0, 2, 0, 0, 0, 1, 0) * 2
    (folder / "arena.pts").write_bytes(orig)
    ad.read_mod(s, folder)
    ctx.view_layer.update()
    out = ad.stage(s, tempfile.mkdtemp(dir=d))
    assert (out / "arena.pts").read_bytes() == orig
    bpy.data.objects["Spawn 0"].location.x += 3
    ctx.view_layer.update()
    updated = (ad.stage(s, tempfile.mkdtemp(dir=d)) / "arena.pts").read_bytes()
    assert updated == struct.pack("<i", 310) + orig[4:]
    assert (folder / "arena.pts").read_bytes() == orig
ad.unregister()
print("PASS")
