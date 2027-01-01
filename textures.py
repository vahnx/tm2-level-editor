"""Paint a level's own textures, or imported pictures, onto walls and scenery.

A "paint" is a rectangle of the level's texture memory plus how to lay it on a face. Each painted
face holds a paint's id in the "ad_paint" face attribute. The scene holds what the ids mean.
Disc pixels are only ever kept in memory, never saved in the .blend.
"""
import hashlib
import json
import math
import os
import struct
from pathlib import Path

import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector

if __package__:
    from . import native_bridge as native
else:
    import native_bridge as native

ad = None  # the add-on module, set by register()
CORNERS = ((0, 0), (1, 0), (0, 1), (1, 1))  # top left, top right, bottom left, bottom right
MAX_TILES = 24
LARGEST_REPEAT = 5.0  # The disc stretches some pictures over huge faces; a barrier repeats them sooner
_catalogs = {}
_previews = None
_items = []
_items_for = None  # the level the grid was built from
_see_through = set()
_busy = False


# ------------------------------------------------------------------ orientation


def frame(points, front):
    """Where each corner of a face sits, seen from the front: (s right, t down), 0 to 1."""
    up = Vector((0, 0, 1)) if abs(front.z) < 0.7 else Vector((0, 1, 0))
    up = (up - front * up.dot(front)).normalized()
    right = up.cross(front)
    flat = [(p.dot(right), -p.dot(up)) for p in points]
    lo = [min(p[i] for p in flat) for i in range(2)]
    size = [max(max(p[i] for p in flat) - lo[i], 1e-6) for i in range(2)]
    if len(points) == 4:
        order = sorted(range(4), key=lambda i: flat[i][1])
        pairs = [sorted(order[:2], key=lambda i: flat[i][0]), sorted(order[2:], key=lambda i: flat[i][0])]
        st = [None] * 4
        for corner, i in zip(CORNERS, pairs[0] + pairs[1]):
            st[i] = corner
    else:
        st = [tuple((p[i] - lo[i]) / size[i] for i in range(2)) for p in flat]
    return st, size


def turn(s, t, rot, flip):
    if flip:
        s = 1 - s
    for _ in range(rot % 4):
        s, t = t, 1 - s
    return s, t


def orientation(st, uv, rect):
    """The turn and flip that best reproduce how a disc face wears its texture."""
    u0, v0, u1, v1 = rect
    want = [((u - u0) / max(u1 - u0, 1), (v - v0) / max(v1 - v0, 1)) for u, v in uv]

    def error(option):
        return sum(math.dist(turn(*a, *option), b) for a, b in zip(st, want))

    return min(((r, f) for f in (0, 1) for r in range(4)), key=error)


def pixel(paint, s, t):
    u0, v0, u1, v1 = paint["rect"]
    s, t = turn(s, t, paint["rot"], paint["flip"])
    return (
        max(0, min(255, round(u0 + s * (u1 - u0)))),
        max(0, min(255, round(v0 + t * (v1 - v0)))),
    )


def face_points(ob, poly, placed=None):
    placed = ad.world(ob) if placed is None else placed
    return [placed @ ob.data.vertices[i].co for i in poly.vertices]


def front_of(ob, points):
    """Disc faces are wound the other way round from Blender's. Barriers and ramps are not."""
    normal = Vector()
    for i, a in enumerate(points):
        normal += a.cross(points[(i + 1) % len(points)])
    if normal.length < 1e-9:
        normal = Vector((0, 0, 1))
    normal.normalize()
    return normal if ob.get("ad_prop") else -normal


# ------------------------------------------------------------------ the disc's textures


def worn(data, record, count):
    """The texture a disc face wears: page, palette, UVs, the rectangle it shows, and how often across and down."""
    entry = ad.face_uv(data, record, count)
    if not entry:
        return None
    (page, clut, window), uv = entry
    xs, ys = zip(*uv)
    lo, hi = (min(xs), min(ys)), (max(xs), max(ys))
    if not window:
        return page, clut, uv, (*lo, *hi), (1.0, 1.0)
    first, last = ad.texels(window, 0, 0), ad.texels(window, 255, 255)
    # A window repeats its square, so the swatch is that square and the face holds several of it.
    times = tuple(max(1.0, (hi[i] - lo[i] + 1) / (last[i] - first[i] + 1)) for i in range(2))
    return page, clut, uv, (*first, *last), times


def wear(points, front, uv, rect, times):
    """Turn, flip and size of one repeat of a disc face's texture."""
    st, size = frame(points, front)
    xs, ys = zip(*uv)
    rot, flip = orientation(st, uv, (min(xs), min(ys), max(xs), max(ys)))
    across, down = times[::-1] if rot % 2 else times
    return rot, flip, [max(size[0] / across, 0.5), max(size[1] / down, 0.5)]


def disc(s, key=None):
    key = key or s.get("ad_level", "LA")
    return ad.disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key)[:2])


def texture_id(page, clut, rect):
    """The name a level's texture goes by: its page, palette (none for 16-bit) and rectangle."""
    return f"{page & 0x19F}-{clut if page >> 7 & 3 != 2 else 0}-{'-'.join(map(str, rect))}"


