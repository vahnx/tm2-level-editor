import bpy, sys, math
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad

ad.register()
ctx = bpy.context
s = ctx.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
ad.load_la(s)
b = ad.car(s)
b.location = s["ad_spawn"]
ctx.view_layer.update()
tree = ad.collision(ctx)
print("ground", tree.ray_cast((0, 0, 1), (0, 0, -1)))
assert len([o for o in s.objects if o.get("ad_base") and not o.hide_select]) > 100
assert len([o for o in s.objects if "ad_node" in o]) == 79
b.rotation_euler = (0, 0, math.pi / 2)
m = ad.Motion(b, tree)
m.keys.add("W")
for _ in range(240):
    m.step(1 / 120)
assert b.location.x < -19 and 0 < b.location.z < 4
print("LA PASS", b.location)
pieces = [o for o in s.objects if o.get("ad_base")]
mat = s["ad_texture_material"]
tex = mat.node_tree.nodes["Disc preview"]
assert tex.image.has_data and not tex.image.packed_file


def mapped():
    return sum(
        1
        for o in pieces
        for poly in o.data.polygons
        if o.data.materials[poly.material_index] == mat
    )


n = mapped()
print(
    "Textured faces after validation",
    n,
    "of",
    sum(len(o.data.polygons) for o in pieces),
)
assert n > 9500
assert all(o.data.uv_layers.active for o in pieces)
assert all(
    0 <= v <= 1 for o in pieces for uv in o.data.uv_layers.active.data for v in uv.uv
)
tex.image.pixels[0] = 0.5
ad.reload_disc(None)
assert mapped() == n
for o in pieces:
    o.data.uv_layers.remove(o.data.uv_layers.active)
    o.data.materials.pop(index=2)
assert ad.refresh_preview(s) == 0
assert mapped() == n
print("Refresh count", mapped())
assert len(s["ad_sky"].data.polygons) == 72
assert s["ad_car_mat"] in b.data.materials[:]
tracks = [(ob, ob.data) for ob in s.objects if ob.get("ad_frames")]
assert len(tracks) == 24
ad.display_frames(tracks, 1.31, 0.25)
assert all(o.data != base for o, base in tracks)
ad.display_frames(tracks, None)
assert all(o.data == base for o, base in tracks)
bank = ad.disc_files(s.ad_disc, ["SCREEN/UACORE.VAB"])[0]
for i in (7, 12, 17):
    pcm = ad.bank_pcm(bank, i)
    assert pcm.shape[1] == 1 and 0.01 < pcm.std() < 1
print("Sky, vehicle, effect frames and sound bank PASS")
