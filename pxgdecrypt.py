import hashlib
import os
import struct
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor

import salsa208 as s

EXT = dict(p.split(":") for p in (
    "kpng:png kogg:ogg klua:luac klua32:luac32 klui:otui kfrag:frag "
    "klmod:otmod kttf:ttf klpe:otpe klfont:otfont klml:otml krev:rev "
    "kmd:md kidx:idx kdat:dat").split())
TEXT = {"klui", "klmod", "klml", "klfont", "klpe", "kmd", "kfrag", "krev"}
SPR_KEY = bytes.fromhex(
    "f87055e183222c97f2539b131e98a4fd4608a75095f80683c8f991ea06094599")


def is_text(b):
    return all(32 <= c < 127 or c in (9, 10, 13) for c in b)


def plausible(ext, b):
    if not b:
        return False
    if ext == "kpng":
        return b[:4] == b"\x89PNG"
    if ext == "kogg":
        return b"OggS" in b[:512]
    if ext in ("klua", "klua32"):
        return b[:3] == b"\x1bLJ" or is_text(b[:64])
    if ext == "kttf":
        return b[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf")
    return ext not in TEXT or is_text(b[:256])


def unshift(raw, key, nonce=b"\x00" * 8):
    L = len(raw)
    r = L % 64
    c = s.Salsa208(key, nonce)
    ks = b"".join(c.block() for _ in range((L + 63) // 64))[:L]
    out = bytearray((int.from_bytes(raw, "little") ^
                     int.from_bytes(ks, "little")).to_bytes(L, "little"))
    if r:
        t = ks[L - r:]
        for i in range(r):
            out[i] ^= t[i]
            out[L - r + i] ^= t[i]
    return bytes(out)


def decrypt(raw, name):
    return unshift(raw, hashlib.sha256(name.encode()).hexdigest()[:32].encode())[8:]


def decrypt_sprite(payload, cs):
    nonce = struct.pack("<II", 0xDEADBEEF, cs ^ 0xBABACA11)
    return zlib.decompress(unshift(payload, SPR_KEY, nonce))


def work(job):
    src, dst, name = job
    ext = name.rsplit(".", 1)[1]
    raw = open(src, "rb").read()
    data = decrypt(raw, name)
    if not plausible(ext, data):
        data = raw
    if ext == "kttf" and data[:4] == b"OTTO":
        dst = dst[:-4] + ".otf"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "wb").write(data)
    return len(data)


def main():
    args = sys.argv[1:]
    src = args[0] if args else os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Programs", "PokeXGames", "assets")
    root = args[1] if len(args) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "decryptedpxg")
    jobs = []
    for d, _, files in os.walk(src):
        for name in files:
            full = os.path.join(d, name)
            rel = os.path.relpath(full, src)
            ext = name.rsplit(".", 1)[-1]
            if ext in EXT:
                dst = os.path.join(root, os.path.splitext(rel)[0] + "." + EXT[ext])
                jobs.append((full, dst, name))
            elif ext != "spr":
                dst = os.path.join(root, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, "wb").write(open(full, "rb").read())
    with ProcessPoolExecutor() as pool:
        for _ in pool.map(work, jobs, chunksize=64):
            pass
    print("%d files -> %s" % (len(jobs), root))


if __name__ == "__main__":
    main()
