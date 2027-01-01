bl_info = {
    "name": "TM2 Level Editor | OpenTM2",
    "author": "TM2 Level Editor",
    "version": (0, 8, 0),
    "blender": (5, 2, 0),
    "category": "3D View",
    "location": "3D View > N > Drive",
}
import base64, bpy, json, math, os, sys, time, struct, tempfile, shutil, subprocess, configparser, hashlib
from pathlib import Path
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from math import sin, cos
from bpy.props import StringProperty, IntProperty, EnumProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

if __package__:
    from . import native_bridge as native, textures
else:
    import native_bridge as native
    import textures

GAME, DISC = native.find_install()
ITEM_HEIGHT = 0.0
SCALE = 100
active = None
palette = {
    "Asphalt": (0.075, 0.105, 0.15),
    "Concrete": (0.27, 0.35, 0.44),
    "Jump": (0.98, 0.32, 0.05),
    "Stripe": (0.94, 0.79, 0.38),
    "Glass": (0.025, 0.085, 0.13),
    "Body": (0.03, 0.78, 0.71),
    "Tire": (0.015, 0.018, 0.024),
    "Tail": (1, 0.04, 0.02),
    "Route": (0.13, 0.65, 1),
    "Spawn": (0.23, 1, 0.22),
    "Warp": (0.75, 0.18, 1),
    "Pickup": (1, 0.73, 0.04),
}


def mesh(name, verts, faces, col, paint):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.update()
    ob = bpy.data.objects.new(name, data)
    col.objects.link(ob)
    ob.color = (*palette[paint], 1)
    mat = bpy.data.materials.get("AD | " + paint) or bpy.data.materials.new(
        "AD | " + paint
    )
    mat.diffuse_color = ob.color
    data.materials.append(mat)
    return ob


def box(name, p, d, col, paint, ramp=False):
    x, y, z = (v / 2 for v in d)
    verts = [
        (i * x, j * y, k * z if not ramp or j > 0 or k < 0 else -z + 0.025)
        for k in (-1, 1)
        for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    faces = [(3, 2, 1, 0), (4, 5, 6, 7)] + [
        (i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)
    ]
    ob = mesh(name, verts, faces, col, paint)
    ob.location = p
    return ob


def group(s, name):
    col = bpy.data.collections.new(name)
    s.collection.children.link(col)
    return col


def disc_shade(data, p, count):
    colors = [
        tuple(data[q : q + 3]) for q in range(p + 16, p + 16 + 4 * data[p + 1], 4)
    ]
    if not colors:
        colors = [(128, 128, 128)]
    if len(colors) == 4:
        colors[2], colors[3] = colors[3], colors[2]
    return tuple((colors * count)[:count])


def shaded_uv(data, p, count):
    entry = face_uv(data, p, count)
    if not entry:
        return None
    key, xy = entry
    colors = disc_shade(data, p, count)
    tint = tuple(round(sum(ch) / count) for ch in zip(*colors))
    if len(set(colors)) > 1:
        return (*key, tint, tuple(xy), colors), xy
    return (*key, tint), xy


def corner_light(key, rect, pad):
    """Interpolate the PS1 triangle strip's baked colors across its UV footprint."""
    import numpy as np

    a, b, c, d = rect
    y, x = np.mgrid[b - pad : d + pad + 1, a - pad : c + pad + 1].astype(np.float32)
    x = np.clip(x, a, c)
    y = np.clip(y, b, d)
    uv, rgb = key[4:]
    rgb = np.asarray(rgb, dtype=np.float32)
    result = np.full((*x.shape, 3), key[3], np.float32)
    best = np.full(x.shape, -np.inf, dtype=np.float32)
    for i, j, k in ([(0, 1, 2)] if len(uv) == 3 else [(0, 1, 3), (2, 3, 1)]):
        ax, ay = uv[i]
        bx, by = uv[j]
        cx, cy = uv[k]
        det = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if not det:
            continue
        u = ((x - ax) * (cy - ay) - (y - ay) * (cx - ax)) / det
        v = ((y - ay) * (bx - ax) - (x - ax) * (by - ay)) / det
        w = 1 - u - v
        quality = np.minimum(np.minimum(u, v), w)
        mask = quality > best
        best[mask] = quality[mask]
        result[mask] = (
            w[mask, None] * rgb[i] + u[mask, None] * rgb[j] + v[mask, None] * rgb[k]
        )
    return np.clip(result, 0, 255) / 127


def car_memory(tms):
    # Car pages are TIM indices. Position each palette on a separate spare row.
    import numpy as np

    vram = np.zeros((512, 1024), dtype=np.uint16)
    n = struct.unpack_from("<I", tms, 12)[0]
    off = 16 + n * 4
    for index in range(n):
        size, magic, flags = struct.unpack_from("<III", tms, off)
        if index >= 16 or magic != 16 or not flags & 8:
            raise ValueError("Unexpected car TIM")
        pos = off + 12
        for y, x in ((256 + index, 0), (0, index * 64)):
            length, _, _, w, h = struct.unpack_from("<I4H", tms, pos)
            vram[y : y + h, x : x + w] = np.frombuffer(
                tms, "<u2", w * h, pos + 12
            ).reshape(h, w)
            pos += length
        off += size + 4
    return vram


def vehicle_preview(s, col=None):
    data, tms = disc_files(bpy.path.abspath(s.ad_disc), ["DMD/RK.DMD", "TMS/RK.TMS"])
    uv = []
    verts, faces, _ = model(data, uv=uv, vehicle=True)
    for i, item in enumerate(uv):
        if item:
            (page, _, window), xy = item
            uv[i] = ((page, (256 + (page & 15)) * 64, window), xy)
    rgba, coords = texture_preview(tms, uv, car_memory(tms))
    mat = disc_material(s, rgba, "ad_car_mat")
    if col is None:
        return
    # Fit to the preview chassis and put the contact points on the driving plane.
    lo = Vector(map(min, zip(*verts)))
    hi = Vector(map(max, zip(*verts)))
    center = (lo + hi) * 0.5
    center.z = lo.z
    scale = 4.0 / (hi.y - lo.y)
    print("Vehicle bounds", lo, hi, len(faces), flush=True)
    ob = mesh(
        "Roadkill | Disc preview",
        [(p - center) * scale - Vector((0, 0, 0.56)) for p in verts],
        faces,
        col,
        "Glass",
    )
    apply_uv(ob, mat, coords)
    ob.data.validate()
    ob["ad_ignore"] = True
    ob.hide_render = ob.hide_select = True
    # Use a short, ground-following contact shadow in flat viewport lighting.
    ring = [
        (1.05 * cos(j * math.pi / 12), 2.08 * sin(j * math.pi / 12), 0)
        for j in range(24)
    ]
    shadow = mesh("Drive | Contact shadow", ring, [tuple(range(24))], col, "Tire")
    shadow.hide_select = shadow.hide_render = True
    shadow["ad_ignore"] = True
    shadow.parent = ob
    shadow.location.z = -0.54
    s["ad_shadow"] = shadow
    s.ad_car = ob
    return ob


def sky_preview(s, data, create):
    import numpy as np

    shades = []
    verts, faces, _ = model(data, root=1, shades=shades)
    # Interpolate each polygon's own sky colors in PS1 display space.
    tile = 64
    cols = 10
    rgba = np.ones(
        (tile * math.ceil(len(faces) / cols), cols * tile, 4), dtype=np.float32
    )
    h, w = rgba.shape[:2]
    v, u = np.mgrid[0:tile, 0:tile].astype(np.float32)
    u = np.clip((u - 2) / (tile - 5), 0, 1)[..., None]
    v = np.clip((v - 2) / (tile - 5), 0, 1)[..., None]
    uv = []
    for i, colors in enumerate(shades):
        x, y = i % cols * tile, i // cols * tile
        rgb = np.array(colors, dtype=np.float32) / 255
        if len(rgb) == 3:
            image = (1 - u - v) * rgb[0] + u * rgb[1] + v * rgb[2]
            corners = [(0, 0), (1, 0), (0, 1)]
        else:
            image = (1 - v) * ((1 - u) * rgb[0] + u * rgb[1]) + v * (
                (1 - u) * rgb[3] + u * rgb[2]
            )
            corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
        rgba[y : y + tile, x : x + tile, :3] = np.clip(image, 0, 1)
        uv.append(
            [
                ((x + 2.5 + a * (tile - 5)) / w, (y + 2.5 + b * (tile - 5)) / h)
                for a, b in corners
            ]
        )
    mat = disc_material(s, rgba, "ad_sky_mat")
    if create:
        sky = mesh(
            "Los Angeles | Sky",
            [p * 3 for p in verts],
            faces,
            group(s, "LA | Horizon"),
            "Glass",
        )
        apply_uv(sky, mat, uv)
        sky.hide_select = True
        sky["ad_ignore"] = True
        s["ad_sky"] = sky


def effects(s, data, tms, sequences, create):
    # Keep animation frames separate from editable meshes. Swap them only during preview.
    all_uv = []
    tracks = []
    for index, matrix, children, delay in sequences:
        frames = []
        for child in children:
            start = len(all_uv)
            v, f, _ = model(data, uv=all_uv, node=child, transform=matrix, lit=True)
            frames.append((v, f, start, len(all_uv)))
        tracks.append((index, delay, frames))
    if not all_uv:
        return
    rgba, coords = texture_preview(tms, all_uv)
    mat = disc_material(s, rgba, "ad_fx_mat")
    if not create:
        return
    pieces = {ob["ad_piece"]: ob for ob in s.objects if "ad_piece" in ob}
    sprites = group(s, "LA | Animated effects")
    for index, delay, frames in tracks:
        if index is None:
            points, faces, a, b = frames[0]
            center = sum(points, Vector()) / len(points)
            ob = mesh(
                "LA | Sprite", [v - center for v in points], faces, sprites, "Tail"
            )
            ob.location = center
            ob["ad_ignore"] = True
            ob["ad_billboard"] = True
            ob.hide_select = True
            apply_uv(ob, mat, coords[a:b])
        else:
            ob = pieces[index]
        ob["ad_delay"] = delay
        ob["ad_frames"] = len(frames)
        for j, (points, faces, a, b) in enumerate(frames):
            tmp = mesh(
                "LA | Effect frame",
                [p - ob.location for p in points],
                faces,
                s.collection,
                "Tail" if index is None else "Concrete",
            )
            apply_uv(tmp, mat, coords[a:b])
            tmp.data.validate()
            ob[f"ad_frame_{j}"] = tmp.data
            bpy.data.objects.remove(tmp, do_unlink=True)
    print(
        "Scene animations",
        len(tracks),
        sum(len(seq) for _, _, seq in tracks),
        flush=True,
    )


def display_frames(tracks, seconds, yaw=0):
    for ob, base in tracks:
        if seconds is None:
            frame = base
        else:
            j = int(seconds * 30 / ob["ad_delay"]) % ob["ad_frames"]
            frame = ob.get(f"ad_frame_{j}") or base
        if ob.data != frame:
            ob.data = frame
        if ob.get("ad_billboard"):
            ob.rotation_euler.z = yaw


def car(s):
    col = group(s, "Drive | Preview car")
    if s.get("ad_la") and s.get("ad_sky"):
        return vehicle_preview(s, col)
    body = box("Preview car", (0, 0, 0), (1.86, 3.9, 0.58), col, "Body")
    for p, d, c in [
        ((0, -0.23, 0.53), (1.55, 1.94, 0.55), "Glass"),
        ((0, -0.28, 0.84), (1.57, 1.8, 0.09), "Body"),
        ((0, -1.86, 0.43), (1.98, 0.22, 0.12), "Glass"),
        ((0, 1.96, 0), (1.6, 0.05, 0.12), "Stripe"),
    ] + [((i * 0.64, -1.96, 0), (0.47, 0.05, 0.17), "Tail") for i in (-1, 1)]:
        box(c, p, d, col, c).parent = body
    for i in (-1, 1):
        for j in (-1, 1):
            vs = [
                (
                    i * 0.92 + x,
                    j * 1.25 + 0.38 * sin(a * math.pi / 8),
                    -0.18 + 0.38 * cos(a * math.pi / 8),
                )
                for x in (-0.17, 0.17)
                for a in range(16)
            ]
            fs = [(k, (k + 1) % 16, 16 + (k + 1) % 16, 16 + k) for k in range(16)]
            fs.extend([tuple(range(16)), tuple(reversed(range(16, 32)))])
            mesh("Wheel", vs, fs, col, "Tire").parent = body
    for o in col.objects:
        o["ad_ignore"] = True
        o.hide_render = True
        o.hide_select = True
    s.ad_car = body
    return body


def course(s):
    col = group(s, "Switchyard | Practice")
    box("Yard", (0, 0, -0.25), (86, 108, 0.5), col, "Asphalt")
    for i in (-1, 1):
        box("Rail", (43 * i, 0, 0.6), (1, 108, 1.2), col, "Concrete")
        box("Rail", (0, 54 * i, 0.6), (86, 1, 1.2), col, "Concrete")
        for j in range(-5, 6):
            box("Dash", (i * 5, j * 9, 0.008), (0.16, 4, 0.016), col, "Stripe")
        for j in range(3):
            box(
                "Island",
                (i * (17 + j * 4), j * 27 - 26, 1.5),
                (6, 12, 3),
                col,
                "Concrete",
            )
    box("Launch", (0, -6, 1.25), (8, 13, 2.5), col, "Jump", True)
    box("Launch", (-14, 17, 1.75), (8, 15, 3.5), col, "Jump", True).rotation_euler.z = (
        math.pi
    )
    s["ad_spawn"] = (0.0, -36.0, 0.56)
    s["ad_demo"] = True


def collision(ctx):
    verts, faces = [], []
    dg = ctx.evaluated_depsgraph_get()
    for ob in ctx.visible_objects:
        if ob.type != "MESH" or ob.get("ad_ignore"):
            continue
        obj = ob.evaluated_get(dg)
        m = obj.data
        off = len(verts)
        verts.extend(obj.matrix_world @ v.co for v in m.vertices)
        faces.extend(tuple(off + i for i in f.vertices) for f in m.polygons)
    if not faces:
        raise ValueError(
            "No visible ground. Add a plane or create the practice course."
        )
    return BVHTree.FromPolygons(verts, faces)


def bank_pcm(data, sample):
    """Read a single ADPCM effect from the local VAB, retaining its loop region."""
    import numpy as np

    if data[:4] != b"pBAV":
        raise ValueError("Invalid sound bank")
    programs, _, count = struct.unpack_from("<3H", data, 18)
    if not 1 <= sample <= count:
        raise ValueError("Sound missing from bank")
    table = 2080 + 512 * programs
    sizes = struct.unpack_from("<256H", data, table)
    offset = table + 512 + 8 * sum(sizes[:sample])
    samples = []
    start = 0
    last = prev = 0
    for pos in range(offset, offset + sizes[sample] * 8, 16):
        code, flags = data[pos : pos + 2]
        a, b = ((0, 0), (60, 0), (115, -52), (98, -55), (122, -60))[min(4, code >> 4)]
        if flags & 4:
            start = len(samples)
        for byte in data[pos + 2 : pos + 16]:
            for nibble in (byte & 15, byte >> 4):
                delta = ((nibble ^ 8) - 8) * 4096 >> (code & 15)
                last, prev = (
                    max(-32768, min(32767, delta + ((last * a + prev * b + 32) >> 6))),
                    last,
                )
                samples.append(last)
        if flags & 1:
            break
    return np.array(samples[start:], dtype=np.float32).reshape(-1, 1) / 32768.0


def music_pcm(disc):
    # USA multi-bin layout: FRWYSUB.DA begins at Track 02 INDEX 01 (2s pregap).
    import numpy as np

    track = Path(disc).with_name(Path(disc).name.replace("Track 01", "Track 02"))
    if track == Path(disc) or track.stat().st_size != 2352 * (150 + 13414):
        raise ValueError("Expected the USA Track 02 BIN beside Track 01")
    return (
        np.fromfile(track, dtype="<i2", offset=150 * 2352)
        .reshape(-1, 2)
        .astype(np.float32)
        / 32768.0
    )


class DriveAudio:
    def __init__(self, s):
        import aud

        self.s = s
        self.dev = aud.Device()
        self.music = self.engine = self.brake = self.impact = None
        self.wait = 0
        self.errors = []
        disc = bpy.path.abspath(s.ad_disc)
        if s.ad_music and s.get("ad_level", "LA") == "LA":
            try:
                song = aud.Sound.buffer(music_pcm(disc), 44100)
                self.music = self.loop(song, s.ad_music * 0.01)
                self.music.position = s.get("ad_playhead", 0.0)
            except Exception as err:
                self.errors.append("Music: " + str(err))
        if s.ad_sfx:
            try:
                bank = disc_files(disc, ["SCREEN/UACORE.VAB"])[0]

                def sample(n):
                    return aud.Sound.buffer(bank_pcm(bank, n), 22050)

                self.hit = sample(17)
                self.brake = self.loop(sample(7), 0.0)
                self.engine = self.loop(sample(12), 0.02)
            except Exception as err:
                self.errors.append("Effects: " + str(err))

    def loop(self, sound, gain):
        self.dev.lock()
        try:
            handle = self.dev.play(sound)
            handle.volume = gain
            handle.loop_count = -1
            return handle
        finally:
            self.dev.unlock()

    def update(self, motion, previous, dt):
        if not self.engine:
            return
        speed = abs(motion.speed)
        gain = self.s.ad_sfx * 0.01
        self.wait -= dt
        self.engine.pitch = 0.62 + speed * 0.048
        self.engine.volume = gain * (0.27 + speed * 0.015)
        self.brake.volume = gain * 0.38 if "SPACE" in motion.keys and speed > 3 else 0.0
        if (
            abs(previous) > 4
            and speed < 0.5
            and self.wait <= 0
            and "R" not in motion.keys
        ):
            if self.impact:
                self.impact.stop()
            self.impact = self.dev.play(self.hit)
            self.impact.volume = gain * 0.9
            self.wait = 0.4

    def stop(self):
        if self.music:
            self.s["ad_playhead"] = self.music.position % (13414 / 75)
        for handle in (self.music, self.engine, self.brake, self.impact):
            if handle:
                handle.stop()


class Motion:
    def __init__(self, body, tree):
        self.body, self.tree = body, tree
        self.speed = self.vz = 0.0
        self.yaw = body.rotation_euler.z
        self.pitch = body.rotation_euler.x
        self.keys = set()
        self.home = body.location.copy()
        self.heading = self.yaw

    def step(self, dt):
        keys = self.keys
        throttle = int(bool(keys & {"W", "UP_ARROW"})) - int(
            bool(keys & {"S", "DOWN_ARROW"})
        )
        steer = int(bool(keys & {"A", "LEFT_ARROW"})) - int(
            bool(keys & {"D", "RIGHT_ARROW"})
        )
        v = self.speed
        if throttle:
            v += throttle * dt * (24 if throttle * v < 0 else 13)
        v *= math.exp(-dt * (6 if "SPACE" in keys else 0.36 if throttle else 0.9))
        v = max(-12, min(30, v))
        self.yaw += steer * dt * 1.9 * max(-1, min(1, v / 4))
        f = Vector((-sin(self.yaw), cos(self.yaw), 0))
        right = Vector((f.y, -f.x, 0))
        pos = self.body.location.copy()
        direction = f if v >= 0 else -f
        for i in (-0.88, 0, 0.88):
            hit, n, _, dist = self.tree.ray_cast(
                pos + right * i, direction, 1.96 + abs(v) * dt
            )
            if hit is not None and abs(n.z) < 0.64:
                v = 0
                break
        pos += f * v * dt
        self.vz -= 22 * dt
        height = pos.z + self.vz * dt
        hit, n, _, _ = self.tree.ray_cast(
            pos + Vector((0, 0, 0.18)), (0, 0, -1), 1.2 + abs(self.vz) * dt
        )
        pitch = 0
        if hit is not None and abs(n.z) > 0.64 and height <= hit.z + 0.565:
            height = hit.z + 0.56
            slope = -n.dot(f) / n.z
            pitch = math.atan(slope)
            self.vz = v * slope
        pos.z = height
        self.pitch += (pitch - self.pitch) * min(1, dt * 10)
        self.speed = v
        if pos.z < self.home.z - 35 or "R" in keys:
            pos = self.home.copy()
            self.speed = self.vz = self.pitch = 0
            self.yaw = self.heading
        self.body.location = pos
        self.body.rotation_euler = (self.pitch, 0, self.yaw)
        return f


def arena_info(folder):
    cfg = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";",))
    cfg.read(folder / "arena.ini", encoding="utf-8-sig")
    return cfg["arena"]


