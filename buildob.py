import array
import glob
import mmap
import os
import re
import shutil
import struct
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor

from pxgdecrypt import decrypt, decrypt_sprite

DAT_SIG = 0x542143B0
SPR_SIG = 0x542143DE
TILE = 32
PIXELS = 1024
ITEM_BASE = 100
MAX_ITEMS = 0x10000 - ITEM_BASE
SPRITE_LIMIT = 4096
FRAME_MS = 100
CHUNK = 180
HERE = os.path.dirname(os.path.abspath(__file__))
BLANK = struct.pack("<HH", PIXELS, 0)
OTFI = ("DatSpr\n  extended: true\n  transparency: true\n  frame-durations: true\n"
        "  frame-groups: false\n  metadata-controller: default\n"
        "  attribute-server: tfs1.4\n  metadata-file: Tibia.dat\n"
        "  sprites-file: Tibia.spr\n  sprite-size: 32\n  sprite-data-size: 4096\n")


def load(path):
    d = decrypt(open(path, "rb").read(), "things.kdat")
    n = struct.unpack_from("<H", d, 0x0E)[0]
    table = dict(struct.unpack_from("<HH", d, 0x10 + 4 * i) for i in range(n))
    o = 0x10 + 4 * n
    declared = struct.unpack_from("<4I", d, o)
    o += 16
    objs = []
    while o < len(d):
        while True:
            pid = struct.unpack_from("<H", d, o)[0]
            o += 2
            if pid == 0xFFFF:
                break
            ln = table.get(pid)
            if ln is not None:
                if ln == 0xFFFF:
                    ln = struct.unpack_from("<H", d, o)[0]
                    o += 2
                o += ln
        w, h, la, px, py, pz, an = d[o:o + 7]
        o += 7
        k = la * px * py * pz * an
        v = struct.unpack_from("<%dI" % (2 * k), d, o)
        o += 8 * k
        objs.append((w, h, la, px, py, pz, an, v[0::2], v[1::2]))
    counts = [declared[0] - ITEM_BASE + 1] + list(declared[1:])
    if sum(counts) != len(objs):
        raise SystemExit("counts %s != %d records" % (counts, len(objs)))
    out, o = [], 0
    for name, c in zip(("item", "outfit", "effect", "missile"), counts):
        out.append((name, objs[o:o + c]))
        o += c
    return out


class Spr:
    def __init__(self, folder):
        self.mm, self.ix = [], [None]
        for p in sorted(glob.glob(os.path.join(folder, "*.spr")),
                        key=lambda p: int(re.sub(r"\D", "", os.path.basename(p)))):
            with open(p, "rb") as f:
                mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            self.mm.append(mm)
            o, end = 4, len(mm)
            while o + 8 <= end:
                w, h, cs = struct.unpack_from("<HHI", mm, o)
                w ^= 0xFACE
                h ^= 0xFACE
                cs ^= 0xBABACA11
                self.ix.append((len(self.mm) - 1, o + 8, w, h, cs))
                o += 8 + cs

    def rgba(self, sid):
        if not sid or sid >= len(self.ix):
            return None
        fi, off, w, h, cs = self.ix[sid]
        if not cs:
            return None
        try:
            raw = decrypt_sprite(self.mm[fi][off:off + cs], cs)
        except zlib.error:
            return None
        return (w, h, raw) if len(raw) == w * h * 4 else None


def tiles(sp, w, h, sid, ox, oy):
    src = sp.rgba(sid)
    if not src:
        return [None] * (w * h)
    sw, sh, raw = src
    st = sw * 4
    out = []
    for cy in range(h - 1, -1, -1):
        for cx in range(w - 1, -1, -1):
            sx, sy = cx * TILE - ox, cy * TILE - oy
            x0, y0 = max(0, -sx), max(0, -sy)
            x1, y1 = min(TILE, sw - sx), min(TILE, sh - sy)
            if x1 <= x0 or y1 <= y0:
                out.append(None)
            elif (x0, y0, x1, y1) == (0, 0, TILE, TILE):
                off = sy * st + sx * 4
                out.append(raw[off:off + PIXELS * 4] if sw == TILE else
                           b"".join(raw[off + r * st:off + r * st + 128]
                                    for r in range(TILE)))
            else:
                b = bytearray(PIXELS * 4)
                n = (x1 - x0) * 4
                for r in range(y0, y1):
                    s = (sy + r) * st + (sx + x0) * 4
                    d = (r * TILE + x0) * 4
                    b[d:d + n] = raw[s:s + n]
                out.append(bytes(b))
    return out


