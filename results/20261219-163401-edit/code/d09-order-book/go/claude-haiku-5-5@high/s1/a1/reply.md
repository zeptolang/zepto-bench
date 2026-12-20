The change adds iceberg orders. Each resting order now tracks a visible quantity (`vis`) alongside its whole remaining quantity (`qty`). Each price level keeps two sums: `total` for visible quantity, used by `book`, and `full` for whole quantity, used by `fok`. Refreshing a depleted iceberg moves it to the back of its level. I traced the change request's example by hand and it produces the expected output; I have not compiled or run the program.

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

type Order struct {
	id      string
	buy     bool
	market  bool
	stop    bool
	price   int64
	trigger int64
	qty     int64
	filled  int64
	show    int64 // 0 if not an iceberg
	vis     int64 // visible quantity while in the book
	state   int
}

func idx(o *Order) int {
	if o.buy {
		return 0
	}
	return 1
}

type level struct {
	orders []*Order
	total  int64 // sum of visible quantities
	full   int64 // sum of whole remaining quantities
}

type side struct {
	prices []int64
	lv     map[int64]*level
}

var books [2]side // 0 = buy, 1 = sell
var orders = map[string]*Order{}
var pending []*Order
var trades, volume, notional, last int64
var out *bufio.Writer

func (s *side) add(o *Order) {
	l := s.lv[o.price]
	if l == nil {
		l = &level{}
		s.lv[o.price] = l
		i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= o.price })
		s.prices = append(s.prices, 0)
		copy(s.prices[i+1:], s.prices[i:])
		s.prices[i] = o.price
	}
	l.orders = append(l.orders, o)
	l.total += o.vis
	l.full += o.qty
}

func (s *side) remove(o *Order) {
	l := s.lv[o.price]
	if len(l.orders) > 0 && l.orders[0] == o {
		l.orders = l.orders[1:]
	} else {
		for i, x := range l.orders {
			if x == o {
				l.orders = append(l.orders[:i], l.orders[i+1:]...)
				break
			}
		}
	}
	l.total -= o.vis
	l.full -= o.qty
	if len(l.orders) == 0 {
		delete(s.lv, o.price)
		i := sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= o.price })
		s.prices = append(s.prices[:i], s.prices[i+1:]...)
	}
}

// setVis sets the visible quantity of an order that is about to enter the book.
func setVis(o *Order) {
	if o.show > 0 && o.show < o.qty {
		o.vis = o.show
	} else {
		o.vis = o.qty
	}
}

func accept(o *Order, p int64) bool {
	if o.market {
		return true
	}
	if o.buy {
		return p <= o.price
	}
	return p >= o.price
}

func oppBook(o *Order) *side {
	if o.buy {
		return &books[1]
	}
	return &books[0]
}

func wouldTrade(o *Order) bool {
	opp := oppBook(o)
	if len(opp.prices) == 0 {
		return false
	}
	var p int64
	if o.buy {
		p = opp.prices[0]
	} else {
		p = opp.prices[len(opp.prices)-1]
	}
	return accept(o, p)
}

func available(o *Order) int64 {
	opp := oppBook(o)
	var tot int64
	if o.buy {
		for _, p := range opp.prices {
			if !accept(o, p) {
				break
			}
			tot += opp.lv[p].full
		}
	} else {
		for i := len(opp.prices) - 1; i >= 0; i-- {
			p := opp.prices[i]
			if !accept(o, p) {
				break
			}
			tot += opp.lv[p].full
		}
	}
	return tot
}

