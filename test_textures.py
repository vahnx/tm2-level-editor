"""Painting and imported pictures, checked in the exported game data. Needs your own disc and game.
Add -- --play for a real match with screenshots in .local/textures."""
import bpy, json, math, struct, subprocess, sys, tempfile, time
from pathlib import Path
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad
import native_bridge as native
import textures as tx

ad.register()
window = bpy.context.window
assert bpy.ops.arena.level(level="LA") == {"FINISHED"}
s = window.scene
s.ad_ai = 0
car = s.ad_car
# Route point 74 has a single link, so the game always faces the car down the same straight.
car.location = next(o for o in s.objects if o.get("ad_node") == 74).location
disc = dict(zip(native.EXT, ad.disc_files(s.ad_disc, native.LA_FILES)))


def export():
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory() as d:
        out, notes = ad.prepare_native(s, Path(d))
        return {p.name: p.read_bytes() for p in out.iterdir()}, notes


def select(*objects):
    for o in bpy.context.selected_objects:
        o.select_set(False)
    for o in objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


t = time.time()
assert bpy.ops.arena.textures() == {"FINISHED"}
cat = tx.catalog(s)
swatches = tx.listed(s)
assert len(swatches) > 300 and len(tx._items) == len(swatches)
print("catalog", len(swatches), round(time.time() - t, 1), "s", {k: sum(w["auto"] == k for w in swatches) for k, _, _ in tx.AUTO[2:]})

# A large upright texture, so it is easy to see.
pick = next(w for w in swatches if w["auto"] == "WALLS" and w["rect"][2] - w["rect"][0] >= 31)
s.ad_swatch = pick["id"]
wall = ad.box("Barrier", car.location + Vector((0, -9, 2)), (12, 1, 5), s.collection, "Concrete")
wall["ad_prop"] = "WALL"
bpy.context.view_layer.update()
def untouched():
    """The disc's arena as a test match gets it: pads that lead nowhere are off."""
    return native.move_pads(disc["dmd"], ad.pad_moves(s, "LA"))


plain = export()[0]["arena.dmd"]
select(wall)
assert bpy.ops.arena.paint() == {"FINISHED"}
assert all(tx.face_values(wall))
painted = export()[0]["arena.dmd"]
record = struct.pack("<I", 0x95840000)
assert painted[len(disc["dmd"]) :].count(record) >= 6 and len(painted) > len(plain)
print("wall paint", painted[len(disc["dmd"]) :].count(record), "tiles")
# The preview keeps its tile size when the barrier is made longer.
def span():
    uv = wall.data.uv_layers.active.data
    # Turned and mirrored pictures run into negative coordinates, so measure each side's extent.
    total = 0
    for p in wall.data.polygons:
        for k in (0, 1):
            values = [uv[i].uv[k] for i in p.loop_indices]
            total += max(values) - min(values)
    return total
before = span()
wall.scale.x = 2
bpy.context.view_layer.update()
bpy.context.evaluated_depsgraph_get()
assert span() > before, (before, span())
wall.scale.x = 1
bpy.context.view_layer.update()
assert bpy.ops.arena.paint(erase=True) == {"FINISHED"}
assert export()[0]["arena.dmd"] == plain
assert bpy.ops.arena.paint() == {"FINISHED"}

# Scenery: paint a piece, then put it back exactly.
bpy.data.objects.remove(wall)
assert export()[0]["arena.dmd"] == untouched()
piece = next(o for o in s.objects if o.get("ad_piece") == 40)
uv_before = [tuple(u.uv) for u in piece.data.uv_layers.active.data]
slots = [p.material_index for p in piece.data.polygons]
select(piece)
assert bpy.ops.arena.paint() == {"FINISHED"}
files, notes = export()
changed = sum(a != b for a, b in zip(files["arena.dmd"], untouched()))
assert len(files["arena.dmd"]) == len(untouched()) and changed and not notes, (changed, notes)
assert files["arena.tms"] == disc["tms"]
print("scenery paint changed", changed, "bytes")
assert bpy.ops.arena.paint(erase=True) == {"FINISHED"}
assert export()[0]["arena.dmd"] == untouched()
assert uv_before == [tuple(u.uv) for u in piece.data.uv_layers.active.data]
assert slots == [p.material_index for p in piece.data.polygons]

# Repainting a face with its own texture changes nothing but, at most, how it is turned.
face = next(p.index for p in piece.data.polygons if tx.swatch_of(s, piece, p.index)[0])
ident, swatch = tx.swatch_of(s, piece, face)
tx.paint_faces(s, piece, [face], tx.add_paint(s, swatch))
same = sum(a != b for a, b in zip(export()[0]["arena.dmd"], untouched()))
print("own texture repaint changes", same, "bytes")
assert same <= 8
tx.paint_faces(s, piece, [face], 0)

