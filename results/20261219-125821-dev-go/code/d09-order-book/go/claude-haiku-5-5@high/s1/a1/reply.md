```go
package main

import (
	"bufio"
	"fmt"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	stOpen = iota
	stPending
	stFilled
	stCancelled
)

var stateNames = [...]string{"open", "pending", "filled", "cancelled"}

type level struct {
	price      int64
	head, tail *order
	total      int64
	count      int64
}

type order struct {
	id         string
	side       int // 0 buy, 1 sell
	price      int64
	qty        int64
	filled     int64
	state      int
	trigger    int64
	prev, next *order
	lvl        *level
}

type bookSide struct {
	buy    bool
	prices []int64 // ascending
	levels map[int64]*level
}

var (
	sides    [2]*bookSide
	orders   = map[string]*order{}
	pend     []*order
	nTrades  int64
	volume   int64
	notional int64
	last     int64
	out      *bufio.Writer
)

func (s *bookSide) best() *level {
	if len(s.prices) == 0 {
		return nil
	}
	if s.buy {
		return s.levels[s.prices[len(s.prices)-1]]
	}
	return s.levels[s.prices[0]]
}

func (s *bookSide) insertLevel(p int64) *level {
	l := &level{price: p}
	s.levels[p] = l
	i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
	s.prices = append(s.prices, 0)
	copy(s.prices[i+1:], s.prices[i:])
	s.prices[i] = p
	return l
}

func (s *bookSide) removeLevel(p int64) {
	delete(s.levels, p)
	i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
	if i < len(s.prices) && s.prices[i] == p {
		s.prices = append(s.prices[:i], s.prices[i+1:]...)
	}
}

func addToBook(o *order) {
	s := sides[o.side]
	l := s.levels[o.price]
	if l == nil {
		l = s.insertLevel(o.price)
	}
	o.lvl = l
	o.prev = l.tail
	o.next = nil
	if l.tail != nil {
		l.tail.next = o
	} else {
		l.head = o
	}
	l.tail = o
	l.total += o.qty
	l.count++
}

func unlink(o *order) {
	l := o.lvl
	if o.prev != nil {
		o.prev.next = o.next
	} else {
		l.head = o.next
	}
	if o.next != nil {
		o.next.prev = o.prev
	} else {
		l.tail = o.prev
	}
	l.count--
	o.prev, o.next = nil, nil
	o.lvl = nil
	if l.count == 0 {
		sides[o.side].removeLevel(l.price)
	}
}

func removeFromBook(o *order) {
	o.lvl.total -= o.qty
	unlink(o)
}

func recordTrade(q, p int64) {
	nTrades++
	volume += q
	notional += q * p
	last = p
}

// acceptable: whether a resting price is acceptable to an incoming order on side
func acceptable(side int, bestPrice, limit int64) bool {
	if side == 0 {
		return bestPrice <= limit
	}
	return bestPrice >= limit
}

// match executes incoming order o against the opposite side.
func match(o *order, limited bool, limit int64) {
	opp := sides[1-o.side]
	for o.qty > 0 {
		l := opp.best()
		if l == nil {
			return
		}
		if limited && !acceptable(o.side, l.price, limit) {
			return
		}
		b := l.head
		t := o.qty
		if b.qty < t {
			t = b.qty
		}
		if o.side == 0 {
			fmt.Fprintf(out, "trade %s %s %d %d\n", o.id, b.id, t, l.price)
		} else {
			fmt.Fprintf(out, "trade %s %s %d %d\n", b.id, o.id, t, l.price)
		}
		recordTrade(t, l.price)
		o.qty -= t
		o.filled += t
		b.qty -= t
		b.filled += t
		l.total -= t
		if b.qty == 0 {
			b.state = stFilled
			unlink(b)
		}
	}
}

func wouldTrade(side int, price int64) bool {
	l := sides[1-side].best()
	return l != nil && acceptable(side, l.price, price)
}

func available(side int, limit, need int64) int64 {
	s := sides[1-side]
	var sum int64
	if side == 0 {
		for _, p := range s.prices {
			if p > limit {
				break
			}
			sum += s.levels[p].total
			if sum >= need {
				break
			}
		}
	} else {
		for i := len(s.prices) - 1; i >= 0; i-- {
			p := s.prices[i]
			if p < limit {
				break
			}
			sum += s.levels[p].total
			if sum >= need {
				break
			}
		}
	}
	return sum
}

func removePending(o *order) {
	for i, x := range pend {
		if x == o {
			pend = append(pend[:i], pend[i+1:]...)
			return
		}
	}
}

func runTriggers() {
	for {
		idx := -1
		if nTrades > 0 {
			for i, o := range pend {
				if (o.side == 0 && last >= o.trigger) || (o.side == 1 && last <= o.trigger) {
					idx = i
					break
				}
			}
		}
		if idx < 0 {
			return
		}
		o := pend[idx]
		pend = append(pend[:idx], pend[idx+1:]...)
		fmt.Fprintf(out, "triggered %s\n", o.id)
		match(o, false, 0)
		if o.qty == 0 {
			o.state = stFilled
		} else {
			fmt.Fprintf(out, "expired %s %d\n", o.id, o.qty)
			o.state = stCancelled
		}
	}
}

func parseInt(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func handleOrder(f []string) {
	side := 1
	if f[0] == "buy" {
		side = 0
	}
	id := f[1]
	qty := parseInt(f[2])
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	o := &order{id: id, side: side, qty: qty, state: stOpen}
	if f[3] == "market" {
		orders[id] = o
		match(o, false, 0)
		if o.qty > 0 {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
		} else {
			o.state = stFilled
		}
		return
	}
	price := parseInt(f[3])
	flag := ""
	if len(f) > 4 {
		flag = f[4]
	}
	o.price = price
	if flag == "post" && wouldTrade(side, price) {
		fmt.Fprintf(out, "reject %s would trade\n", id)
		return
	}
	orders[id] = o
	if flag == "fok" && available(side, price, qty) < qty {
		o.state = stCancelled
		fmt.Fprintf(out, "killed %s\n", id)
		return
	}
	match(o, true, price)
	if o.qty > 0 {
		if flag == "" || flag == "post" {
			o.state = stOpen
			addToBook(o)
			fmt.Fprintf(out, "open %s %d\n", id, o.qty)
		} else {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
		}
	} else {
		o.state = stFilled
	}
}

func handleStop(f []string) {
	side := 1
	if f[0] == "stopbuy" {
		side = 0
	}
	id := f[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	o := &order{id: id, side: side, qty: parseInt(f[2]), trigger: parseInt(f[3]), state: stPending}
	orders[id] = o
	pend = append(pend, o)
	fmt.Fprintf(out, "pending %s\n", id)
}

func cancelOrder(o *order) {
	if o.state == stOpen {
		removeFromBook(o)
	} else {
		removePending(o)
	}
	o.state = stCancelled
	fmt.Fprintf(out, "cancelled %s %d\n", o.id, o.qty)
}

func printBook(n int) {
	s := sides[1]
	k := n
	if len(s.prices) < k {
		k = len(s.prices)
	}
	if k == 0 {
		fmt.Fprintln(out, "S -")
	} else {
		for i := k - 1; i >= 0; i-- {
			l := s.levels[s.prices[i]]
			fmt.Fprintf(out, "S %d %d %d\n", l.price, l.total, l.count)
		}
	}
	b := sides[0]
	k = n
	if len(b.prices) < k {
		k = len(b.prices)
	}
	if k == 0 {
		fmt.Fprintln(out, "B -")
	} else {
		for i := len(b.prices) - 1; i >= len(b.prices)-k; i-- {
			l := b.levels[b.prices[i]]
			fmt.Fprintf(out, "B %d %d %d\n", l.price, l.total, l.count)
		}
	}
}

func printStats() {
	if nTrades == 0 {
		fmt.Fprintln(out, "trades 0 volume 0 notional 0 last - vwap -")
		return
	}
	// q = round(10000*X/V), half up
	num := new(big.Int).Mul(big.NewInt(notional), big.NewInt(20000))
	num.Add(num, big.NewInt(volume))
	den := new(big.Int).Mul(big.NewInt(volume), big.NewInt(2))
	q := new(big.Int).Quo(num, den)
	ip := new(big.Int).Quo(q, big.NewInt(10000))
	fp := new(big.Int).Rem(q, big.NewInt(10000))
	vwap := fmt.Sprintf("%s.%04d", ip.String(), fp.Int64())
	fmt.Fprintf(out, "trades %d volume %d notional %d last %d vwap %s\n", nTrades, volume, notional, last, vwap)
}

func handle(f []string) {
	switch f[0] {
	case "buy", "sell":
		handleOrder(f)
	case "stopbuy", "stopsell":
		handleStop(f)
	case "cancel":
		id := f[1]
		o, ok := orders[id]
		if !ok || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		cancelOrder(o)
	case "reduce":
		id := f[1]
		q := parseInt(f[2])
		o, ok := orders[id]
		if !ok || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		if q >= o.qty {
			cancelOrder(o)
			return
		}
		if o.state == stOpen {
			o.lvl.total -= q
		}
		o.qty -= q
		fmt.Fprintf(out, "reduced %s %d\n", id, o.qty)
	case "reprice":
		id := f[1]
		p := parseInt(f[2])
		o, ok := orders[id]
		if !ok || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		if o.state == stPending {
			fmt.Fprintf(out, "reject %s is a stop\n", id)
			return
		}
		removeFromBook(o)
		o.price = p
		match(o, true, p)
		if o.qty > 0 {
			o.state = stOpen
			addToBook(o)
			fmt.Fprintf(out, "open %s %d\n", id, o.qty)
		} else {
			o.state = stFilled
		}
	case "order":
		id := f[1]
		o, ok := orders[id]
		if !ok {
			fmt.Fprintf(out, "reject %s unknown\n", id)
			return
		}
		var rem int64
		if o.state == stOpen || o.state == stPending {
			rem = o.qty
		}
		fmt.Fprintf(out, "order %s %s filled %d remaining %d\n", id, stateNames[o.state], o.filled, rem)
	case "book":
		n, _ := strconv.Atoi(f[1])
		printBook(n)
	case "stats":
		printStats()
	}
}

func newSide(buy bool) *bookSide {
	return &bookSide{buy: buy, levels: map[int64]*level{}}
}

func main() {
	sides[0] = newSide(true)
	sides[1] = newSide(false)
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()

	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		handle(f)
		runTriggers()
	}
	out.Flush()
	os.Exit(0)
}
```