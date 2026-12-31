import bpy, tm2_level_editor as ad, traceback


def run():
    ctx = bpy.context
    w = ctx.window
    area = next(a for a in ctx.screen.areas if a.type == "VIEW_3D")
    side = next(r for r in area.regions if r.type == "UI")
    print("category", side.active_panel_category, flush=True)
    r = next(r for r in area.regions if r.type == "WINDOW")

    # F8 plays the real game on LA, so drive the preview with Shift+F8.
    def key(k, v="PRESS"):
        w.event_simulate(type=k, value=v, shift=k == "F8", x=r.x + r.width // 2, y=r.y + r.height // 2)

    key("MOUSEMOVE", "NOTHING")
    yield 0.3
    key("F8")
    key("F8", "RELEASE")
    yield 0.9
    assert ad.active
    key("W")
    yield 1.0
    key("W", "RELEASE")
    if ctx.scene.get("ad_la"):
        sound = ad.active.sound
        assert sound and not sound.errors and sound.music.position > 0
        assert sound.engine.pitch > 0.7
        assert len(ad.active.tracks) >= 20
    key("TAB")
    yield 0.4
    assert not ad.active
    b = ctx.scene.ad_car
    print("park", b.location, flush=True)
    axis = 0 if ctx.scene.get("ad_la") else 1
    sign = -1 if axis == 0 else 1
    parked = sign * b.location[axis]
    assert parked > -36
    with ctx.temp_override(area=area, region=r):
        bpy.ops.arena.edit(action="WALL")
    yield 0.3
    key("F8")
    key("F8", "RELEASE")
    yield 0.9
    assert ad.active
    key("W")
    yield 2.0
    key("W", "RELEASE")
    if ctx.scene.get("ad_la"):
        assert ad.active.sound.music.position > ctx.scene["ad_playhead"]
        assert ad.active.sound.impact is not None
        print("Music resume, engine and impact PASS", flush=True)
    key("ESC")
    yield 0.4
    assert not ad.active
    assert 7.25 < sign * b.location[axis] - parked < 7.6
    print("UI PASS", b.location, flush=True)


steps = run()


def tick():
    try:
        return next(steps)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(tick, first_interval=3.0)
