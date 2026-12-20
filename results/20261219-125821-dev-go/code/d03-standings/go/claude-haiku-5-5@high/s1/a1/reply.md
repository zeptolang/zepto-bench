## Approach

1. **Read and sort.** Read all `n` submissions, then stable-sort them by time. This keeps input order for equal times, so judging order is correct.

2. **Process each submission in judged order.**
   - Every submission registers its team and problem as appearing in the log.
   - `CE` is never a counted attempt, so it does nothing else.
   - For `OK` or `WA`, mark the team's problem as attempted (incrementing the problem's "tried" count the first time). Ignore it if the problem is already solved.
   - A `WA` on an unsolved problem increments that problem's WA counter.
   - An `OK` solves the problem. Its penalty is the solve time plus 20 per prior WA. The team's solved count, penalty and last time update. The problem's solver count increases, and the first solver is recorded if none exists yet.

3. **Standings.** Sort teams by solved count (descending), penalty (ascending), last time (ascending), then name (byte order). Teams equal in the first three keys share a rank. Since equal teams are contiguous after sorting, each team's rank is its index plus one, or the rank of the team above it when they tie.

4. **Details.** For each team, list its attempted problems sorted by name. A solved problem shows `X:+` or `X:+k`. An unsolved one shows `X:-k`. If there are none, print `-`.

5. **Problem table.** For every problem seen in the log (including CE-only ones), print the solver count, tried count and first solver (or `-`), sorted by name.

I checked this by hand against the example: blue gets 2 solved and penalty 70, red gets 1 solved and penalty 70, green gets 0, and the problem lines `A 2 2 blue` and `B 1 2 blue` match.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strings"
)

type ps struct {
	attempted bool
	solved    bool
	wa        int
	st        int
}

type team struct {
	name   string
	solved int
	pen    int
	last   int
	probs  map[string]*ps
}

type sub struct {
	t       int
	team    string
	prob    string
	verdict string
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
	sort.SliceStable(subs, func(a, b int) bool { return subs[a].t < subs[b].t })

	teams := map[string]*team{}
	pSeen := map[string]bool{}
	pSolvers := map[string]int{}
	pTried := map[string]int{}
	pFirst := map[string]string{}

	getTeam := func(name string) *team {
		tm, ok := teams[name]
		if !ok {
			tm = &team{name: name, probs: map[string]*ps{}}
			teams[name] = tm
		}
		return tm
	}

	for _, s := range subs {
		tm := getTeam(s.team)
		pSeen[s.prob] = true
		if s.verdict == "CE" {
			continue
		}
		st, ok := tm.probs[s.prob]
		if !ok {
			st = &ps{}
			tm.probs[s.prob] = st
		}
		if st.solved {
			continue
		}
		if !st.attempted {
			st.attempted = true
			pTried[s.prob]++
		}
		if s.verdict == "WA" {
			st.wa++
		} else if s.verdict == "OK" {
			st.solved = true
			st.st = s.t
			tm.solved++
			tm.pen += s.t + 20*st.wa
			if s.t > tm.last {
				tm.last = s.t
			}
			if pSolvers[s.prob] == 0 {
				pFirst[s.prob] = s.team
			}
			pSolvers[s.prob]++
		}
	}

	list := make([]*team, 0, len(teams))
	for _, tm := range teams {
		list = append(list, tm)
	}
	sort.Slice(list, func(i, j int) bool {
		a, b := list[i], list[j]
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

	rank := 0
	for i, tm := range list {
		if i == 0 || !(list[i-1].solved == tm.solved && list[i-1].pen == tm.pen && list[i-1].last == tm.last) {
			rank = i + 1
		}
		names := make([]string, 0, len(tm.probs))
		for p, st := range tm.probs {
			if st.attempted {
				names = append(names, p)
			}
		}
		sort.Strings(names)
		parts := make([]string, 0, len(names))
		for _, p := range names {
			st := tm.probs[p]
			if st.solved {
				if st.wa == 0 {
					parts = append(parts, p+":+")
				} else {
					parts = append(parts, fmt.Sprintf("%s:+%d", p, st.wa))
				}
			} else {
				parts = append(parts, fmt.Sprintf("%s:-%d", p, st.wa))
			}
		}
		det := "-"
		if len(parts) > 0 {
			det = strings.Join(parts, ",")
		}
		fmt.Fprintf(writer, "%d %s %d %d %s\n", rank, tm.name, tm.solved, tm.pen, det)
	}
	fmt.Fprintln(writer, "==")

	probs := make([]string, 0, len(pSeen))
	for p := range pSeen {
		probs = append(probs, p)
	}
	sort.Strings(probs)
	for _, p := range probs {
		first := "-"
		if pSolvers[p] > 0 {
			first = pFirst[p]
		}
		fmt.Fprintf(writer, "%s %d %d %s\n", p, pSolvers[p], pTried[p], first)
	}
}
```