def catalog(s):
    """Every texture the level's faces use, and which disc record each piece's face comes from."""
    key = (bpy.path.abspath(s.ad_disc), s.get("ad_level", "LA"))
    if key in _catalogs:
        return _catalogs[key]
    data, _ = disc(s)
    binding = {"pieces": [], "pickups": [], "faces": []}
    parts = []
    verts, faces, _ = ad.model(data, parts, bindings=binding)
    swatches, pieces, users, found = {}, [], {}, {}
    palettes = set()  # every (page, palette) a face draws with
    for k, (va, vb, fa, fb) in enumerate(parts):
        lookup = {}
        for f in range(fa, fb):
            record, count = binding["faces"][f]
            local = frozenset(v - va for v in faces[f])
            lookup.setdefault(local, []).append((record, [v - va for v in faces[f]]))
            users.setdefault(record, set()).add((k, local))
            if record in found:
                continue
            found[record] = None
            entry = worn(data, record, count)
            if not entry:
                continue
            page, clut, uv, rect, times = entry
            ident = f"{page}-{clut}-{'-'.join(map(str, rect))}"
            found[record] = ident
            words = struct.unpack_from("<2I", data, record + 16 + 4 * data[record + 1])
            palettes.add((words[1] >> 16, words[0] >> 16))
            points = [verts[v] for v in faces[f]]
            normal = Vector()
            for i, a in enumerate(points):
                normal += a.cross(points[(i + 1) % len(points)])
            area = normal.length / 2
            front = -normal.normalized() if area > 1e-9 else Vector((0, 0, 1))
            swatch = swatches.get(ident)
            if not swatch:
                start = record + 16 + 4 * data[record + 1]
                words = struct.unpack_from("<2I", data, start)
                swatch = swatches[ident] = dict(
                    id=ident, page=words[1] >> 16, clut=words[0] >> 16, rect=list(rect),
                    faces=0, area=0.0, floor=0.0, wall=0.0, slope=0.0, best=-1.0,
                )
            swatch["faces"] += 1
            swatch["area"] += area
            lean = abs(front.z)
            swatch["floor" if lean > 0.85 else "wall" if lean < 0.35 else "slope"] += area + 1e-6
            # The largest whole quad shows how the disc lays this texture, and how big.
            score = area + (1e6 if count == 4 else 0)
            if score > swatch["best"]:
                rot, flip, size = wear(points, front, uv, rect, times)
                swatch.update(best=score, rot=rot, flip=flip, size=size,
                              tint=list(data[record + 16 : record + 19]))
        pieces.append(lookup)
    for swatch in swatches.values():
        kind = max(("floor", "wall", "slope"), key=lambda n: swatch[n])
        swatch["auto"] = (
            "DETAIL" if swatch["faces"] <= 3 and swatch["area"] < 40
            else {"floor": "GROUND", "wall": "WALLS", "slope": "SLOPES"}[kind]
        )
    mark_own_colors(swatches)
    result = _catalogs[key] = dict(swatches=swatches, pieces=pieces, users=users, palettes=palettes)
    return result


def mark_own_colors(swatches):
    """A picture can bring its own colors only if nothing else draws with this texture's palette."""
    users = {}
    for w in swatches.values():
        users.setdefault(w["clut"], []).append(w)
    for w in swatches.values():
        a, b, c, d = w["rect"]
        w["own"] = w["page"] >> 7 & 3 == 2 or all(
            o["page"] & 0x19F == w["page"] & 0x19F
            and o["rect"][0] >= a and o["rect"][1] >= b and o["rect"][2] <= c and o["rect"][3] <= d
            for o in users[w["clut"]]
        )


def vram_of(s, tms):
    return ad.video_memory(patched(s, tms))