func match(in *Order) {
	opp := oppBook(in)
	for in.qty > 0 && len(opp.prices) > 0 {
		var p int64
		if in.buy {
			p = opp.prices[0]
		} else {
			p = opp.prices[len(opp.prices)-1]
		}
		if !accept(in, p) {
			break
		}
		l := opp.lv[p]
		r := l.orders[0]
		q := in.qty
		if r.vis < q {
			q = r.vis
		}
		var bid, sid string
		if in.buy {
			bid, sid = in.id, r.id
		} else {
			bid, sid = r.id, in.id
		}
		fmt.Fprintf(out, "trade %s %s %d %d\n", bid, sid, q, p)
		in.qty -= q
		in.filled += q
		r.qty -= q
		r.filled += q
		r.vis -= q
		l.total -= q
		l.full -= q
		trades++
		volume += q
		notional += q * p
		last = p
		if r.qty == 0 {
			r.state = stFilled
			opp.remove(r)
		} else if r.vis == 0 {
			// iceberg: show again and move to the newest place
			opp.remove(r)
			setVis(r)
			opp.add(r)
		}
	}
}

func submit(id string, buy bool, qty int64, market bool, price int64, flag string, show int64) {
	o := &Order{id: id, buy: buy, market: market, price: price, qty: qty, show: show}
	if flag == "post" && wouldTrade(o) {
		fmt.Fprintf(out, "reject %s would trade\n", id)
		return
	}
	if flag == "fok" && available(o) < qty {
		fmt.Fprintf(out, "killed %s\n", id)
		o.state = stCancelled
		orders[id] = o
		return
	}
	orders[id] = o
	match(o)
	if o.qty == 0 {
		o.state = stFilled
		return
	}
	if market || flag == "ioc" {
		fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
		o.state = stCancelled
		return
	}
	setVis(o)
	books[idx(o)].add(o)
	o.state = stOpen
	fmt.Fprintf(out, "open %s %d\n", id, o.qty)
}

func removePending(o *Order) {
	for i, x := range pending {
		if x == o {
			pending = append(pending[:i], pending[i+1:]...)
			return
		}
	}
}

func cancelOrder(o *Order) {
	if o.state == stOpen {
		books[idx(o)].remove(o)
	} else {
		removePending(o)
	}
	o.state = stCancelled
	fmt.Fprintf(out, "cancelled %s %d\n", o.id, o.qty)
}

func runStops() {
	for {
		idxFound := -1
		if trades > 0 {
			for i, o := range pending {
				if (o.buy && last >= o.trigger) || (!o.buy && last <= o.trigger) {
					idxFound = i
					break
				}
			}
		}
		if idxFound < 0 {
			return
		}
		o := pending[idxFound]
		pending = append(pending[:idxFound], pending[idxFound+1:]...)
		fmt.Fprintf(out, "triggered %s\n", o.id)
		o.market = true
		o.stop = false
		match(o)
		if o.qty > 0 {
			fmt.Fprintf(out, "expired %s %d\n", o.id, o.qty)
			o.state = stCancelled
		} else {
			o.state = stFilled
		}
	}
}

func printBook(n int) {
	sl := &books[1]
	if len(sl.prices) == 0 {
		fmt.Fprintf(out, "S -\n")
	} else {
		cnt := n
		if cnt > len(sl.prices) {
			cnt = len(sl.prices)
		}
		for i := cnt - 1; i >= 0; i-- {
			p := sl.prices[i]
			l := sl.lv[p]
			fmt.Fprintf(out, "S %d %d %d\n", p, l.total, len(l.orders))
		}
	}
	bb := &books[0]
	if len(bb.prices) == 0 {
		fmt.Fprintf(out, "B -\n")
	} else {
		cnt := n
		if cnt > len(bb.prices) {
			cnt = len(bb.prices)
		}
		for i := len(bb.prices) - 1; i >= len(bb.prices)-cnt; i-- {
			p := bb.prices[i]
			l := bb.lv[p]
			fmt.Fprintf(out, "B %d %d %d\n", p, l.total, len(l.orders))
		}
	}
}

func printStats() {
	if trades == 0 {
		fmt.Fprintf(out, "trades 0 volume 0 notional 0 last - vwap -\n")
		return
	}
	num := big.NewInt(notional)
	num.Mul(num, big.NewInt(20000))
	num.Add(num, big.NewInt(volume))
	den := big.NewInt(2 * volume)
	q := new(big.Int).Quo(num, den)
	ip := new(big.Int)
	fp := new(big.Int)
	ip.QuoRem(q, big.NewInt(10000), fp)
	fmt.Fprintf(out, "trades %d volume %d notional %d last %d vwap %s.%04d\n",
		trades, volume, notional, last, ip.String(), fp.Int64())
}

