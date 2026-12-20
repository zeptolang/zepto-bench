## Approach

1. **Read input** with a buffered reader. Each submission keeps its input index.
2. **Sort by time, stable.** Judging order is time, with ties kept in input order, so a stable sort by time gives the judging order.
3. **Process submissions in judged order.** For each (team, problem):
   - `CE` creates the team and problem entries but is not an attempt.
   - Once a problem is solved, later submissions are ignored.
   - `WA` increments the team's wrong-attempt count on that problem and marks it attempted.
   - `OK` solves the problem. The penalty is `time + 20 * wa`, the team's solved count increases, and its last time is the max of its solving times. The problem's solver count increases, and the first solver is recorded if none is yet.
   - Each problem also tracks how many teams attempted it (`tried`).
4. **Sort teams** by solved (desc), penalty (asc), last time (asc), then name (byte order). Ranks come from comparing each team with the previous one: equal keys share a rank, and otherwise the rank is the 1-based position.
5. **Output** each team's line with its details (problems with a counted attempt, sorted by name), then `==`, then the problem summary sorted by name.

<br>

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

type pstate struct {
	wa        int
	solved    bool
	attempted bool
}

type team struct {
	name   string
	probs  map[string]*pstate
	solved int
	pen    int
	last   int
}

type pinfo struct {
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
	probs := make(map[string]*pinfo)

	for _, s := range subs {
		tm, ok := teams[s.team]
		if !ok {
			tm = &team{name: s.team, probs: make(map[string]*pstate)}
			teams[s.team] = tm
		}
		pi, ok := probs[s.prob]
		if !ok {
			pi = &pinfo{}
			probs[s.prob] = pi
		}
		pr, ok := tm.probs[s.prob]
		if !ok {
			pr = &pstate{}
			tm.probs[s.prob] = pr
		}
		if s.verdict == "CE" {
			continue
		}
		if pr.solved {
			continue
		}
		if !pr.attempted {
			pr.attempted = true
			pi.tried++
		}
		if s.verdict == "WA" {
			pr.wa++
		} else if s.verdict == "OK" {
			pr.solved = true
			tm.solved++
			tm.pen += s.t + 20*pr.wa
			if s.t > tm.last {
				tm.last = s.t
			}
			pi.solvers++
			if pi.first == "" {
				pi.first = s.team
			}
		}
	}

	tlist := make([]*team, 0, len(teams))
	for _, tm := range teams {
		tlist = append(tlist, tm)
	}
	sort.Slice(tlist, func(a, b int) bool {
		x, y := tlist[a], tlist[b]
		if x.solved != y.solved {
			return x.solved > y.solved
		}
		if x.pen != y.pen {
			return x.pen < y.pen
		}
		if x.last != y.last {
			return x.last < y.last
		}
		return x.name < y.name
	})

	rank := 0
	for i, tm := range tlist {
		if i == 0 {
			rank = 1
		} else {
			p := tlist[i-1]
			if p.solved != tm.solved || p.pen != tm.pen || p.last != tm.last {
				rank = i + 1
			}
		}
		// details
		keys := make([]string, 0, len(tm.probs))
		for k, v := range tm.probs {
			if v.attempted {
				keys = append(keys, k)
			}
		}
		sort.Strings(keys)
		parts := make([]string, 0, len(keys))
		for _, k := range keys {
			v := tm.probs[k]
			if v.solved {
				if v.wa == 0 {
					parts = append(parts, k+":+")
				} else {
					parts = append(parts, fmt.Sprintf("%s:+%d", k, v.wa))
				}
			} else {
				parts = append(parts, fmt.Sprintf("%s:-%d", k, v.wa))
			}
		}
		det := "-"
		if len(parts) > 0 {
			det = strings.Join(parts, ",")
		}
		fmt.Fprintf(writer, "%d %s %d %d %s\n", rank, tm.name, tm.solved, tm.pen, det)
	}

	fmt.Fprintln(writer, "==")

	pkeys := make([]string, 0, len(probs))
	for k := range probs {
		pkeys = append(pkeys, k)
	}
	sort.Strings(pkeys)
	for _, k := range pkeys {
		pi := probs[k]
		first := pi.first
		if first == "" {
			first = "-"
		}
		fmt.Fprintf(writer, "%s %d %d %s\n", k, pi.solvers, pi.tried, first)
	}
}
```