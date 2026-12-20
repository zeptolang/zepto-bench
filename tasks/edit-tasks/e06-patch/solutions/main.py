# State machine over the patch lines; hunks are applied to the live list, line numbers mapped with a running delta.
import sys


def number(s):
    return int(s) if s.isdigit() and 1 <= len(s) <= 7 and (s == "0" or s[0] != "0") else None


def pair(s, sign):
    if s[:1] != sign:
        return None
    ps = s[1:].split(",")
    if len(ps) == 1:
        ps.append("1")
    if len(ps) != 2:
        return None
    a, b = number(ps[0]), number(ps[1])
    if a is None or b is None or (a == 0 and b > 0):
        return None
    return a, b


def header(line):
    w = line.split(" ")
    if len(w) < 4 or w[0] != "@@" or w[3] != "@@":
        return None
    o, n = pair(w[1], "-"), pair(w[2], "+")
    if not o or not n or o[1] + n[1] == 0:
        return None
    return [o, n]


def read_patch(ls):
    secs, state = [], "start"  # start: before section; between: after a hunk; garbage; plus; first; body
    c = d = 0
    marked = True  # no marker is possible at this line
    for no, l in enumerate(ls, 1):
        if l == "\\ No newline at end of file":
            if marked:
                return no
            marked = True
            body = secs[-1][2][-1][2]
            kind, (text, _) = body.pop()
            body.append((kind, (text, False)))
            continue
        marked = True
        if state == "body":
            k = l[:1]
            if k == " " and c and d:
                c, d = c - 1, d - 1
            elif k == "-" and c:
                c -= 1
            elif k == "+" and d:
                d -= 1
            else:
                return no
            secs[-1][2][-1][2].append((k, (l[1:], True)))
            marked = False
            if c + d == 0:
                state = "between"
            continue
        if state in ("first", "between"):
            h = header(l)
            if h:
                secs[-1][2].append([h[0], h[1], []])
                c, d = h[0][1], h[1][1]
                state = "body"
                continue
            if state == "first":
                return no
        if state == "plus":
            nm = l[4:]
            if l[:4] != "+++ " or not nm or " " in nm:
                return no
            if nm[:2] == "b/":
                nm = nm[2:]
            if nm == secs[-1][0] == "/dev/null":
                return no
            secs[-1][1] = nm
            state = "first"
            continue
        if l[:5] == "diff " or l[:6] == "index ":
            state = "garbage"
            continue
        nm = l[4:]
        if l[:4] != "--- " or not nm or " " in nm:
            return no
        secs.append([nm[2:] if nm[:2] == "a/" else nm, None, []])
        state = "plus"
    if state not in ("start", "between"):
        return len(ls) + 1
    return secs


def main():
    src = sys.stdin.read()
    ls = src.split("\n")
    if src.endswith("\n"):
        ls = ls[:-1]
    disk = {}
    p = 0
    while ls[p].startswith("file "):
        w = ls[p].split()
        disk[w[1]] = [(x, True) for x in ls[p + 1:p + 1 + int(w[2])]]
        if len(w) == 4:
            disk[w[1]].append((disk[w[1]].pop()[0], False))
        p += 1 + int(w[2])
    back = ls[p] == "patch reverse"
    secs = read_patch(ls[p + 1:])
    if isinstance(secs, int):
        print("malformed patch at line", secs)
        return
    if back:
        secs.reverse()
    minus, plus = ("+", "-") if back else ("-", "+")
    for s in secs:
        old, new = (s[1], s[0]) if back else (s[0], s[1])
        if old == "/dev/null":
            print("create", new)
            verb = "c"
        elif new == "/dev/null":
            print("delete", old)
            verb = "d"
        elif old == new:
            print("modify", old)
            verb = "m"
        else:
            print("rename", old, new)
            verb = "r"
        if verb != "c" and old not in disk:
            print("error: no such file")
            continue
        if verb in "cr" and new in disk:
            print("error: file exists")
            continue
        live = [] if verb == "c" else list(disk[old])
        delta = 0   # live index = original index + delta, for everything from low on
        low, shift, bad = 1, 0, 0
        for k, h in enumerate(s[2], 1):
            S, C = h[1] if back else h[0]
            nominal = S + (C == 0)
            body = h[2]
            done = False
            for f in range(3):
                cut = list(body)
                a = 0
                while a < f and cut[0][0] == " ":
                    cut.pop(0)
                    a += 1
                b = 0
                while b < f and cut[-1][0] == " ":
                    cut.pop()
                    b += 1
                olds = [x[1] for x in cut if x[0] != plus]
                news = [x[1] for x in cut if x[0] != minus]
                e = nominal + shift + a
                n = len(live) - delta
                best = None
                for q in range(low, n - len(olds) + 2):
                    if best is not None and abs(q - e) >= abs(best - e):
                        if q > e:
                            break
                        continue
                    at = q + delta - 1
                    if (not olds or live[at] == olds[0]) and live[at:at + len(olds)] == olds:
                        best = q
                if best is not None:
                    at = best + delta - 1
                    live[at:at + len(olds)] = news
                    delta += len(news) - len(olds)
                    low = best + len(olds)
                    shift = best - a - nominal
                    msg = f"hunk {k} ok"
                    if shift:
                        msg += f" offset {shift}"
                    if f:
                        msg += f" fuzz {f}"
                    print(msg)
                    done = True
                    break
            if not done:
                bad += 1
                print(f"hunk {k} failed")
        for i in range(len(live) - 1):
            live[i] = (live[i][0], True)
        if verb == "c":
            if live:
                disk[new] = live
            else:
                print("not created")
        elif verb == "d":
            if live or bad:
                print("not deleted")
                disk[old] = live
            else:
                disk.pop(old)
        else:
            disk.pop(old)
            disk[new] = live
    for k in sorted(disk):
        print("file", k, len(disk[k]), *(["open"] if disk[k] and not disk[k][-1][1] else []))
        for x, _ in disk[k]:
            print(x)


main()