func atoi(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func reject(id, reason string) {
	fmt.Fprintf(out, "reject %s %s\n", id, reason)
}

func process(f []string) {
	if len(f) == 0 {
		return
	}
	switch f[0] {
	case "buy", "sell":
		if len(f) < 4 {
			return
		}
		id := f[1]
		if _, ok := orders[id]; ok {
			reject(id, "duplicate")
			return
		}
		qty := atoi(f[2])
		buy := f[0] == "buy"
		if f[3] == "market" {
			submit(id, buy, qty, true, 0, "", 0)
		} else {
			price := atoi(f[3])
			flag := ""
			var show int64
			if len(f) > 4 {
				if f[4] == "show" && len(f) > 5 {
					show = atoi(f[5])
				} else {
					flag = f[4]
				}
			}
			submit(id, buy, qty, false, price, flag, show)
		}
	case "stopbuy", "stopsell":
		if len(f) < 4 {
			return
		}
		id := f[1]
		if _, ok := orders[id]; ok {
			reject(id, "duplicate")
			return
		}
		o := &Order{
			id:      id,
			buy:     f[0] == "stopbuy",
			stop:    true,
			qty:     atoi(f[2]),
			trigger: atoi(f[3]),
			state:   stPending,
		}
		orders[id] = o
		pending = append(pending, o)
		fmt.Fprintf(out, "pending %s\n", id)
	case "cancel":
		if len(f) < 2 {
			return
		}
		o := orders[f[1]]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			reject(f[1], "not active")
			return
		}
		cancelOrder(o)
	case "reduce":
		if len(f) < 3 {
			return
		}
		o := orders[f[1]]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			reject(f[1], "not active")
			return
		}
		q := atoi(f[2])
		if q >= o.qty {
			cancelOrder(o)
			return
		}
		if o.state == stOpen {
			newQty := o.qty - q
			newVis := o.vis
			if newVis > newQty {
				newVis = newQty
			}
			l := books[idx(o)].lv[o.price]
			l.total -= o.vis - newVis
			l.full -= q
			o.vis = newVis
			o.qty = newQty
		} else {
			o.qty -= q
		}
		fmt.Fprintf(out, "reduced %s %d\n", o.id, o.qty)
	case "reprice":
		if len(f) < 3 {
			return
		}
		o := orders[f[1]]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			reject(f[1], "not active")
			return
		}
		if o.state == stPending {
			reject(f[1], "is a stop")
			return
		}
		books[idx(o)].remove(o)
		o.price = atoi(f[2])
		match(o)
		if o.qty == 0 {
			o.state = stFilled
		} else {
			setVis(o)
			books[idx(o)].add(o)
			o.state = stOpen
			fmt.Fprintf(out, "open %s %d\n", o.id, o.qty)
		}
	case "order":
		if len(f) < 2 {
			return
		}
		o := orders[f[1]]
		if o == nil {
			reject(f[1], "unknown")
			return
		}
		var r int64
		if o.state == stOpen || o.state == stPending {
			r = o.qty
		}
		fmt.Fprintf(out, "order %s %s filled %d remaining %d\n", o.id, stateNames[o.state], o.filled, r)
	case "book":
		if len(f) < 2 {
			return
		}
		printBook(int(atoi(f[1])))
	case "stats":
		printStats()
	}
}

func main() {
	books[0].lv = make(map[int64]*level)
	books[1].lv = make(map[int64]*level)
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	sc := bufio.NewScanner(os.Stdin)
	sc.Buffer(make([]byte, 1<<16), 1<<20)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		f := strings.Fields(line)
		process(f)
		runStops()
	}
	out.Flush()
	os.Exit(0)
}
```