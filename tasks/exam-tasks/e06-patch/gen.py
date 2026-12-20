import difflib
import random

WORDS = "alpha beta gamma delta if else return { } -- ++ @@ x=1 y=2 loop end begin".split()


def text(r, n, rich):
    vocab = WORDS if rich < 2 else WORDS + [f"v{i}" for i in range(rich)]
    return [" ".join(r.choice(vocab) for _ in range(r.randint(0 if r.random() < 0.1 else 1, 3))) for _ in range(n)]


def edit(r, lines, k, rich):
    lines = list(lines)
    for _ in range(k):
        i = r.randint(0, len(lines))
        c = r.random()
        if c < 0.4:
            lines[i:i] = text(r, r.randint(1, 3), rich)
        elif c < 0.7:
            del lines[i:i + r.randint(1, 3)]
        else:
            lines[i:i + 1] = text(r, 1, rich)
    return lines


def diff(a, b, old, new, ctx, r):
    rows = [x for x in difflib.unified_diff(a, b, old, new, n=ctx, lineterm="")]
    rows = [x.replace("\t", "") for x in rows]
    out = []
    for x in rows:
        if x.startswith("@@ ") and r.random() < 0.3:
            x += r.choice([" def f():", " ", " @@ -1 +1 @@"])
        out.append(x)
    if out and r.random() < 0.4:
        out = [f"diff --git {old} {new}", "index 123..456 100644"] + out
    return out


def scenario(r, nfiles, size, edits, drift, rich, ctx=3, reverse=False):
    names = [f"{r.choice(['src', 'doc', 'A'])}/f{i}.txt" for i in range(nfiles)]
    base = {x: text(r, r.randint(size // 2, size), rich) for x in names}
    disk = {}
    patch = []
    for i, x in enumerate(names):
        a = base[x]
        k = r.random()
        if k < 0.1:
            part = diff(a, [], "a/" + x, "/dev/null", ctx, r)
            after = None
        elif k < 0.2:
            part = diff([], a, "/dev/null", "b/" + x, ctx, r)
            after = a
            a = None
        else:
            b = edit(r, a, edits, rich)
            to = x if k < 0.85 else x + ".new"
            part = diff(a, b, "a/" + x, "b/" + to, ctx, r)
            after = b
            if not part:
                continue
            if to != x:
                if reverse:
                    disk[to] = edit(r, after, drift, rich)
                else:
                    disk[x] = edit(r, a, drift, rich)
                patch += part
                continue
        patch += part
        src = after if reverse else a
        if src is not None and r.random() < 0.95:
            disk[x] = edit(r, src, drift, rich)
        elif src is None and r.random() < 0.2:
            disk[x] = ["in the way"]
    rows = []
    for x in disk:
        rows += [f"file {x} {len(disk[x])}"] + disk[x]
    return rows, "patch reverse" if reverse else "patch", patch


def join(s):
    rows, mode, patch = s
    return "\n".join(rows + [mode] + patch) + "\n"


def cases() -> list[str]:
    r = random.Random(7106)
    cs = [
        "patch\n",
        "file b 0\nfile a 2\n\nx\npatch reverse\n",
        # ties go to the smaller line, the place must be after the previous hunk, repeated lines
        "file t 12\na\nb\na\nb\na\nb\na\nb\na\nb\na\nb\npatch\n--- t\n+++ t\n@@ -4 +4 @@\n-a\n+A\n@@ -4 +4 @@\n-a\n+A\n@@ -1 +1 @@\n-b\n+B\n@@ -100,1 +1,1 @@\n-b\n+B\n@@ -1 +1 @@\n-a\n+never\n@@ -1,0 +1 @@\n+end\n",
        # fuzz: context only at one end, everything removable, insertions
        "file t 6\n1\n2\n3\n4\n5\n6\nfile e 0\npatch\n--- t\n+++ t\n@@ -1,4 +1,5 @@\n x\n 2\n+new\n y\n z\n@@ -5,2 +6,2 @@\n 5\n-7\n+8\n@@ -5,3 +6,4 @@\n p\n q\n r\n+tail\n--- e\n+++ e\n@@ -9,2 +9,3 @@\n a\n+only\n b\n@@ -0,0 +1 @@\n+more\n@@ -1,3 +1,4 @@\n a\n b\n c\n+x\n",
        # create, delete and rename in all outcomes; two sections for one file
        "file a 1\nq\nfile b 2\nq\nw\nfile c 1\nz\npatch\n--- a\n+++ /dev/null\n@@ -1 +0,0 @@\n-q\n--- b\n+++ /dev/null\n@@ -1 +0,0 @@\n-q\n--- c\n+++ /dev/null\n@@ -1 +0,0 @@\n-q\n--- /dev/null\n+++ b/a\n@@ -1 +1 @@\n-q\n+r\n--- /dev/null\n+++ b/a\n@@ -0,0 +1 @@\n+r\n--- /dev/null\n+++ b/a\n@@ -0,0 +1 @@\n+r\n--- a/a\n+++ b/c\n@@ -1 +1 @@\n-r\n+s\n--- a/a\n+++ b/d\n@@ -1 +1 @@\n-r\n+s\n@@ -1 +1 @@\n-r\n+s\n--- a/a\n+++ b/c\n@@ -1 +1 @@\n-r\n+s\n--- d\n+++ d\n@@ -1 +0,0 @@\n-s\n--- a/d\n+++ /dev/null\n@@ -0,0 +1 @@\n+s\n",
    ]
    # malformed patches: one changed, removed or doubled line each
    good = scenario(r, 3, 12, 4, 0, 0)
    cs.append("file x 1\npatch\npatch\n--- x\n+++ x\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n \n")
    cs.append("file x 1\n1\npatch\n--- x\n+++ x\n@@ -1 +1 @@\n--- x\n+++ x\n@@ -01 +1 @@\n-a\n+b\n")
    cs.append("file x 1\n1\npatch\ndiff x\n--- x\n+++ x\n@@ -1 +1 @@\n-1\n+2\nindex 5\n@@ -1 +1 @@\n-1\n+2\n")
    cs.append(join(good) + "diff at the end\n")
    cs.append(join(scenario(r, 4, 20, 4, 2, 0)))
    cs.append(join(scenario(r, 8, 40, 5, 5, 0)))
    cs.append(join(scenario(r, 8, 40, 5, 5, 40, reverse=True)))
    cs.append(join(scenario(r, 30, 60, 6, 6, 0, ctx=2, reverse=True)))
    cs.append(join(scenario(r, 40, 80, 8, 10, 15, ctx=3)))
    cs.append(join(scenario(r, 3, 3000, 300, 60, 400)))
    # far offsets with many almost equal lines
    rows = ["x" if i % 50 else f"mark {i}" for i in range(6000)]
    patch = ["--- big", "+++ big"]
    for i in range(0, 6000, 100):
        patch += [f"@@ -{max(1, (i * 37) % 6000)},2 +{i + 1},2 @@", f"-mark {i}", "+MARK", " x"]
    cs.append("\n".join(["file big 6000"] + rows + ["patch"] + patch) + "\n")
    return cs