def fingerprint(folder):
    h = hashlib.sha256()
    for ext in ("ini", "pts", "dmd", "grp", "tms", "rmp"):
        h.update((folder / ("arena." + ext)).read_bytes())
    return h.hexdigest()


def model(
    data,
    parts=None,
    uv=None,
    *,
    root=0,
    node=None,
    transform=None,
    shades=None,
    vehicle=False,
    lit=False,
    sequences=None,
    bindings=None,
):
    """Static DXSP preview. Follow the geometry root and one branch per switch/LOD."""

    def read(fmt, p):
        return struct.unpack_from("<" + fmt, data, p)

    def u(p):
        return read("I", p)[0]

    def ptr(p):
        a = u(p)
        if not a:
            return None
        a -= u(12)
        if not 0 <= a < len(data):
            raise ValueError("Invalid arena model pointer")
        return a

    if data[:4] != b"DXSP":
        raise ValueError("Expected DXSP arena geometry")
    verts, faces, pickups = [], [], []
    budget = 100000

    def visit(o, m, depth):
        nonlocal budget
        if o is None:
            return
        budget -= 1
        if depth > 64 or budget < 0:
            raise ValueError("Arena hierarchy too complex")
        op, _, ident = read("BBH", o)
        if vehicle and ident in (150, 151, 147, 148):
            return
        if op == 0:
            vp = ptr(o + 4)
            p = ptr(o + 12)
            indices = {}
            first_v, first_f = len(verts), len(faces)
            offsets = []
            for _ in range(u(o + 16)):
                count = data[p + 14] & 7
                if node is not None and count in (0, 1):
                    vi, w, h = read("3H", p + 4)
                    center = (m @ Vector(read("3h", vp + 8 * vi))) / SCALE
                    faces.append(tuple(range(len(verts), len(verts) + 4)))
                    for side, up in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
                        verts.append(
                            center + Vector((side * w / SCALE, 0, up * h / SCALE))
                        )
                    uv.append(shaded_uv(data, p, 4))
                if count in (3, 4):
                    face = []
                    for idx in read(str(count) + "h", p + 4):
                        if idx not in indices:
                            indices[idx] = len(verts)
                            verts.append((m @ Vector(read("3h", vp + 8 * idx))) / SCALE)
                            offsets.append(vp + 8 * idx)
                        face.append(indices[idx])
                    if count == 4:
                        face[2], face[3] = face[3], face[2]
                    if len(set(face)) == count:
                        faces.append(face)
                        if bindings is not None and "faces" in bindings:
                            bindings["faces"].append((p, count))
                        if uv is not None:
                            uv.append((shaded_uv if lit else face_uv)(data, p, count))
                        if shades is not None:
                            shades.append(disc_shade(data, p, count))
                stride = data[p + 2] * 4
                if not stride:
                    raise ValueError("Invalid polygon length")
                p += stride
            if parts is not None and first_f < len(faces):
                parts.append((first_v, len(verts), first_f, len(faces)))
                if bindings is not None:
                    bindings["pieces"].append((offsets, m.copy()))
            return
        parent, place = m, None
        if op in (4, 5):
            place = o + (4 if op == 4 else 24)
            t = Matrix.Translation(Vector(read("3i", o + (4 if op == 4 else 24))))
            if op == 5:
                r = read("9h", o + 4)
                t = (
                    t
                    @ Matrix(
                        [[r[i + 3 * j] / 4096 for j in range(3)] for i in range(3)]
                    ).to_4x4()
                )
            m = m @ t
        if 401 <= ident <= 430:
            pickups.append((ident, m.translation / SCALE))
            if bindings is not None:
                bindings["pickups"].append((place, parent.copy(), o))
            return
        if op == 2:
            if u(o + 16):
                lod = min(
                    (ptr(o + 20 + 4 * j) for j in range(u(o + 16))),
                    key=lambda a: u(a + 4),
                )
                if lod is not None:
                    visit(ptr(lod + 8), m, depth + 1)
            return
        if op == 11:
            for a in (8, 12):
                visit(ptr(o + a), m, depth + 1)
            return
        if op == 12:
            start, n = 8, read("H", o + 6)[0]
        elif op in (1, 3, 4, 5, 9):
            start, count = {
                1: (24, 20),
                3: (32, 11),
                4: (20, 18),
                5: (40, 38),
                9: (16, 6),
            }[op]
            n = data[o + count]
            if op == 3 and sequences is not None and n > 1:
                children = [ptr(o + start + 4 * i) for i in range(n)]
                if all(
                    a
                    and data[a] == 0
                    and u(a + 16) > 0
                    and data[ptr(a + 12) + 14] & 7 in (3, 4)
                    for a in children
                ):
                    sequences.append(
                        (len(parts), m.copy(), children, max(1, data[o + 6]))
                    )
                elif all(
                    a
                    and data[a] == 0
                    and u(a + 16) > 0
                    and data[ptr(a + 12) + 14] & 7 in (0, 1)
                    for a in children
                ):
                    sequences.append((None, m.copy(), children, max(1, data[o + 6])))
            if op in (3, 9) and n:
                start += 4 * min(n - 1, data[o + (12 if op == 3 else 7)])
                n = 1
        else:
            return
        for a in range(n):
            visit(ptr(o + start + 4 * a), m, depth + 1)

    visit(
        ptr(native.find_root(data, root + 1)) if node is None else node,
        Matrix.Identity(4) if transform is None else transform,
        0,
    )
    if not faces:
        raise ValueError("No static geometry in this arena")
    return verts, faces, pickups


def marker(col, name, p, kind):
    ob = bpy.data.objects.new(name, None)
    col.objects.link(ob)
    ob.location = p
    ob.empty_display_type = (
        "SPHERE" if kind == "Route" else "CONE" if kind == "Spawn" else "CUBE"
    )
    ob.empty_display_size = 0.55 if kind == "Route" else 1.2
    ob.color = (*palette[kind], 1)
    ob.show_in_front = True
    ob.show_name = kind in ("Spawn", "Warp")
    return ob


