"""Items and teleporters: add, move, copy and reopen. Add -- --play for real matches. Uses a temporary levels folder."""
import bpy, math, os, shutil, subprocess, sys, tempfile
from pathlib import Path

folder = Path(tempfile.mkdtemp(prefix="arena-levels-"))
os.environ["TM2_LEVEL_EDITOR_LEVELS"] = str(folder)
sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad
import native_bridge as native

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


def picks(files):
    return ad.model(files["arena.dmd"])[2]


def lines(files, start):
    return [l for l in files["arena.ini"].decode().splitlines() if l.startswith(start)]


def refused(s, text):
    try:
        export(s)
    except ValueError as e:
        assert text in str(e), e
    else:
        raise AssertionError("Expected refusal: " + text)


def marker(s, key, value, end=None):
    return next(o for o in s.objects if o.get(key) == value and (end is None or o.get("ad_end") == end))


s = go(level="PARIS")
before = export(s)
assert lines(before, "warp") == [l for l in native.LEVELS["PARIS"][4] if l.startswith("warp")]
assert not lines(before, "tele") and not ad.edited(s)
old = picks(before)

# A disc warp moves, and moving it counts as an edit.
marker(s, "ad_warp", "warp1", 0).location.x += 3
assert ad.edited(s)
# The pad itself goes along: the old box is sunk and a copy sits under the top node.
def pad_count(files):
    return sorted(p[0] for p in native.warp_pads(files["arena.dmd"]))


assert lines(export(s), "warp1 =") == ["warp1 = -84, 7920, 192, 0, 7584, 832, 2"]
assert pad_count(before) == [694, 695] and pad_count(export(s)) == [694, 694, 695]
marker(s, "ad_warp", "warp1", 0).location.x -= 3
assert export(s) == before
marker(s, "ad_warp", "warp2", 1).location.x += 1
assert lines(export(s), "warp2 =") == ["warp2 = 0, -6144, 232, 100, -6144, 1344, 2"] and not lines(export(s), "tele")
assert list(ad.pad_moves(s, "PARIS")) == [696]
# A deleted entrance switches its pad off.
bpy.data.objects.remove(marker(s, "ad_warp", "warp2", 0))
assert ad.pad_moves(s, "PARIS")[695] is None

# A new item, then a Shift+D copy of an original one. The originals keep their places.
ident = old[0][0]
new = ad.add_item(s, ident)
copy = marker(s, "ad_pickup", 0).copy()
s.collection.objects.link(copy)
copy.location.x += 4
more = picks(export(s))
assert len(more) == len(old) + 2
assert [p[0] for p in more[: len(old)]] == [p[0] for p in old]
assert all((a[1] - b[1]).length < 0.02 for a, b in zip(more, old))
assert sorted(p[0] for p in more[len(old) :]) == [ident, ident]
for spot in (new.location, copy.location):
    assert min((p[1] - spot).length for p in more[len(old) :]) < 0.02

# Teleporters: where, how big and which way out all follow the markers.
a = ad.add_teleporter(s)
b = marker(s, "ad_tele", 1, 1)
a.location, b.location = (10, 20, 2), (-30, 5, 1)
a.scale = (2, 2, 2)
b.rotation_euler.z = -math.pi / 2
assert lines(export(s), "tele") == ["tele1 = 1000, 2000, 200, 500, -3000, 500, 100, 90"]

# All of it is still there after saving and opening again.
saved = export(s)
assert ad.keep(s)
title = ad.title_of(s)
window.scene = bpy.data.scenes.new("Other")
bpy.data.scenes.remove(s)
bpy.data.orphans_purge(do_recursive=True)
s = go(mine=title)
assert export(s) == saved and not ad.edited(s)
assert not [o for o in s.objects if o.get("ad_warp") == "warp2" and o["ad_end"] == 0]

# Half a teleporter, too many items and a kind the level lacks are refused.
b = marker(s, "ad_tele", 1, 1)
bpy.data.objects.remove(b)
refused(s, "entrance and its exit")
bpy.data.objects.remove(marker(s, "ad_tele", 1, 0))
extras = [ad.add_item(s, ident) for _ in range(native.ITEM_LIMIT)]
refused(s, "items. Delete")
for ob in extras:
    bpy.data.objects.remove(ob)
extras = ad.add_item(s, 499)
refused(s, "to copy")
bpy.data.objects.remove(extras)
assert len(picks(export(s))) == len(old) + 2
print("Items and teleporters PASS", flush=True)


