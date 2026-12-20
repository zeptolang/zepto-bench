This change adds iceberg orders. Each order now tracks its visible quantity, and each price level tracks both visible and total remaining quantity. Matching, refresh-and-requeue after a visible slice is exhausted, `fok` availability, `reduce`, `reprice`, and `book` all follow the new rules. I traced the change request's example by hand and it produces the expected output.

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
	rem     int64
	vis     int64
	show    int64
	price   int64
	market  bool
	stop    bool
	trigger int64
	state   int
	filled  int64
	elem    *list.Element
}

type Level struct {
	price int64
	q     *list.List
	qty   int64 // visible quantity sum
	tot   int64 // total remaining quantity sum
}

type Side struct {
	levels map[int64]*Level
	prices []int64
}

var (
	buySide    = &Side{levels: map[int64]*Level{}}
	sellSide   = &Side{levels: map[int64]*Level{}}
	orders     = map[string]*Order{}
	pending    = list.New()
	tradeCount int64
	volume     int64
	notional   = new(big.Int)
	lastPrice  int64
	hasTrade   bool
	out        *bufio.Writer
)

func sideOf(buy bool) *Side {
	if buy {
		return buySide
	}
	return sellSide
}

func oppSide(buy bool) *Side { return sideOf(!buy) }

func pInt(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func visOf(o *Order) int64 {
	if o.show == 0 || o.rem < o.show {
		return o.rem
	}
	return o.show
}

func (s *Side) insertPrice(p int64) {
	i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
	s.prices = append(s.prices, 0)
	copy(s.prices[i+1:], s.prices[i:])
	s.prices[i] = p
}

func (s *Side) removePrice(p int64) {
	i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
	s.prices = append(s.prices[:i], s.prices[i+1:]...)
}

func (s *Side) addOrder(o *Order) {
	lvl := s.levels[o.price]
	if lvl == nil {
		lvl = &Level{price: o.price, q: list.New()}
		s.levels[o.price] = lvl
		s.insertPrice(o.price)
	}
	o.vis = visOf(o)
	o.elem = lvl.q.PushBack(o)
	lvl.qty += o.vis
	lvl.tot += o.rem
	o.state = stOpen
}

func (s *Side) removeOrder(o *Order) {
	lvl := s.levels[o.price]
	lvl.q.Remove(o.elem)
	o.elem = nil
	lvl.qty -= o.vis
	lvl.tot -= o.rem
	o.vis = 0
	if lvl.q.Len() == 0 {
		delete(s.levels, o.price)
		s.removePrice(o.price)
	}
}

func (o *Order) acceptable(p int64) bool {
	if o.market {
		return true
	}
	if o.buy {
		return p <= o.price
	}
	return p >= o.price
}

func match(o *Order) {
	for o.rem > 0 {
		s := oppSide(o.buy)
		n := len(s.prices)
		if n == 0 {
			return
		}
		var p int64
		if o.buy {
			p = s.prices[0]
		} else {
			p = s.prices[n-1]
		}
		if !o.acceptable(p) {
			return
		}
		lvl := s.levels[p]
		e := lvl.q.Front()
		r := e.Value.(*Order)
		q := o.rem
		if r.vis < q {
			q = r.vis
		}
		buyID, sellID := o.id, r.id
		if !o.buy {
			buyID, sellID = r.id, o.id
		}
		fmt.Fprintf(out, "trade %s %s %d %d\n", buyID, sellID, q, p)
		o.rem -= q
		o.filled += q
		r.rem -= q
		r.filled += q
		r.vis -= q
		lvl.qty -= q
		lvl.tot -= q
		tradeCount++
		volume += q
		notional.Add(notional, new(big.Int).Mul(big.NewInt(q), big.NewInt(p)))
		lastPrice = p
		hasTrade = true
		if r.rem == 0 {
			lvl.q.Remove(e)
			r.elem = nil
			r.state = stFilled
			if lvl.q.Len() == 0 {
				delete(s.levels, p)
				s.removePrice(p)
			}
		} else if r.vis == 0 {
			r.vis = visOf(r)
			lvl.qty += r.vis
			lvl.q.MoveToBack(e)
		}
	}
}

func handleLimit(f []string) {
	buy := f[0] == "buy"
	id := f[1]
	qty := pInt(f[2])
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	o := &Order{id: id, buy: buy, rem: qty}
	flag := ""
	if f[3] == "market" {
		o.market = true
	} else {
		o.price = pInt(f[3])
		if len(f) > 4 {
			if f[4] == "show" {
				if len(f) > 5 {
					o.show = pInt(f[5])
				}
			} else {
				flag = f[4]
			}
		}
	}
	opp := oppSide(buy)
	n := len(opp.prices)
	if flag == "post" && !o.market && n > 0 {
		var p int64
		if buy {
			p = opp.prices[0]
		} else {
			p = opp.prices[n-1]
		}
		if o.acceptable(p) {
			fmt.Fprintf(out, "reject %s would trade\n", id)
			return
		}
	}
	orders[id] = o
	if flag == "fok" {
		var avail int64
		for k := 0; k < n; k++ {
			var p int64
			if buy {
				p = opp.prices[k]
			} else {
				p = opp.prices[n-1-k]
			}
			if !o.acceptable(p) {
				break
			}
			avail += opp.levels[p].tot
		}
		if avail < qty {
			o.state = stCancelled
			fmt.Fprintf(out, "killed %s\n", id)
			return
		}
	}
	match(o)
	if o.rem == 0 {
		o.state = stFilled
		return
	}
	if !o.market && (flag == "" || flag == "post") {
		sideOf(buy).addOrder(o)
		fmt.Fprintf(out, "open %s %d\n", id, o.rem)
		return
	}
	o.state = stCancelled
	fmt.Fprintf(out, "expired %s %d\n", id, o.rem)
}

func handleStop(f []string) {
	id := f[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	buy := f[0] == "stopbuy"
	o := &Order{id: id, buy: buy, rem: pInt(f[2]), stop: true, trigger: pInt(f[3]), state: stPending}
	orders[id] = o
	o.elem = pending.PushBack(o)
	fmt.Fprintf(out, "pending %s\n", id)
}

func cancelOrder(o *Order) {
	rem := o.rem
	if o.state == stOpen {
		sideOf(o.buy).removeOrder(o)
	} else {
		pending.Remove(o.elem)
		o.elem = nil
	}
	o.state = stCancelled
	fmt.Fprintf(out, "cancelled %s %d\n", o.id, rem)
}

func active(o *Order) bool {
	return o != nil && (o.state == stOpen || o.state == stPending)
}

func handleCancel(f []string) {
	o := orders[f[1]]
	if !active(o) {
		fmt.Fprintf(out, "reject %s not active\n", f[1])
		return
	}
	cancelOrder(o)
}

func handleReduce(f []string) {
	o := orders[f[1]]
	if !active(o) {
		fmt.Fprintf(out, "reject %s not active\n", f[1])
		return
	}
	q := pInt(f[2])
	if q >= o.rem {
		cancelOrder(o)
		return
	}
	if o.state == stOpen {
		lvl := sideOf(o.buy).levels[o.price]
		hidden := o.rem - o.vis
		o.rem -= q
		if q > hidden {
			dv := q - hidden
			o.vis -= dv
			lvl.qty -= dv
		}
		lvl.tot -= q
	} else {
		o.rem -= q
	}
	fmt.Fprintf(out, "reduced %s %d\n", o.id, o.rem)
}

func handleReprice(f []string) {
	o := orders[f[1]]
	if !active(o) {
		fmt.Fprintf(out, "reject %s not active\n", f[1])
		return
	}
	if o.state == stPending {
		fmt.Fprintf(out, "reject %s is a stop\n", f[1])
		return
	}
	sd := sideOf(o.buy)
	sd.removeOrder(o)
	o.price = pInt(f[2])
	match(o)
	if o.rem == 0 {
		o.state = stFilled
		return
	}
	sd.addOrder(o)
	fmt.Fprintf(out, "open %s %d\n", o.id, o.rem)
}

func handleOrder(f []string) {
	o := orders[f[1]]
	if o == nil {
		fmt.Fprintf(out, "reject %s unknown\n", f[1])
		return
	}
	state := ""
	switch o.state {
	case stOpen:
		state = "open"
	case stPending:
		state = "pending"
	case stFilled:
		state = "filled"
	case stCancelled:
		state = "cancelled"
	}
	var r int64
	if o.state == stOpen || o.state == stPending {
		r = o.rem
	}
	fmt.Fprintf(out, "order %s %s filled %d remaining %d\n", o.id, state, o.filled, r)
}

func handleBook(f []string) {
	n := int(pInt(f[1]))
	s := sellSide
	if len(s.prices) == 0 {
		fmt.Fprintln(out, "S -")
	} else {
		k := n
		if k > len(s.prices) {
			k = len(s.prices)
		}
		for i := k - 1; i >= 0; i-- {
			lvl := s.levels[s.prices[i]]
			fmt.Fprintf(out, "S %d %d %d\n", lvl.price, lvl.qty, lvl.q.Len())
		}
	}
	b := buySide
	if len(b.prices) == 0 {
		fmt.Fprintln(out, "B -")
	} else {
		k := n
		if k > len(b.prices) {
			k = len(b.prices)
		}
		for i := len(b.prices) - 1; i >= len(b.prices)-k; i-- {
			lvl := b.levels[b.prices[i]]
			fmt.Fprintf(out, "B %d %d %d\n", lvl.price, lvl.qty, lvl.q.Len())
		}
	}
}

func handleStats() {
	if tradeCount == 0 {
		fmt.Fprintln(out, "trades 0 volume 0 notional 0 last - vwap -")
		return
	}
	big10000 := big.NewInt(10000)
	num := new(big.Int).Mul(notional, big10000)
	t := new(big.Int).Mul(num, big.NewInt(2))
	t.Add(t, big.NewInt(volume))
	den := big.NewInt(2 * volume)
	r := new(big.Int).Quo(t, den)
	ip := new(big.Int)
	fp := new(big.Int)
	ip.QuoRem(r, big10000, fp)
	fmt.Fprintf(out, "trades %d volume %d notional %s last %d vwap %s.%04d\n",
		tradeCount, volume, notional.String(), lastPrice, ip.String(), fp.Int64())
}

func runStops() {
	for hasTrade {
		var found *list.Element
		for e := pending.Front(); e != nil; e = e.Next() {
			o := e.Value.(*Order)
			if (o.buy && lastPrice >= o.trigger) || (!o.buy && lastPrice <= o.trigger) {
				found = e
				break
			}
		}
		if found == nil {
			return
		}
		o := found.Value.(*Order)
		pending.Remove(found)
		o.elem = nil
		fmt.Fprintf(out, "triggered %s\n", o.id)
		o.market = true
		match(o)
		if o.rem > 0 {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", o.id, o.rem)
		} else {
			o.state = stFilled
		}
	}
}

func process(f []string) {
	switch f[0] {
	case "buy", "sell":
		handleLimit(f)
	case "stopbuy", "stopsell":
		handleStop(f)
	case "cancel":
		handleCancel(f)
	case "reduce":
		handleReduce(f)
	case "reprice":
		handleReprice(f)
	case "order":
		handleOrder(f)
	case "book":
		handleBook(f)
	case "stats":
		handleStats()
	}
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 0 {
			continue
		}
		process(f)
		runStops()
	}
	out.Flush()
}
```