def disc_files(path, paths):
    """Read requested ISO9660 extents in memory from a raw Mode 2 data track."""
    if not os.path.isfile(path):
        raise ValueError("Disc image not found. Set PS1 Track 01 in the Drive sidebar to your PlayStation disc's Track 01 .bin file.")
    with open(path, "rb") as track:

        def extent(first, size):
            if not 0 < size <= 8 * 1024 * 1024:
                raise ValueError("Invalid disc file length")
            track.seek(first * 2352)
            n = (size + 2047) // 2048
            raw = track.read(n * 2352)
            if len(raw) != n * 2352:
                raise ValueError("Truncated data track")
            return b"".join(raw[p + 24 : p + 2072] for p in range(0, len(raw), 2352))[
                :size
            ]

        def entry(buf, i):
            return struct.unpack_from("<I4xI", buf, i + 2)

        pvd = extent(16, 2048)
        if pvd[:6] != b"\x01CD001":
            raise ValueError("Select the PS1 Track 01 BIN")
        result = []
        for path in paths:
            pos = entry(pvd, 156)
            for part in path.split("/"):
                directory = extent(*pos)
                i = 0
                while i < len(directory):
                    length = directory[i]
                    if not length:
                        i = (i // 2048 + 1) * 2048
                        continue
                    name = directory[i + 33 : i + 33 + directory[i + 32]].split(b";")[0]
                    if name.upper() == part.encode("ascii"):
                        pos = entry(directory, i)
                        break
                    i += length
                else:
                    raise ValueError(f"Missing {path} on disc")
            result.append(extent(*pos))
        return result


def texels(window, u, v):
    """The PS1 texture window (GP0 E2): tile one power-of-two square of the page."""
    mx, my = (window & 31) * 8, (window >> 5 & 31) * 8
    ox, oy = (window >> 10 & 31) * 8 & mx, (window >> 15 & 31) * 8 & my
    return (u & ~mx) | ox, (v & ~my) | oy


def face_uv(data, p, count):
    # DXSP stores color words before the GPU's UV/CLUT and UV/page words.
    n = data[p] & 127
    if not n:
        return None
    start = p + 16 + 4 * data[p + 1]
    if n != count or start + 4 * n > p + 4 * data[p + 2]:
        raise ValueError("Unexpected Freeway UV record")
    words = struct.unpack_from("<" + str(n) + "I", data, start)
    page = (words[1] >> 16) & 0x19F
    # A set high bit means a texture window follows the UVs. Much of the ground is drawn this way.
    window = 0
    if data[p] & 128:
        word = struct.unpack_from("<I", data, start + 4 * n)[0]
        if word >> 24 == 0xE2:
            window = word & 0xFFFFF
    key = (page, words[0] >> 16 if page >> 7 != 2 else 0, window)
    uv = [(w & 255, (w >> 8) & 255) for w in words]
    if n == 4:
        uv[2], uv[3] = uv[3], uv[2]
    return key, uv


def video_memory(tms):
    import numpy as np

    if tms[:4] != b"TXSP":
        raise ValueError("Expected a PS1 texture bank")
    vram = np.zeros((512, 1024), dtype="<u2")
    total = struct.unpack_from("<I", tms, 12)[0]
    offset = 16 + total * 4
    for _ in range(total):
        size, signature, flags = struct.unpack_from("<III", tms, offset)
        end = offset + 4 + size
        if signature != 16 or end > len(tms):
            raise ValueError("Invalid TIM record")
        block = offset + 12
        for _ in range(2 if flags & 8 else 1):
            length, x, y, w, h = struct.unpack_from("<I4H", tms, block)
            if (
                x + w > 1024
                or y + h > 512
                or length < 12 + 2 * w * h
                or block + length > end
            ):
                raise ValueError("Invalid texture rectangle")
            vram[y : y + h, x : x + w] = np.frombuffer(
                tms, dtype="<u2", count=w * h, offset=block + 12
            ).reshape(h, w)
            block += length
        offset = end
    return vram


def texture_preview(tms, faces, memory=None):
    """Build a transient viewport atlas of the sampled regions, with padded edges."""
    import numpy as np

    vram = video_memory(tms) if memory is None else memory
    bounds = {}
    for entry in faces:
        if entry is None:
            continue
        key, uv = entry
        x, y = zip(*uv)
        a, b, c, d = bounds.get(key, (256, 256, -1, -1))
        bounds[key] = (min(a, min(x)), min(b, min(y)), max(c, max(x)), max(d, max(y)))
    width = 2048
    left = top = row = 0
    origins = {}
    pad = 4
    for key, (a, b, c, d) in sorted(
        bounds.items(), key=lambda item: item[1][1] - item[1][3]
    ):
        w, h = c - a + 1 + 2 * pad, d - b + 1 + 2 * pad
        if left + w > width:
            left = 0
            top += row
            row = 0
        origins[key] = (left + pad - a, top + pad - b)
        left += w
        row = max(row, h)
    height = top + row
    if not 0 < height <= 8192:
        raise ValueError("Unexpected texture layout")
    atlas = np.zeros((height, width), dtype=np.uint16)
    for key, (a, b, c, d) in bounds.items():
        page, clut, window = key[:3]
        depth = page >> 7
        if depth > 2:
            raise ValueError("Unknown PS1 color depth")
        bits = 4 << depth
        div = 16 // bits
        u = np.arange(a, c + 1)
        v = np.arange(b, d + 1)[:, None]
        u, v = texels(window, u, v)
        pixels = vram[256 * ((page >> 4) & 1) + v, (64 * (page & 15) + u // div) % 1024]
        if depth < 2:
            indices = (pixels >> ((u % div) * bits)) & ((1 << bits) - 1)
            pixels = vram[(clut >> 6) & 511, (16 * (clut & 63) + indices) % 1024]
        x, y = origins[key]
        atlas[y + b - pad : y + d + 1 + pad, x + a - pad : x + c + 1 + pad] = np.pad(
            pixels, pad, mode="edge"
        )
    rgba = np.empty((height, width, 4), dtype=np.float32)
    for i in range(3):
        rgba[:, :, i] = ((atlas[::-1] >> (5 * i)) & 31) / 31.0
    rgba[:, :, 3] = atlas[::-1] != 0
    for key, (a, b, c, d) in bounds.items():
        if len(key) > 3:
            x, y = origins[key]
            block = rgba[::-1][
                y + b - pad : y + d + 1 + pad, x + a - pad : x + c + 1 + pad, :3
            ]
            block *= (
                corner_light(key, (a, b, c, d), pad)
                if len(key) > 4
                else np.array(key[3], dtype=np.float32) / 127
            )
            np.minimum(block, 1, out=block)
    coords = []
    for entry in faces:
        if entry is None:
            coords.append(None)
        else:
            key, uv = entry
            x, y = origins[key]
            coords.append(
                [((x + u + 0.5) / width, 1 - (y + v + 0.5) / height) for u, v in uv]
            )
    return rgba, coords


def disc_material(s, rgba, slot="ad_texture_material"):
    h, w = rgba.shape[:2]
    mat = s.get(slot)
    if not mat:
        mat = bpy.data.materials.new("LA | Disc preview")
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        nodes.clear()
        tex = nodes.new("ShaderNodeTexImage")
        tex.name = "Disc preview"
        tex.interpolation = "Closest"
        tex.location = (-350, 0)
        emission = nodes.new("ShaderNodeEmission")
        output = nodes.new("ShaderNodeOutputMaterial")
        output.location = (220, 0)
        mat.node_tree.links.new(tex.outputs["Color"], emission.inputs["Color"])
        mat.node_tree.links.new(emission.outputs[0], output.inputs["Surface"])
        nodes.active = tex
        s[slot] = mat
    tex = mat.node_tree.nodes.get("Disc preview")
    if not tex:
        raise ValueError("The disc preview material was modified")
    img = tex.image
    if img is None or tuple(img.size) != (w, h):
        img = bpy.data.images.new("LA | Disc viewport", width=w, height=h, alpha=True)
        tex.image = img
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    return mat


def apply_uv(obj, mat, coords):
    data = obj.data
    layer = data.uv_layers.new(name="Disc UV")
    data.materials.append(mat)
    slot = len(data.materials) - 1
    for poly, uv in zip(data.polygons, coords, strict=True):
        if uv is not None:
            poly.material_index = slot
            for loop, xy in zip(poly.loop_indices, uv, strict=True):
                layer.data[loop].uv = xy


def refresh_preview(s):
    data, tms = disc_files(
        bpy.path.abspath(s.ad_disc), native.level_paths(s.get("ad_level", "LA"))[:2]
    )
    parts, uv = [], []
    seq = []
    modern = bool(s.get("ad_sky"))
    verts, faces, _ = model(
        data, parts, uv, lit=modern, sequences=seq if modern else None
    )
    if modern:
        sky_preview(s, data, False)
        effects(s, data, tms, seq, False)
        if s.get("ad_car_mat"):
            vehicle_preview(s)
    rgba, coords = texture_preview(textures.patched(s, tms), uv)
    mat = disc_material(s, rgba)
    # Older gray scenes can opt in. Never overwrite edited UVs or guess changed topology.
    skipped = 0
    for ob in s.objects:
        if not ob.get("ad_base") or ob.type != "MESH" or ob.data.uv_layers:
            continue
        suffix = str(ob.get("ad_piece", ob.name.removeprefix("Freeway ")))
        if not suffix.isdigit() or int(suffix) >= len(parts):
            skipped += 1
            continue
        a, b, c, d = parts[int(suffix)]
        original = [[v - a for v in face] for face in faces[c:d]]
        mapped = coords[c:d]
        if len(ob.data.polygons) != len(original):
            # Older imports validated away duplicate polygons before assigning UVs.
            probe = bpy.data.meshes.new("LA topology check")
            try:
                probe.from_pydata(verts[a:b], [], original)
                attr = probe.attributes.new("source_face", "INT", "FACE")
                attr.data.foreach_set("value", list(range(len(original))))
                probe.validate()
                original = [list(poly.vertices) for poly in probe.polygons]
                mapped = [
                    mapped[item.value] for item in probe.attributes["source_face"].data
                ]
            finally:
                bpy.data.meshes.remove(probe)
        if len(ob.data.polygons) != len(original) or any(
            list(poly.vertices) != face
            for poly, face in zip(ob.data.polygons, original)
        ):
            skipped += 1
            continue
        apply_uv(ob, mat, mapped)
    textures.refresh(s)
    return skipped


@bpy.app.handlers.persistent
def reload_disc(_):
    for s in bpy.data.scenes:
        if (
            s.get("ad_la")
            and s.get("ad_texture_material")
            and bpy.path.abspath(s.ad_disc) == DISC
        ):
            try:
                refresh_preview(s)
            except Exception as exc:
                print("TM2 Level Editor: refresh disc textures manually:", exc)


def texture_view(sp):
    sp.shading.type = "SOLID"
    sp.shading.color_type = "TEXTURE"
    sp.shading.light = "FLAT"
    sp.clip_end = max(2000, sp.clip_end)
    sp.shading.show_cavity = False
    sp.shading.show_shadows = False
    sp.shading.background_type = "VIEWPORT"
    sp.shading.background_color = (0.045, 0.026, 0.007)


def piece_center(points):
    return sum(points, Vector()) / len(points)


def load_level(s, key):
    title = native.LEVELS[key][0]
    data, tms, pts = disc_files(
        bpy.path.abspath(s.ad_disc), native.level_paths(key)[:3]
    )
    s["ad_level"] = key
    records = list(struct.iter_unpack("<iih4h4bBB", pts))
    while records and not any(records[-1]):
        records.pop()
    if not records:
        raise ValueError("No route points")
    parts = []
    uv = []
    seq = []
    verts, faces, picks = model(data, parts, uv, lit=True, sequences=seq)
    rgba, coords = texture_preview(tms, uv)
    mat = disc_material(s, rgba)
    print("Texture preview", rgba.shape, sum(bool(x) for x in coords), flush=True)
    col = group(s, f"{title} | Editable terrain")
    road = bpy.data.materials.new("LA | Pavement")
    road.diffuse_color = (0.16, 0.17, 0.19, 1)
    for i, (a, b, c, d) in enumerate(parts):
        points = verts[a:b]
        center = piece_center(points)
        terrain = mesh(
            f"{'Freeway' if key == 'LA' else title} {i:03}",
            [p - center for p in points],
            [[j - a for j in f] for f in faces[c:d]],
            col,
            "Concrete",
        )
        terrain.location = center
        terrain["ad_base"] = True
        terrain["ad_piece"] = i

        terrain.data.materials.append(road)
        for poly in terrain.data.polygons:
            if abs(poly.normal.z) > 0.84:
                poly.material_index = 1
        apply_uv(terrain, mat, coords[c:d])
        terrain.data.validate()
        terrain["ad_topology"] = topology(terrain)
    sky_preview(s, data, True)
    effects(s, data, tms, seq, True)
    print("Editable pieces", len(parts), flush=True)
    guides = group(s, f"{title} | Route points and pickups")
    for i, r in enumerate(records):
        ob = marker(guides, f"Route {i}", Vector(r[:3]) / SCALE, "Route")
        ob["ad_node"] = i
        if r[-2]:
            ob["ad_links"] = list(r[3 : 3 + min(4, r[-2])])
    for i, (ident, p) in enumerate(picks):
        marker(guides, item_name(ident), p, "Pickup")["ad_pickup"] = i
    guides.hide_viewport = True
    s["ad_guides"] = guides.name
    s["ad_kinds"] = sorted({ident for ident, _ in picks})
    warp_markers(s, guides, key)
    s["ad_la"] = True
    s["ad_origin"] = hashlib.sha256(data).hexdigest()
    s["ad_spawn"] = tuple(Vector(records[0][:3]) / SCALE + Vector((0, 0, 0.56)))
    _saved[s.session_uid] = content(s)
    print(title, "loaded", len(verts), len(faces), len(records), len(picks), flush=True)


def load_la(s):
    load_level(s, "LA")


def item_name(ident):
    return "Item: " + native.ITEMS.get(ident, str(ident))


def warp_markers(s, col, key):
    """Markers for the disc warps a test match keeps. Made once, so a deleted entrance stays deleted."""
    if s.get("ad_warps"):
        return
    have = {(o["ad_warp"], o["ad_end"]) for o in s.objects if "ad_warp" in o}
    for name, v in disc_warps(key).items():
        for end, label in enumerate(("entrance", "exit")):
            if (name, end) not in have:
                p = Vector(v[3 * end : 3 * end + 3]) / SCALE
                ob = marker(col, f"Warp {name[4:]} {label}", p, "Warp")
                ob["ad_warp"], ob["ad_end"] = name, end
    s["ad_warps"] = True


def disc_warps(key):
    """The warps this level has destinations for: name -> entrance, exit, pair."""
    lines = (line.partition(" = ") for line in native.LEVELS[key][4])
    return {name: [int(x) for x in v.split(",")] for name, _, v in lines if name in native.PADS}


def pad_moves(s, key):
    """What happens to each warp pad. One without a destination would send cars to the middle of the map."""
    warps, moves = disc_warps(key), {}
    for name, ident in native.PADS.items():
        if name not in warps:
            moves[ident] = None
            continue
        here = next((o for o in s.objects if o.get("ad_warp") == name and o["ad_end"] == 0), None)
        if here is None:
            if s.get("ad_warps"):
                moves[ident] = None
        elif list(native.xyz(world(here).translation)) != warps[name][:3]:
            moves[ident] = (warps[name][:3], native.xyz(world(here).translation))
    return moves


def teleporters(s):
    """Added teleporters as (entrance, exit). Shift+D copies pair up in name order."""
    ends = ({}, {})
    for ob in sorted(s.objects, key=lambda o: o.name):
        if "ad_tele" in ob:
            ends[ob["ad_end"]].setdefault(ob["ad_tele"], []).append(ob)
    pairs = []
    for ident in sorted(set(ends[0]) | set(ends[1])):
        a, b = ends[0].get(ident, []), ends[1].get(ident, [])
        if len(a) != len(b):
            raise ValueError(f"Teleporter {ident} needs both its entrance and its exit. Delete or add both.")
        pairs.extend(zip(a, b))
    return pairs


def arena_lines(s, key):
    """The level's extra arena.ini lines, with warps and teleporters where their markers are."""
    warps = disc_warps(key)
    lines = []
    for line in native.LEVELS[key][4]:
        name = line.partition(" = ")[0]
        if name in warps:
            v = list(warps[name])
            for ob in s.objects:
                if ob.get("ad_warp") == name:
                    at = 3 * ob["ad_end"]
                    v[at : at + 3] = native.xyz(world(ob).translation)
            line = name + " = " + ", ".join(map(str, v))
        lines.append(line)
    pairs = teleporters(s)
    if len(pairs) > native.TELEPORTERS:
        raise ValueError(f"A level can have {native.TELEPORTERS} added teleporters")
    for n, (a, b) in enumerate(pairs, 1):
        into, out = world(a), world(b)
        radius = min(3000, max(60, round(max(into.to_scale()) * a.empty_display_size * SCALE)))
        # Blender turns counterclockwise from +Y. The game's heading is a compass: clockwise from north.
        heading = round(-math.degrees(out.to_euler().z)) % 360
        v = (*native.xyz(into.translation), radius, *native.xyz(out.translation), heading)
        lines.append(f"tele{n} = " + ", ".join(map(str, v)))
    return lines


def ahead(s, distance, height):
    """A spot in front of the car, that high above whatever ground is there."""
    b = s.ad_car
    yaw = b.rotation_euler.z
    p = b.location + Vector((-sin(yaw) * distance, cos(yaw) * distance, 0))
    graph = bpy.context.evaluated_depsgraph_get()
    hit, at, *_ = s.ray_cast(graph, p + Vector((0, 0, 1.5)), Vector((0, 0, -1)), distance=20)
    return Vector((p.x, p.y, (at.z if hit else b.location.z - 0.56) + height))


def add_item(s, ident):
    col = guide_collection(s)
    col.hide_viewport = False
    ob = marker(col, item_name(ident), ahead(s, 10, ITEM_HEIGHT), "Pickup")
    ob["ad_item"] = ident
    return ob


def add_teleporter(s):
    col = guide_collection(s)
    col.hide_viewport = False
    ident = 1 + max((o["ad_tele"] for o in s.objects if "ad_tele" in o), default=0)
    a = marker(col, f"Teleporter {ident} entrance", ahead(s, 10, 0.5), "Warp")
    a.empty_display_type, a.empty_display_size = "SPHERE", 2.5
    b = marker(col, f"Teleporter {ident} exit", ahead(s, 25, 0), "Warp")
    b.empty_display_type, b.empty_display_size = "ARROWS", 3
    b.rotation_euler.z = s.ad_car.rotation_euler.z
    a["ad_tele"] = b["ad_tele"] = ident
    a["ad_end"], b["ad_end"] = 0, 1
    return a


def guide_collection(s):
    # By content: a reopened level's collections can get new names.
    return next((c for c in s.collection.children if any("ad_node" in o for o in c.objects[:1])), None)


def start_yaw(s):
    """Face along the first route link, so the car never opens nose to a wall."""
    if s.get("ad_level", "LA") == "LA":
        return math.pi / 2 if s.get("ad_la") else 0
    nodes = {o["ad_node"]: o for o in s.objects if "ad_node" in o}
    d = world(nodes[nodes[0]["ad_links"][0]]).translation - world(nodes[0]).translation
    return math.atan2(-d.x, d.y)


def read_mod(s, folder):
    info = arena_info(folder)
    digest = fingerprint(folder)
    count = int(info["points"])
    starts = [int(i) for i in info["starts"].split(",")]
    if not 1 <= count <= 140 or not all(0 <= i < count for i in starts):
        raise ValueError("Check points and starts")
    pts = (folder / "arena.pts").read_bytes()
    records = [struct.unpack_from("<iih4h4bBB", pts, i * 24) for i in range(count)]
    verts, faces, picks = model((folder / "arena.dmd").read_bytes())
    warps = {
        k: [int(v) for v in info[k].split(",")]
        for k in ("warp1", "warp2", "warp3")
        if k in info
    }
    terrain = mesh(
        "Arena | Static preview", verts, faces, group(s, "Arena | Terrain"), "Concrete"
    )
    terrain["ad_base"] = True
    terrain.hide_select = True
    groups = {k: group(s, "Arena | " + k) for k in ("Spawn", "Route", "Pickup", "Warp")}
    nodes = []
    for i, r in enumerate(records):
        k = "Spawn" if i in starts else "Route"
        ob = marker(groups[k], f"{k} {i}", Vector(r[:3]) / SCALE, k)
        ob["ad_node"] = i
        nodes.append(ob)
    for i, r in enumerate(records):
        if r[-2]:
            nodes[i]["ad_links"] = list(r[3 : 3 + min(4, r[-2])])
    for ident, p in picks:
        marker(groups["Pickup"], f"Pickup {ident}", p, "Pickup")
    for k, v in warps.items():
        for j, label in ((0, " pad"), (3, " exit")):
            marker(groups["Warp"], k + label, Vector(v[j : j + 3]) / SCALE, "Warp")
    s["ad_source"] = str(folder)
    s["ad_digest"] = digest
    s["ad_start"] = starts[0]
    s["ad_spawn"] = tuple(nodes[starts[0]].location + Vector((0, 0, 0.56)))


def world(ob):
    """An object's real placement. Blender leaves matrix_world stale while an object is hidden."""
    if ob.visible_get():
        return ob.matrix_world
    if ob.parent:
        return world(ob.parent) @ ob.matrix_parent_inverse @ ob.matrix_basis
    return ob.matrix_basis


def stage(s, work):
    folder = Path(s["ad_source"])
    if fingerprint(folder) != s["ad_digest"]:
        raise ValueError("Source changed. Reopen the arena in a new scene.")
    info = arena_info(folder)
    pts = bytearray((folder / "arena.pts").read_bytes())
    count = int(info["points"])
    seen = set()
    for ob in s.objects:
        if "ad_node" not in ob:
            continue
        i = ob["ad_node"]
        if i in seen or not 0 <= i < count:
            raise ValueError("Duplicate or invalid route point")
        seen.add(i)
        xyz = [round(x * SCALE) for x in world(ob).translation]
        if any(abs(x) > 32767 for x in xyz):
            raise ValueError(f"Point {i} outside game coordinates")
        struct.pack_into("<iih", pts, i * 24, *xyz)
    if len(seen) != count:
        raise ValueError("Missing route points. Undo deletion before testing.")
    out = Path(work) / "drive-test"
    out.mkdir()
    for name in (
        "mod.ini",
        "arena.ini",
        "arena.dmd",
        "arena.grp",
        "arena.rmp",
        "arena.tms",
        "card.bmp",
        "lineup.bmp",
        "wide.bmp",
        "radar.bmp",
    ):
        if (folder / name).is_file():
            shutil.copyfile(folder / name, out / name)
    (out / "arena.pts").write_bytes(pts)
    return out


def routes():
    ctx = bpy.context
    if (
        not (ctx.scene.get("ad_source") or ctx.scene.get("ad_la"))
        or not ctx.space_data.overlay.show_overlays
    ):
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    nodes = {o["ad_node"]: o for o in ctx.visible_objects if "ad_node" in o}
    lines = []
    for ob in nodes.values():
        for j in ob.get("ad_links", []):
            if j in nodes:
                lines.extend(
                    (ob.matrix_world.translation, nodes[j].matrix_world.translation)
                )
    jumps = []
    ends = {}
    for ob in ctx.visible_objects:
        if "ad_warp" in ob or "ad_tele" in ob:
            # Shift+D copies share a number and pair up in name order.
            ident = ob.get("ad_warp") or ob.get("ad_tele")
            ends.setdefault((ident, ob.name.partition(".")[2]), {})[ob["ad_end"]] = ob
    for pair in ends.values():
        if len(pair) == 2:
            jumps.extend((pair[0].matrix_world.translation, pair[1].matrix_world.translation))
    for points, color in ((lines, (0.08, 0.7, 1, 1)), (jumps, (0.75, 0.18, 1, 1))):
        if points:
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            shader.bind()
            shader.uniform_float("color", color)
            batch_for_shader(shader, "LINES", {"pos": points}).draw(shader)


def focus(ctx, ob):
    for o in ctx.selected_objects:
        o.select_set(False)
    ob.select_set(True)
    ctx.view_layer.objects.active = ob


def view(ctx, p):
    sp = ctx.space_data
    sp.shading.type = "SOLID"
    sp.shading.color_type = "MATERIAL"
    if ctx.scene.get("ad_texture_material"):
        texture_view(sp)
    rv = sp.region_3d
    rv.view_perspective = "PERSP"
    rv.view_location = p
    rv.view_distance = 23
    yaw = ctx.scene.ad_car.rotation_euler.z
    rv.view_rotation = Vector((-sin(yaw), cos(yaw), -0.68)).to_track_quat("-Z", "Y")


class AD_Action(bpy.types.Operator):
    bl_idname = "arena.edit"
    bl_label = "Arena tools"
    bl_options = {"UNDO"}
    action: StringProperty()

    def execute(self, ctx):
        s = ctx.scene
        try:
            if self.action in ("COURSE", "OPEN", "LA"):
                if s.get("ad_demo") or s.get("ad_source") or s.get("ad_la"):
                    raise ValueError("Start a new scene first")
                folder = Path(bpy.path.abspath(s.ad_folder))
                if self.action == "LA":
                    load_la(s)
                elif self.action == "OPEN":
                    read_mod(s, folder)
                else:
                    course(s)
                b = s.ad_car or car(s)
                b.location = s["ad_spawn"]
                b.rotation_euler = (0, 0, start_yaw(s))
                view(ctx, b.location)
            elif self.action == "REFRESH":
                skipped = refresh_preview(s)
                texture_view(ctx.space_data)
                if skipped:
                    self.report({"WARNING"}, f"Skipped {skipped} changed mesh pieces")
            elif self.action == "RESET":
                b = s.ad_car or car(s)
                if s.get("ad_source"):
                    n = next(o for o in s.objects if o.get("ad_node") == s["ad_start"])
                    b.location = world(n).translation + Vector((0, 0, 0.56))
                else:
                    b.location = s.get("ad_spawn", (0, 0, 0.56))
                b.rotation_euler = (0, 0, start_yaw(s))
                view(ctx, b.location)
            elif self.action == "CURSOR":
                b = s.ad_car or car(s)
                b.location = s.cursor.location + Vector((0, 0, 0.56))
                b.rotation_euler = (0, 0, s.cursor.rotation_euler.z)
                view(ctx, b.location)
            elif self.action.startswith("ITEM:") or self.action == "TELEPORT":
                if not s.get("ad_la") or not s.ad_car:
                    raise ValueError("Open a level from your disc first")
                if self.action == "TELEPORT":
                    obj = add_teleporter(s)
                else:
                    obj = add_item(s, int(self.action[5:]))
                focus(ctx, obj)
                view(ctx, obj.location)
            else:
                b = s.ad_car
                yaw = b.rotation_euler.z
                p = b.location + Vector((-sin(yaw) * 10, cos(yaw) * 10, -0.56))
                ramp = self.action == "RAMP"
                obj = box(
                    "Ramp" if ramp else "Barrier",
                    p + Vector((0, 0, 1)),
                    (7, 10 if ramp else 1, 2),
                    s.collection,
                    "Jump" if ramp else "Concrete",
                    ramp,
                )
                obj.rotation_euler.z = yaw
                obj["ad_prop"] = self.action
                focus(ctx, obj)
                view(ctx, p)
        except Exception as e:
            self.report({"ERROR"}, str(e) or "Missing spawn point")
            return {"CANCELLED"}
        return {"FINISHED"}


# ---- your own levels. The originals are only ever read from the disc.
_titles, _saved = {}, {}  # by scene session_uid, so Undo cannot forget them


def levels_folder():
    if os.getenv("TM2_LEVEL_EDITOR_LEVELS"):
        return Path(os.environ["TM2_LEVEL_EDITOR_LEVELS"])
    documents = Path.home() / "Documents"
    if os.name == "nt":
        import ctypes

        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            documents = Path(buf.value)
    return documents / "TM2 Level Editor Levels"


def my_levels():
    folder = levels_folder()
    return sorted(p.stem for p in folder.glob("*.blend")) if folder.is_dir() else []


def title_of(s):
    return _titles.get(s.session_uid) or s.get("ad_title", "")


def level_name(s):
    if s.get("ad_la"):
        return title_of(s) or native.LEVELS[s.get("ad_level", "LA")][0]
    if s.get("ad_source"):
        return "Arena mod"
    return "Practice course" if s.get("ad_demo") else ""


def content(s):
    """Changes whenever anything editable does. The car and effects do not count."""
    import numpy as np

    h = hashlib.sha256(s.get("ad_replaced", "[]").encode())
    for ob in sorted(s.objects, key=lambda o: o.name):
        if ob.get("ad_ignore"):
            continue
        h.update(repr((ob.get("ad_prop"), ob.get("ad_piece"), ob.get("ad_node"))).encode())
        if any(k in ob for k in ("ad_item", "ad_tele", "ad_warp")):
            h.update(repr((ob.get("ad_item"), ob.get("ad_tele"), ob.get("ad_warp"), ob.get("ad_end"))).encode())
        h.update(struct.pack("<16f", *(v for row in ob.matrix_basis for v in row)))
        if ob.type == "MESH":
            co = np.empty(3 * len(ob.data.vertices), np.float32)
            ob.data.vertices.foreach_get("co", co)
            h.update(co.tobytes())
            h.update(struct.pack("<2i", len(ob.data.polygons), len(ob.modifiers)))
            if any(textures.face_values(ob)):
                h.update(repr(list(textures.face_values(ob))).encode())
    return h.hexdigest()


def edited(s):
    return bool(s.get("ad_la")) and content(s) != _saved.get(s.session_uid)


def free_title(base):
    taken = {t.lower() for t in my_levels()} | {title_of(x).lower() for x in bpy.data.scenes}
    n = 1
    while f"{base} {n}".lower() in taken:
        n += 1
    return f"{base} {n}"


def keep(s, force=False):
    """Save an edited level to its own file. A changed original becomes a new level first."""
    if not s.get("ad_la") or not (force or edited(s)):
        return ""
    title = title_of(s) or free_title("My " + native.LEVELS[s.get("ad_level", "LA")][0])
    folder = levels_folder()
    folder.mkdir(parents=True, exist_ok=True)
    _titles[s.session_uid] = s["ad_title"] = title
    path, fresh = folder / (title + ".blend"), folder / (title + ".saving")
    # Write beside it, then swap, keeping the previous save as a backup.
    pictures = {bpy.data.images.get(e["image"]) for e in textures.replaced(s)} - {None}
    bpy.data.libraries.write(str(fresh), {s} | pictures, fake_user=True)
    if path.exists():
        os.replace(path, folder / (title + ".blend1"))
    os.replace(fresh, path)
    _saved[s.session_uid] = content(s)
    return title


def open_mine(title):
    path = levels_folder() / (title + ".blend")
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        dst.scenes = src.scenes[:1]
        names = [n for n in src.images if n.startswith("AD import")]
        dst.images = list(names)
    s = dst.scenes[0] if dst.scenes else None
    if s is None or not s.get("ad_la"):
        raise ValueError(f"{title} is not a TM2 Level Editor level")
    _titles[s.session_uid] = s["ad_title"] = title
    s.ad_disc = DISC or s.ad_disc
    # A picture can get a new name on the way in.
    pictures = {n: img.name for n, img in zip(names, dst.images) if img}
    entries = textures.replaced(s)
    if entries:
        s["ad_replaced"] = json.dumps([{**e, "image": pictures.get(e["image"], e["image"])} for e in entries])
    refresh_preview(s)
    key = s.get("ad_level", "LA")
    guides = guide_collection(s)
    if guides:
        warp_markers(s, guides, key)
        if "ad_kinds" not in s:
            data = disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key)[:1])[0]
            s["ad_kinds"] = sorted({ident for ident, _ in model(data)[2]})
    _saved[s.session_uid] = content(s)
    return s


def keep_all():
    """Autosave. Waits while something is being edited or driven."""
    if active is None and bpy.context.mode == "OBJECT":
        for s in list(bpy.data.scenes):
            try:
                if keep(s):
                    redraw()
            except Exception as exc:
                print("TM2 Level Editor autosave:", exc, flush=True)
    return 60.0


@bpy.app.handlers.persistent
def keep_on_exit(*_):
    keep_all()


class AD_Level(bpy.types.Operator):
    bl_idname = "arena.level"
    bl_label = "Go to level"
    level: StringProperty(options={"HIDDEN"})
    mine: StringProperty(options={"HIDDEN"})
    scene: StringProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, ctx, props):
        if props.level:
            return "Open the original from your disc. Your edited versions stay under My levels"
        return "Open this level. The one you are leaving is saved first"

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and active is None

    def execute(self, ctx):
        # Every open level is its own scene.
        old, made = ctx.scene, None
        try:
            kept = keep(old)
            if kept:
                self.report({"INFO"}, f"Saved as {kept}")
            loaded = [x for x in bpy.data.scenes if x.get("ad_la")]
            if self.scene:
                s = bpy.data.scenes[self.scene]
            elif self.mine:
                s = next((x for x in loaded if title_of(x) == self.mine), None) or open_mine(self.mine)
            elif self.level in native.LEVELS:
                # Only an untouched copy counts as the original.
                s = next(
                    (
                        x
                        for x in loaded
                        if x.get("ad_level", "LA") == self.level and not title_of(x) and not edited(x)
                    ),
                    None,
                )
                if s is None:
                    made = s = bpy.data.scenes.new(native.LEVELS[self.level][0])
                    for name in ("ad_disc", "ad_driver", "ad_ai", "ad_music", "ad_sfx"):
                        setattr(s, name, getattr(old, name))
                    ctx.window.scene = s
                    load_level(s, self.level)
                    b = car(s)
                    b.location = s["ad_spawn"]
                    b.rotation_euler = (0, 0, start_yaw(s))
            else:
                raise ValueError("Unknown level")
            ctx.window.scene = s
            textures.refresh(s)  # Open levels share preview pictures.
        except Exception as exc:
            ctx.window.scene = old
            if made:
                bpy.data.scenes.remove(made)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if s.ad_car and ctx.space_data and ctx.space_data.type == "VIEW_3D":
            view(ctx, s.ad_car.location)
        return {"FINISHED"}


