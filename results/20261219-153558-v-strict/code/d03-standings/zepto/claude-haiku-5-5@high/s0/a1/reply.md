```zepto
import sys


def main() -> None:
    data: list[str] = sys.stdin.read().split()
    n = int(data[0])
    times: list[int] = []
    teams_s: list[str] = []
    probs_s: list[str] = []
    verds: list[str] = []
    p = 1
    for i in range(n):
        times.append(int(data[p]))
        teams_s.append(data[p + 1])
        probs_s.append(data[p + 2])
        verds.append(data[p + 3])
        p += 4

    order: list[int] = sorted(range(n), key=lambda i: times[i] * 40000 + i)

    team_idx: dict[str, int] = {}
    team_names: list[str] = []
    team_solved: list[int] = []
    team_pen: list[int] = []
    team_last: list[int] = []
    team_probs: list[list[str]] = []

    prob_idx: dict[str, int] = {}
    prob_names: list[str] = []
    prob_solvers: list[int] = []
    prob_tried: list[int] = []
    prob_first: list[str] = []

    wa: dict[str, int] = {}
    done: dict[str, bool] = {}

    for i in order:
        t = teams_s[i]
        pr = probs_s[i]
        v = verds[i]
        tm = times[i]
        if t not in team_idx:
            team_idx[t] = len(team_names)
            team_names.append(t)
            team_solved.append(0)
            team_pen.append(0)
            team_last.append(0)
            team_probs.append([])
        if pr not in prob_idx:
            prob_idx[pr] = len(prob_names)
            prob_names.append(pr)
            prob_solvers.append(0)
            prob_tried.append(0)
            prob_first.append("-")
        if v == "CE":
            continue
        ti = team_idx[t]
        pi = prob_idx[pr]
        key = t + " " + pr
        if key not in wa:
            wa[key] = 0
            team_probs[ti].append(pr)
            prob_tried[pi] += 1
        if key in done:
            continue
        if v == "WA":
            wa[key] = wa[key] + 1
        else:
            done[key] = True
            pen = tm + 20 * wa[key]
            team_solved[ti] += 1
            team_pen[ti] += pen
            team_last[ti] = tm
            prob_solvers[pi] += 1
            if prob_first[pi] == "-":
                prob_first[pi] = t

    T = len(team_names)
    rank_order: list[int] = sorted(
        range(T),
        key=lambda i: (-team_solved[i], team_pen[i], team_last[i], team_names[i]),
    )

    out: list[str] = []
    prev_rank = 0
    prev_s = -1
    prev_p = -1
    prev_l = -1
    for k in range(T):
        ti = rank_order[k]
        s = team_solved[ti]
        pe = team_pen[ti]
        la = team_last[ti]
        if k == 0:
            rank = 1
        elif s == prev_s and pe == prev_p and la == prev_l:
            rank = prev_rank
        else:
            rank = k + 1
        prev_rank = rank
        prev_s = s
        prev_p = pe
        prev_l = la

        plist: list[str] = sorted(team_probs[ti])
        parts: list[str] = []
        for pr in plist:
            key = team_names[ti] + " " + pr
            w = wa[key]
            if key in done:
                if w == 0:
                    parts.append(pr + ":+")
                else:
                    parts.append(pr + ":+" + str(w))
            else:
                parts.append(pr + ":-" + str(w))
        details = "-"
        if len(parts) > 0:
            details = ",".join(parts)
        out.append(str(rank) + " " + team_names[ti] + " " + str(s) + " " + str(pe) + " " + details)

    out.append("==")

    porder: list[int] = sorted(range(len(prob_names)), key=lambda i: prob_names[i])
    for pi in porder:
        out.append(prob_names[pi] + " " + str(prob_solvers[pi]) + " " + str(prob_tried[pi]) + " " + prob_first[pi])

    print("\n".join(out))


main()
```