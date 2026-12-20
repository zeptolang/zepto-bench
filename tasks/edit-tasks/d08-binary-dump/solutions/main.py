# Second solution, written from the statement only. Generators stream output lines; indentation is added by the caller.
import sys


class Err(Exception):
    def __init__(self, p, text):
        self.p, self.text = p, text


def need(m, p, n=1):
    if p + n > len(m):
        raise Err(len(m), "truncated")


def get_varint(m, p):
    q = p
    while True:
        need(m, q)
        if m[q] < 128:
            break
        q += 1
    if q > p and m[q] == 0:
        raise Err(p, "overlong varint")
    v = 0
    for b in reversed(m[p : q + 1]):
        v = v * 128 + b % 128
    return v, q + 1


def get_tag(m, p):
    need(m, p)
    return m[p] // 32, m[p] % 32


def get_arg(m, p, info):
    """p is the position after the tag byte"""
    if info == 31:
        return get_varint(m, p)
    size = {28: 1, 29: 2, 30: 8}.get(info, 0)
    if size == 0:
        return info, p
    need(m, p, size)
    return int.from_bytes(m[p : p + size], "big"), p + size


def quote(b):
    return '"' + "".join("\\" + chr(c) if chr(c) in '"\\' else chr(c) for c in b) + '"'


def at_end(m, p, i, count):
    """after i elements of a list or map; count -1: up to the end mark"""
    if count >= 0:
        return i == count
    need(m, p)
    return m[p] == 255


def parse(m, p, d, st):
    """Value at p; a list or map here has depth d. Returns (lines, next position, map key)."""
    start = p
    typ, info = get_tag(m, p)
    p += 1
    st["values"] += 1
    if typ == 7:
        if info <= 2:
            return [["false", "true", "null"][info]], p, None
        if info > 6:
            raise Err(start, "bad simple value")
        if info == 3:
            i, p = get_varint(m, p)
            if i >= len(st["strings"]):
                raise Err(start, "bad reference")
            return [st["strings"][i]], p, None
        if info == 6:
            if get_tag(m, p)[0] != 3:
                raise Err(p, "bad label")
            (name,), p, _ = parse(m, p, d, st)
            st["values"] -= 1
            lines, p, _ = parse(m, p, d, st)
            return [name + "@" + lines[0]] + lines[1:], p, None
        typ, a = info, -1
        if d == 65:
            raise Err(start, "too deep")
    else:
        if typ in (4, 5) and d == 65:
            raise Err(start, "too deep")
        a, p = get_arg(m, p, info)
    if typ < 2:
        v = -1 - a if typ else a
        st["sum"] += v
        return [str(v)], p, (0, v)
    if typ < 4:
        need(m, p, a)
        raw = m[p : p + a]
        if typ == 3:
            for i, c in enumerate(raw):
                if c < 32 or c > 126:
                    raise Err(p + i, "bad text")
            s = quote(raw)
        else:
            s = "<" + "".join(f"{c:02x}" for c in raw) + ">"
        st["strings"].append(s)
        return [s], p + a, (1, raw)
    if typ == 6:
        if a > 1000:
            raise Err(start, "bad scale")
        t2, i2 = get_tag(m, p)
        if t2 > 1:
            raise Err(p, "bad digits")
        v, p = get_arg(m, p + 1, i2)
        sign = ""
        if t2 == 1:
            sign = "-"
            v += 1
        whole, frac = divmod(v, 10**a)
        return [sign + str(whole) + ("." + str(frac).zfill(a) if a else "")], p, None
    st["depth"] = max(st["depth"], d)
    if typ == 4:
        lines = ["["]
        i = 0
        while not at_end(m, p, i, a):
            sub, p, _ = parse(m, p, d + 1, st)
            lines += ["  " + x for x in sub]
            i += 1
        return lines + ["]"] if i else ["[]"], p + (a < 0), None
    entries = {}
    i = 0
    while not at_end(m, p, i, a):
        kt, _ = get_tag(m, p)
        if kt not in (0, 1, 3):
            raise Err(p, "bad key")
        at = p
        (ks,), p, key = parse(m, p, d + 1, st)
        if key in entries:
            raise Err(at, "duplicate key")
        sub, p, _ = parse(m, p, d + 1, st)
        entries[key] = [ks + ": " + sub[0]] + sub[1:]
        i += 1
    lines = ["{"]
    for part in (0, 1):
        for key in sorted(k for k in entries if k[0] == part):
            lines += ["  " + x for x in entries[key]]
    return lines + ["}"] if i else ["{}"], p + (a < 0), None


def main():
    lines = sys.stdin.read().split("\n")
    for k in range(int(lines[0])):
        h = lines[k + 1]
        m = bytes(int(h[i : i + 2], 16) for i in range(0, len(h), 2))
        print(f"message {k + 1}:")
        st = {"values": 0, "sum": 0, "depth": 0, "strings": []}
        try:
            out, p, _ = parse(m, 0, 1, st)
            if p != len(m):
                raise Err(p, "trailing bytes")
            print("\n".join(out))
            print(f"ok values={st['values']} depth={st['depth']} sum={st['sum']}")
        except Err as e:
            print(f"error at byte {e.p}: {e.text}")


main()