def decode(vram, paint):
    """A texture rectangle as RGBA floats, top row first."""
    import numpy as np

    page, clut = paint["page"] & 0x19F, paint["clut"]
    a, b, c, d = paint["rect"]
    depth = page >> 7
    bits = 4 << depth
    div = 16 // bits
    u = np.arange(a, c + 1)
    v = np.arange(b, d + 1)[:, None]
    pixels = vram[256 * ((page >> 4) & 1) + v, (64 * (page & 15) + u // div) % 1024]
    if depth < 2:
        indices = (pixels >> ((u % div) * bits)) & ((1 << bits) - 1)
        pixels = vram[(clut >> 6) & 511, (16 * (clut & 63) + indices) % 1024]
    rgba = np.empty((*pixels.shape, 4), dtype=np.float32)
    for i in range(3):
        rgba[:, :, i] = ((pixels >> (5 * i)) & 31) / 31.0
    rgba[:, :, 3] = pixels != 0
    return rgba


# ------------------------------------------------------------------ paints on faces


def paints(s):
    try:
        return json.loads(s.get("ad_paints", "{}"))
    except ValueError:
        return {}


def add_paint(s, swatch, tile=1.0):
    paint = {k: swatch[k] for k in ("page", "clut", "rect", "rot", "flip", "tint")}
    shrink = min(1.0, LARGEST_REPEAT / max(swatch["size"]))
    paint["size"] = [round(n * shrink * tile, 3) for n in swatch["size"]]
    text = json.dumps(paint, sort_keys=True)
    ident = int(hashlib.sha256(text.encode()).hexdigest()[:7], 16) or 1
    known = paints(s)
    known[str(ident)] = paint
    s["ad_paints"] = json.dumps(known)
    return ident


def image_from(name, rgba, pack=False):
    h, w = rgba.shape[:2]
    img = bpy.data.images.get(name)
    if img is None or tuple(img.size) != (w, h):
        img = bpy.data.images.new(name, width=w, height=h, alpha=True)
        img.name = name
    img.pixels.foreach_set(rgba[::-1].astype("float32").ravel())
    img.update()
    return img


def material(ident, paint, vram, ground=False):
    """A preview material that repeats one texture, tinted the way the disc lights its source face."""
    import numpy as np

    name = f"AD paint {ident}"
    mat = bpy.data.materials.get(name)
    if mat and vram is None:
        return mat
    rgba = decode(vram, paint)
    rgba[:, :, :3] = np.minimum(rgba[:, :, :3] * (np.array(paint["tint"], dtype=np.float32) / 127), 1)
    img = image_from(name, rgba)
    if not mat:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        nodes.clear()
        tex = nodes.new("ShaderNodeTexImage")
        tex.name = "Paint"
        tex.interpolation = "Closest"
        emission = nodes.new("ShaderNodeEmission")
        output = nodes.new("ShaderNodeOutputMaterial")
        mat.node_tree.links.new(tex.outputs["Color"], emission.inputs["Color"])
        mat.node_tree.links.new(emission.outputs[0], output.inputs["Surface"])
        nodes.active = tex
    mat.node_tree.nodes["Paint"].image = img
    return mat


def tiles(size, paint):
    return [max(1, min(MAX_TILES, round(size[i] / max(paint["size"][i], 0.05)))) for i in range(2)]


def face_values(ob):
    attr = ob.data.attributes.get("ad_paint")
    values = [0] * len(ob.data.polygons)
    if attr and attr.domain == "FACE" and len(attr.data) == len(values):
        attr.data.foreach_get("value", values)
    return values


def attribute(mesh, name, kind, domain):
    return mesh.attributes.get(name) or mesh.attributes.new(name, kind, domain)


def apply(s, ob, chosen, ident, vram=None):
    """Paint polygons of one object. ident 0 puts back what was there before."""
    mesh = ob.data
    first = mesh.attributes.get("ad_paint") is None
    if first:
        if ident == 0:
            return
        if not mesh.uv_layers:
            mesh.uv_layers.new(name="Disc UV")
        if not mesh.materials:
            mesh.materials.append(bpy.data.materials.get("AD | Concrete"))
        old = [0.0] * (2 * len(mesh.loops))
        mesh.uv_layers.active.data.foreach_get("uv", old)
        slots = [p.material_index for p in mesh.polygons]
        attribute(mesh, "ad_paint", "INT", "FACE")
        attribute(mesh, "ad_mat0", "INT", "FACE").data.foreach_set("value", slots)
        attribute(mesh, "ad_uv0", "FLOAT2", "CORNER").data.foreach_set("vector", old)
    known = paints(s)
    paint = known.get(str(ident))
    mat = material(ident, paint, vram) if paint else None
    slot = 0
    if mat:
        slot = next((i for i, m in enumerate(mesh.materials) if m == mat), -1)
        if slot < 0:
            mesh.materials.append(mat)
            slot = len(mesh.materials) - 1
    placed = ad.world(ob)
    for i in chosen:
        poly = mesh.polygons[i]
        layer = mesh.uv_layers.active.data
        mesh.attributes["ad_paint"].data[i].value = ident if paint else 0
        if not paint:
            poly.material_index = mesh.attributes["ad_mat0"].data[i].value
            for loop in poly.loop_indices:
                layer[loop].uv = mesh.attributes["ad_uv0"].data[loop].vector
            continue
        points = face_points(ob, poly, placed)
        st, size = frame(points, front_of(ob, points))
        nx, ny = tiles(size, paint) if ob.get("ad_prop") else (1, 1)
        poly.material_index = slot
        for loop, (a, b) in zip(poly.loop_indices, st):
            x, y = a * nx, b * ny
            x, y = turn(x, y, paint["rot"], paint["flip"])
            layer[loop].uv = (x, 1 - y)
    mesh.update()
    if ob.get("ad_prop"):
        ob["ad_sig"] = signature(ob)


def paintable(s, ob):
    return ob is not None and ob.type == "MESH" and (ob.get("ad_base") or ob.get("ad_prop") in ("WALL", "RAMP"))


def paint_faces(s, ob, chosen, ident):
    """Paint, and repeat on every other place the game draws from the same disc polygon."""
    _, tms = disc(s)
    vram = vram_of(s, tms)
    apply(s, ob, chosen, ident, vram)
    if not ob.get("ad_base"):
        return 0
    cat = catalog(s)
    lookup = cat["pieces"][ob["ad_piece"]]
    others = {}
    for i in chosen:
        local = frozenset(ob.data.polygons[i].vertices)
        for record, _ in lookup.get(local, []):
            for piece, verts in cat["users"][record]:
                if piece != ob["ad_piece"]:
                    others.setdefault(piece, set()).add(verts)
    pieces = {o["ad_piece"]: o for o in s.objects if o.get("ad_base") and "ad_piece" in o}
    for k, sets in others.items():
        other = pieces.get(k)
        if other:
            apply(s, other, [p.index for p in other.data.polygons if frozenset(p.vertices) in sets], ident, vram)
    return len(others)


def signature(ob):
    m = ad.world(ob)
    return repr([round(x, 2) for v in ob.data.vertices for x in m.to_3x3() @ v.co])


def refresh(s):
    """Rebuild the preview pictures, after opening a file or importing a picture."""
    known = paints(s)
    if not known:
        return
    _, tms = disc(s)
    vram = vram_of(s, tms)
    for ident, paint in known.items():
        material(int(ident), paint, vram)


@bpy.app.handlers.persistent
def retile(scene, depsgraph):
    """Keep a painted barrier's texture the same size while it is resized."""
    global _busy
    if _busy or ad is None:
        return
    ctx_object = getattr(bpy.context, "object", None)
    if ctx_object is not None and ctx_object.mode != "OBJECT":
        return
    for update in depsgraph.updates:
        ob = update.id.original
        if not isinstance(ob, bpy.types.Object) or ob.type != "MESH" or not ob.get("ad_prop"):
            continue
        values = face_values(ob)
        if not any(values) or ob.get("ad_sig") == signature(ob):
            continue
        _busy = True
        try:
            for ident in set(values) - {0}:
                apply(scene, ob, [i for i, v in enumerate(values) if v == ident], ident)
        finally:
            _busy = False


# ------------------------------------------------------------------ export


def export_faces(s, data, parts, binding, verts, faces, objects):
    """Write painted scenery faces into the staged model. Returns how many disc faces changed."""
    known = paints(s)
    done = set()
    for k, ob in sorted(objects.items()):
        values = face_values(ob)
        if not any(values):
            continue
        va, _, fa, fb = parts[k]
        wanted = {
            frozenset(ob.data.polygons[i].vertices): (ob.data.polygons[i], known[str(v)])
            for i, v in enumerate(values)
            if v and str(v) in known
        }
        placed = ad.world(ob)
        for f in range(fa, fb):
            match = wanted.get(frozenset(v - va for v in faces[f]))
            record, count = binding["faces"][f]
            if not match or record in done:
                continue
            if data[record] & 127 != count:
                raise ValueError(f"{ob.name}: a painted face has no texture slot in the game. Unpaint it.")
            paint = match[1]
            local = [v - va for v in faces[f]]
            points = [placed @ ob.data.vertices[i].co for i in local]
            st, _ = frame(points, front_of(ob, points))
            uv = [pixel(paint, *corner) for corner in st]
            if count == 4:
                uv[2], uv[3] = uv[3], uv[2]
            start = record + 16 + 4 * data[record + 1]
            words = [u | v << 8 for u, v in uv]
            words[0] |= paint["clut"] << 16
            words[1] |= paint["page"] << 16
            struct.pack_into(f"<{count}I", data, start, *words)
            if data[record] & 128 and data[start + 4 * count + 3] == 0xE2:
                struct.pack_into("<I", data, start + 4 * count, 0xE2000000)  # or the game crops the new paint
            done.add(record)
    return len(done)


def export_prop(s, ob, pts):
    """A barrier or ramp's paints, one entry per side in the order add_props builds them."""
    values = face_values(ob)
    if not any(values):
        return None
    known = paints(s)
    sides = [frozenset(f) for f in native.PROP_FACES]
    result = [None] * 6
    for poly, ident in zip(ob.data.polygons, values):
        paint = known.get(str(ident))
        key = frozenset(poly.vertices)
        if not paint or key not in sides:
            continue
        i = sides.index(key)
        points = face_points(ob, poly)
        st, size = frame(points, front_of(ob, points))
        order = [poly.vertices[st.index(corner)] for corner in CORNERS]
        result[i] = dict(
            order=order,
            tiles=tiles(size, paint),
            uv=[pixel(paint, *corner) for corner in CORNERS],
            page=paint["page"],
            clut=paint["clut"],
            tint=paint["tint"],
        )
    return result


# ------------------------------------------------------------------ imported pictures


def replaced(s):
    try:
        return json.loads(s.get("ad_replaced", "[]"))
    except ValueError:
        return []


def tim_rects(tms):
    total = struct.unpack_from("<I", tms, 12)[0]
    offset = 16 + total * 4
    for _ in range(total):
        size, _, flags = struct.unpack_from("<III", tms, offset)
        block = offset + 12
        for _ in range(2 if flags & 8 else 1):
            length, x, y, w, h = struct.unpack_from("<I4H", tms, block)
            yield x, y, w, h, block + 12
            block += length
        offset += 4 + size


def palette_of(colors, count):
    """Median cut: up to count colors that stand for these RGB555 channel rows."""
    import numpy as np

    boxes = [colors]
    while len(boxes) < count:
        spread = [np.ptp(b, axis=0).max() if len(b) > 1 else 0 for b in boxes]
        i = int(np.argmax(spread))
        if spread[i] == 0:
            break
        box = boxes.pop(i)
        box = box[np.argsort(box[:, np.argmax(np.ptp(box, axis=0))], kind="stable")]
        boxes += [box[: len(box) // 2], box[len(box) // 2 :]]
    return np.array([b.mean(axis=0) for b in boxes]).round().astype(np.int32)


def words_of(rgb):
    """RGB555 rows as PS1 pixels. A zero word is see-through, so black sets the top bit."""
    words = (rgb[..., 0] | rgb[..., 1] << 5 | rgb[..., 2] << 10).astype("uint16")
    words[words == 0] = 0x8000
    return words


def write_picture(vram, entry, picture):
    """Put an RGBA picture (top row first, the rectangle's size) into texture memory."""
    import numpy as np

    page, clut = entry["page"] & 0x19F, entry["clut"]
    a, b, c, d = entry["rect"]
    depth = page >> 7
    clear = picture[:, :, 3] < 0.5
    rgb = np.clip(picture[:, :, :3] * 31 + 0.5, 0, 31).astype(np.int32)
    px, py = 64 * (page & 15), 256 * ((page >> 4) & 1)
    if depth == 2:
        words = words_of(rgb)
        words[clear] = 0
        vram[py + b : py + d + 1, px + a : px + c + 1] = words
        return
    bits, div = 4 << depth, 16 // (4 << depth)
    cy, cx = (clut >> 6) & 511, 16 * (clut & 63)
    n = 1 << bits
    columns = (cx + np.arange(n)) % 1024
    if entry.get("own"):
        first = 1 if clear.any() else 0
        chosen = palette_of(rgb[~clear].reshape(-1, 3) if (~clear).any() else rgb.reshape(-1, 3), n - first)
        table = np.zeros(n, dtype=np.uint16)
        table[first : first + len(chosen)] = words_of(chosen)
        vram[cy, columns] = table
    table = vram[cy, columns]
    colors = np.stack([(table >> (5 * i)) & 31 for i in range(3)], axis=1).astype(np.int32)
    distance = ((rgb[:, :, None, :] - colors[None, None, :, :]) ** 2).sum(axis=3)
    distance[:, :, table == 0] = 1 << 20
    index = distance.argmin(axis=2).astype(np.uint16)
    holes = np.flatnonzero(table == 0)
    if len(holes):
        index[clear] = holes[0]
    for row, v in enumerate(range(b, d + 1)):
        for col, u in enumerate(range(a, c + 1)):
            x, shift = (px + u // div) % 1024, (u % div) * bits
            word = int(vram[py + v, x]) & ~((n - 1) << shift) & 0xFFFF
            vram[py + v, x] = word | int(index[row, col]) << shift


def picture_of(img, width, height):
    """An image's pixels at a texture's size, top row first."""
    import numpy as np

    w, h = img.size
    if not w or not h:
        raise ValueError(f"Could not read {img.name}")
    pixels = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(pixels)
    pixels = pixels.reshape(h, w, 4)[::-1]
    ys = ((np.arange(height) + 0.5) * h / height).astype(int)
    xs = ((np.arange(width) + 0.5) * w / width).astype(int)
    return pixels[ys][:, xs]


def patched(s, tms):
    """The level's texture file with the imported pictures written into it. Same size."""
    entries = replaced(s)
    if not entries:
        return tms
    import numpy as np

    before = ad.video_memory(tms)
    vram = before.copy()
    for entry in entries:
        img = bpy.data.images.get(entry["image"])
        if not img:
            raise ValueError(f"Imported picture is missing: {entry['image']}")
        a, b, c, d = entry["rect"]
        write_picture(vram, entry, picture_of(img, c - a + 1, d - b + 1))
    changed = vram != before
    out = bytearray(tms)
    for x, y, w, h, offset in tim_rects(tms):
        mask = changed[y : y + h, x : x + w]
        if mask.any():
            words = np.frombuffer(tms, dtype="<u2", count=w * h, offset=offset).reshape(h, w).copy()
            words[mask] = vram[y : y + h, x : x + w][mask]
            out[offset : offset + 2 * w * h] = words.tobytes()
    return bytes(out)


# ------------------------------------------------------------------ favorites and categories


def store():
    return Path(bpy.utils.user_resource("CONFIG")) / "tm2_level_editor_textures.json"


def marks(level):
    try:
        return json.loads(store().read_text("utf8")).get(level, {})
    except (OSError, ValueError, AttributeError):
        return {}


def set_mark(level, ident, **change):
    try:
        everything = json.loads(store().read_text("utf8"))
    except (OSError, ValueError):
        everything = {}
    entry = everything.setdefault(level, {}).setdefault(ident, {})
    entry.update(change)
    store().parent.mkdir(parents=True, exist_ok=True)
    store().write_text(json.dumps(everything, indent=1), encoding="utf8")


AUTO = [
    ("ALL", "All", ""),
    ("FAVORITE", "Favorites", ""),
    ("GROUND", "Ground", "Mostly on flat surfaces"),
    ("WALLS", "Walls", "Mostly on upright surfaces"),
    ("SLOPES", "Slopes and roofs", ""),
    ("DETAIL", "Small details", "Used on only a few small faces"),
    ("FULL", "Takes any picture", "An imported picture keeps its own colors here"),
]
_categories = []


def categories(self, ctx):
    global _categories
    level = ctx.scene.get("ad_level", "LA")
    mine = sorted({v["category"] for v in marks(level).values() if v.get("category")})
    _categories = [(*c, i) for i, c in enumerate(AUTO)] + [
        ("MY_" + name, name, "Your category", 100 + int(hashlib.sha256(name.encode()).hexdigest()[:6], 16))
        for name in mine
    ]
    return _categories


def loaded(s):
    return _catalogs.get((bpy.path.abspath(s.ad_disc), s.get("ad_level", "LA"))) if s.get("ad_la") else None


def listed(s):
    cat = loaded(s)
    if not cat:
        return []
    mine = marks(s.get("ad_level", "LA"))
    want = s.ad_category

    def inside(w):
        mark = mine.get(w["id"], {})
        if want == "ALL":
            return True
        if want == "FULL":
            return w["own"]
        if want == "FAVORITE":
            return mark.get("favorite", False)
        if want.startswith("MY_"):
            return mark.get("category") == want[3:]
        return w["auto"] == want

    return sorted((w for w in cat["swatches"].values() if inside(w)), key=lambda w: (-w["area"], w["id"]))


def icon(s, swatch, vram):
    import numpy as np

    name = f"{s.get('ad_level', 'LA')}:{swatch['id']}:{len(replaced(s))}:{hash(s.get('ad_replaced', ''))}"
    preview = _previews.get(name)
    if preview is None:
        rgba = decode(vram, swatch)
        h, w = rgba.shape[:2]
        ys = ((np.arange(64) + 0.5) * h / 64).astype(int)
        xs = ((np.arange(64) + 0.5) * w / 64).astype(int)
        small = rgba[ys][:, xs][::-1].copy()
        small[:, :, :3] = np.minimum(small[:, :, :3] * (np.array(swatch["tint"], dtype=np.float32) / 127), 1)
        small[:, :, 3] = 1
        preview = _previews.new(name)
        preview.image_size = (64, 64)
        preview.image_pixels_float = small.ravel().tolist()
    return preview.icon_id


def rebuild_items(s):
    """Enum items for the thumbnail grid. Built by operators, never while drawing."""
    global _items, _items_for
    _items_for = (bpy.path.abspath(s.ad_disc), s.get("ad_level", "LA"))
    cat = loaded(s)
    if not cat:
        _items = []
        return
    _, tms = disc(s)
    vram = vram_of(s, tms)
    listing = listed(s)
    _see_through.clear()
    _see_through.update(w["id"] for w in listing if (decode(vram, w)[:, :, 3] == 0).any())
    _items = [
        (w["id"], f"{w['faces']} faces", "Texture from this level", icon(s, w, vram), i)
        for i, w in enumerate(listing)
    ]


def swatch_items(self, ctx):
    return _items or [("NONE", "None", "No textures here", 0, 0)]


def shown(s):
    """Whether the thumbnail grid holds this level's textures."""
    return _items_for == (bpy.path.abspath(s.ad_disc), s.get("ad_level", "LA"))


def category_changed(s, ctx):
    rebuild_items(s)
    if _items:
        s.ad_swatch = _items[0][0]


def current(s):
    cat = loaded(s)
    return cat["swatches"].get(s.ad_swatch) if cat and shown(s) else None


def choose(s, ident):
    s.ad_category = "ALL"
    rebuild_items(s)
    s.ad_swatch = ident


# ------------------------------------------------------------------ operators


def under_mouse(ctx, area, region, rv3d, xy):
    """The first paintable face under the pointer, looking past the sky, car and markers."""
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy)
    graph = ctx.evaluated_depsgraph_get()
    for _ in range(12):
        hit, point, _, index, ob, _ = ctx.scene.ray_cast(graph, origin, direction)
        if not hit:
            return None, -1
        ob = ob.original
        if paintable(ctx.scene, ob) and index < len(ob.data.polygons):
            return ob, index
        origin = point + direction * 0.01
    return None, -1


def swatch_of(s, ob, index):
    """What a face is wearing now, as a swatch that can be painted elsewhere."""
    known = paints(s)
    ident = face_values(ob)[index]
    cat = catalog(s)
    if ident and str(ident) in known:
        p = known[str(ident)]
        return texture_id(p["page"], p["clut"], p["rect"]), dict(p)
    if not ob.get("ad_base"):
        return None, None
    lookup = cat["pieces"][ob["ad_piece"]]
    entries = lookup.get(frozenset(ob.data.polygons[index].vertices))
    if not entries:
        return None, None
    data, _ = disc(s)
    record, local = entries[0]
    count = len(local)
    entry = worn(data, record, count)
    if not entry:
        return None, None
    page, clut, uv, rect, times = entry
    ident = f"{page}-{clut}-{'-'.join(map(str, rect))}"
    swatch = dict(cat["swatches"].get(ident, {}))
    if not swatch:
        return None, None
    # Keep this face's own direction, size and lighting.
    placed = ad.world(ob)
    points = [placed @ ob.data.vertices[i].co for i in local]
    rot, flip, size = wear(points, front_of(ob, points), uv, rect, times)
    swatch.update(rot=rot, flip=flip, size=size,
                  tint=list(data[record + 16 : record + 19]))
    return ident, swatch


class AD_TextureLoad(bpy.types.Operator):
    bl_idname = "arena.textures"
    bl_label = "Show this level's textures"
    bl_description = "Read the textures from your disc"

    def execute(self, ctx):
        try:
            catalog(ctx.scene)
            choose(ctx.scene, listed(ctx.scene)[0]["id"])
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class AD_Brush(bpy.types.Operator):
    bl_idname = "arena.brush"
    bl_label = "Paint by clicking"
    bl_options = {"REGISTER", "UNDO"}
    bl_description = "Click faces to paint them. Shift paints the whole object. Alt picks up a texture. Right-click or Esc ends"
    pick: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene.get("ad_la") and ctx.mode == "OBJECT" and ctx.area and ctx.area.type == "VIEW_3D")

    def invoke(self, ctx, event):
        s = ctx.scene
        try:
            catalog(s)
            if not current(s):
                choose(s, listed(s)[0]["id"])
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.scene, self.area = s, ctx.area
        ad.texture_view(ctx.space_data)
        self.hint()
        ctx.window.cursor_modal_set("EYEDROPPER" if self.pick else "PAINT_BRUSH")
        ctx.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def hint(self):
        self.area.header_text_set(
            "Eyedropper: click a face to pick up its texture  •  Esc ends"
            if self.pick
            else "Paint: click a face  •  Shift whole object  •  Alt eyedropper  •  Ctrl erase  •  Esc ends"
        )

    def finish(self, ctx):
        self.area.header_text_set(None)
        ctx.window.cursor_modal_restore()
        return {"FINISHED"}

    def modal(self, ctx, event):
        if ctx.scene != self.scene or ctx.mode != "OBJECT":
            return self.finish(ctx)
        if event.type in ("ESC", "RIGHTMOUSE") and event.value == "PRESS":
            return self.finish(ctx)
        if event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}
        inside = [
            r for r in self.area.regions
            if r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height
        ]
        # Clicks on the sidebar, header and gizmos keep working.
        if not inside or any(r.type != "WINDOW" for r in inside):
            return {"PASS_THROUGH"}
        region = inside[0]
        xy = (event.mouse_x - region.x, event.mouse_y - region.y)
        ob, index = under_mouse(ctx, self.area, region, self.area.spaces.active.region_3d, xy)
        if not ob:
            return {"RUNNING_MODAL"}
        s = self.scene
        try:
            if self.pick or event.alt:
                ident, swatch = swatch_of(s, ob, index)
                if not swatch:
                    self.report({"WARNING"}, "That face has no texture to pick up")
                    return {"RUNNING_MODAL"}
                choose(s, ident)
                # Remember exactly how this face wore it.
                s["ad_picked"] = json.dumps(swatch)
                self.pick = False
                self.hint()
                ctx.window.cursor_modal_set("PAINT_BRUSH")
                self.report({"INFO"}, "Picked. Click faces to paint them.")
            else:
                chosen = list(range(len(ob.data.polygons))) if event.shift else [index]
                if event.ctrl:
                    repeats = paint_faces(s, ob, chosen, 0)
                else:
                    repeats = paint_faces(s, ob, chosen, brush(s))
                if repeats:
                    self.report({"INFO"}, f"The game repeats this surface: also changed on {repeats} other pieces")
                bpy.ops.ed.undo_push(message="Paint texture")
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
        self.area.tag_redraw()
        return {"RUNNING_MODAL"}


def picked(s):
    """The eyedropper's version of the current swatch, if it is still the current one."""
    try:
        swatch = json.loads(s.get("ad_picked", ""))
    except ValueError:
        return None
    w = current(s)
    if w and swatch["rect"] == w["rect"] and swatch["clut"] == w["clut"] and swatch["page"] & 0x19F == w["page"] & 0x19F:
        return swatch
    return None


def brush(s):
    swatch = picked(s) or current(s)
    if not swatch:
        raise ValueError("Choose a texture first")
    swatch = dict(swatch)
    swatch["rot"] = (swatch["rot"] + s.ad_turn) % 4
    swatch["flip"] = swatch["flip"] ^ int(s.ad_flip)
    if s.ad_turn % 2:
        swatch["size"] = swatch["size"][::-1]
    return add_paint(s, swatch, s.ad_tile)


class AD_PaintSelected(bpy.types.Operator):
    bl_idname = "arena.paint"
    bl_label = "Paint selected"
    bl_description = "Paint the selected objects, or in Edit Mode the selected faces"
    bl_options = {"REGISTER", "UNDO"}
    erase: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene.get("ad_la") and ctx.mode in ("OBJECT", "EDIT_MESH"))

    def execute(self, ctx):
        s = ctx.scene
        editing = ctx.mode == "EDIT_MESH"
        targets = list(ctx.objects_in_mode_unique_data) if editing else list(ctx.selected_objects)
        targets = [o for o in targets if paintable(s, o)]
        if not targets:
            self.report({"WARNING"}, "Select a barrier, ramp or piece of scenery")
            return {"CANCELLED"}
        if editing:
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            catalog(s)
            ident = 0 if self.erase else brush(s)
            count = 0
            for ob in targets:
                chosen = [p.index for p in ob.data.polygons if p.select or not editing]
                if chosen:
                    paint_faces(s, ob, chosen, ident)
                    count += len(chosen)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            if editing:
                bpy.ops.object.mode_set(mode="EDIT")
        if ctx.space_data and ctx.space_data.type == "VIEW_3D":
            ad.texture_view(ctx.space_data)
        self.report({"INFO"}, f"{'Restored' if self.erase else 'Painted'} {count} faces")
        return {"FINISHED"}


class AD_Favorite(bpy.types.Operator):
    bl_idname = "arena.favorite"
    bl_label = "Favorite"
    bl_description = "Add this texture to Favorites, or take it out"

    def execute(self, ctx):
        s = ctx.scene
        w = current(s)
        if not w:
            return {"CANCELLED"}
        level = s.get("ad_level", "LA")
        set_mark(level, w["id"], favorite=not marks(level).get(w["id"], {}).get("favorite", False))
        if s.ad_category == "FAVORITE":
            rebuild_items(s)
        return {"FINISHED"}


class AD_Categorize(bpy.types.Operator):
    bl_idname = "arena.categorize"
    bl_label = "Set category"
    bl_description = "File this texture under a name of your own. Leave empty to remove it"
    name: StringProperty(name="Category", maxlen=40)

    def invoke(self, ctx, event):
        w = current(ctx.scene)
        if not w:
            return {"CANCELLED"}
        self.name = marks(ctx.scene.get("ad_level", "LA")).get(w["id"], {}).get("category", "")
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        s = ctx.scene
        w = current(s)
        if not w:
            return {"CANCELLED"}
        ident = w["id"]
        set_mark(s.get("ad_level", "LA"), ident, category=self.name.strip())
        choose(s, ident)
        return {"FINISHED"}


class AD_Import(bpy.types.Operator, ImportHelper):
    bl_idname = "arena.import_texture"
    bl_label = "Replace with a picture"
    bl_description = "Put your picture in place of the chosen texture, everywhere the level uses it"
    bl_options = {"REGISTER", "UNDO"}
    filter_glob: StringProperty(default="*.png;*.jpg;*.jpeg;*.bmp;*.tga", options={"HIDDEN"})

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene.get("ad_la") and current(ctx.scene))

    def execute(self, ctx):
        s = ctx.scene
        w = current(s)
        ident = w["id"]
        try:
            source = bpy.data.images.load(self.filepath, check_existing=False)
            a, b, c, d = w["rect"]
            # Keep only a copy at the texture's size. It is the user's picture, so it is saved in the .blend.
            small = picture_of(source, c - a + 1, d - b + 1)
            bpy.data.images.remove(source)
            img = image_from(f"AD import {ident} {os.urandom(4).hex()}", small)
            img.pack()
            img.use_fake_user = True
            entry = {k: w[k] for k in ("page", "clut", "rect")}
            entry.update(image=img.name, own=w["own"])
            others = [e for e in replaced(s) if (e["page"], e["clut"], e["rect"]) != (entry["page"], entry["clut"], entry["rect"])]
            s["ad_replaced"] = json.dumps(others + [entry])
            ad.refresh_preview(s)
            choose(s, ident)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not w["own"]:
            self.report({"WARNING"}, "This texture shares its colors with others, so your picture uses those colors")
        return {"FINISHED"}


