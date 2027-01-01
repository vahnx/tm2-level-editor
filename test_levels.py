"""Every disc level loads and exports. After --: level keys to limit it to, and --play for a short real match on each."""
import bpy, struct, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import tm2_level_editor as ad
import native_bridge as native

ad.register()
args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
window = bpy.context.window
for key in [a for a in args if a in native.LEVELS] or native.LEVELS:
    t = time.time()
    assert bpy.ops.arena.level(level=key) == {"FINISHED"}
    s = window.scene
    s.ad_ai = 3
    disc = dict(zip(native.EXT, ad.disc_files(s.ad_disc, native.level_paths(key))))
    took = time.time() - t
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        bpy.context.view_layer.update()
        # Untouched: identical game data.
        out, notes = ad.prepare_native(s, Path(d))
        assert not notes, notes
        for ext in native.EXT:
            want = native.move_pads(disc[ext], ad.pad_moves(s, key)) if ext == "dmd" else disc[ext]
            assert (out / ("arena." + ext)).read_bytes() == want, (key, ext)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        # A barrier and a ramp land in this level's arena and terrain tables.
        for kind, ramp in (("WALL", False), ("RAMP", True)):
            spot = s.ad_car.location + ad.Vector((0, 0, 0.5))
            ob = ad.box(kind, spot, (4, 6, 2), s.collection, "Jump", ramp)
            ob["ad_prop"] = kind
        bpy.context.view_layer.update()
        out, _ = ad.prepare_native(s, Path(d))
        data = (out / "arena.dmd").read_bytes()
        slot = native.find_root(disc["dmd"])
        assert data[slot : slot + 4] != disc["dmd"][slot : slot + 4]
        assert (out / "arena.rmp").read_bytes() != disc["rmp"]
        print("LEVEL", key, "PASS", round(took, 1), "s", len(s.objects), "objects", flush=True)
        for ob in [o for o in s.objects if "ad_prop" in o]:
            bpy.data.objects.remove(ob)
        if "--play" in args:
            out = ad.prepare_native(s, Path(tempfile.mkdtemp(dir=d)))[0]
            trace, shots = Path(d) / "cam.txt", Path(".local/levels") / key
            shots.mkdir(parents=True, exist_ok=True)
            env = native.environment()
            env["TM2PC_PAD1_SCRIPT"] += ",400:square,700:-"
            env["TM2PC_BENCH"] = "300,700"
            env["TM2PC_CAM_TRACE"] = str(trace)
            exe = Path(native.find_install()[0])
            run = subprocess.run(
                native.command(exe, out, "roadkill", 3)
                + ["--vblanks", "700", "--shot-dir", str(shots.resolve()), "--shots", "480v"],
                cwd=exe.parent, env=env, capture_output=True, timeout=55,
            )
            assert run.returncode == 0, (run.stdout + run.stderr)[-900:]
            path = [tuple(map(int, l.split()[8:11])) for l in trace.read_text().splitlines()]
            print("PLAY", key, len(path), "from", path[0], "to", path[-1], "z", min(p[2] for p in path), flush=True)
            assert len(path) > 100 and max(abs(a - b) for a, b in zip(path[0], path[-1])) > 200
ad.unregister()
