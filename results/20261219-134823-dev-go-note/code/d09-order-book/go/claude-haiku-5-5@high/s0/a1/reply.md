## Approach

- **Book:** each side keeps a sorted slice of distinct price levels plus a map from price to a level. Each level holds a FIFO `container/list` of orders and a running total quantity. The best bid is the last price and the best ask is the first, so matching, `book N`, and the FOK availability check all work directly on these slices.
- **Matching:** `execute` repeatedly takes the best opposite level while it is acceptable to the incoming order. It trades the front order at the resting price and detaches fully filled orders.
- **Commands:** each command is handled as specified. A rejected order is never registered, so its id stays unused. Killed, ioc and market leftovers are registered as `cancelled`.
- **Stops:** after every input line, the first triggerable pending stop in entry order is executed as a market order, and this repeats until none is triggerable.
- **VWAP:** computed with `math/big` as `floor((2·X·10000 + V) / (2V))`, which gives round-half-up to four decimals without overflow.

I traced the sample input by hand and the output matches, including the `reprice` and `stats` lines. The program has not been compiled or run.

```go
package main

import (
	"bufio"
	"container/list"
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

type Order struct {
	id      string
	buy     bool
	market  bool
	stop    bool
	price   int64
	trigger int64
	qty     int64
	filled  int64
	state   int
	elem    *list.Element
	level   *Level
}

type Level struct {
	price int64
	q     *list.List
	qty   int64
}

type Side struct {
	buy    bool
	prices []int64
	lv     map[int64]*Level
}

func newSide(buy bool) *Side {
	return &Side{buy: buy, lv: map[int64]*Level{}}
}

func (s *Side) best() *Level {
	if len(s.prices) == 0 {
		return nil
	}
	if s.buy {
		return s.lv[s.prices[len(s.prices)-1]]
	}
	return s.lv[s.prices[0]]
}

func (s *Side) add(o *Order) {
	lev := s.lv[o.price]
	if lev == nil {
		lev = &Level{price: o.price, q: list.New()}
		s.lv[o.price] = lev
		p := o.price
		i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
		s.prices = append(s.prices, 0)
		copy(s.prices[i+1:], s.prices[i:])
		s.prices[i] = p
	}
	o.elem = lev.q.PushBack(o)
	o.level = lev
	lev.qty += o.qty
}

func (s *Side) detach(o *Order) {
	lev := o.level
	lev.q.Remove(o.elem)
	lev.qty -= o.qty
	o.elem = nil
	o.level = nil
	if lev.q.Len() == 0 {
		delete(s.lv, lev.price)
		p := lev.price
		i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
		s.prices = append(s.prices[:i], s.prices[i+1:]...)
	}
}

var (
	out       *bufio.Writer
	buySide   *Side
	sellSide  *Side
	orders    = map[string]*Order{}
	pending   []*Order
	hasLast   bool
	last      int64
	tradeCnt  int64
	volume    int64
	notional  int64
)

func atoi(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func oppSide(o *Order) *Side {
	if o.buy {
		return sellSide
	}
	return buySide
}

func ownSide(o *Order) *Side {
	if o.buy {
		return buySide
	}
	return sellSide
}

func acceptable(o *Order, p int64) bool {
	if o.market {
		return true
	}
	if o.buy {
		return p <= o.price
	}
	return p >= o.price
}

func hasAcceptable(o *Order) bool {
	lev := oppSide(o).best()
	return lev != nil && acceptable(o, lev.price)
}

func available(o *Order) int64 {
	opp := oppSide(o)
	var sum int64
	if o.buy {
		for i := 0; i < len(opp.prices); i++ {
			p := opp.prices[i]
			if !acceptable(o, p) {
				break
			}
			sum += opp.lv[p].qty
		}
	} else {
		for i := len(opp.prices) - 1; i >= 0; i-- {
			p := opp.prices[i]
			if !acceptable(o, p) {
				break
			}
			sum += opp.lv[p].qty
		}
	}
	return sum
}

func execute(o *Order) {
	opp := oppSide(o)
	for o.qty > 0 {
		lev := opp.best()
		if lev == nil || !acceptable(o, lev.price) {
			break
		}
		front := lev.q.Front().Value.(*Order)
		q := o.qty
		if front.qty < q {
			q = front.qty
		}
		var b, s string
		if o.buy {
			b, s = o.id, front.id
		} else {
			b, s = front.id, o.id
		}
		fmt.Fprintf(out, "trade %s %s %d %d\n", b, s, q, lev.price)
		o.qty -= q
		o.filled += q
		front.qty -= q
		front.filled += q
		lev.qty -= q
		tradeCnt++
		volume += q
		notional += q * lev.price
		last = lev.price
		hasLast = true
		if front.qty == 0 {
			front.state = stFilled
			opp.detach(front)
		}
	}
}

func stName(s int) string {
	switch s {
	case stOpen:
		return "open"
	case stPending:
		return "pending"
	case stFilled:
		return "filled"
	}
	return "cancelled"
}

func isActive(o *Order) bool {
	return o != nil && (o.state == stOpen || o.state == stPending)
}

func removePending(o *Order) {
	for i, p := range pending {
		if p == o {
			pending = append(pending[:i], pending[i+1:]...)
			return
		}
	}
}

func cancelOrder(o *Order) {
	rem := o.qty
	if o.state == stOpen {
		ownSide(o).detach(o)
	} else {
		removePending(o)
	}
	o.state = stCancelled
	fmt.Fprintf(out, "cancelled %s %d\n", o.id, rem)
}

func cmdLimit(t []string, buy bool) {
	id := t[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	qty := atoi(t[2])
	o := &Order{id: id, buy: buy, qty: qty, state: stOpen}
	flag := ""
	if t[3] == "market" {
		o.market = true
	} else {
		o.price = atoi(t[3])
		if len(t) >= 5 {
			flag = t[4]
		}
	}
	if flag == "post" && hasAcceptable(o) {
		fmt.Fprintf(out, "reject %s would trade\n", id)
		return
	}
	orders[id] = o
	if flag == "fok" && available(o) < o.qty {
		o.state = stCancelled
		fmt.Fprintf(out, "killed %s\n", id)
		return
	}
	execute(o)
	if o.qty == 0 {
		o.state = stFilled
		return
	}
	if !o.market && (flag == "" || flag == "post") {
		o.state = stOpen
		ownSide(o).add(o)
		fmt.Fprintf(out, "open %s %d\n", id, o.qty)
	} else {
		o.state = stCancelled
		fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
	}
}

func cmdStop(t []string, buy bool) {
	id := t[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	o := &Order{id: id, buy: buy, qty: atoi(t[2]), stop: true, trigger: atoi(t[3]), state: stPending}
	orders[id] = o
	pending = append(pending, o)
	fmt.Fprintf(out, "pending %s\n", id)
}

func processStops() {
	for {
		idx := -1
		for i, o := range pending {
			if hasLast && ((o.buy && last >= o.trigger) || (!o.buy && last <= o.trigger)) {
				idx = i
				break
			}
		}
		if idx < 0 {
			return
		}
		o := pending[idx]
		pending = append(pending[:idx], pending[idx+1:]...)
		fmt.Fprintf(out, "triggered %s\n", o.id)
		o.market = true
		execute(o)
		if o.qty == 0 {
			o.state = stFilled
		} else {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", o.id, o.qty)
		}
	}
}

func cmdReduce(t []string) {
	id := t[1]
	o := orders[id]
	if !isActive(o) {
		fmt.Fprintf(out, "reject %s not active\n", id)
		return
	}
	q := atoi(t[2])
	if q >= o.qty {
		cancelOrder(o)
		return
	}
	if o.state == stOpen {
		o.level.qty -= q
	}
	o.qty -= q
	fmt.Fprintf(out, "reduced %s %d\n", id, o.qty)
}

func cmdReprice(t []string) {
	id := t[1]
	o := orders[id]
	if !isActive(o) {
		fmt.Fprintf(out, "reject %s not active\n", id)
		return
	}
	if o.state == stPending {
		fmt.Fprintf(out, "reject %s is a stop\n", id)
		return
	}
	ownSide(o).detach(o)
	o.price = atoi(t[2])
	execute(o)
	if o.qty == 0 {
		o.state = stFilled
		return
	}
	o.state = stOpen
	ownSide(o).add(o)
	fmt.Fprintf(out, "open %s %d\n", id, o.qty)
}

func cmdOrder(id string) {
	o := orders[id]
	if o == nil {
		fmt.Fprintf(out, "reject %s unknown\n", id)
		return
	}
	var r int64
	if o.state == stOpen || o.state == stPending {
		r = o.qty
	}
	fmt.Fprintf(out, "order %s %s filled %d remaining %d\n", id, stName(o.state), o.filled, r)
}

func printBook(n int) {
	s := sellSide
	k := n
	if len(s.prices) < k {
		k = len(s.prices)
	}
	if k == 0 {
		fmt.Fprintln(out, "S -")
	} else {
		for i := k - 1; i >= 0; i-- {
			lev := s.lv[s.prices[i]]
			fmt.Fprintf(out, "S %d %d %d\n", lev.price, lev.qty, lev.q.Len())
		}
	}
	b := buySide
	m := len(b.prices)
	if m == 0 {
		fmt.Fprintln(out, "B -")
	} else {
		lo := m - n
		if lo < 0 {
			lo = 0
		}
		for i := m - 1; i >= lo; i-- {
			lev := b.lv[b.prices[i]]
			fmt.Fprintf(out, "B %d %d %d\n", lev.price, lev.qty, lev.q.Len())
		}
	}
}

func printStats() {
	if tradeCnt == 0 {
		fmt.Fprintln(out, "trades 0 volume 0 notional 0 last - vwap -")
		return
	}
	num := new(big.Int).Mul(big.NewInt(notional), big.NewInt(10000))
	num.Mul(num, big.NewInt(2))
	num.Add(num, big.NewInt(volume))
	den := new(big.Int).Mul(big.NewInt(volume), big.NewInt(2))
	r := new(big.Int).Quo(num, den)
	ip := new(big.Int)
	fr := new(big.Int)
	ip.QuoRem(r, big.NewInt(10000), fr)
	vwap := fmt.Sprintf("%s.%04d", ip.String(), fr.Int64())
	fmt.Fprintf(out, "trades %d volume %d notional %d last %d vwap %s\n", tradeCnt, volume, notional, last, vwap)
}

func dispatch(t []string) {
	switch t[0] {
	case "buy":
		cmdLimit(t, true)
	case "sell":
		cmdLimit(t, false)
	case "stopbuy":
		cmdStop(t, true)
	case "stopsell":
		cmdStop(t, false)
	case "cancel":
		o := orders[t[1]]
		if !isActive(o) {
			fmt.Fprintf(out, "reject %s not active\n", t[1])
			return
		}
		cancelOrder(o)
	case "reduce":
		cmdReduce(t)
	case "reprice":
		cmdReprice(t)
	case "order":
		cmdOrder(t[1])
	case "book":
		printBook(int(atoi(t[1])))
	case "stats":
		printStats()
	}
}

func main() {
	buySide = newSide(true)
	sellSide = newSide(false)
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		t := strings.Fields(sc.Text())
		if len(t) == 0 {
			continue
		}
		dispatch(t)
		processStops()
	}
	out.Flush()
}
```