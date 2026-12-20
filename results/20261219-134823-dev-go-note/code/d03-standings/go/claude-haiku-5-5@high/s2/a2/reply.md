The output was empty because of `os.Exit(0)` at the end of `main`. `os.Exit` terminates the process immediately, so the deferred `writer.Flush()` never ran and the buffered output was lost. The fix is to flush explicitly and let `main` return normally, which also exits with status 0.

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

	writer.Flush()
}
```