class AD_Keep(bpy.types.Operator):
    bl_idname = "arena.keep"
    bl_label = "Save level"
    bl_description = "Save to My levels. The original is never changed"

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.scene.get("ad_la")) and ctx.mode == "OBJECT" and active is None

    def execute(self, ctx):
        try:
            self.report({"INFO"}, "Saved as " + keep(ctx.scene, True))
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class AD_Rename(bpy.types.Operator):
    bl_idname = "arena.rename"
    bl_label = "Name this level"
    bl_description = "Give this level its own name in My levels"
    title: StringProperty(name="Name")

    @classmethod
    def poll(cls, ctx):
        return AD_Keep.poll(ctx)

    def invoke(self, ctx, event):
        self.title = title_of(ctx.scene) or free_title("My " + level_name(ctx.scene))
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        s, old = ctx.scene, title_of(ctx.scene)
        new = clean_name(self.title)
        try:
            if not new:
                raise ValueError("Type a name")
            taken = {t.lower() for t in my_levels()} | {title_of(x).lower() for x in bpy.data.scenes if x != s}
            if new.lower() != old.lower() and new.lower() in taken:
                raise ValueError(f"You already have a level called {new}")
            _titles[s.session_uid] = s["ad_title"] = new
            keep(s, True)
            if old and new.lower() != old.lower():
                for ext in (".blend", ".blend1"):
                    (levels_folder() / (old + ext)).unlink(missing_ok=True)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


