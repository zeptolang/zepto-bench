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
    def __init__(self, r, new=0):
        self.r = r
        self.new = new  # share of open lists and maps, and of labels
        self.strings = 0

    def text(self):
        s = "".join(self.r.choice('abcXYZ 019"\\~_') for _ in range(self.r.choice([0, 1, 2, 3, 5, 12, 30])))
        self.strings += 1
        return s

    def group(self, typ, n, body):
        if self.new and self.r.random() < self.new:
            return bytes([0xE0 + typ]) + body + b"\xff"
        return head(typ, n, self.r) + body

    def value(self, depth):
        r = self.r
        if self.new and r.random() < self.new / 4:
            return b"\xe6" + text(self.text(), r) + self.value(depth)
        x = r.random()
        if depth > 0 and x < 0.45:
            n = r.choice([0, 1, 2, 3, 4, 6])
            if r.random() < 0.5:
                return self.group(4, n, b"".join(self.value(depth - 1) for _ in range(n)))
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
            return self.group(5, n, out)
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


def old_cases() -> list[str]:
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


def damage(r, m):
    m = bytearray(m)
    for _ in range(r.randint(1, 2)):
        x = r.random()
        if x < 0.2 and m:
            del m[r.randrange(len(m)) :]
        elif x < 0.4:
            m.insert(r.randint(0, len(m)), r.choice([0xFF, 0xFF, 0xE4, 0xE5, 0xE6, 0xE7]))
        elif x < 0.5 and m:
            del m[r.randrange(len(m))]
        elif m:
            m[r.randrange(len(m))] = r.choice([0, 0xFF, 0x80, 0xE4, 0xE5, 0xE6, 0x61, r.randrange(256)])
    return bytes(m)


def fuzz(r):
    ms = []
    for _ in range(60):
        k = r.random()
        if k < 0.2:
            ms.append(bytes(r.choice([r.randrange(256), r.randrange(0x60, 0x64), r.randrange(0xE0, 0xE8), 0xFF]) for _ in range(r.randint(1, 12))).hex())
            continue
        m = Gen(r, r.choice([0.3, 0.7, 1])).value(r.randint(1, 5))
        ms.append((damage(r, m) if k < 0.6 else m).hex())
    return make(ms)


def cases() -> list[str]:
    r = random.Random(8208)
    old = old_cases()
    nest = lambda n, inner, end="": "e4" * n + inner + "ff" * n
    cs = [old[1], old[2], old[5], old[7], old[10]]
    # open lists and maps: empty, ends in wrong places, all errors inside
    cs.append(make(["e4ff", "e5ff", "e4", "e5", "e401", "e501", "e501ff", "e50102", "e50102ff", "e4ff00", "e4ffff", "ff", "81ff", "8201ff", "a1ff", "a101ff", "c1ff", "e3ff00", "e4c1ffff", "e4e4ffe5ffffff", "e48100e4ffa0ff",
                    "e5010201", "e501020103ff", "e501026131e0611f", "e561320161310220030ae0ff", "e5e0ff", "e540ff", "e580ff", "e5e4ffff", "e5e6616101ff", "e4e0e7ff", "e4ebff", "e5613100e30000ff", "e54100", "8120ff", "e420e0ffe1", "a1e4ff01"]))
    # labels: nested, on lists and maps, in maps, references to and after them, errors
    cs.append(make(["e6614105", "e66141", "e661", "e6", "e66005", "e6622241e66142c20a", "e661618201e66162e2", "e6616180", "e66161a0", "e66161e4ff", "e66161e5ff", "e66161e4e300ff", "e66161e300", "82e66161e300e301", "82e66161016162e301"[:16] + "e301", "e6e30000", "e6416101", "e6810001",
                    "e6e6616101", "e60561", "e6ff", "e66161ff", "e661610001", "e6617f00", "e662617f", "a101e661614162"[:14], "a2e6616101", "a1616be661726162", "a102e66175e5613180ff", "c2e6616105", "e661615f80", "e67cffff", "e67c0378797ae66077", "83616be66161e301e66162e302"]))
    # depth: open and other lists mixed, labels do not count
    cs.append(make([nest(64, ""), nest(65, ""), nest(64, "81"), nest(64, "e5"), nest(64, "e6616180"), nest(64, "e6616105"), nest(63, "e5ff"), nest(63, "e500a0ff"), nest(63, "e500e4ffff"), "81" * 32 + nest(32, "80"), "81" * 32 + nest(32, "07"), "e500" * 64 + "05" + "ff" * 64, "e500" * 65,
                    "e66161" * 40 + "e4" + "e66161" * 30 + "81e5ffff", "e66161" * 80 + "00", nest(30, "e1") + "ff", "e4" * 64 + "ff" * 63, "e4" * 64 + "e4"]))
    cs.append(make([Gen(r, 0.6).value(3).hex() for _ in range(40)]))
    cs.append(make([Gen(r, 0.5).value(5).hex().upper() for _ in range(150)]))
    cs.append(make([damage(r, Gen(r, 0.7).value(r.choice([2, 3, 4]))).hex() for _ in range(1200)]))
    cs.append(make([bytes(r.choice([r.randrange(256), r.randrange(0xE0, 0xE8), r.randrange(0x60, 0x64), 0xFF]) for _ in range(r.randint(1, 12))).hex() for _ in range(3000)]))
    # one large message, an open map of labelled values
    ks = list(range(-2000, 2000))
    r.shuffle(ks)
    body = b"".join((num(k) if k % 2 else text(f"k{k}")) + b"\xe6" + text("L" + str(k % 7)) + r.choice([num(k), b"\xe4" + num(k) + b"\xff", b"\xe3" + varint(0)]) for k in ks)
    cs.append(make([(b"\xe5" + text("first") + b"\xe1" + body + b"\xff").hex()]))
    return cs