class AD_Restore(bpy.types.Operator):
    bl_idname = "arena.restore_textures"
    bl_label = "Undo all imported pictures"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        s = ctx.scene
        s["ad_replaced"] = "[]"
        try:
            ad.refresh_preview(s)
            rebuild_items(s)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class AD_TexturePanel(bpy.types.Panel):
    bl_label = "Textures"
    bl_idname = "AD_PT_textures"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Drive"

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene.get("ad_la"))

    def draw(self, ctx):
        s, l = ctx.scene, self.layout
        ob = ctx.object
        if ob and ob.get("ad_prop") and ob.select_get() and ctx.mode == "OBJECT":
            box = l.box()
            box.label(text=f"{ob.name} size")
            box.prop(ob, "dimensions", text="")
            box.prop(ob, "rotation_euler", index=2, text="Turn")
        l.operator("arena.brush", text="Eyedropper", icon="EYEDROPPER").pick = True
        if not loaded(s) or not shown(s):
            l.operator("arena.textures", icon="TEXTURE")
            return
        l.prop(s, "ad_category", text="")
        l.template_icon_view(s, "ad_swatch", show_labels=False, scale=6, scale_popup=4)
        w = current(s)
        if w:
            if w["id"] in _see_through:
                l.label(text="Has see-through parts: leaves holes", icon="ERROR")
            mark = marks(s.get("ad_level", "LA")).get(w["id"], {})
            r = l.row(align=True)
            r.operator("arena.favorite", icon="SOLO_ON" if mark.get("favorite") else "SOLO_OFF")
            r.operator("arena.categorize", text=mark.get("category") or "Category")
        r = l.row(align=True)
        r.prop(s, "ad_turn", text="Turn")
        r.prop(s, "ad_flip", toggle=True)
        l.prop(s, "ad_tile")
        l.operator("arena.brush", icon="BRUSH_DATA").pick = False
        r = l.row(align=True)
        r.operator("arena.paint", icon="CHECKMARK")
        r.operator("arena.paint", text="Unpaint", icon="X").erase = True
        l.operator("arena.import_texture", icon="IMAGE_DATA")
        if replaced(s):
            l.operator("arena.restore_textures", icon="LOOP_BACK")


