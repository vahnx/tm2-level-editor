"""Share an edited level, open it from a clean original and get identical game files. Bad files are refused.
Needs your own disc. Uses temporary folders. Add level names after -- to choose them."""
import base64, bpy, collections, json, math, os, pickle, shutil, sys, tempfile, time
from pathlib import Path

folder = Path(tempfile.mkdtemp(prefix="arena-levels-"))
sent = Path(tempfile.mkdtemp(prefix="arena-shared-"))
os.environ["TM2_LEVEL_EDITOR_LEVELS"] = str(folder)
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
from mathutils import Vector
import tm2_level_editor as ad
import native_bridge as native
import textures as tx

ad.register()
window = bpy.context.window


def go(**k):
    assert bpy.ops.arena.level(**k) == {"FINISHED"}
    return window.scene


def export(s):
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory() as d:
        out, _ = ad.prepare_native(s, Path(d))
        return {p.name: p.read_bytes() for p in out.iterdir() if p.name != "mod.ini"}  # it gets a new id each time


def forget():
    """As on someone else's computer: no open levels, and nothing left over from them."""
    window.scene = bpy.data.scenes.new("Other")
    for x in [x for x in bpy.data.scenes if x.get("ad_la")]:
        bpy.data.scenes.remove(x)
    bpy.data.orphans_purge(do_recursive=True)
    for img in [i for i in bpy.data.images if i.name.startswith("AD ")]:
        bpy.data.images.remove(img)
    for mat in [m for m in bpy.data.materials if m.name.startswith("AD paint")]:
        bpy.data.materials.remove(mat)
    tx._catalogs.clear()


def receive(path):
    assert bpy.ops.arena.open_shared(filepath=str(path)) == {"FINISHED"}
    return window.scene


def unshared(s):
    """A piece and vertex nothing else uses, and a piece none of whose vertices are shared (or None)."""
    data = ad.disc_files(ad.DISC, native.level_paths(s["ad_level"])[:1])[0]
    binding = {"pieces": [], "pickups": [], "faces": []}
    ad.model(data, [], bindings=binding)
    uses = collections.Counter(off for offsets, _ in binding["pieces"] for off in offsets)
    k, j = next((k, j) for k, (offsets, _) in enumerate(binding["pieces"])
                for j, off in enumerate(offsets) if uses[off] == 1)
    whole = next((k for k, (offsets, _) in reversed(list(enumerate(binding["pieces"])))
                  if all(uses[off] == 1 for off in offsets)), None)
    return k, j, whole


