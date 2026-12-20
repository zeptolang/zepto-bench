import random


def varint(v):
    out = bytearray()
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    out.append(v)
    return bytes(out)


def head(typ, a, r=None):
    """Tag and argument; with r, sometimes a longer form than necessary."""
    forms = [bytes([typ << 5 | 31]) + varint(a)]
    if a < 2**64:
        forms.insert(0, bytes([typ << 5 | 30]) + a.to_bytes(8, "big"))
    if a < 2**16:
        forms.insert(0, bytes([typ << 5 | 29]) + a.to_bytes(2, "big"))
    if a < 2**8:
        forms.insert(0, bytes([typ << 5 | 28]) + a.to_bytes(1, "big"))
    if a < 28:
        forms.insert(0, bytes([typ << 5 | a]))
    return r.choice(forms) if r and r.random() < 0.15 else forms[0]


def num(v, r=None):
    return head(0, v, r) if v >= 0 else head(1, -1 - v, r)


def text(s, r=None):
    return head(3, len(s), r) + s.encode()


def make(msgs):
    return f"{len(msgs)}\n" + "".join(m + "\n" for m in msgs)


def rand_int(r):
    x = r.random()
    b = r.choice([3, 5, 8, 16, 31, 32, 63, 64, 65]) if x < 0.95 else r.randint(66, 900)
    v = r.getrandbits(b)
    if r.random() < 0.1:
        v = 2**b - r.randint(0, 1)
    return -v if r.random() < 0.4 else v


class Gen:
    def __init__(self, r):
        self.r = r
        self.strings = 0

    def text(self):
        s = "".join(self.r.choice('abcXYZ 019"\\~_') for _ in range(self.r.choice([0, 1, 2, 3, 5, 12, 30])))
        self.strings += 1
        return s

    def value(self, depth):
        r = self.r
        x = r.random()
        if depth > 0 and x < 0.45:
            n = r.choice([0, 1, 2, 3, 4, 6])
            if r.random() < 0.5:
                return head(4, n, r) + b"".join(self.value(depth - 1) for _ in range(n))
            out = b""
            used = []
            for _ in range(n):
                before = self.strings
                k = r.randint(-20, 300) if r.random() < 0.3 else rand_int(r) if r.random() < 0.3 else self.text()
                if k in used:
                    self.strings = before
                    k = 10**20 + len(used)
                used.append(k)
                out += (text(k, r) if isinstance(k, str) else num(k, r)) + self.value(depth - 1)
            return head(5, n, r) + out
        if x < 0.65:
            return num(rand_int(r), r)
        if x < 0.73:
            return head(6, r.choice([0, 1, 2, 2, 3, 10, 30]), r) + num(rand_int(r), r)
        if x < 0.8:
            return bytes([0xE0 + r.randint(0, 2)])
        if x < 0.85 and self.strings:
            return b"\xe3" + varint(r.randrange(self.strings))
        if x < 0.92:
            b = bytes(r.randrange(256) for _ in range(r.randint(0, 9)))
            self.strings += 1
            return head(2, len(b), r) + b
        return text(self.text(), r)


def cases() -> list[str]:
    r = random.Random(208)

    def msg(depth):
        return Gen(r).value(depth)

    nest = lambda n, inner: "81" * n + inner
    cs = [
        "1\n\n",
        # integers: all forms, limits of 64 bits
        make(["00", "1b", "1c00", "1cff", "1d0100", "1e7fffffffffffffff", "1effffffffffffffff", "1f00", "1f7f", "1f8001", "1f8000", "1f808000", "1f80", "1f", "1c", "1d01", "1e00000000000000",
              "20", "3b", "3cff", "3e7fffffffffffffff", "3e8000000000000000", "3effffffffffffffff", "3fffffffffffffffffff01", "3fffffffffffffffffffff03", "831effffffffffffffff0120", "833effffffffffffffff3effffffffffffffff1f8080808080808080808002"]),
        # decimals
        make(["c000", "c020", "c205", "c224", "c200", "c21c64", "c23c63", "c300", "c51d3039", "c53d3039", "dc1eff", "dd03e800", "dd03e900", "dd03e9", "dffe", "dfe90700", "c2", "c240", "c2c200", "c261", "c2ff", "d21effffffffffffffff", "83c0050520"]),
        # strings, references, simple values
        make(["40", "43010aFF", "4301", "5f80", "5fffffffffffffffffffffff0100", "60", "6122", "615c", "63225c22", "62417f", "621f41", "634180", "6341e2", "7c03616263", "e0", "e1", "e2", "e3", "e300", "e4", "ff", "8260e300",
              "826161e301", "82e30060", "8361616162e301", "824100e300", "84416161624163e302", "85416161624163e303e300", "a16161e300", "a26161e3006162e301", "a161618161e3", "82616 1e38000".replace(" ", ""), "8261615f00"]),
        # maps: order, duplicates, bad keys
        make(["a0", "a1", "a100", "a10000", "a3000100020103", "a20001200102"[:-2], "a500e020e021e01ce0e03f8001e0", "a200e01c00e0", "a200e020e0", "a20be0602e", "a2613161", "a3613031e0"[:10], "a2613100013101"[:14], "a26131e001e0", "a26131e06131e0", "a26131e07c0131e0",
              "a46162e06141e060e0626161e0", "a140", "a180", "a1c000", "a1e0", "a1e300", "a27fe1", "a11f8000", "a1616"+"1", "a1617f", "a201a101010180", "a201a101010102a0", "a3613100236100e060e0"]),
        # nesting
        make([nest(63, "80"), nest(64, "80"), nest(64, "00"), nest(64, "9f"), nest(64, "a0"), nest(63, "a10081"), nest(63, "a0"), nest(64, "e0") + "00", "a100" * 64 + "05", "a100" * 64 + "bf", "a100" * 65, "80", "8000", "8180", "828080", "9f80", "9effffffffffffffff0000", "bf808080808080808080800100"]),
    ]
    cs.append(make([msg(3).hex() for _ in range(30)]))
    cs.append(make([msg(5).hex().upper() for _ in range(200)]))
    # damaged messages: cut, extended or with changed bytes
    bad = []
    for i in range(1500):
        m = bytearray(msg(r.choice([2, 3, 4])))
        for _ in range(r.randint(1, 2)):
            x = r.random()
            if x < 0.25 and m:
                del m[r.randrange(len(m)) :]
            elif x < 0.35:
                m += bytes(r.randrange(256) for _ in range(r.randint(1, 3)))
            elif m:
                m[r.randrange(len(m))] = r.choice([0, 0xFF, 0x80, r.randrange(256)])
        bad.append(m.hex())
    cs.append(make(bad))
    cs.append(make([bytes(r.choice([r.randrange(256), r.randrange(0x60, 0xE4)]) for _ in range(r.randint(1, 12))).hex() for _ in range(5000)]))
    big = [num(r.choice([-1, 1]) * r.getrandbits(3500)) for _ in range(12)]
    big.append(head(6, 1000) + num(-r.getrandbits(3400)))
    big.append(head(6, 999) + num(7))
    cs.append(make([(head(4, 14) + b"".join(big)).hex(), (head(5, 12) + b"".join(b + b"\xe1" for b in big[:12])).hex()]))
    # one large message
    ks = list(range(-3000, 3000))
    r.shuffle(ks)
    cs.append(make([(head(5, 6000) + b"".join(num(k) + r.choice([msg(0) if k % 3 else text("k" + str(k))]) for k in ks)).hex()]))
    return cs
