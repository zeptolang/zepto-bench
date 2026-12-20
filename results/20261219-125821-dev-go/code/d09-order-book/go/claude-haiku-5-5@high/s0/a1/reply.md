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

type Level struct {
	price int64
	qty   int64
	count int
	head  *Order
	tail  *Order
	book  *Side
}

type Side struct {
	levels map[int64]*Level
	prices []int64
}

const (
	stOpen = iota
	stPending
	stFilled
	stCancelled
)

type Order struct {
	id      string
	side    byte
	market  bool
	stop    bool
	price   int64
	trigger int64
	qty     int64
	filled  int64
	state   int
	lev     *Level
	prev    *Order
	next    *Order
}

var (
	buyBook  *Side
	sellBook *Side
	orders   = map[string]*Order{}
	pending  []*Order
	trades   int64
	volume   int64
	notional int64
	latest   int64
	hasLatest bool
	dirty    bool
	out      *bufio.Writer
)

func sideOf(c byte) *Side {
	if c == 'B' {
		return buyBook
	}
	return sellBook
}

func (s *Side) searchPrice(p int64) int {
	return sort.Search(len(s.prices), func(i int) bool { return s.prices[i] >= p })
}

func (s *Side) insertPrice(p int64) {
	i := s.searchPrice(p)
	s.prices = append(s.prices, 0)
	copy(s.prices[i+1:], s.prices[i:])
	s.prices[i] = p
}

func (s *Side) removePrice(p int64) {
	i := s.searchPrice(p)
	s.prices = append(s.prices[:i], s.prices[i+1:]...)
}

func (s *Side) getLevel(p int64) *Level {
	if l, ok := s.levels[p]; ok {
		return l
	}
	l := &Level{price: p, book: s}
	s.levels[p] = l
	s.insertPrice(p)
	return l
}

func addOrder(o *Order) {
	lev := sideOf(o.side).getLevel(o.price)
	o.lev = lev
	o.state = stOpen
	o.prev = lev.tail
	o.next = nil
	if lev.tail != nil {
		lev.tail.next = o
	} else {
		lev.head = o
	}
	lev.tail = o
	lev.qty += o.qty
	lev.count++
}

func detach(o *Order) {
	lev := o.lev
	s := lev.book
	if o.prev != nil {
		o.prev.next = o.next
	} else {
		lev.head = o.next
	}
	if o.next != nil {
		o.next.prev = o.prev
	} else {
		lev.tail = o.prev
	}
	o.prev, o.next = nil, nil
	lev.count--
	if lev.count == 0 {
		delete(s.levels, lev.price)
		s.removePrice(lev.price)
	}
	o.lev = nil
}

func bestLevel(opp *Side, buyInc bool) *Level {
	n := len(opp.prices)
	if n == 0 {
		return nil
	}
	var p int64
	if buyInc {
		p = opp.prices[0]
	} else {
		p = opp.prices[n-1]
	}
	return opp.levels[p]
}

func acceptable(buyInc bool, limit int64, p int64) bool {
	if buyInc {
		return p <= limit
	}
	return p >= limit
}

func match(inc *Order) {
	buyInc := inc.side == 'B'
	opp := sellBook
	if !buyInc {
		opp = buyBook
	}
	for inc.qty > 0 {
		lev := bestLevel(opp, buyInc)
		if lev == nil {
			break
		}
		if !inc.market && !acceptable(buyInc, inc.price, lev.price) {
			break
		}
		r := lev.head
		q := inc.qty
		if r.qty < q {
			q = r.qty
		}
		var bid, sid string
		if buyInc {
			bid = inc.id
			sid = r.id
		} else {
			bid = r.id
			sid = inc.id
		}
		fmt.Fprintf(out, "trade %s %s %d %d\n", bid, sid, q, lev.price)
		inc.qty -= q
		inc.filled += q
		r.qty -= q
		r.filled += q
		lev.qty -= q
		latest = lev.price
		hasLatest = true
		trades++
		volume += q
		notional += q * lev.price
		dirty = true
		if r.qty == 0 {
			detach(r)
			r.state = stFilled
		}
	}
}

