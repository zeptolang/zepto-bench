## Approach

1. **Read and order the log.** Parse all submissions, then stable-sort them by time. Stability keeps equal-time submissions in input order, which matches the judging rule.

2. **Process submissions in judged order.** For each (team, problem) pair, track:
   - `wa`: the number of counted `WA`s so far.
   - `solved`, `solveTime`: whether and when the problem was solved.
   - `counted`: whether the pair has at least one counted attempt (a `WA` or `OK` made before solving).

   Per verdict:
   - `CE` only registers the team and problem as present.
   - `WA` before solving increments `wa` and marks the pair as attempted.
   - `OK` before solving marks the pair solved, adds `time + 20*wa` to the team's penalty, increments the solved count, and updates the team's last time. It also updates the problem's solver count, and records the first solver when the count goes from 0 to 1.
   - Anything after a solve is ignored.

   Per problem, the tried count increases the first time a team gets a counted attempt on it.

3. **Rank teams.** Sort by solved (descending), penalty (ascending), last time (ascending), then name (byte order). A team shares the previous rank when the first three keys match; otherwise its rank is its 1-based position.

4. **Output.**
   - For each team, list problems with a counted attempt, sorted by name. Solved problems print `X:+` or `X:+k`; unsolved ones print `X:-k`. An empty list prints `-`.
   - Print `==`.
   - For each problem in the log, sorted by name, print solvers, tried, and the first solver (or `-`).

Checking against the example: blue solves B at 30 and A at 40 (its later `WA` and `CE` are ignored), giving 2 solved and penalty 70. Red's A has one `WA` before its solve at 50, giving penalty 70, and B is unsolved with two `WA`s. Green has only a `CE`, so it has 0 solved and details `-`. Problem A has 2 solvers, 2 tried, first blue. Problem B has 1 solver, 2 tried, first blue. This matches the expected output.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strings"
)

type sub struct {
	t       int
	team    string
	prob    string
	verdict string
}

type pst struct {
	wa      int
	solved  bool
	counted bool
}

type team struct {
	name   string
	solved int
	pen    int
	last   int
	probs  map[string]*pst
}

type prob struct {
	solvers int
	tried   int
	first   string
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	var n int
	fmt.Fscan(reader, &n)
	subs := make([]sub, n)
	for i := 0; i < n; i++ {
		fmt.Fscan(reader, &subs[i].t, &subs[i].team, &subs[i].prob, &subs[i].verdict)
	}
	sort.SliceStable(subs, func(a, b int) bool {
		return subs[a].t < subs[b].t
	})

	teams := make(map[string]*team)
	probs := make(map[string]*prob)

	getTeam := func(name string) *team {
		tm, ok := teams[name]
		if !ok {
			tm = &team{name: name, probs: make(map[string]*pst)}
			teams[name] = tm
		}
		return tm
	}
	getProb := func(name string) *prob {
		p, ok := probs[name]
		if !ok {
			p = &prob{}
			probs[name] = p
		}
		return p
	}

	for _, s := range subs {
		tm := getTeam(s.team)
		pr := getProb(s.prob)
		ps, ok := tm.probs[s.prob]
		if !ok {
			ps = &pst{}
			tm.probs[s.prob] = ps
		}
		switch s.verdict {
		case "CE":
			// only registers presence
		case "WA":
			if !ps.solved {
				ps.wa++
				if !ps.counted {
					ps.counted = true
					pr.tried++
				}
			}
		case "OK":
			if !ps.solved {
				if !ps.counted {
					ps.counted = true
					pr.tried++
				}
				ps.solved = true
				tm.solved++
				tm.pen += s.t + 20*ps.wa
				if s.t > tm.last {
					tm.last = s.t
				}
				pr.solvers++
				if pr.solvers == 1 {
					pr.first = s.team
				}
			}
		}
	}

	teamList := make([]*team, 0, len(teams))
	for _, tm := range teams {
		teamList = append(teamList, tm)
	}
	sort.Slice(teamList, func(i, j int) bool {
		a, b := teamList[i], teamList[j]
		if a.solved != b.solved {
			return a.solved > b.solved
		}
		if a.pen != b.pen {
			return a.pen < b.pen
		}
		if a.last != b.last {
			return a.last < b.last
		}
		return a.name < b.name
	})

	rank := make([]int, len(teamList))
	for i, tm := range teamList {
		if i > 0 {
			p := teamList[i-1]
			if p.solved == tm.solved && p.pen == tm.pen && p.last == tm.last {
				rank[i] = rank[i-1]
				continue
			}
		}
		rank[i] = i + 1
	}

	for i, tm := range teamList {
		names := make([]string, 0, len(tm.probs))
		for pn, ps := range tm.probs {
			if ps.counted {
				names = append(names, pn)
			}
		}
		sort.Strings(names)
		parts := make([]string, 0, len(names))
		for _, pn := range names {
			ps := tm.probs[pn]
			if ps.solved {
				if ps.wa == 0 {
					parts = append(parts, pn+":+")
				} else {
					parts = append(parts, fmt.Sprintf("%s:+%d", pn, ps.wa))
				}
			} else {
				parts = append(parts, fmt.Sprintf("%s:-%d", pn, ps.wa))
			}
		}
		details := "-"
		if len(parts) > 0 {
			details = strings.Join(parts, ",")
		}
		fmt.Fprintf(writer, "%d %s %d %d %s\n", rank[i], tm.name, tm.solved, tm.pen, details)
	}

	fmt.Fprintln(writer, "==")

	pnames := make([]string, 0, len(probs))
	for pn := range probs {
		pnames = append(pnames, pn)
	}
	sort.Strings(pnames)
	for _, pn := range pnames {
		p := probs[pn]
		first := "-"
		if p.solvers > 0 {
			first = p.first
		}
		fmt.Fprintf(writer, "%s %d %d %s\n", pn, p.solvers, p.tried, first)
	}
	os.Exit(0)
}
```