# ---- sharing. A shared level holds only what differs from the original, never the level itself:
# the recipient rebuilds it from their own disc. The files come from strangers, so they are plain
# JSON, every value is checked, and nothing in them is run or used as a path.
SHARE_EXT = ".tm2level"
SHARE_FORMAT = "tm2-shared-level"
SHARE_LIMIT = 32 * 1024 * 1024  # bytes
EDITOR_KEYS = ("ad_base", "ad_prop", "ad_node", "ad_pickup", "ad_item", "ad_tele", "ad_warp", "ad_ignore")
RESERVED = {"con", "prn", "aux", "nul", *(f"{port}{n}" for port in ("com", "lpt") for n in range(10))}
FAR = 1000.0  # no number in a level gets near this


def clean_name(text):
    """A level name that is safe as a file name."""
    return "".join(c for c in text if c.isalnum() or c in " '-_()").strip()[:48].strip()


def disc_digest(s, key):
    """Tells one disc's copy of a level from another's."""
    files = disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key))
    return hashlib.sha256(b"".join(hashlib.sha256(f).digest() for f in files)).hexdigest()


def minus(a, b):
    """Differences of Blender's 32-bit values, kept in full so adding them back is exact."""
    return [float(x) - float(y) for x, y in zip(a, b)]


def plus(a, b):
    return Vector([float(x) + y for x, y in zip(a, b)])


def plain(ob):
    """Whether location, rotation and scale alone place this object."""
    return (
        not ob.parent
        and not ob.constraints
        and ob.rotation_mode == "XYZ"
        and not any(ob.delta_location)
        and not any(ob.delta_rotation_euler)
        and tuple(ob.delta_scale) == (1, 1, 1)
    )


def skipped_objects(s):
    """What was added in Blender that neither the game nor a shared level carries."""
    return sorted(o.name for o in s.objects if not any(k in o for k in EDITOR_KEYS))


def shared_changes(s):
    """Everything about an edited level that differs from the disc's original, as plain data."""
    import numpy as np

    if not s.get("ad_la"):
        raise ValueError("Only levels from your disc can be shared")
    bpy.context.view_layer.update()
    with tempfile.TemporaryDirectory() as work:
        prepare_native(s, Path(work))  # only a level that can be played is worth sharing
    key = s.get("ad_level", "LA")
    data, pts = disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key)[:3:2])
    parts, binding = [], {"pieces": [], "pickups": [], "faces": []}
    verts, _, picks = model(data, parts, bindings=binding)
    paints, known, used = textures.paints(s), {}, []
    cat = textures.catalog(s) if paints or textures.replaced(s) else None

    def texture_of(entry):
        """Where in the level's texture memory a paint or picture is, and the grid's texture there."""
        swatch = cat["swatches"].get(textures.texture_id(entry["page"], entry["clut"], entry["rect"]))
        if (entry["page"], entry["clut"]) not in cat["palettes"]:
            raise ValueError("A painted texture is not from this level. Paint it again.")
        return {n: entry[n] for n in ("page", "clut", "rect")}, swatch

    def paint_of(value):
        """Which of the file's paints a face wears."""
        if value not in known:
            paint = paints[value]
            where, swatch = texture_of(paint)
            entry = dict(where, rot=paint["rot"], flip=paint["flip"], size=paint["size"])
            if not swatch or paint["tint"] != swatch["tint"]:
                entry["tint"] = paint["tint"]  # a brightness of its own, not the grid's
            known[value] = len(used)
            used.append(entry)
        return known[value]

    terrain = []
    for ob in sorted((o for o in s.objects if o.get("ad_base")), key=lambda o: o["ad_piece"]):
        k = ob["ad_piece"]
        a, b = parts[k][:2]
        center = piece_center(verts[a:b])
        change = {"piece": k}
        if plain(ob):
            move = minus(ob.location, center)
            if any(abs(x) > 1e-5 for x in move):
                change["move"] = move
            if any(ob.rotation_euler):
                change["turn"] = list(ob.rotation_euler)
            if tuple(ob.scale) != (1, 1, 1):
                change["size"] = list(ob.scale)
            points = [v.co for v in ob.data.vertices]
        else:
            placed = world(ob)
            points = [placed @ v.co - center for v in ob.data.vertices]
        now = np.array(points, np.float32).astype(np.float64)
        was = np.array([verts[j] - center for j in range(a, b)], np.float32).astype(np.float64)
        moved = now - was
        rows = [[int(j), *moved[j].tolist()] for j in np.flatnonzero((np.abs(moved) > 1e-5).any(axis=1))]
        if rows:
            change["verts"] = rows
        faces = [[i, paint_of(str(v))] for i, v in enumerate(textures.face_values(ob)) if str(v) in paints]
        if faces:
            change["paint"] = faces
        if len(change) > 1:
            terrain.append(change)

    route = []
    for ob in sorted((o for o in s.objects if "ad_node" in o), key=lambda o: o["ad_node"]):
        spot = native.xyz(world(ob).translation)
        if spot != struct.unpack_from("<iih", pts, ob["ad_node"] * 24):
            route.append([ob["ad_node"], *spot])

    kept, added = item_objects(s, picks)
    moved_items = [
        [k, *minus(world(ob).translation, picks[k][1])]
        for k, ob in sorted(kept.items())
        if (world(ob).translation - picks[k][1]).length >= 0.004
    ]
    added_items = [[k, *world(ob).translation] for k, ob in added]

    teleporter_rows = []
    for line in arena_lines(s, key):
        name, _, value = line.partition(" = ")
        if name.startswith("tele"):
            teleporter_rows.append([int(v) for v in value.split(",")])

    warps = []
    for name, v in sorted(disc_warps(key).items()):
        for end in (0, 1):
            ob = next((o for o in s.objects if o.get("ad_warp") == name and o["ad_end"] == end), None)
            if ob is None:
                if s.get("ad_warps"):
                    warps.append([name, end, None])
            else:
                spot = native.xyz(world(ob).translation)
                if list(spot) != v[3 * end : 3 * end + 3]:
                    warps.append([name, end, list(spot)])

    props = []
    sides = [frozenset(f) for f in native.PROP_FACES]
    for ob in s.objects:
        if not ob.get("ad_prop"):
            continue
        if plain(ob):
            prop = dict(at=list(ob.location), turn=list(ob.rotation_euler), size=list(ob.scale),
                        verts=[list(v.co) for v in ob.data.vertices])
        else:
            placed = world(ob)
            prop = dict(at=[0, 0, 0], turn=[0, 0, 0], size=[1, 1, 1],
                        verts=[list(placed @ v.co) for v in ob.data.vertices])
        prop["kind"] = ob["ad_prop"]
        faces = [
            [sides.index(frozenset(poly.vertices)), paint_of(str(v))]
            for poly, v in zip(ob.data.polygons, textures.face_values(ob))
            if str(v) in paints and frozenset(poly.vertices) in sides
        ]
        if faces:
            prop["paint"] = faces
        props.append(prop)

    pictures = []
    for entry in textures.replaced(s):
        img = bpy.data.images.get(entry["image"])
        if not img:
            raise ValueError(f"Imported picture is missing: {entry['image']}")
        a, b, c, d = entry["rect"]
        pixels = textures.picture_of(img, c - a + 1, d - b + 1)
        raw = np.clip(pixels * 255 + 0.5, 0, 255).astype(np.uint8).tobytes()
        pictures.append(dict(texture_of(entry)[0], own=int(entry["own"]), pixels=base64.b64encode(raw).decode("ascii")))

    car_place = None
    b = s.ad_car
    if b:
        spot, yaw = tuple(b.location), b.rotation_euler.z
        if (b.location - Vector(s["ad_spawn"])).length > 1e-4 or abs(yaw - start_yaw(s)) > 1e-4:
            car_place = dict(at=list(spot), turn=yaw)

    return dict(
        format=SHARE_FORMAT, version=1, level=key, disc=disc_digest(s, key),
        name=title_of(s) or "My " + native.LEVELS[key][0], car=car_place,
        terrain=terrain, route=route, moved_items=moved_items, added_items=added_items,
        teleporters=teleporter_rows, warps=warps, props=props, paints=used, pictures=pictures,
    )