def play(s, cars=0, vblanks=600, **extra):
    """Run a short real match holding accelerate. Returns the log and the car's path."""
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        out, _ = ad.prepare_native(s, Path(d))
        trace = Path(d) / "cam.txt"
        env = native.environment()
        env["TM2PC_PAD1_SCRIPT"] += f",400:square,{vblanks}:-"
        env["TM2PC_BENCH"] = f"300,{vblanks}"
        env["TM2PC_CAM_TRACE"] = str(trace)
        env.update(extra)
        exe = Path(native.find_install()[0])
        run = subprocess.run(
            native.command(exe, out, "roadkill", cars) + ["--vblanks", str(vblanks)],
            cwd=exe.parent, env=env, capture_output=True, timeout=120,
        )
        log = (run.stdout + run.stderr).decode("utf8", errors="replace")
        assert run.returncode == 0, log[-900:]
        return log, [tuple(map(int, l.split()[8:11])) for l in trace.read_text().splitlines()]


if "--play" in sys.argv:
    # Route point 74 in Los Angeles has one link, so the car always faces down the same straight.
    s = go(level="LA")
    s.ad_ai = 0
    s.ad_car.location = marker(s, "ad_node", 74).location
    start = s.ad_car.location * ad.SCALE

    # Every item place, original and added, as the game itself holds them.
    count = len(picks(export(s)))
    new = ad.add_item(s, 430)
    new.location = s.ad_car.location + ad.Vector((0, -6, -0.56))
    spot = native.xyz(new.location)
    sent = picks(export(s))
    log, _ = play(s, vblanks=500 + 120 * (count + 16), TM2PC_TEST_PICKUP_TOUR="400", TM2PC_PICKUP_DEBUG="1")
    wanted = [l for l in log.splitlines() if "pickup" in l]
    print("\n".join(wanted[:4] + wanted[-8:]), flush=True)
    # The game numbers its places itself, so find the added one by where it is.
    tour = [l.split() for l in wanted if l.startswith("pickup tour:")]
    slots = {w[5] for w in tour if w[7] == "430" and w[11:13] == [str(spot[0]), str(spot[1])]}
    print("added item", spot, "slots", slots, "places seen", len({w[5] for w in tour}), "of", count + 1, flush=True)
    # Every item is there. The game adds some places of its own.
    assert slots and len({w[5] for w in tour}) >= count + 1
    held = {(w[11], w[12]) for w in tour}
    missing = [p for p in sent if tuple(map(str, native.xyz(p[1])[:2])) not in held]
    assert not missing, missing
    assert any(f"took kind 430 at slot {n}:" in l for n in slots for l in wanted), "The added item was not collected"

    # A teleporter across the road ahead takes the car to its exit.
    bpy.data.objects.remove(new)
    a = ad.add_teleporter(s)
    b = marker(s, "ad_tele", 1, 1)
    a.location = s.ad_car.location + ad.Vector((0, -8, 0))
    b.location = marker(s, "ad_node", 24).location
    log, path = play(s, TM2PC_MODS_DEBUG="1")
    print([l for l in log.splitlines() if "teleporter" in l], flush=True)
    goal = native.xyz(b.location)
    assert min(math.dist(p[:2], goal[:2]) for p in path) < 600, (goal, path[-1])

    # A moved Paris warp takes the car from its new entrance, and a pad's moved exit is where it puts one.
    s = go(level="PARIS")
    s.ad_ai = 0
    nodes = {o["ad_node"]: o for o in s.objects if "ad_node" in o}
    here = next(o for _, o in sorted(nodes.items()) if len(o.get("ad_links", [])) == 1)
    way = nodes[here["ad_links"][0]].location - here.location
    s.ad_car.location = here.location
    entrance = marker(s, "ad_warp", "warp1", 0)
    home = entrance.location.copy()
    entrance.location = here.location + way.normalized() * min(8, way.length)
    log, path = play(s, TM2PC_MODS_DEBUG="1")
    goal = native.xyz(marker(s, "ad_warp", "warp1", 1).location)
    assert min(math.dist(p[:2], goal[:2]) for p in path) < 600, (goal, path[-1])
    # Warp 2's pad is just ahead of the same start. Switched off, it lets the car past.
    entrance.location = home
    pad = marker(s, "ad_warp", "warp2", 0)
    keep = pad.location.copy()
    bpy.data.objects.remove(pad)
    log, path = play(s)
    assert max(math.dist(a[:2], b[:2]) for a, b in zip(path, path[1:])) < 600, path[-1]
    pad = ad.marker(s.collection, "Warp 2 entrance", keep, "Warp")
    pad["ad_warp"], pad["ad_end"] = "warp2", 0
    marker(s, "ad_warp", "warp2", 1).location = marker(s, "ad_node", 90).location
    log, path = play(s)
    goal = native.xyz(marker(s, "ad_warp", "warp2", 1).location)
    assert min(math.dist(p[:2], goal[:2]) for p in path) < 600, (goal, path[-1])
    print("Items and teleporters play PASS", flush=True)

ad.unregister()
shutil.rmtree(folder, ignore_errors=True)
