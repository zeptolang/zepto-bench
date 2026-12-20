```zepto
import sys

def main() -> None:
    data: list[str] = sys.stdin.read().split()
    n: int = int(data[0])
    times: list[int] = []
    teams_in: list[str] = []
    probs_in: list[str] = []
    verds: list[str] = []
    for i in range(n):
        base = 1 + 4 * i
        times.append(int(data[base]))
        teams_in.append(data[base + 1])
        probs_in.append(data[base + 2])
        verds.append(data[base + 3])

    order: list[int] = sorted(range(n), key=lambda i: times[i] * 100000 + i)

    tid: dict[str, int] = {}
    names: list[str] = []
    pid: dict[str, int] = {}
    pnames: list[str] = []
    pair_id: dict[str, int] = {}
    pkeys: list[str] = []
    pair_team: list[int] = []
    pair_prob: list[int] = []
    pair_wa: list[int] = []
    pair_solved: list[bool] = []
    pair_attempted: list[bool] = []
    pair_pen: list[int] = []
    pair_time: list[int] = []
    p_solvers: list[int] = []
    p_tried: list[int] = []
    p_first: list[int] = []

    for i in order:
        t_name = teams_in[i]
        if t_name not in tid:
            tid[t_name] = len(names)
            names.append(t_name)
        t = tid[t_name]
        p_name = probs_in[i]
        if p_name not in pid:
            pid[p_name] = len(pnames)
            pnames.append(p_name)
            p_solvers.append(0)
            p_tried.append(0)
            p_first.append(-1)
        p = pid[p_name]
        key = t_name + " " + p_name
        if key not in pair_id:
            pair_id[key] = len(pair_team)
            pkeys.append(key)
            pair_team.append(t)
            pair_prob.append(p)
            pair_wa.append(0)
            pair_solved.append(False)
            pair_attempted.append(False)
            pair_pen.append(0)
            pair_time.append(0)
        k = pair_id[key]
        v = verds[i]
        if v == "CE":
            continue
        if pair_solved[k]:
            continue
        if v == "WA":
            pair_wa[k] += 1
            pair_attempted[k] = True
        else:
            pair_solved[k] = True
            pair_attempted[k] = True
            pair_time[k] = times[i]
            pair_pen[k] = times[i] + 20 * pair_wa[k]
            p_solvers[p] += 1
            if p_first[p] < 0:
                p_first[p] = t

    m = len(names)
    t_solved: list[int] = []
    t_pen: list[int] = []
    t_last: list[int] = []
    t_details: list[list[str]] = []
    for t in range(m):
        t_solved.append(0)
        t_pen.append(0)
        t_last.append(0)
        t_details.append([])

    npairs = len(pair_team)
    porder = sorted(range(npairs), key=lambda k: pkeys[k])
    for k in porder:
        if not pair_attempted[k]:
            continue
        t = pair_team[k]
        p = pair_prob[k]
        s = ""
        if pair_solved[k]:
            if pair_wa[k] == 0:
                s = pnames[p] + ":+"
            else:
                s = pnames[p] + ":+" + str(pair_wa[k])
            t_solved[t] += 1
            t_pen[t] += pair_pen[k]
            if pair_time[k] > t_last[t]:
                t_last[t] = pair_time[k]
        else:
            s = pnames[p] + ":-" + str(pair_wa[k])
        t_details[t].append(s)
        p_tried[p] += 1

    torder = sorted(range(m), key=lambda t: (-t_solved[t], t_pen[t], t_last[t], names[t]))

    out: list[str] = []
    prev_s = -1
    prev_p = -1
    prev_l = -1
    rank = 0
    for pos in range(m):
        t = torder[pos]
        if pos == 0 or t_solved[t] != prev_s or t_pen[t] != prev_p or t_last[t] != prev_l:
            rank = pos + 1
            prev_s = t_solved[t]
            prev_p = t_pen[t]
            prev_l = t_last[t]
        det = "-"
        if len(t_details[t]) > 0:
            det = ",".join(t_details[t])
        out.append(str(rank) + " " + names[t] + " " + str(t_solved[t]) + " " + str(t_pen[t]) + " " + det)

    out.append("==")

    porder2 = sorted(range(len(pnames)), key=lambda p: pnames[p])
    for p in porder2:
        first = "-"
        if p_first[p] >= 0:
            first = names[p_first[p]]
        out.append(pnames[p] + " " + str(p_solvers[p]) + " " + str(p_tried[p]) + " " + first)

    print("\n".join(out))

main()
```