def rle(t):
    if t is None:
        return BLANK
    a = t[3::4]
    out, i = bytearray(), 0
    while i < PIXELS:
        j = i
        while j < PIXELS and not a[j]:
            j += 1
        k = j
        while k < PIXELS and a[k]:
            k += 1
        out += struct.pack("<HH", j - i, k - j) + t[j * 4:k * 4]
        i = k
    return bytes(out)


SPR = None


def _init(folder):
    global SPR
    SPR = Spr(folder)


def work(job):
    kind, objs = job
    lens = array.array("I")
    entries = []
    buf = bytearray()
    for (w, h, la, px, py, pz, an, ids, offs) in objs:
        per = la * px * py * pz
        slot = w * h * per
        frames = max(1, min(an, SPRITE_LIMIT // max(1, slot)))
        for f in range(frames):
            for r in range(per):
                i = f * per + r
                for t in tiles(SPR, w, h, ids[i], offs[i] & 0xFFFF, offs[i] >> 16):
                    d = rle(t)
                    lens.append(len(d))
                    buf += b"\xff\x00\xff" + struct.pack("<H", len(d)) + d
        entries.append((kind, w, h, la, px, py, pz, frames, slot * frames))
    return lens, entries, bytes(buf)


def write_spr(path, lens, payload):
    pos = 8 + 4 * len(lens)
    addrs = array.array("I")
    for n in lens:
        addrs.append(pos)
        pos += 5 + n
    with open(path, "wb") as f:
        f.write(struct.pack("<II", SPR_SIG, len(lens)))
        f.write(addrs.tobytes())
        with open(payload, "rb") as p:
            shutil.copyfileobj(p, f, 1 << 22)


def write_dat(path, entries, counts):
    out = bytearray(struct.pack("<I4H", DAT_SIG, counts[0] + ITEM_BASE - 1, *counts[1:]))
    first = 1
    for kind, w, h, la, px, py, pz, frames, nt in entries:
        out += b"\xff" + bytes((w, h))
        if w > 1 or h > 1:
            out += bytes((min(255, max(w, h) * TILE),))
        out += bytes((la, px, py, pz, frames))
        if frames > 1:
            out += struct.pack("<BIB", 0, 0, 0) + struct.pack("<II", FRAME_MS, FRAME_MS) * frames
        out += array.array("I", range(first, first + nt)).tobytes()
        first += nt
    open(path, "wb").write(out)


def build(outdir, groups, folder):
    os.makedirs(outdir, exist_ok=True)
    payload = os.path.join(outdir, ".payload")
    jobs = []
    for kind, objs in groups:
        for i in range(0, len(objs), CHUNK):
            jobs.append((kind, objs[i:i + CHUNK]))
    lens, entries = array.array("I"), []
    with open(payload, "wb") as f, \
            ProcessPoolExecutor(initializer=_init, initargs=(folder,)) as pool:
        for cl, ents, data in pool.map(work, jobs):
            f.write(data)
            lens.extend(cl)
            entries.extend(ents)
    counts = [len(objs) for _, objs in groups]
    write_spr(os.path.join(outdir, "Tibia.spr"), lens, payload)
    write_dat(os.path.join(outdir, "Tibia.dat"), entries, counts)
    open(os.path.join(outdir, "things.otfi"), "w", newline="\n").write(OTFI)
    os.remove(payload)
    return counts, len(lens)


def main():
    args = sys.argv[1:]
    root = args[0] if args else os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Programs", "PokeXGames", "assets")
    out = args[1] if len(args) > 1 else os.path.join(HERE, "objectbuilder")
    things = os.path.join(root, "things")
    groups = load(os.path.join(things, "things.kdat"))
    items = groups[0][1]
    groups[0] = ("item", items[:MAX_ITEMS])
    counts, sprites = build(out, groups, things)
    print("%d objects, %d sprites -> %s" % (sum(counts), sprites, out))
    if len(items) > MAX_ITEMS:
        ovf = os.path.join(os.path.dirname(out), "oboverflow")
        c, s = build(ovf, [("item", items[MAX_ITEMS:])] + [(k, []) for k in ("outfit", "effect", "missile")], things)
        print("%d objects, %d sprites -> %s" % (sum(c), s, ovf))


if __name__ == "__main__":
    main()