def share_level(s, path):
    """Write the shared file. Returns the names of the objects it leaves out."""
    text = json.dumps(shared_changes(s), separators=(",", ":"), allow_nan=False).encode("utf8")
    if len(text) > SHARE_LIMIT:
        raise ValueError("Too large to share. Undo some imported pictures.")
    parse_shared(text)  # never write a file that could not be opened
    fresh = Path(str(path) + ".saving")
    fresh.write_bytes(text)
    os.replace(fresh, path)
    return skipped_objects(s)


def parse_shared(raw):
    """Check everything about a shared file that can be checked without the disc."""

    def need(ok):
        if not ok:
            raise ValueError("This is not a shared level the editor can open, or it is damaged")

    def whole(x, low, high):
        need(type(x) is int and low <= x <= high)

    def number(x, limit=FAR):
        need(type(x) in (int, float) and -limit <= x <= limit)  # also refuses NaN and infinity

    def rows(x, most, length=None):
        need(type(x) is list and len(x) <= most)
        if length is not None:
            need(all(type(r) is list and len(r) == length for r in x))
        return x

    def vector(x, length=3):
        need(type(x) is list and len(x) == length)
        for n in x:
            number(n)

    def record(x, required, optional=()):
        need(type(x) is dict and set(required) <= set(x) <= set(required) | set(optional))

    def indexed(x, most, length, high):
        """Rows that each start with their own index."""
        rows(x, most, length)
        for r in x:
            whole(r[0], 0, high)
        need(len({r[0] for r in x}) == len(x))

    def game(values):
        for n in values:
            whole(n, -32767, 32767)

    def texture(x):
        whole(x["page"], 0, 0xFFFF)
        whole(x["clut"], 0, 0xFFFF)
        need(type(x["rect"]) is list and len(x["rect"]) == 4)
        for n in x["rect"]:
            whole(n, 0, 255)
        left, top, right, bottom = x["rect"]
        need(left <= right and top <= bottom)

    need(len(raw) <= SHARE_LIMIT)
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        need(False)
    need(type(d) is dict and d.get("format") == SHARE_FORMAT)
    if d.get("version") != 1:
        raise ValueError("This shared level needs a newer TM2 Level Editor")
    record(d, ("format", "version", "level", "disc", "name", "car", "terrain", "route", "moved_items",
               "added_items", "teleporters", "warps", "props", "paints", "pictures"))
    need(type(d["level"]) is str and d["level"] in native.LEVELS)
    need(type(d["disc"]) is str and len(d["disc"]) == 64)
    need(type(d["name"]) is str and len(d["name"]) <= 200)
    if d["car"] is not None:
        record(d["car"], ("at", "turn"))
        vector(d["car"]["at"])
        number(d["car"]["turn"])

    for x in rows(d["paints"], 4096):
        record(x, ("page", "clut", "rect", "rot", "flip", "size"), ("tint",))
        texture(x)
        whole(x["rot"], 0, 3)
        whole(x["flip"], 0, 1)
        vector(x["size"], 2)
        need(min(x["size"]) > 0)
        if "tint" in x:
            need(type(x["tint"]) is list and len(x["tint"]) == 3)
            for n in x["tint"]:
                whole(n, 0, 255)

    def faces(x, most):
        indexed(x, most, 2, most - 1)
        for r in x:
            whole(r[1], 0, len(d["paints"]) - 1)

    pieces = set()
    for x in rows(d["terrain"], 20000):
        record(x, ("piece",), ("move", "turn", "size", "verts", "paint"))
        whole(x["piece"], 0, 19999)
        need(x["piece"] not in pieces)
        pieces.add(x["piece"])
        for name in ("move", "turn", "size"):
            if name in x:
                vector(x[name])
        indexed(x.get("verts", []), 20000, 4, 19999)
        for r in x.get("verts", []):
            vector(r[1:])
        faces(x.get("paint", []), 20000)
    indexed(d["route"], 140, 4, 139)
    for r in d["route"]:
        game(r[1:])
    indexed(d["moved_items"], native.ITEM_LIMIT, 4, native.ITEM_LIMIT - 1)
    for r in rows(d["added_items"], native.ITEM_LIMIT, 4):
        whole(r[0], 0, native.ITEM_LIMIT - 1)
    for r in d["moved_items"] + d["added_items"]:
        vector(r[1:])
    for r in rows(d["teleporters"], native.TELEPORTERS, 8):
        game(r[:3] + r[4:7])
        whole(r[3], 60, 3000)
        whole(r[7], 0, 359)
    for r in rows(d["warps"], 6, 3):
        need(type(r[0]) is str and r[0] in native.PADS)
        whole(r[1], 0, 1)
        if r[2] is not None:
            need(type(r[2]) is list and len(r[2]) == 3)
            game(r[2])
    need(len({(r[0], r[1]) for r in d["warps"]}) == len(d["warps"]))
    for x in rows(d["props"], 255):
        record(x, ("kind", "at", "turn", "size", "verts"), ("paint",))
        need(x["kind"] in ("WALL", "RAMP"))
        for name in ("at", "turn", "size"):
            vector(x[name])
        for v in rows(x["verts"], 8):
            vector(v)
        need(len(x["verts"]) == 8)
        faces(x.get("paint", []), 6)
    for x in rows(d["pictures"], 1024):
        record(x, ("page", "clut", "rect", "own", "pixels"))
        texture(x)
        whole(x["own"], 0, 1)
        need(type(x["pixels"]) is str and len(x["pixels"]) <= 4 * (256 * 256 * 4 + 2) // 3)
    need(len({(x["page"], x["clut"], *x["rect"]) for x in d["pictures"]}) == len(d["pictures"]))
    return d


def apply_shared(s, d):
    """Make a freshly loaded original match the shared file. Anything that does not fit is refused."""
    import numpy as np

    def fits(ok):
        if not ok:
            raise ValueError("This shared level does not fit the original on your disc. It may be damaged.")

    key = d["level"]
    data = disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key)[:1])[0]
    parts = []
    verts, _, picks = model(data, parts)
    objects = list(s.objects)
    pieces = {o["ad_piece"]: o for o in objects if o.get("ad_base")}
    cat = textures.catalog(s) if d["paints"] or d["pictures"] else None

    def texture(x):
        """The texture memory a paint or picture names, and the grid's texture there."""
        fits((x["page"], x["clut"]) in cat["palettes"])
        swatch = cat["swatches"].get(textures.texture_id(x["page"], x["clut"], x["rect"]))
        return {n: x[n] for n in ("page", "clut", "rect")}, swatch

    entries = []
    for x in d["pictures"]:
        where = texture(x)[0]
        a, b, c, e = x["rect"]
        width, height = c - a + 1, e - b + 1
        try:
            raw = base64.b64decode(x["pixels"], validate=True)
        except ValueError:
            raw = b""
        fits(len(raw) == width * height * 4)
        pixels = np.frombuffer(raw, np.uint8).reshape(height, width, 4).astype(np.float32) / 255
        name = textures.texture_id(x["page"], x["clut"], x["rect"])
        img = textures.image_from(f"AD import {name} {os.urandom(4).hex()}", pixels)
        img.pack()
        img.use_fake_user = True
        entries.append(dict(where, own=bool(x["own"]), image=img.name))
    s["ad_replaced"] = json.dumps(entries)

    idents, known = [], {}
    for x in d["paints"]:
        where, swatch = texture(x)
        fits("tint" in x or swatch is not None)
        paint = dict(where, rot=x["rot"], flip=x["flip"], size=x["size"], tint=x.get("tint") or swatch["tint"])
        text = json.dumps(paint, sort_keys=True)
        ident = int(hashlib.sha256(text.encode()).hexdigest()[:7], 16) or 1
        known[str(ident)] = paint
        idents.append(ident)
    if known:
        s["ad_paints"] = json.dumps(known)

    for x in d["terrain"]:
        fits(x["piece"] in pieces)
        ob = pieces[x["piece"]]
        a, b = parts[x["piece"]][:2]
        center = piece_center(verts[a:b])
        if "move" in x:
            ob.location = plus(center, x["move"])
        if "turn" in x:
            ob.rotation_euler = x["turn"]
        if "size" in x:
            ob.scale = x["size"]
        for j, *moved in x.get("verts", []):
            fits(j < len(ob.data.vertices))
            ob.data.vertices[j].co = plus(verts[a + j] - center, moved)
        ob.data.update()

    nodes = {o["ad_node"]: o for o in objects if "ad_node" in o}
    for i, *spot in d["route"]:
        fits(i in nodes)
        nodes[i].location = Vector(spot) / SCALE

    markers = {o["ad_pickup"]: o for o in objects if "ad_pickup" in o}
    for k, *moved in d["moved_items"]:
        fits(k in markers)
        markers[k].location = plus(picks[k][1], moved)
    guides = guide_collection(s)
    for k, *spot in d["added_items"]:
        fits(k < len(picks))
        ident = picks[k][0]
        ob = marker(guides, item_name(ident), Vector(spot), "Pickup")
        if k == next(i for i, p in enumerate(picks) if p[0] == ident):
            ob["ad_item"] = ident
        else:
            ob["ad_pickup"] = k

    for n, (*into, radius, x, y, z, heading) in enumerate(d["teleporters"], 1):
        a = marker(guides, f"Teleporter {n} entrance", Vector(into) / SCALE, "Warp")
        a.empty_display_type, a.empty_display_size = "SPHERE", 2.5
        a.scale = (radius / SCALE / 2.5,) * 3
        b = marker(guides, f"Teleporter {n} exit", Vector((x, y, z)) / SCALE, "Warp")
        b.empty_display_type, b.empty_display_size = "ARROWS", 3
        b.rotation_euler.z = -math.radians(heading)
        a["ad_tele"] = b["ad_tele"] = n
        a["ad_end"], b["ad_end"] = 0, 1

    for name, end, spot in d["warps"]:
        ob = next((o for o in objects if o.get("ad_warp") == name and o["ad_end"] == end), None)
        fits(ob is not None)
        if spot is None:
            objects.remove(ob)
            bpy.data.objects.remove(ob)
        else:
            ob.location = Vector(spot) / SCALE

    props = []
    for x in d["props"]:
        ramp = x["kind"] == "RAMP"
        ob = box("Ramp" if ramp else "Barrier", (0, 0, 0), (1, 1, 1), s.collection,
                 "Jump" if ramp else "Concrete", ramp)
        ob["ad_prop"] = x["kind"]
        ob.location, ob.rotation_euler, ob.scale = x["at"], x["turn"], x["size"]
        for v, co in zip(ob.data.vertices, x["verts"]):
            v.co = co
        ob.data.update()
        props.append((ob, x))

    bpy.context.view_layer.update()  # paint lies according to where things now are
    refresh_preview(s)
    if idents:
        vram = textures.vram_of(s, textures.disc(s)[1])
        sides = [frozenset(f) for f in native.PROP_FACES]
        jobs = [(pieces[x["piece"]], x.get("paint", [])) for x in d["terrain"]]
        for ob, x in props:
            order = {frozenset(p.vertices): p.index for p in ob.data.polygons}
            jobs.append((ob, [[order[sides[i]], n] for i, n in x.get("paint", [])]))
        for ob, faces in jobs:
            wanted = {}
            for i, n in faces:
                fits(i < len(ob.data.polygons))
                wanted.setdefault(idents[n], []).append(i)
            for ident, chosen in wanted.items():
                textures.apply(s, ob, chosen, ident, vram)

    if d["car"]:
        s.ad_car.location = d["car"]["at"]
        s.ad_car.rotation_euler = (0, 0, d["car"]["turn"])


def shared_title(name, level):
    """A name for a level someone else made that cannot land on one already here."""
    base = clean_name(name)
    if not base or base.lower() in RESERVED:
        base = "Shared " + native.LEVELS[level][0]
    folder = levels_folder()
    taken = {t.casefold() for t in my_levels()} | {title_of(x).casefold() for x in bpy.data.scenes}
    title, n = base, 1
    while title.casefold() in taken or any((folder / (title + e)).exists() for e in (".blend", ".blend1")):
        n += 1
        title = f"{base} {n}"
    return title


