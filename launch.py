"""Run only in a new Blender session."""

import bpy, sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
import tm2_level_editor as ad

if not hasattr(bpy.types.Scene, "ad_car"):
    ad.register()

splash = bpy.context.preferences.view.show_splash
bpy.context.preferences.view.show_splash = False


def start():
    bpy.context.preferences.view.show_splash = splash
    ctx = bpy.context
    area = max(
        (a for a in ctx.screen.areas if a.type == "VIEW_3D"),
        key=lambda a: a.width * a.height,
    )
    region = next(r for r in area.regions if r.type == "WINDOW")
    s = bpy.data.scenes.new("TM2 Level Editor")
    ctx.window.scene = s
    with ctx.temp_override(area=area, region=region):
        if "--la" in sys.argv:
            bpy.ops.arena.edit(action="LA")
        elif "--empty" not in sys.argv:
            bpy.ops.arena.edit(action="COURSE")
        area.spaces.active.show_region_ui = True

    def panel():
        side = next(r for r in area.regions if r.type == "UI")
        with ctx.temp_override(area=area, region=side):
            side.active_panel_category = "Drive"
        area.tag_redraw()

    bpy.app.timers.register(panel, first_interval=0.65)


bpy.app.timers.register(start, first_interval=0.6)