classes = (AD_TextureLoad, AD_Brush, AD_PaintSelected, AD_Favorite, AD_Categorize, AD_Import, AD_Restore, AD_TexturePanel)


def register(module):
    global ad, _previews
    ad = module
    _previews = bpy.utils.previews.new()
    S = bpy.types.Scene
    S.ad_category = EnumProperty(name="Category", items=categories, update=category_changed)
    S.ad_swatch = EnumProperty(name="Texture", items=swatch_items)
    S.ad_turn = bpy.props.IntProperty(name="Turn", min=0, max=3, description="Quarter turns")
    S.ad_flip = BoolProperty(name="Mirror")
    S.ad_tile = FloatProperty(name="Tile size", default=1.0, min=0.25, max=8,
                              description="How large the texture repeats on barriers and ramps")
    for c in classes:
        bpy.utils.register_class(c)
    bpy.app.handlers.depsgraph_update_post.append(retile)


def unregister():
    global _previews
    bpy.app.handlers.depsgraph_update_post.remove(retile)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    for name in ("ad_category", "ad_swatch", "ad_turn", "ad_flip", "ad_tile"):
        delattr(bpy.types.Scene, name)
    bpy.utils.previews.remove(_previews)
    _previews = None
    _catalogs.clear()
    _items.clear()
