import sys
from collections import Counter


def simplify(addr: str):
    local, domain = addr.lower().split("@")
    local = local.split("+")[0]
    if domain == "mail.example":
        local = local.replace(".", "")
    return domain, local


def ranges(nums) -> str:
    parts = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            parts.append(f"{nums[i]}-{nums[j]}")
        else:
            parts.extend(str(x) for x in nums[i:j + 1])
        i = j + 1
    return ",".join(parts)


def solve(data: str) -> str:
    lines = data.split("\n")
    n = int(lines[0])
    parent = list(range(n + 1))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    names = [""]
    mails = [[]]
    owner = {}
    for i in range(1, n + 1):
        name, _, rest = lines[i].partition(":")
        names.append(name)
        ms = [simplify(a) for a in rest.replace(",", " ").split()]
        mails.append(ms)
        for m in ms:
            if m in owner:
                a, b = find(owner[m]), find(i)
                parent[max(a, b)] = min(a, b)
            else:
                owner[m] = i
    groups = {}
    for i in range(1, n + 1):
        groups.setdefault(find(i), []).append(i)
    out = []
    for root, recs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        counts = Counter(names[i] for i in recs)
        name = min(counts, key=lambda s: (-counts[s], -len(s), s))
        ms = sorted({m for i in recs for m in mails[i]})
        out.append(f"{name} [{ranges(recs)}]")
        out.append("  " + (" ".join(f"{l}@{d}" for d, l in ms) or "-"))
    out.append(f"{len(groups)} persons")
    return "".join(x + "\n" for x in out)


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
