## Approach

1. **Read and order the log.** Read all `n` submissions. Sort them stably by time, so submissions with equal times keep their input order. Every later step then sees them in judging order.

2. **Process each submission** in that order, tracking per-team and per-problem state:
   - `CE` only makes the team and problem known. It is never an attempt.
   - For a `WA` or `OK` on a problem the team has already solved, the submission is ignored.
   - `WA` increments the team's wrong count on that problem and marks it as attempted. The problem's `tried` count goes up the first time any team attempts it.
   - `OK` marks the problem solved at that time. The team's penalty grows by `time + 20 * wrongs`, its solved count goes up, and its last time becomes this time, since times are non-decreasing. The problem's `solvers` count goes up, and the first solving team is recorded the first time this happens for the problem.

3. **Rank teams.** Sort by solved (descending), penalty, last time, then name (byte order, ascending). A team's rank is its position's first index with the same three values, plus one. This gives ranks like 1, 2, 2, 4.

4. **Build details.** For each team, list the attempted problems in name order. Solved problems print `X:+` or `X:+k`, and unsolved ones print `X:-k`. A team with none prints `-`.

5. **Print the problem table.** Every problem seen in the log, including CE-only ones, is listed in name order as `problem solvers tried first`, with `first` set to `-` when nobody solved it.

I have not compiled or run this code.

```go
package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
)

type sub struct {
	t       int
	team    string
	prob    string
	verdict string
}

type PS struct {
	wa        int
	solved    bool
	attempted bool
}

type Team struct {
	name   string
	solved int
	pen    int
	last   int
	probs  map[string]*PS
}

type Prob struct {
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
	sort.SliceStable(subs, func(a, b int) bool { return subs[a].t < subs[b].t })

	teams := make(map[string]*Team)
	probs := make(map[string]*Prob)

	for _, s := range subs {
		t, ok := teams[s.team]
		if !ok {
			t = &Team{name: s.team, probs: make(map[string]*PS)}
			teams[s.team] = t
		}
		p, ok := probs[s.prob]
		if !ok {
			p = &Prob{first: "-"}
			probs[s.prob] = p
		}
		ps, ok := t.probs[s.prob]
		if !ok {
			ps = &PS{}
			t.probs[s.prob] = ps
		}
		if s.verdict == "CE" {
			continue
		}
		if ps.solved {
			continue
		}
		if s.verdict == "WA" {
			ps.wa++
			if !ps.attempted {
				ps.attempted = true
				p.tried++
			}
		} else if s.verdict == "OK" {
			if !ps.attempted {
				ps.attempted = true
				p.tried++
			}
			ps.solved = true
			t.solved++
			t.pen += s.t + 20*ps.wa
			t.last = s.t
			p.solvers++
			if p.first == "-" {
				p.first = s.team
			}
		}
	}

	list := make([]*Team, 0, len(teams))
	for _, t := range teams {
		list = append(list, t)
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

	rank := make([]int, len(list))
	for i := range list {
		if i > 0 && list[i].solved == list[i-1].solved && list[i].pen == list[i-1].pen && list[i].last == list[i-1].last {
			rank[i] = rank[i-1]
		} else {
			rank[i] = i + 1
		}
	}

	for i, t := range list {
		names := make([]string, 0)
		for pn, ps := range t.probs {
			if ps.attempted {
				names = append(names, pn)
			}
		}
		sort.Strings(names)
		parts := make([]string, 0, len(names))
		for _, pn := range names {
			ps := t.probs[pn]
			if ps.solved {
				if ps.wa == 0 {
					parts = append(parts, pn+":+")
				} else {
					parts = append(parts, pn+":+"+strconv.Itoa(ps.wa))
				}
			} else {
				parts = append(parts, pn+":-"+strconv.Itoa(ps.wa))
			}
		}
		details := "-"
		if len(parts) > 0 {
			details = strings.Join(parts, ",")
		}
		fmt.Fprintf(writer, "%d %s %d %d %s\n", rank[i], t.name, t.solved, t.pen, details)
	}

	fmt.Fprintln(writer, "==")

	pnames := make([]string, 0, len(probs))
	for pn := range probs {
		pnames = append(pnames, pn)
	}
	sort.Strings(pnames)
	for _, pn := range pnames {
		p := probs[pn]
		fmt.Fprintf(writer, "%s %d %d %s\n", pn, p.solvers, p.tried, p.first)
	}
}
```