# Graph view: BFS over records through an address index.
import sys
from collections import defaultdict


def norm(a):
    at = a.index("@")
    loc, dom = a[:at].lower(), a[at + 1:].lower()
    plus = loc.find("+")
    if plus >= 0:
        loc = loc[:plus]
    if dom == "mail.example":
        loc = "".join(c for c in loc if c != ".")
    return loc + "@" + dom


text = sys.stdin.read().split("\n")
n = int(text[0])
recs = []
index = defaultdict(list)
for i in range(n):
    name, rest = text[i + 1].split(":", 1)
    ms = [norm(x) for x in rest.strip().split(", ")] if rest.strip() else []
    recs.append((name, ms))
    for m in ms:
        index[m].append(i)
seen = [False] * n
used = set()
people = []
for s in range(n):
    if seen[s]:
        continue
    seen[s] = True
    comp, addrs, k = [s], [], 0
    while k < len(comp):
        for m in recs[comp[k]][1]:
            if m not in used:
                used.add(m)
                addrs.append(m)
                for j in index[m]:
                    if not seen[j]:
                        seen[j] = True
                        comp.append(j)
        k += 1
    people.append((sorted(comp), addrs))
people.sort(key=lambda p: len(p[0]), reverse=True)  # stable: smallest record first
for comp, addrs in people:
    tally = defaultdict(int)
    for i in comp:
        tally[recs[i][0]] += 1
    top = max(tally.values())
    cand = [x for x in tally if tally[x] == top]
    longest = max(map(len, cand))
    name = sorted(x for x in cand if len(x) == longest)[0]
    pieces = []
    member = set(comp)
    for i in comp:
        left, right = i - 1 in member, i + 1 in member
        if left and right:
            if pieces[-1] != "-":
                pieces.append("-")
        elif left and pieces[-1] == "-":
            pieces[-1] = pieces.pop(-2) + "-" + str(i + 1)
        else:
            pieces.append(str(i + 1))
    print(f"{name} [{','.join(pieces)}]")
    addrs.sort(key=lambda a: a.split("@")[::-1])
    print("  " + (" ".join(addrs) if addrs else "-"))
print(len(people), "persons")
