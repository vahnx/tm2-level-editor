"""Export checks for the OpenTM2 game test. Needs your own disc and game. Add -- --play for a real match."""
import bpy, hashlib, math, os, struct, subprocess, sys, tempfile
from pathlib import Path
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad
import native_bridge as native

ad.register()
s = bpy.context.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
ad.load_la(s)
car = ad.car(s)
car.location = s["ad_spawn"]
s.ad_ai = 0
disc = dict(zip(native.EXT, ad.disc_files(s.ad_disc, native.LA_FILES)))


def export():
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory() as d:
        out, notes = ad.prepare_native(s, Path(d))
        files = {p.name: p.read_bytes() for p in out.iterdir()}
    return files, notes


def refused(text):
    try:
        export()
    except ValueError as e:
        assert text in str(e), e
    else:
        raise AssertionError("Expected refusal: " + text)


def starts(files):
    line = next(l for l in files["arena.ini"].decode().splitlines() if "starts" in l)
    return [int(v) for v in line.split("=")[1].split(",")]


# Untouched scene: identical game data, even though the markers are hidden.
files, notes = export()
assert not notes, notes
for ext in native.EXT:
    want = native.move_pads(disc[ext], ad.pad_moves(s, "LA")) if ext == "dmd" else disc[ext]
    assert files["arena." + ext] == want, ext
assert starts(files) == [0]

# The start follows the parked car. More cars get nearby, separated points.
node = next(o for o in s.objects if o.get("ad_node") == 24)
car.location = node.location
assert starts(export()[0]) == [24]
s.ad_ai = 3
near = starts(export()[0])
xy = [struct.unpack_from("<ii", disc["pts"], i * 24) for i in near]
assert near[0] == 24 and len(near) == 6
assert min(math.dist(a, b) for a in xy for b in xy if a is not b) >= native.SPACING
s.ad_ai = 0

# Hidden route and pickup markers export where they were moved.
old = node.location.copy()
node.location.x += 1
files, _ = export()
assert struct.unpack_from("<i", files["arena.pts"], 24 * 24)[0] == round(old.x * 100) + 100
node.location = old
pick = next(o for o in s.objects if o.get("ad_pickup") == 0)
pick.location.z += 2
moved = ad.model(export()[0]["arena.dmd"])[2]
assert (moved[0][1] - pick.location).length < 0.02
assert sum((a[1] - b[1]).length > 0.02 for a, b in zip(moved, ad.model(disc["dmd"])[2])) == 1
pick.location.z -= 2

# Terrain: one piece moves, the rest stays, and the note says collision does not follow.
piece = next(o for o in s.objects if o.get("ad_piece") == 40)
piece.location.z += 1
try:
    files, notes = export()
    parts = []
    verts = ad.model(files["arena.dmd"], parts)[0]
    first = parts[40][0]
    assert (verts[first] - piece.matrix_world @ piece.data.vertices[0].co).length < 0.02
    assert "collision" in notes[0]
except ValueError as e:
    assert "shares vertices" in str(e), e
piece.location.z -= 1

# Props: drawn opaque, solid, and ramps add drivable surfaces.
wall = ad.box("Barrier", (0, 5, 1), (7, 1, 2), s.collection, "Concrete")
wall["ad_prop"] = "WALL"
files, _ = export()
dmd = files["arena.dmd"]
assert len(dmd) > len(disc["dmd"]) and files["arena.rmp"] == disc["rmp"]
assert struct.pack("<I4B", 0x91442000, 224, 75, 20, 0x28) in dmd[len(disc["dmd"]) :]
ramp = ad.box("Ramp", (0, 12, 1), (7, 10, 2), s.collection, "Jump", True)
ramp["ad_prop"] = "RAMP"
assert export()[0]["arena.rmp"] != disc["rmp"]
ramp.rotation_euler.x = 0.2
refused("rotate only on Z")
ramp.rotation_euler.x = 0
ramp.scale.x = -1
refused("positive scale")
bpy.data.objects.remove(ramp)
extra = ad.box("Loose", (0, 0, 9), (1, 1, 1), s.collection, "Concrete")
assert "Loose" in export()[1][0]
bpy.data.objects.remove(extra)

# Lost pieces are refused instead of silently dropped.
del piece["ad_base"]
refused("Missing terrain")
piece["ad_base"] = True

# The skip presses stop long before the arena loads.
script = native.environment()["TM2PC_PAD1_SCRIPT"].split(",")
assert script[-1].endswith(":-") and int(script[-1].split(":")[0]) < 220
print("Native export PASS", flush=True)

if "--play" in sys.argv:
    exe = Path(native.find_install()[0])
    native.supported(exe)
    ini = exe.with_suffix(".ini")
    before = hashlib.sha256(ini.read_bytes()).digest()

    def drive():
        bpy.context.view_layer.update()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            out, _ = ad.prepare_native(s, Path(d))
            trace = Path(d) / "cam.txt"
            env = native.environment()
            env["TM2PC_PAD1_SCRIPT"] += ",400:square,600:-"
            env["TM2PC_BENCH"] = "300,600"
            env["TM2PC_CAM_TRACE"] = str(trace)
            run = subprocess.run(
                native.command(exe, out, "roadkill", 0) + ["--vblanks", "600"],
                cwd=exe.parent,
                env=env,
                capture_output=True,
                timeout=40,
            )
            assert run.returncode == 0, (run.stdout + run.stderr)[-900:]
            # The car's x y z on every frame.
            return [tuple(map(int, l.split()[8:11])) for l in trace.read_text().splitlines()]

    # Route point 74 has a single link, so the game always faces the car down the same straight.
    car.location = next(o for o in s.objects if o.get("ad_node") == 74).location
    wall.location = car.location + Vector((0, -4, 1.2))
    blocked = min(y for _, y, _ in drive())
    bpy.data.objects.remove(wall)
    clear = min(y for _, y, _ in drive())
    print("Reached with and without the barrier:", blocked, clear)
    assert clear < 0 < 616 < blocked < 1000
    assert hashlib.sha256(ini.read_bytes()).digest() == before
    print("Native play PASS", flush=True)
ad.unregister()
