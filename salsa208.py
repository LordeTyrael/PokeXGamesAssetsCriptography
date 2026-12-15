# salsa20/8 - as used by the game
import struct

M32 = 0xffffffff
SIGMA = (0x61707865, 0x3320646e, 0x79622d32, 0x6b206574)


def _rotl(v, n):
    return ((v << n) | (v >> (32 - n))) & M32


def _qr(y0, y1, y2, y3):
    y1 ^= _rotl((y0 + y3) & M32, 7)
    y2 ^= _rotl((y1 + y0) & M32, 9)
    y3 ^= _rotl((y2 + y1) & M32, 13)
    y0 ^= _rotl((y3 + y2) & M32, 18)
    return y0 & M32, y1, y2, y3


class Salsa208(object):
    def __init__(self, key, nonce=b"\x00" * 8):
        assert len(key) == 32 and len(nonce) == 8
        self.kw = struct.unpack("<8I", key)
        self.nw = struct.unpack("<2I", nonce)
        self.ctr = 0

    def block(self, idx=None):
        if idx is None:
            idx = self.ctr
            self.ctr += 1
        st = (SIGMA[0],) + self.kw[:4] + (SIGMA[1],) + self.nw + \
             (idx & M32, (idx >> 32) & M32, SIGMA[2]) + self.kw[4:] + (SIGMA[3],)
        x = list(st)
        for _ in range(4):
            x[0], x[4], x[8], x[12] = _qr(x[0], x[4], x[8], x[12])
            x[5], x[9], x[13], x[1] = _qr(x[5], x[9], x[13], x[1])
            x[10], x[14], x[2], x[6] = _qr(x[10], x[14], x[2], x[6])
            x[15], x[3], x[7], x[11] = _qr(x[15], x[3], x[7], x[11])
            x[0], x[1], x[2], x[3] = _qr(x[0], x[1], x[2], x[3])
            x[5], x[6], x[7], x[4] = _qr(x[5], x[6], x[7], x[4])
            x[10], x[11], x[8], x[9] = _qr(x[10], x[11], x[8], x[9])
            x[15], x[12], x[13], x[14] = _qr(x[15], x[12], x[13], x[14])
        return struct.pack("<16I", *((a + b) & M32 for a, b in zip(x, st)))

    def crypt(self, data):
        out = bytearray()
        for off in range(0, len(data), 64):
            n = min(64, len(data) - off)
            ks = self.block()[:n]
            out += (int.from_bytes(data[off:off + n], "little") ^
                    int.from_bytes(ks, "little")).to_bytes(n, "little")
        return bytes(out)
