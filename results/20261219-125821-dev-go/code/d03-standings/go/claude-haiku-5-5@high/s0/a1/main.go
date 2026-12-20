package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
	"strings"
)

type PS struct {
	solved  bool
	wa      int
	counted bool
}

type Team struct {
	name   string
	solved int
	pen    int
	last   int
	probs  map[string]*PS
}

type Prob struct {
	name    string
	solvers int
	tried   int
	first   string
}

type Sub struct {
	t       int
	team    string
	problem string
	verdict string
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	writer := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer writer.Flush()

	var n int
	fmt.Fscan(reader, &n)
	subs := make([]Sub, n)
	for i := 0; i < n; i++ {
		fmt.Fscan(reader, &subs[i].t, &subs[i].team, &subs[i].problem, &subs[i].verdict)
	}
	sort.SliceStable(subs, func(a, b int) bool { return subs[a].t < subs[b].t })

	teams := map[string]*Team{}
	probs := map[string]*Prob{}

	for _, s := range subs {
		tm, ok := teams[s.team]
		if !ok {
			tm = &Team{name: s.team, probs: map[string]*PS{}}
			teams[s.team] = tm
		}
		pr, ok := probs[s.problem]
		if !ok {
			pr = &Prob{name: s.problem}
			probs[s.problem] = pr
		}
		if s.verdict == "CE" {
			if _, ok := tm.probs[s.problem]; !ok {
				tm.probs[s.problem] = &PS{}
			}
			continue
		}
		ps, ok := tm.probs[s.problem]
		if !ok {
			ps = &PS{}
			tm.probs[s.problem] = ps
		}
		if ps.solved {
			continue
		}
		if !ps.counted {
			ps.counted = true
			pr.tried++
		}
		if s.verdict == "OK" {
			ps.solved = true
			tm.solved++
			tm.pen += s.t + 20*ps.wa
			if s.t > tm.last {
				tm.last = s.t
			}
			pr.solvers++
			if pr.first == "" {
				pr.first = s.team
			}
		} else if s.verdict == "WA" {
			ps.wa++
		}
	}

	tlist := make([]*Team, 0, len(teams))
	for _, t := range teams {
		tlist = append(tlist, t)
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

	rank := make([]int, len(tlist))
	for i := range tlist {
		if i > 0 && tlist[i].solved == tlist[i-1].solved && tlist[i].pen == tlist[i-1].pen && tlist[i].last == tlist[i-1].last {
			rank[i] = rank[i-1]
		} else {
			rank[i] = i + 1
		}
	}

	for i, tm := range tlist {
		names := make([]string, 0, len(tm.probs))
		for p, ps := range tm.probs {
			if ps.counted {
				names = append(names, p)
			}
		}
		sort.Strings(names)
		parts := make([]string, 0, len(names))
		for _, p := range names {
			ps := tm.probs[p]
			if ps.solved {
				if ps.wa == 0 {
					parts = append(parts, p+":+")
				} else {
					parts = append(parts, fmt.Sprintf("%s:+%d", p, ps.wa))
				}
			} else {
				parts = append(parts, fmt.Sprintf("%s:-%d", p, ps.wa))
			}
		}
		det := "-"
		if len(parts) > 0 {
			det = strings.Join(parts, ",")
		}
		fmt.Fprintf(writer, "%d %s %d %d %s\n", rank[i], tm.name, tm.solved, tm.pen, det)
	}
	fmt.Fprintln(writer, "==")

	pnames := make([]string, 0, len(probs))
	for p := range probs {
		pnames = append(pnames, p)
	}
	sort.Strings(pnames)
	for _, p := range pnames {
		pr := probs[p]
		first := pr.first
		if first == "" {
			first = "-"
		}
		fmt.Fprintf(writer, "%s %d %d %s\n", pr.name, pr.solvers, pr.tried, first)
	}
}
