# Binary trie over bit strings; validation with regular expressions.
import re
import sys

ADDR = r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})"


def bits_of(text):
    m = re.fullmatch(ADDR, text)
    if not m or max(map(int, m.groups())) > 255:
        return None
    return "".join(format(int(g), "08b") for g in m.groups())


def net_of(text):
    m = re.fullmatch(r"([^/]*)/([0-9]+)", text)
    if not m:
        return "bad network", None
    b = bits_of(m.group(1))
    if b is None:
        return "bad address", None
    if not re.fullmatch(r"[12]?[0-9]|3[0-2]", m.group(2)):
        return "bad length", None
    n = int(m.group(2))
    if "1" in b[n:]:
        return "host bits set", None
    return None, b[:n]


def name(prefix):
    b = prefix.ljust(32, "0")
    return ".".join(str(int(b[i:i + 8], 2)) for i in (0, 8, 16, 24)) + "/" + str(len(prefix))


root = [None, None, None]  # zero-child, one-child, hop


def node(prefix, create):
    cur = root
    for ch in prefix:
        k = int(ch)
        if cur[k] is None:
            if not create:
                return None
            cur[k] = [None, None, None]
        cur = cur[k]
    return cur


def walk(cur, prefix, acc):
    # preorder = address ascending, shorter first
    if cur is None:
        return
    if cur[2] is not None:
        acc.append(name(prefix) + " " + cur[2])
    walk(cur[0], prefix + "0", acc)
    walk(cur[1], prefix + "1", acc)


for line in sys.stdin.read().splitlines():
    t = line.split(" ")
    if t[0] == "list":
        acc = []
        walk(root, "", acc)
        for x in acc:
            print(x)
        print("total", len(acc))
    elif t[0] == "get":
        b = bits_of(t[1])
        if b is None:
            print("bad address")
            continue
        best = None
        cur = root
        for i in range(33):
            if cur[2] is not None:
                best = name(b[:i]) + " " + cur[2]
            if i == 32 or cur[int(b[i])] is None:
                break
            cur = cur[int(b[i])]
        print(best or "unreachable")
    else:
        err, p = net_of(t[1])
        if err:
            print(err)
            continue
        nd = node(p, t[0] == "add")
        if t[0] == "add":
            if nd[2] is not None:
                print("replaced", nd[2])
            nd[2] = t[2]
        elif nd is None or nd[2] is None:
            print("no route")
        elif t[0] == "del":
            nd[2] = None
        elif len(p) == 32:
            print("cannot split")
        else:
            hop, nd[2] = nd[2], None
            for ch in "01":
                half = node(p + ch, True)
                if half[2] is None:
                    half[2] = hop