func sumAvailable(opp *Side, buyInc bool, limit int64, need int64) int64 {
	var total int64
	if buyInc {
		for _, p := range opp.prices {
			if p > limit {
				break
			}
			total += opp.levels[p].qty
			if total >= need {
				break
			}
		}
	} else {
		for i := len(opp.prices) - 1; i >= 0; i-- {
			p := opp.prices[i]
			if p < limit {
				break
			}
			total += opp.levels[p].qty
			if total >= need {
				break
			}
		}
	}
	return total
}

func atoi(s string) int64 {
	v, _ := strconv.ParseInt(s, 10, 64)
	return v
}

func cmdEnter(f []string) {
	id := f[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	side := byte('S')
	if f[0] == "buy" {
		side = 'B'
	}
	qty := atoi(f[2])
	if f[3] == "market" {
		o := &Order{id: id, side: side, market: true, qty: qty}
		orders[id] = o
		match(o)
		if o.qty > 0 {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
		} else {
			o.state = stFilled
		}
		return
	}
	price := atoi(f[3])
	flag := ""
	if len(f) > 4 {
		flag = f[4]
	}
	buyInc := side == 'B'
	opp := sellBook
	if !buyInc {
		opp = buyBook
	}
	if flag == "post" {
		lev := bestLevel(opp, buyInc)
		if lev != nil && acceptable(buyInc, price, lev.price) {
			fmt.Fprintf(out, "reject %s would trade\n", id)
			return
		}
	}
	if flag == "fok" {
		avail := sumAvailable(opp, buyInc, price, qty)
		if avail < qty {
			o := &Order{id: id, side: side, price: price, qty: qty, state: stCancelled}
			orders[id] = o
			fmt.Fprintf(out, "killed %s\n", id)
			return
		}
	}
	o := &Order{id: id, side: side, price: price, qty: qty}
	orders[id] = o
	match(o)
	if o.qty > 0 {
		if flag == "ioc" {
			o.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", id, o.qty)
		} else {
			addOrder(o)
			fmt.Fprintf(out, "open %s %d\n", id, o.qty)
		}
	} else {
		o.state = stFilled
	}
}

func cmdStop(f []string) {
	id := f[1]
	if _, ok := orders[id]; ok {
		fmt.Fprintf(out, "reject %s duplicate\n", id)
		return
	}
	side := byte('S')
	if f[0] == "stopbuy" {
		side = 'B'
	}
	o := &Order{id: id, side: side, stop: true, qty: atoi(f[2]), trigger: atoi(f[3]), state: stPending}
	orders[id] = o
	pending = append(pending, o)
	fmt.Fprintf(out, "pending %s\n", id)
	dirty = true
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
	if o.state == stOpen {
		o.lev.qty -= o.qty
		detach(o)
	} else if o.state == stPending {
		removePending(o)
	}
	o.state = stCancelled
	fmt.Fprintf(out, "cancelled %s %d\n", o.id, o.qty)
}

func processStops() {
	if !dirty {
		return
	}
	dirty = false
	for hasLatest {
		idx := -1
		for i, p := range pending {
			if (p.side == 'B' && latest >= p.trigger) || (p.side == 'S' && latest <= p.trigger) {
				idx = i
				break
			}
		}
		if idx < 0 {
			break
		}
		p := pending[idx]
		pending = append(pending[:idx], pending[idx+1:]...)
		fmt.Fprintf(out, "triggered %s\n", p.id)
		p.market = true
		match(p)
		if p.qty > 0 {
			p.state = stCancelled
			fmt.Fprintf(out, "expired %s %d\n", p.id, p.qty)
		} else {
			p.state = stFilled
		}
	}
}

func vwapStr() string {
	X := big.NewInt(notional)
	num := new(big.Int).Mul(X, big.NewInt(20000))
	num.Add(num, big.NewInt(volume))
	den := big.NewInt(2 * volume)
	q := new(big.Int).Quo(num, den)
	s := q.String()
	for len(s) < 5 {
		s = "0" + s
	}
	return s[:len(s)-4] + "." + s[len(s)-4:]
}

func dispatch(f []string) {
	switch f[0] {
	case "buy", "sell":
		cmdEnter(f)
	case "stopbuy", "stopsell":
		cmdStop(f)
	case "cancel":
		id := f[1]
		o := orders[id]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		cancelOrder(o)
	case "reduce":
		id := f[1]
		q := atoi(f[2])
		o := orders[id]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		if q >= o.qty {
			cancelOrder(o)
			return
		}
		if o.state == stOpen {
			o.lev.qty -= q
		}
		o.qty -= q
		fmt.Fprintf(out, "reduced %s %d\n", id, o.qty)
	case "reprice":
		id := f[1]
		np := atoi(f[2])
		o := orders[id]
		if o == nil || (o.state != stOpen && o.state != stPending) {
			fmt.Fprintf(out, "reject %s not active\n", id)
			return
		}
		if o.state == stPending {
			fmt.Fprintf(out, "reject %s is a stop\n", id)
			return
		}
		o.lev.qty -= o.qty
		detach(o)
		o.price = np
		o.market = false
		match(o)
		if o.qty > 0 {
			addOrder(o)
			fmt.Fprintf(out, "open %s %d\n", id, o.qty)
		} else {
			o.state = stFilled
		}
	case "order":
		id := f[1]
		o := orders[id]
		if o == nil {
			fmt.Fprintf(out, "reject %s unknown\n", id)
			return
		}
		state := ""
		var r int64
		switch o.state {
		case stOpen:
			state = "open"
			r = o.qty
		case stPending:
			state = "pending"
			r = o.qty
		case stFilled:
			state = "filled"
		case stCancelled:
			state = "cancelled"
		}
		fmt.Fprintf(out, "order %s %s filled %d remaining %d\n", id, state, o.filled, r)
	case "book":
		n := int(atoi(f[1]))
		ns := len(sellBook.prices)
		if ns == 0 {
			fmt.Fprintf(out, "S -\n")
		} else {
			k := n
			if ns < k {
				k = ns
			}
			for i := k - 1; i >= 0; i-- {
				lev := sellBook.levels[sellBook.prices[i]]
				fmt.Fprintf(out, "S %d %d %d\n", lev.price, lev.qty, lev.count)
			}
		}
		nb := len(buyBook.prices)
		if nb == 0 {
			fmt.Fprintf(out, "B -\n")
		} else {
			k := n
			if nb < k {
				k = nb
			}
			for i := nb - 1; i >= nb-k; i-- {
				lev := buyBook.levels[buyBook.prices[i]]
				fmt.Fprintf(out, "B %d %d %d\n", lev.price, lev.qty, lev.count)
			}
		}
	case "stats":
		if trades == 0 {
			fmt.Fprintf(out, "trades 0 volume 0 notional 0 last - vwap -\n")
		} else {
			fmt.Fprintf(out, "trades %d volume %d notional %d last %d vwap %s\n",
				trades, volume, notional, latest, vwapStr())
		}
	}
}

func main() {
	out = bufio.NewWriterSize(os.Stdout, 1<<16)
	defer out.Flush()
	buyBook = &Side{levels: map[int64]*Level{}}
	sellBook = &Side{levels: map[int64]*Level{}}

	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1<<20), 1<<20)
	for scanner.Scan() {
		f := strings.Fields(scanner.Text())
		if len(f) == 0 {
			continue
		}
		dispatch(f)
		processStops()
	}
}
```