def open_shared(path, old):
    """Rebuild a shared level from this computer's disc as a new entry in My levels."""
    with open(path, "rb") as f:
        d = parse_shared(f.read(SHARE_LIMIT + 1))
    window = bpy.context.window
    images = set(bpy.data.images)
    s = bpy.data.scenes.new(native.LEVELS[d["level"]][0])
    try:
        for name in ("ad_disc", "ad_driver", "ad_ai", "ad_music", "ad_sfx"):
            setattr(s, name, getattr(old, name))
        s.ad_disc = s.ad_disc or DISC
        window.scene = s
        if disc_digest(s, d["level"]) != d["disc"]:
            raise ValueError("This level was made from a different copy of the game than your disc")
        load_level(s, d["level"])
        b = car(s)
        b.location = s["ad_spawn"]
        b.rotation_euler = (0, 0, start_yaw(s))
        apply_shared(s, d)
        bpy.context.view_layer.update()
        with tempfile.TemporaryDirectory() as work:
            prepare_native(s, Path(work))  # refuse it now rather than at F8
        _titles[s.session_uid] = s["ad_title"] = shared_title(d["name"], d["level"])
        keep(s, True)
    except Exception:
        window.scene = old
        _titles.pop(s.session_uid, None)
        _saved.pop(s.session_uid, None)
        bpy.data.scenes.remove(s)
        for img in set(bpy.data.images) - images:
            if img.name.startswith("AD import"):
                bpy.data.images.remove(img)
        raise
    return s


class AD_Share(bpy.types.Operator, ExportHelper):
    bl_idname = "arena.share"
    bl_label = "Share level"
    bl_description = "Save a small file of your changes. Others open it with their own disc"
    filename_ext = SHARE_EXT
    filter_glob: StringProperty(default="*" + SHARE_EXT, options={"HIDDEN"})

    @classmethod
    def poll(cls, ctx):
        return AD_Keep.poll(ctx)

    def invoke(self, ctx, event):
        s = ctx.scene
        name = title_of(s) or "My " + native.LEVELS[s.get("ad_level", "LA")][0]
        self.filepath = str(levels_folder().parent / (name + SHARE_EXT))  # Documents
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        try:
            skipped = share_level(ctx.scene, self.filepath)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if skipped:
            names = ", ".join(skipped[:5]) + (f" and {len(skipped) - 5} more" if len(skipped) > 5 else "")
            self.report({"WARNING"}, f"Shared without what the game cannot use: {names}")
        else:
            self.report({"INFO"}, "Shared as " + Path(self.filepath).name)
        return {"FINISHED"}


class AD_OpenShared(bpy.types.Operator, ImportHelper):
    bl_idname = "arena.open_shared"
    bl_label = "Open shared level"
    bl_description = "Add someone's shared level to My levels, built from your own disc"
    filename_ext = SHARE_EXT
    filter_glob: StringProperty(default="*" + SHARE_EXT, options={"HIDDEN"})

    @classmethod
    def poll(cls, ctx):
        return AD_Level.poll(ctx)

    def execute(self, ctx):
        old = ctx.scene
        try:
            keep(old)
            s = open_shared(self.filepath, old)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if s.ad_car and ctx.space_data and ctx.space_data.type == "VIEW_3D":
            view(ctx, s.ad_car.location)
        self.report({"INFO"}, f"Added to My levels as {title_of(s)}")
        return {"FINISHED"}


class AD_LevelMenu(bpy.types.Menu):
    bl_idname = "AD_MT_levels"
    bl_label = "Levels"

    def draw(self, ctx):
        l = self.layout
        l.label(text="Originals")
        for key, info in native.LEVELS.items():
            l.operator("arena.level", text=info[0], icon="WORLD").level = key
        l.separator()
        l.label(text="My levels")
        here = title_of(ctx.scene)
        mine = my_levels()
        for title in mine:
            icon = "CHECKMARK" if title == here else "FILE_BLEND"
            l.operator("arena.level", text=title, icon=icon).mine = title
        if not mine:
            l.label(text="Edits are saved here for you")
        l.operator("arena.open_shared", icon="IMPORT")
        others = [x for x in bpy.data.scenes if level_name(x) and not x.get("ad_la")]
        if others:
            l.separator()
        for x in others:
            l.operator("arena.level", text=level_name(x), icon="SCENE_DATA").scene = x.name


class AD_ItemMenu(bpy.types.Menu):
    bl_idname = "AD_MT_items"
    bl_label = "Add item ahead of car"

    def draw(self, ctx):
        # Only kinds this level already has: an added item borrows that one's model.
        for ident in ctx.scene.get("ad_kinds", []):
            if ident in native.ITEMS:
                op = self.layout.operator("arena.edit", text=native.ITEMS[ident])
                op.action = f"ITEM:{ident}"


class AD_Drive(bpy.types.Operator):
    bl_idname = "arena.drive"
    bl_label = "Drive / Resume"

    @classmethod
    def poll(cls, ctx):
        return (
            ctx.area
            and ctx.area.type == "VIEW_3D"
            and ctx.mode == "OBJECT"
            and active is None
        )

    def invoke(self, ctx, event):
        global active
        s = ctx.scene
        try:
            tree = collision(ctx)
        except ValueError as e:
            self.report({"WARNING"}, str(e))
            return {"CANCELLED"}
        if not s.ad_car:
            car(s).location = s.cursor.location + Vector((0, 0, 0.56))
        self.motion = Motion(s.ad_car, tree)
        self.tracks = [(o, o.data) for o in s.objects if o.get("ad_frames")]
        self.elapsed = 0
        self.sky = s.get("ad_sky")
        self.shadow = s.get("ad_shadow")
        self.sound = None
        if s.get("ad_la") and (s.ad_music or s.ad_sfx):
            try:
                self.sound = DriveAudio(s)
                if self.sound.errors:
                    self.report({"WARNING"}, " / ".join(self.sound.errors))
            except Exception as err:
                self.report({"WARNING"}, "Audio unavailable: " + str(err))
        self.area = ctx.area
        self.sp = ctx.space_data
        self.scene = s
        rv = self.sp.region_3d
        self.old = (
            rv.view_perspective,
            rv.view_location.copy(),
            rv.view_rotation.copy(),
            rv.view_distance,
            self.sp.overlay.show_overlays,
        )
        rv.view_perspective = "PERSP"
        self.sp.overlay.show_overlays = False
        self.last = time.perf_counter()
        self.timer = ctx.window_manager.event_timer_add(1 / 60, window=ctx.window)
        ctx.window_manager.modal_handler_add(self)
        active = self
        return {"RUNNING_MODAL"}

    def modal(self, ctx, event):
        if (
            ctx.scene != self.scene
            or ctx.area != self.area
            or event.type
            in {"WINDOW_DEACTIVATE", "ESC", "TAB", "F8", "P", "LEFTMOUSE", "RIGHTMOUSE"}
            and event.value != "RELEASE"
        ):
            self.cancel(ctx)
            return {"FINISHED"}
        if event.type == "TIMER":
            now = time.perf_counter()
            dt = min(now - self.last, 0.08)
            self.last = now
            previous = self.motion.speed
            n = max(1, math.ceil(dt * 120))
            for _ in range(n):
                f = self.motion.step(dt / n)
            if self.sound:
                try:
                    self.sound.update(self.motion, previous, dt)
                except Exception as err:
                    print("Preview audio:", err)
                    self.sound.stop()
                    self.sound = None
            if self.shadow:
                point, normal, _, _ = self.motion.tree.ray_cast(
                    self.motion.body.location, (0, 0, -1), 4
                )
                self.shadow.hide_viewport = point is None
                if point is not None:
                    if normal.z < 0:
                        normal = -normal
                    forward = f - normal * f.dot(normal)
                    orient = Matrix(
                        (
                            forward.cross(normal).normalized(),
                            forward.normalized(),
                            normal,
                        )
                    ).transposed()
                    self.shadow.matrix_basis = (
                        self.motion.body.matrix_basis.inverted_safe()
                        @ Matrix.Translation(point + normal * 0.025)
                        @ orient.to_4x4()
                    )
            self.elapsed += dt
            display_frames(self.tracks, self.elapsed, self.motion.yaw)
            if self.sky:
                self.sky.location = self.motion.body.location
            rv = self.sp.region_3d
            rv.view_location = (
                self.motion.body.location
                + f * 2
                + Vector((0, 0, 1.05 if self.sky else 0.65))
            )
            rv.view_rotation = (
                f - Vector((0, 0, 0.19 if self.sky else 0.38))
            ).to_track_quat("-Z", "Y")
            rv.view_distance = 11
            if self.sky:
                # Shorten the boom before an overpass or wall cuts across the car.
                pos = self.motion.body.location + Vector((0, 0, 0.35))
                eye = rv.view_location + rv.view_rotation @ Vector((0, 0, 11))
                delta = eye - pos
                hit, _, _, dist = self.motion.tree.ray_cast(
                    pos, delta.normalized(), delta.length
                )
                if hit is not None:
                    # Try to pass under the deck before moving toward the bumper.
                    target = pos + f * 2 + Vector((0, 0, 0.45))
                    eye = pos - f * 8.5 + Vector((0, 0, 0.85))
                    ray = eye - pos
                    wall, _, _, reach = self.motion.tree.ray_cast(
                        pos, ray.normalized(), ray.length
                    )
                    if wall is not None:
                        back = max(1.2, reach * 0.88)
                        eye = pos - f * back + Vector((0, 0, min(2.0, back * 0.32)))
                        target = pos + f * 2
                    rv.view_location = target
                    rv.view_rotation = (target - eye).to_track_quat("-Z", "Y")
                    rv.view_distance = (target - eye).length
            self.area.header_text_set(
                f"DRIVE    {abs(self.motion.speed)*3.6:3.0f} km/h     WASD / Arrows    Space brake    R restart    Tab / Esc edit"
            )
            self.area.tag_redraw()
        elif event.value == "PRESS":
            self.motion.keys.add(event.type)
        elif event.value == "RELEASE":
            self.motion.keys.discard(event.type)
        return {"RUNNING_MODAL"}

    def cancel(self, ctx):
        global active
        active = None
        ctx.window_manager.event_timer_remove(self.timer)
        if self.sound:
            self.sound.stop()
        display_frames(self.tracks, None)
        if self.sky:
            self.sky.location = (0, 0, 0)
        try:
            rv = self.sp.region_3d
            (
                rv.view_perspective,
                rv.view_location,
                rv.view_rotation,
                rv.view_distance,
                self.sp.overlay.show_overlays,
            ) = self.old
            if rv.view_perspective != "CAMERA":
                rv.view_location = self.motion.body.location
            self.area.header_text_set(None)
            self.area.tag_redraw()
        except ReferenceError:
            pass


def topology(obj):
    shape = repr([tuple(p.vertices) for p in obj.data.polygons])
    return hashlib.sha256(shape.encode()).hexdigest()


def item_objects(s, picks):
    """The marker standing for each of the level's own items, and every added one with the item it copies."""
    found, added = {}, []
    for obj in sorted(s.objects, key=lambda o: o.name):
        if "ad_pickup" in obj:
            found.setdefault(obj["ad_pickup"], []).append(obj)
        elif "ad_item" in obj:
            ident = obj["ad_item"]
            k = next((i for i, p in enumerate(picks) if p[0] == ident), None)
            if k is None:
                raise ValueError(f"This level has no {native.ITEMS.get(ident, ident)} to copy")
            added.append((k, obj))
    kept = {}
    for k, obs in found.items():
        if not 0 <= k < len(picks):
            raise ValueError("Unrecognized item marker. Open a fresh copy of the level.")
        # Shift+D makes more of an item: the one nearest its old place stays that item.
        kept[k] = min(obs, key=lambda o: (world(o).translation - picks[k][1]).length)
        added.extend((k, o) for o in obs if o != kept[k])
    # By what they are and where, so object names do not change the game files.
    added.sort(key=lambda item: (item[0], tuple(world(item[1]).translation)))
    return kept, added


def native_geometry(s, data):
    """Match Blender edits to the original disc offsets. Never trust offsets from a scene."""
    binding = {"pieces": [], "pickups": [], "faces": []}
    parts = []
    verts, faces, picks = model(data, parts, bindings=binding)
    staged = bytearray(data)
    changes, seen = {}, set()
    edits = 0
    pieces = {}
    kept, added = item_objects(s, picks)
    markers = set(kept)
    for k, obj in kept.items():
        spot = world(obj).translation
        if (spot - picks[k][1]).length < 0.004:
            continue
        off, parent = binding["pickups"][k][:2]
        if off is None:
            raise ValueError(f"{obj.name} has no independent placement")
        point = parent.inverted() @ (spot * SCALE)
        struct.pack_into("<3i", staged, off, *native.xyz(point / SCALE))
    if len(picks) + len(added) > native.ITEM_LIMIT:
        raise ValueError(f"A level holds {native.ITEM_LIMIT} items. Delete {len(picks) + len(added) - native.ITEM_LIMIT}.")
    for obj in s.objects:
        if not obj.get("ad_base"):
            continue
        k = obj.get("ad_piece", -1)
        if k in seen or not 0 <= k < len(parts):
            raise ValueError("Unrecognized or duplicated terrain. Open a fresh copy of the level.")
        seen.add(k)
        pieces[k] = obj
        a, b, _, _ = parts[k]
        shape = topology(obj)
        if (
            len(obj.data.vertices) != b - a
            or obj.modifiers
            or obj.get("ad_topology", shape) != shape
        ):
            raise ValueError(f"{obj.name}: keep vertex order and topology for game tests")
        offsets, transform = binding["pieces"][k]
        inverse = transform.inverted()
        placed = world(obj)
        for j, v in enumerate(obj.data.vertices):
            moved = placed @ v.co
            off = offsets[j]
            point = struct.unpack_from("<3h", data, off)
            if (moved - verts[a + j]).length > 0.004:
                point = native.xyz((inverse @ (moved * SCALE)) / SCALE)
                edits += 1
            if changes.setdefault(off, point) != point:
                raise ValueError(
                    f"{obj.name} shares vertices with another piece. Undo the conflicting move."
                )
    if len(seen) != len(parts):
        raise ValueError("Missing terrain pieces. Undo deletion before testing.")
    if markers and len(markers) != len(picks):
        raise ValueError("Missing pickup markers. Undo deletion before testing.")
    for off, point in changes.items():
        struct.pack_into("<3h", staged, off, *point)
    textures.export_faces(s, staged, parts, binding, verts, faces, pieces)
    items = [(binding["pickups"][k][2], native.xyz(world(o).translation)) for k, o in added]
    staged = native.move_pads(staged, pad_moves(s, s.get("ad_level", "LA")))
    return native.add_items(staged, items), edits


