"""Make the two release zips in dist/: the add-on for Blender, and the project with its launchers."""
import ast
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent
source = (root / "tm2_level_editor.py").read_text("utf8")
version = ".".join(map(str, ast.literal_eval(source.split("bl_info = ", 1)[1].split("}")[0] + "}")["version"]))
dist = root / "dist"
dist.mkdir(exist_ok=True)

# An explicit list, so discs, captures, settings and saves can never slip in.
PROJECT = ["README.md", "LICENSE", "tm2_level_editor.py", "native_bridge.py", "textures.py", "launch.py", "build.py",
           "blender.cmd", "Drive.cmd", "TM2 Level Editor.cmd",
           "test_drive.py", "test_items.py", "test_la.py", "test_levels.py", "test_mylevels.py", "test_native.py", "test_share.py", "test_textures.py", "test_ui.py"]
with ZipFile(dist / f"tm2_level_editor-{version}-addon.zip", "w", ZIP_DEFLATED) as z:
    z.write(root / "tm2_level_editor.py", "tm2_level_editor/__init__.py")
    z.write(root / "native_bridge.py", "tm2_level_editor/native_bridge.py")
    z.write(root / "textures.py", "tm2_level_editor/textures.py")
    z.write(root / "LICENSE", "tm2_level_editor/LICENSE")
with ZipFile(dist / f"tm2-level-editor-{version}.zip", "w", ZIP_DEFLATED) as z:
    for name in PROJECT:
        z.write(root / name, "tm2-level-editor/" + name)
for path in sorted(dist.glob(f"*{version}*.zip")):
    print(path.name, path.stat().st_size)