# Favorites and own categories (put back afterwards).
store = tx.store()
kept = store.read_bytes() if store.exists() else None
try:
    s.ad_swatch = pick["id"]
    assert bpy.ops.arena.favorite() == {"FINISHED"}
    assert bpy.ops.arena.categorize("EXEC_DEFAULT", name="Test bricks") == {"FINISHED"}
    s.ad_category = "MY_Test bricks"
    assert [w["id"] for w in tx.listed(s)] == [pick["id"]]
    s.ad_category = "FAVORITE"
    assert pick["id"] in [w["id"] for w in tx.listed(s)]
    s.ad_category = "ALL"
finally:
    if kept is None:
        store.unlink(missing_ok=True)
    else:
        store.write_bytes(kept)

# An imported picture: written into the texture file, same size, only near that texture.
with tempfile.TemporaryDirectory() as d:
    img = bpy.data.images.new("checker", 64, 64, alpha=True)
    import numpy as np
    y, x = np.mgrid[0:64, 0:64]
    rgba = np.ones((64, 64, 4), np.float32)
    rgba[:, :, :3] = np.where((((x // 16) + (y // 16)) % 2)[:, :, None] == 0, (1, 0, 1), (0, 1, 0))
    img.pixels.foreach_set(rgba.ravel())
    Path(".local/textures").mkdir(parents=True, exist_ok=True)
    img.filepath_raw, img.file_format = str(Path(".local/textures/checker.png").resolve()), "PNG"
    img.save()
    pick = next(w for w in swatches if w["own"] and w["auto"] == "WALLS" and w["rect"][2] - w["rect"][0] >= 31)
    print("full color textures", sum(w["own"] for w in swatches))
    s.ad_swatch = pick["id"]
    assert bpy.ops.arena.import_texture(filepath=img.filepath_raw) == {"FINISHED"}
files, _ = export()
assert len(files["arena.tms"]) == len(disc["tms"]) and files["arena.tms"] != disc["tms"]
assert files["arena.dmd"] == untouched()
shown = tx.decode(ad.video_memory(files["arena.tms"]), pick)
colors = shown[:, :, :3].reshape(-1, 3)
print("imported picture: own palette", tx.replaced(s)[0]["own"], "colors", len(np.unique(colors.round(2), axis=0)), "mean", colors.mean(0).round(2))

# Saved and reopened: paints and the imported picture stay.
select(piece)
assert bpy.ops.arena.paint() == {"FINISHED"}
want = export()[0]
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    path = str(Path(d) / "painted.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    window = bpy.context.window_manager.windows[0]
    s = window.scene = next(x for x in bpy.data.scenes if x.get("ad_la"))
    got = export()[0]
    assert got["arena.dmd"] == want["arena.dmd"] and got["arena.tms"] == want["arena.tms"]
print("Textures PASS", flush=True)

if "--play" in sys.argv:
    s["ad_replaced"] = "[]"
    for o in [o for o in s.objects if tx.paintable(s, o)]:
        tx.apply(s, o, range(len(o.data.polygons)), 0)
    car = s.ad_car
    assert bpy.ops.arena.textures() == {"FINISHED"}
    s.ad_swatch = pick["id"]
    wall = ad.box("Barrier", car.location + Vector((0, -9, 2)), (12, 1, 5), s.collection, "Concrete")
    wall["ad_prop"] = "WALL"
    bpy.context.view_layer.update()
    exe = Path(native.find_install()[0])
    shots = Path(".local/textures").resolve()

    def play(name):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            bpy.context.view_layer.update()
            out, _ = ad.prepare_native(s, Path(d))
            (shots / name).mkdir(parents=True, exist_ok=True)
            env = native.environment()
            env["TM2PC_BENCH"] = "300,520"
            run = subprocess.run(
                native.command(exe, out, "roadkill", 0)
                + ["--vblanks", "520", "--shot-dir", str(shots / name), "--shots", "480v"],
                cwd=exe.parent, env=env, capture_output=True, timeout=55,
            )
            assert run.returncode == 0, (run.stdout + run.stderr)[-900:]
        print("PLAY", name, sorted(p.name for p in (shots / name).iterdir()), flush=True)

    play("flat")
    select(wall)
    assert bpy.ops.arena.paint() == {"FINISHED"}
    play("painted")
    assert bpy.ops.arena.import_texture(filepath=str(Path(".local/textures/checker.png").resolve())) == {"FINISHED"}
    play("imported")
    print("Native texture play done", flush=True)
ad.unregister()
