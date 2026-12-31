"""Edits become separate levels and the originals always open clean. Uses a temporary levels folder."""
import bpy, os, sys, tempfile, time
from pathlib import Path

folder = Path(tempfile.mkdtemp(prefix="arena-levels-"))
os.environ["TM2_LEVEL_EDITOR_LEVELS"] = str(folder)
sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad
import native_bridge as native
import textures as tx

ad.register()
window = bpy.context.window
disc = Path(ad.DISC)
picture = folder / "picture.png"
img = bpy.data.images.new("picture", 8, 8)
img.pixels.foreach_set([0.9, 0.1, 0.3, 1.0] * 64)
img.filepath_raw, img.file_format = str(picture), "PNG"
img.save()
stamp = disc.stat().st_mtime_ns, disc.stat().st_size


def go(**k):
    assert bpy.ops.arena.level(**k) == {"FINISHED"}
    return window.scene


def export(s):
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory() as d:
        out, _ = ad.prepare_native(s, Path(d))
        return {e: (out / ("arena." + e)).read_bytes() for e in native.EXT}


keys = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else ["PARIS"]
for key in keys:
    name = native.LEVELS[key][0]
    original = dict(zip(native.EXT, ad.disc_files(str(disc), native.level_paths(key))))
    s = go(level=key)
    # Looking around, or driving the preview car, is not an edit.
    s.ad_car.location.x += 5
    go(level=key)
    assert window.scene == s and not list(folder.glob(f"My {name}*"))
    # An edit is saved as a new level when leaving, and the original opens clean.
    ob = ad.box("Barrier", s.ad_car.location, (7, 1, 2), s.collection, "Concrete")
    ob["ad_prop"] = "WALL"
    node = next(o for o in s.objects if o.get("ad_node") == 3)
    node.location.x += 2
    assert bpy.ops.arena.textures() == {"FINISHED"}
    swatches = sorted(tx.catalog(s)["swatches"].values(), key=lambda w: (not w["own"], -w["area"]))
    tx.choose(s, swatches[0]["id"])
    assert bpy.ops.arena.import_texture(filepath=str(picture)) == {"FINISHED"}
    t = time.time()
    mine = export(s)
    assert mine["tms"] != original["tms"]
    clean = go(level=key)
    print(key, "save and reopen", round(time.time() - t, 1), "s", flush=True)
    assert clean != s and ad.title_of(s) == f"My {name} 1", ad.title_of(s)
    assert export(clean) == original != mine
    # A second set of edits gets its own level.
    next(o for o in clean.objects if o.get("ad_node") == 5).location.x += 1
    go(mine=f"My {name} 1")
    assert window.scene == s and ad.title_of(clean) == f"My {name} 2"
    # As after a restart: only the files remain.
    window.scene = bpy.data.scenes.new("Other")
    for old in (s, clean):
        bpy.data.scenes.remove(old)
    bpy.data.orphans_purge(do_recursive=True)
    back = go(mine=f"My {name} 1")
    assert export(back) == mine
    assert ad.guide_collection(back) and back.ad_car and not ad.edited(back)
    # Its textures come back from the disc.
    image = back["ad_texture_material"].node_tree.nodes["Disc preview"].image
    assert max(image.pixels[:4000]) > 0
    assert bpy.ops.arena.rename(title="Tower: Jump!") == {"FINISHED"}
    names = ad.my_levels()
    assert f"My {name} 2" in names and "Tower Jump" in names and f"My {name} 1" not in names
    try:
        bpy.ops.arena.rename(title=f"my {name} 2")
    except RuntimeError as e:
        assert "already have" in str(e)
    else:
        raise AssertionError("Overwrote another level")
    assert bpy.ops.arena.rename(title=f"Done {name}") == {"FINISHED"}
    assert export(go(level=key)) == original
    print("MY LEVELS", key, "PASS", flush=True)
assert stamp == (disc.stat().st_mtime_ns, disc.stat().st_size)
ad.unregister()
for f in folder.iterdir():
    f.unlink()
folder.rmdir()