def native_props(s):
    props = []
    for ob in s.objects:
        kind = ob.get("ad_prop")
        if not kind:
            continue
        if (
            kind not in ("WALL", "RAMP")
            or ob.type != "MESH"
            or len(ob.data.vertices) != 8
            or ob.modifiers
        ):
            raise ValueError(f"{ob.name}: move, turn or resize it, but keep its 8 corners")
        placed = world(ob)
        if placed.determinant() <= 0:
            raise ValueError(f"{ob.name}: use a positive scale")
        pts = [native.xyz(placed @ v.co) for v in ob.data.vertices]
        if (
            any(pts[k][:2] != pts[k + 4][:2] for k in range(4))
            or len({p[2] for p in pts[:4]}) != 1
        ):
            raise ValueError(f"{ob.name}: keep upright and rotate only on Z")
        if min(p[2] for p in pts[4:]) <= pts[0][2]:
            raise ValueError(f"{ob.name}: keep a positive height")
        props.append((kind, pts, textures.export_prop(s, ob, pts)))
    return sorted(props, key=repr)  # the same game files however the objects are listed


def preview_only(s):
    """Names of visible meshes that the game test cannot carry."""
    sent = ("ad_base", "ad_ignore") + (("ad_prop",) if s.get("ad_la") else ())
    return [
        ob.name
        for ob in s.objects
        if ob.type == "MESH"
        and not ob.hide_viewport
        and not any(ob.get(key) for key in sent)
    ]


def prepare_native(s, work):
    """Write a throwaway arena mod. Returns its folder and notes on what was left out."""
    notes = []
    extra = preview_only(s)
    if extra:
        names = ", ".join(extra[:3]) + (" ..." if len(extra) > 3 else "")
        notes.append(f"Not in the game test: {names}")
    if not s.get("ad_la"):
        return stage(s, work), notes
    out = Path(work) / "drive-test"
    key = s.get("ad_level", "LA")
    files = dict(
        zip(native.EXT, disc_files(bpy.path.abspath(s.ad_disc), native.level_paths(key)))
    )
    if s.get("ad_origin", "") not in ("", hashlib.sha256(files["dmd"]).hexdigest()):
        raise ValueError("The disc changed. Reopen the level before testing.")
    pts = files["pts"]
    count = len(pts) // 24
    while count and not any(pts[24 * (count - 1) : 24 * count]):
        count -= 1
    files["pts"] = native.update_points(pts, count, s.objects, world)
    first = 0
    if s.ad_car:
        spot = world(s.ad_car).translation * SCALE
        first = native.nearest_point(files["pts"], count, spot)
    info = native.level_config(files, count, first, 1 + s.ad_ai, key)
    files["dmd"], edits = native_geometry(s, files["dmd"])
    if edits:
        notes.append("Moved terrain looks different but keeps its original collision")
    native.add_props(files, info, native_props(s))
    files["tms"] = textures.patched(s, files["tms"])
    native.write_level(out, files, info, arena_lines(s, key))
    return out, notes


_native_job = None
_native_status = ""


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def watch_native():
    global _native_job, _native_status
    if not _native_job:
        return None
    game, work, log = _native_job
    code = game.poll()
    if code is None:
        return 0.5
    log.close()
    if code:
        text = (Path(work.name) / "game.log").read_text("utf8", errors="replace")
        print("OpenTM2:", text[-1800:], flush=True)
    _native_status = (
        "Match closed" if not code else f"Game exited ({code}). See Blender console."
    )
    _native_job = None
    work.cleanup()
    redraw()
    return None


class AD_Play(bpy.types.Operator):
    bl_idname = "arena.play"
    bl_label = "Play in OpenTM2"
    bl_description = "Start a real match in the arena as it is now. Quit the match to return"

    @classmethod
    def poll(cls, ctx):
        return bool(
            ctx.area
            and ctx.area.type == "VIEW_3D"
            and ctx.mode == "OBJECT"
            and active is None
        )

    def execute(self, ctx):
        global _native_job, _native_status
        if not (ctx.scene.get("ad_la") or ctx.scene.get("ad_source")):
            # F8 on the practice course or an empty scene: nothing to send, so preview it.
            bpy.ops.arena.drive("INVOKE_DEFAULT")
            return {"FINISHED"}
        if _native_job:
            self.report({"WARNING"}, "A match is already open. Quit it first.")
            return {"CANCELLED"}
        work = log = None
        try:
            exe = Path(bpy.path.abspath(ctx.window_manager.ad_exe or "")).resolve()
            native.supported(exe)
            ctx.view_layer.update()
            work = tempfile.TemporaryDirectory(
                prefix="tm2-level-editor-", ignore_cleanup_errors=True
            )
            folder, notes = prepare_native(ctx.scene, Path(work.name))
            args = native.command(exe, folder, ctx.scene.ad_driver, ctx.scene.ad_ai)
            log = (Path(work.name) / "game.log").open("wb")
            game = subprocess.Popen(
                args,
                cwd=exe.parent,
                env=native.environment(),
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        except Exception as exc:
            if log:
                log.close()
            if work:
                work.cleanup()
            _native_status = "Test failed • See error"
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        _native_job = (game, work, log)
        _native_status = "OpenTM2 running • Quit to return"
        bpy.app.timers.register(watch_native, first_interval=0.5, persistent=True)
        for note in notes:
            self.report({"WARNING"}, note)
        try:
            keep(ctx.scene)
        except Exception as exc:
            self.report({"WARNING"}, "Level not saved: " + str(exc))
        return {"FINISHED"}


class AD_Panel(bpy.types.Panel):
    bl_label = "TM2 Level Editor"
    bl_idname = "AD_PT_drive"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Drive"

    def draw(self, ctx):
        s = ctx.scene
        l = self.layout

        def button(layout, key, label, icon="NONE"):
            layout.operator("arena.edit", text=label, icon=icon).action = key

        if active is not None:
            l.label(text="Driving  •  Tab to edit", icon="PAUSE")
            l.label(text="WASD / arrows to drive")
            l.label(text="Space to brake  •  R to reset")
            return
        if ctx.mode != "OBJECT":
            l.label(text="Tab to Object Mode to drive")
            return
        r = l.row()
        r.scale_y = 1.4
        r.menu("AD_MT_levels", text=level_name(s) or "Choose a level", icon="WORLD")
        if s.get("ad_la"):
            r = l.row(align=True)
            r.operator("arena.keep", icon="FILE_TICK")
            r.operator("arena.rename", text="Name", icon="GREASEPENCIL")
            l.label(text="Saved in My levels" if title_of(s) else "Original • Edits save as a new level")
            r = l.row(align=True)
            r.operator("arena.share", icon="EXPORT")
            r.operator("arena.open_shared", text="Open shared", icon="IMPORT")
            button(l, "REFRESH", "Refresh disc textures", "FILE_REFRESH")
            if s.get("ad_level", "LA") == "LA":
                l.prop(s, "ad_music", slider=True)
            l.prop(s, "ad_sfx", slider=True)
            guides = guide_collection(s)
            if guides:
                l.prop(
                    guides,
                    "hide_viewport",
                    text="Routes, items and warps",
                    invert_checkbox=True,
                )
            if s.ad_car:
                r = l.row(align=True)
                r.menu("AD_MT_items", text="Add item", icon="ADD")
                button(r, "TELEPORT", "Add teleporter", "ADD")
                ob = ctx.object
                if ob and "ad_tele" in ob:
                    l.label(text="Rotate: the way you come out" if ob["ad_end"] else "Scale: how big it is")
                elif ob and "ad_warp" in ob:
                    l.label(text="Where it puts you" if ob["ad_end"] else "Move it, or X to remove the warp")
        elif not s.get("ad_demo") and not s.get("ad_source"):
            l.prop(s, "ad_disc", text="")
            l.operator("arena.open_shared", icon="IMPORT")
            button(l, "COURSE", "Create practice course", "ADD")
        playable = s.get("ad_la") or s.get("ad_source")
        if playable:
            r = l.row()
            r.scale_y = 1.65
            r.enabled = _native_job is None
            r.operator("arena.play", text="Play in OpenTM2   F8", icon="PLAY")
            if _native_status:
                l.label(text=_native_status, icon="INFO")
            l.prop(s, "ad_driver")
            l.prop(s, "ad_ai")
            l.prop(ctx.window_manager, "ad_exe", text="Game")
            l.separator()
        r = l.row()
        r.scale_y = 1.0 if playable else 1.65
        r.operator(
            "arena.drive",
            text="Blender preview   Shift F8" if playable else "Drive / Resume   F8",
            icon="PLAY",
        )
        l.label(text="WASD / arrows   •   Space brakes")
        l.label(text="Tab or Esc to park and edit")
        button(l, "CURSOR", "Place car at 3D cursor", "PIVOT_CURSOR")
        if s.ad_car:
            button(l, "RESET", "Back to start", "LOOP_BACK")
            l.separator()
            l.label(
                text="Add ahead of car"
                if s.get("ad_la")
                else "Add ahead of car • Preview only"
            )
            r = l.row(align=True)
            button(r, "RAMP", "Ramp", "ADD")
            button(r, "WALL", "Barrier", "ADD")
        if s.get("ad_la"):
            l.label(text="Originals stay on your disc, untouched")
            return
        if s.get("ad_demo"):
            return
        b = l.box()
        b.label(text="OpenTM2 • Arena mod")
        if not s.get("ad_source"):
            b.prop(s, "ad_folder", text="")
            button(b, "OPEN", "Open arena folder", "IMPORT")
        else:
            b.label(text="Game test sends route and spawn XYZ only")
            b.label(text="Terrain, props and pads are preview only")


DRIVERS = [
    ("NONE", "Car select", "Choose in the game"),
    *(
        (name.lower().replace(" ", "-").replace(".", ""), name, "")
        for name in (
            "Axel",
            "Grasshopper",
            "Hammerhead",
            "Mr. Grimm",
            "Mr. Slam",
            "Outlaw 2",
            "Roadkill",
            "Shadow",
            "Spectre",
            "Thumper",
            "Twister",
            "Warthog",
        )
    ),
]
_game_path = GAME


def get_game(_):
    return _game_path


def set_game(_, value):
    # Kept in this session only, so an opened .blend can never choose a program to run.
    global _game_path
    _game_path = value


classes = (AD_Action, AD_Level, AD_Keep, AD_Rename, AD_Share, AD_OpenShared, AD_LevelMenu, AD_ItemMenu, AD_Drive, AD_Play, AD_Panel)
keys = []


def register():
    global handle
    for c in classes:
        bpy.utils.register_class(c)
    S = bpy.types.Scene
    S.ad_music = IntProperty(
        name="Music", subtype="PERCENTAGE", min=0, max=100, default=28
    )
    S.ad_sfx = IntProperty(
        name="Effects", subtype="PERCENTAGE", min=0, max=100, default=35
    )
    S.ad_car = bpy.props.PointerProperty(type=bpy.types.Object)
    S.ad_disc = StringProperty(subtype="FILE_PATH", name="PS1 Track 01", default=DISC)
    S.ad_folder = StringProperty(subtype="DIR_PATH", name="Folder containing arena.ini")
    S.ad_driver = EnumProperty(name="Driver", items=DRIVERS, default="roadkill")
    S.ad_ai = IntProperty(name="Opponents", min=0, max=15, default=3)
    bpy.types.WindowManager.ad_exe = StringProperty(
        subtype="FILE_PATH", name="OpenTM2 executable", get=get_game, set=set_game
    )
    textures.register(sys.modules[__name__])
    bpy.app.handlers.load_post.append(reload_disc)
    if hasattr(bpy.app.handlers, "exit_pre"):
        bpy.app.handlers.exit_pre.append(keep_on_exit)
    if not bpy.app.background:
        bpy.app.timers.register(keep_all, first_interval=60, persistent=True)
    handle = bpy.types.SpaceView3D.draw_handler_add(routes, (), "WINDOW", "POST_VIEW")
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        for name, shift in (("arena.play", False), ("arena.drive", True)):
            item = km.keymap_items.new(name, "F8", "PRESS", shift=shift)
            keys.append((km, item))


def unregister():
    bpy.app.handlers.load_post.remove(reload_disc)
    if hasattr(bpy.app.handlers, "exit_pre"):
        bpy.app.handlers.exit_pre.remove(keep_on_exit)
    if bpy.app.timers.is_registered(keep_all):
        bpy.app.timers.unregister(keep_all)
    bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
    for km, k in keys:
        km.keymap_items.remove(k)
    keys.clear()
    textures.unregister()
    for name in (
        "ad_music",
        "ad_sfx",
        "ad_car",
        "ad_disc",
        "ad_folder",
        "ad_driver",
        "ad_ai",
    ):
        delattr(bpy.types.Scene, name)
    del bpy.types.WindowManager.ad_exe
    if bpy.app.timers.is_registered(watch_native):
        bpy.app.timers.unregister(watch_native)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
