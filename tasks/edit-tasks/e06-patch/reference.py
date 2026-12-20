import re
import sys

NULL = "/dev/null"
MARKER = "\\ No newline at end of file"
OPEN = "\0"  # at the end of a line: no newline follows
NUM = r"(0|[1-9][0-9]{0,6})"
HEADER = re.compile(rf"@@ -{NUM}(?:,{NUM})? \+{NUM}(?:,{NUM})? @@(?: .*)?")


class Malformed(Exception):
    pass


def parse(lines):
    """-> [(old, new, [(S, C, T, D, [(kind, text)])])]"""
    sections = []
    i = 0
    n = len(lines)

    def need(ok):
        if not ok:
            raise Malformed(i + 1)

    def name(prefix, strip):
        need(i < n and lines[i].startswith(prefix))
        s = lines[i][len(prefix):]
        need(s and " " not in s)
        return s[2:] if s.startswith(strip) else s

    def is_header():
        if i >= n:
            return None
        m = HEADER.fullmatch(lines[i])
        if not m:
            return None
        s, c, t, d = (1 if g is None else int(g) for g in m.groups())
        if (s == 0 and c > 0) or (t == 0 and d > 0) or c + d == 0:
            return None
        return s, c, t, d

    while i < n:
        while i < n and lines[i].startswith(("diff ", "index ")):
            i += 1
        old = name("--- ", "a/")
        i += 1
        new = name("+++ ", "b/")
        need(not (old == NULL and new == NULL))
        i += 1
        hunks = []
        while True:
            h = is_header()
            if h is None:
                need(hunks)
                break
            i += 1
            c, d = h[1], h[3]
            body = []
            while c or d:
                need(i < n and lines[i][:1] in (" ", "-", "+"))
                k = lines[i][0]
                if k != "+":
                    need(c > 0)
                if k != "-":
                    need(d > 0)
                c -= k != "+"
                d -= k != "-"
                text = lines[i][1:]
                i += 1
                if i < n and lines[i] == MARKER:
                    text += OPEN
                    i += 1
                body.append((k, text))
            hunks.append((*h, body))
        sections.append((old, new, hunks))
    return sections


def swap(section):
    old, new, hunks = section
    turn = {" ": " ", "+": "-", "-": "+"}
    return new, old, [(t, d, s, c, [(turn[k], x) for k, x in body]) for s, c, t, d, body in hunks]


def place(lines, want, low, e):
    """closest 1-based q >= low where want matches"""
    m = len(want)
    high = len(lines) - m + 1
    if low > high:
        return None
    first = min(max(e, low), high)
    dist = 0
    down, up = first, first + 1
    while down >= low or up <= high:
        # smaller distance to e first, the smaller line if equal
        if down >= low and (up > high or abs(down - e) <= abs(up - e)):
            q = down
            down -= 1
        else:
            q = up
            up += 1
        if (m == 0 or lines[q - 1] == want[0]) and lines[q - 1:q - 1 + m] == want:
            return q
    return None


def apply_hunks(lines, hunks, out):
    result = []
    low, shift = 1, 0
    failed = False
    for k, (s, c, _, _, body) in enumerate(hunks, 1):
        nominal = s if c else s + 1
        changes = [i for i, (kind, _) in enumerate(body) if kind != " "]
        lead, trail = changes[0], len(body) - 1 - changes[-1]
        for f in range(3):
            a, b = min(f, lead), min(f, trail)
            part = body[a:len(body) - b]
            want = [x for kind, x in part if kind != "+"]
            q = place(lines, want, low, nominal + shift + a)
            if q is not None:
                result += lines[low - 1:q - 1]
                result += [x for kind, x in part if kind != "-"]
                low = q + len(want)
                shift = q - a - nominal
                out.append(f"hunk {k} ok" + (f" offset {shift}" if shift else "") + (f" fuzz {f}" if f else ""))
                break
        else:
            out.append(f"hunk {k} failed")
            failed = True
    result += lines[low - 1:]
    return [x.rstrip(OPEN) for x in result[:-1]] + result[-1:], failed


def solve(data: str) -> str:
    lines = data.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    files = {}
    i = 0
    while lines[i] not in ("patch", "patch reverse"):
        _, name, count, *last = lines[i].split(" ")
        files[name] = lines[i + 1:i + 1 + int(count)]
        if last:
            files[name][-1] += OPEN
        i += 1 + int(count)
    try:
        sections = parse(lines[i + 1:])
    except Malformed as e:
        return f"malformed patch at line {e.args[0]}\n"
    if lines[i] == "patch reverse":
        sections = [swap(s) for s in reversed(sections)]
    out = []
    for old, new, hunks in sections:
        if old == NULL:
            out.append(f"create {new}")
        elif new == NULL:
            out.append(f"delete {old}")
        elif old != new:
            out.append(f"rename {old} {new}")
        else:
            out.append(f"modify {old}")
        if old != NULL and old not in files:
            out.append("error: no such file")
            continue
        if new != NULL and new != old and new in files:
            out.append("error: file exists")
            continue
        result, failed = apply_hunks([] if old == NULL else files[old], hunks, out)
        if old == NULL:
            if result:
                files[new] = result
            else:
                out.append("not created")
        elif new == NULL:
            if failed or result:
                out.append("not deleted")
                files[old] = result
            else:
                del files[old]
        else:
            del files[old]
            files[new] = result
    for name in sorted(files):
        rows = files[name]
        last = " open" if rows and rows[-1].endswith(OPEN) else ""
        out.append(f"file {name} {len(rows)}{last}")
        out.extend(x.rstrip(OPEN) for x in rows)
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
