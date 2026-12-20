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