def edit(s):
    """One of everything a shared level carries."""
    pieces = {o["ad_piece"]: o for o in s.objects if o.get("ad_base")}
    nodes = {o["ad_node"]: o for o in s.objects if "ad_node" in o}
    guides = ad.guide_collection(s)
    # Terrain: one vertex that no other piece shares.
    k, j, _ = unshared(s)
    pieces[k].data.vertices[j].co.z += 0.37
    # Route points and the parked car.
    nodes[3].location.x += 2.13
    nodes[7].location += Vector((-1.5, 0.25, 0.5))
    s.ad_car.location = nodes[7].location + Vector((0.3, 0, 0.56))
    s.ad_car.rotation_euler.z += 0.4
    # Items: one moved, one new, one Shift+D copy.
    item = next(o for o in s.objects if o.get("ad_pickup") == 1)
    item.location.x += 1.234
    ident = ad.model(ad.disc_files(ad.DISC, native.level_paths(s["ad_level"])[:1])[0])[2][0][0]
    ad.add_item(s, ident).location = (3.3, 4.4, 2.2)
    copy = next(o for o in s.objects if o.get("ad_pickup") == 2).copy()
    guides.objects.link(copy)
    copy.location.y += 3.7
    # Two teleporters, and the level's warps if it has any.
    for x in (0, 20):
        a = ad.add_teleporter(s)
        b = next(o for o in s.objects if o.get("ad_tele") == a["ad_tele"] and o["ad_end"] == 1)
        a.location, b.location = (x + 1.11, 20, 2), (-30, x + 5.55, 1)
        a.scale = (1.7,) * 3
        b.rotation_euler.z = 2.1 + x
    warps = {(o["ad_warp"], o["ad_end"]): o for o in s.objects if "ad_warp" in o}
    if warps:
        warps["warp1", 0].location.x += 3
        warps["warp1", 1].location.y -= 2
        bpy.data.objects.remove(warps["warp2", 0])
    # A barrier and a ramp beside the car.
    for kind, away in (("WALL", 9), ("RAMP", 20)):
        spot = s.ad_car.location + Vector((0, -away, 0.5))
        prop = ad.box("Ramp" if kind == "RAMP" else "Barrier", spot, (7, 10 if kind == "RAMP" else 1, 2),
                      s.collection, "Jump" if kind == "RAMP" else "Concrete", kind == "RAMP")
        prop["ad_prop"] = kind
    props = [o for o in s.objects if o.get("ad_prop")]
    props[0].scale = (1.9, 1, 1.3)
    props[1].location.x += 0.77
    # Paint: a piece, a barrier's sides with a picked-up brightness, and an imported picture.
    assert bpy.ops.arena.textures() == {"FINISHED"}
    listing = tx.listed(s)
    own = next(w for w in listing if w["own"] and w["rect"][2] - w["rect"][0] >= 31)
    other = next(w for w in listing if w["id"] != own["id"] and w["rect"][2] - w["rect"][0] >= 31)
    tx.paint_faces(s, props[0], list(range(6)), tx.add_paint(s, own, 1.5))
    tx.paint_faces(s, props[1], [1, 3], tx.add_paint(s, dict(other, tint=[90, 100, 110], rot=1, flip=1)))
    face = next(p.index for p in pieces[40].data.polygons if tx.swatch_of(s, pieces[40], p.index)[0])
    tx.paint_faces(s, pieces[40], [face], tx.add_paint(s, other))
    # A rectangle the grid does not list, as a script can paint.
    a, b, c, e = own["rect"]
    part = dict(own, rect=[a, b, a + (c - a) // 2, e], tint=[127, 127, 127])
    tx.paint_faces(s, props[1], [2], tx.add_paint(s, part))
    tx.choose(s, own["id"])
    picture = sent / "picture.png"
    img = bpy.data.images.new("picture", 16, 16, alpha=True)
    y, x = np.mgrid[0:16, 0:16]
    rgba = np.ones((16, 16, 4), np.float32)
    rgba[:, :, 0], rgba[:, :, 1] = x / 15, y / 15
    rgba[:4, :4, 3] = 0
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw, img.file_format = str(picture), "PNG"
    img.save()
    assert bpy.ops.arena.import_texture(filepath=str(picture)) == {"FINISHED"}
    bpy.data.images.remove(img)
    # A mesh of the user's own that the game cannot use.
    ad.mesh("My statue", [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], s.collection, "Concrete")


def round_trip(s, name):
    path = sent / (name + ad.SHARE_EXT)
    want = export(s)
    assert bpy.ops.arena.share(filepath=str(path)) == {"FINISHED"}  # the button
    skipped = ad.skipped_objects(s)
    d = json.loads(path.read_text("utf8"))
    forget()
    got = receive(path)
    have = export(got)
    assert sorted(have) == sorted(want)
    assert have == want, [n for n in want if want[n] != have[n]]
    assert not ad.edited(got)
    return path, d, skipped, got


keys = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else ["PARIS", "LA"]
for key in keys:
    name = native.LEVELS[key][0]
    started = time.time()

    # An untouched level shares nothing and opens as the original.
    original = export(go(level=key))
    path, d, skipped, got = round_trip(window.scene, key + "-plain")
    assert d["level"] == key and d["car"] is None and not skipped
    assert not any(d[n] for n in ("terrain", "route", "moved_items", "added_items", "teleporters",
                                   "warps", "props", "paints", "pictures")), d
    assert export(got) == original
    forget()

    # Everything edited.
    s = go(level=key)
    edit(s)
    assert export(s) != original
    # A piece moved as a whole still comes through, where the level has one that shares no corners.
    _, _, whole = unshared(s)
    if whole is not None:
        next(o for o in s.objects if o.get("ad_piece") == whole).location.z += 0.5
    assert ad.keep(s)
    title = ad.title_of(s)
    saved = (folder / (title + ".blend")).read_bytes()
    path, d, skipped, got = round_trip(s, key)
    assert skipped == ["My statue"], skipped
    assert d["terrain"] and d["route"] and d["moved_items"] and len(d["added_items"]) == 2
    assert len(d["teleporters"]) == 2 and len(d["props"]) == 2 and len(d["pictures"]) == 1
    assert bool(d["warps"]) == (key in ("PARIS", "HOLLAND"))
    # Only changes are in it, no level: small, and nothing about untouched vertices.
    # One paint stroke can repeat over hundreds of pieces, so painted faces are not counted.
    rest = dict(d, pictures=[], terrain=[{k: v for k, v in x.items() if k != "paint"} for x in d["terrain"]
                                         if len(x) > 2 or "paint" not in x])
    assert len(json.dumps(rest)) < 5000, len(json.dumps(rest))
    assert sum(len(x.get("verts", [])) for x in d["terrain"]) < 20
    # Nothing was overwritten: the sender's level stands and each opening is a new one.
    assert ad.title_of(got) == title + " 2" and (folder / (title + ".blend")).read_bytes() == saved
    again = (folder / (title + " 2.blend")).read_bytes()
    forget()
    assert ad.title_of(receive(path)) == title + " 3"
    assert (folder / (title + " 2.blend")).read_bytes() == again
    # It is an ordinary level afterwards: it reopens the same.
    want = export(window.scene)
    forget()
    assert export(go(mine=title + " 3")) == want
    forget()
    print("SHARE", key, "PASS", path.stat().st_size, "bytes", round(time.time() - started), "s", flush=True)

# ---- files from strangers
good = json.loads((sent / (keys[0] + ad.SHARE_EXT)).read_text("utf8"))
forget()
bad = sent / ("bad" + ad.SHARE_EXT)


def state():
    return (len(bpy.data.scenes), sorted(p.name for p in folder.iterdir()),
            len([i for i in bpy.data.images if i.name.startswith("AD import")]))


def refused(content, text="", what=""):
    bad.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode("utf8"))
    before, here = state(), window.scene
    try:
        bpy.ops.arena.open_shared(filepath=str(bad))
    except RuntimeError as e:
        assert text in str(e), (what, e)
    else:
        raise AssertionError("Accepted: " + (what or text))
    assert state() == before and window.scene == here, (what, before, state())


def changed(change):
    d = json.loads(json.dumps(good))
    change(d)
    return d


damaged = "damaged"
refused(b"", damaged)
refused(b"not json", damaged)
refused(b"\xff\xfe\x00", damaged)
refused(pickle.dumps(good), damaged)
refused(b"BLENDER-v502" + bytes(100), damaged)
refused(b"[" * 100000, damaged)
refused(b"[1,2,3]", damaged)
refused(b" " * (ad.SHARE_LIMIT + 1), damaged, "too big")
refused(changed(lambda d: d.update(version=2)), "newer")
refused(changed(lambda d: d.update(disc="0" * 64)), "different copy")
cases = {
    "unknown key": lambda d: d.update(script="import os"),
    "missing key": lambda d: d.pop("props"),
    "unknown level": lambda d: d.update(level="MARS"),
    "level not text": lambda d: d.update(level=["PARIS"]),
    "name not text": lambda d: d.update(name=5),
    "not a number": lambda d: d["car"]["at"].__setitem__(0, float("nan")),
    "infinite": lambda d: d["car"]["at"].__setitem__(0, float("inf")),
    "huge number": lambda d: d["car"]["at"].__setitem__(0, 10**400),
    "bool as number": lambda d: d["route"][0].__setitem__(1, True),
    "text as number": lambda d: d["route"][0].__setitem__(1, "5"),
    "negative index": lambda d: d["route"][0].__setitem__(0, -1),
    "same piece twice": lambda d: d["terrain"].append(d["terrain"][0]),
    "paint number": lambda d: d["props"][0]["paint"].__setitem__(0, [0, 99]),
    "too many props": lambda d: d.update(props=d["props"] * 200),
    "too many items": lambda d: d.update(added_items=d["added_items"] * 100),
    "nine teleporters": lambda d: d.update(teleporters=d["teleporters"] * 5),
    "seven corners": lambda d: d["props"][0]["verts"].pop(),
    "unknown prop": lambda d: d["props"][0].update(kind="BOMB"),
    "tint": lambda d: d["paints"][0].update(tint=[0, 0, 999]),
    "rectangle": lambda d: d["paints"][0].update(rect=[9, 0, 1, 5]),
    "rectangle size": lambda d: d["pictures"][0].update(rect=[0, 0, 999, 5]),
}
for what, change in cases.items():
    refused(changed(change), damaged, what)
# These pass the first check and only fail against the disc.
later = {
    "piece": lambda d: d["terrain"][0].update(piece=19999),
    "vertex": lambda d: d["terrain"][0].update(verts=[[19999, 0, 0, 1]]),
    "face": lambda d: d["terrain"][0].update(paint=[[19999, 0]]),
    "route point": lambda d: d["route"][0].__setitem__(0, 139),
    "item": lambda d: d["moved_items"][0].__setitem__(0, 127),
    "copied item": lambda d: d["added_items"][0].__setitem__(0, 127),
    "texture": lambda d: d["paints"][0].update(page=12345),
    "picture place": lambda d: d["pictures"][0].update(clut=54321),
    "picture size": lambda d: d["pictures"][0].update(pixels=base64.b64encode(b"1234").decode()),
    "picture text": lambda d: d["pictures"][0].update(pixels="!!!!"),
}
for what, change in later.items():
    refused(changed(change), "does not fit", what)
# And one the game itself could not hold.
refused(changed(lambda d: d["props"][0].update(size=[-1, 1, 1])), "positive scale")

# A name cannot reach outside My levels, or be one Windows will not take.
inside = folder.parent
for name, title in (("..\\..\\escape", "escape"), ("../../etc/passwd", "etcpasswd"), ("CON", None), ("   ", None)):
    forget()
    bad.write_text(json.dumps(changed(lambda d: d.update(name=name))), "utf8")
    got = ad.title_of(receive(bad))
    assert got.startswith(title or "Shared " + native.LEVELS[good["level"]][0]), got
    assert (folder / (got + ".blend")).is_file()
assert not (inside / "escape.blend").exists() and not (inside.parent / "escape.blend").exists()
print("SHARE refusals PASS", flush=True)

ad.unregister()
for f in (folder, sent):
    shutil.rmtree(f, ignore_errors=True)
