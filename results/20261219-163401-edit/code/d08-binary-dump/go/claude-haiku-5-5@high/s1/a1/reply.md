```go
package main

import (
	"bufio"
	"bytes"
	"encoding/hex"
	"fmt"
	"io"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

const (
	kInt = iota
	kBytes
	kText
	kSimple
	kList
	kMap
	kDec
	kLabel
)

type Node struct {
	kind  int
	num   *big.Int
	str   []byte
	name  string
	scale int
	items []*Node
	keys  []*Node
	vals  []*Node
	label *Node
	val   *Node
}

type arg struct {
	small uint64
	over  bool
	big   *big.Int
}

type decErr struct {
	pos int
	msg string
}

type P struct {
	data     []byte
	pos      int
	strs     []*Node
	values   int
	maxDepth int
	sum      *big.Int
}

func (p *P) fail(pos int, msg string) {
	panic(decErr{pos, msg})
}

func (p *P) next() byte {
	if p.pos >= len(p.data) {
		p.fail(len(p.data), "truncated")
	}
	b := p.data[p.pos]
	p.pos++
	return b
}

func (p *P) readN(k int) uint64 {
	var v uint64
	for i := 0; i < k; i++ {
		v = v<<8 | uint64(p.next())
	}
	return v
}

func (p *P) readVarint() arg {
	start := p.pos
	var digits []byte
	var last byte
	for {
		b := p.next()
		digits = append(digits, b&0x7f)
		last = b
		if b&0x80 == 0 {
			break
		}
	}
	if len(digits) > 1 && last == 0 {
		p.fail(start, "overlong varint")
	}
	if len(digits) <= 9 {
		var v uint64
		for i := len(digits) - 1; i >= 0; i-- {
			v = v*128 + uint64(digits[i])
		}
		return arg{small: v}
	}
	b := new(big.Int)
	base := big.NewInt(128)
	for i := len(digits) - 1; i >= 0; i-- {
		b.Mul(b, base)
		b.Add(b, big.NewInt(int64(digits[i])))
	}
	if b.IsUint64() {
		return arg{small: b.Uint64()}
	}
	return arg{over: true, big: b}
}

func (p *P) readArg(info byte) arg {
	switch {
	case info <= 27:
		return arg{small: uint64(info)}
	case info == 28:
		return arg{small: p.readN(1)}
	case info == 29:
		return arg{small: p.readN(2)}
	case info == 30:
		return arg{small: p.readN(8)}
	}
	return p.readVarint()
}

func (p *P) intOf(typ byte, a arg) *big.Int {
	var v *big.Int
	if a.over {
		v = new(big.Int).Set(a.big)
	} else {
		v = new(big.Int).SetUint64(a.small)
	}
	if typ == 1 {
		v.Add(v, big.NewInt(1))
		v.Neg(v)
	}
	return v
}

func keyString(n *Node) string {
	if n.kind == kInt {
		return "i" + n.num.String()
	}
	return "t" + string(n.str)
}

func (p *P) value(depth int) *Node {
	p.values++
	tp := p.pos
	tag := p.next()
	return p.body(tp, tag, depth)
}

// enter checks the nesting depth of a list or map whose tag byte is at tagPos.
func (p *P) enter(tagPos, depth int) int {
	nd := depth + 1
	if nd > 64 {
		p.fail(tagPos, "too deep")
	}
	if nd > p.maxDepth {
		p.maxDepth = nd
	}
	return nd
}

// atEnd reports whether the container loop should stop before element i.
// For open containers it recognises and consumes the end mark 0xff.
func (p *P) atEnd(open bool, i, count uint64) bool {
	if !open {
		return i >= count
	}
	if p.pos >= len(p.data) {
		p.fail(len(p.data), "truncated")
	}
	if p.data[p.pos] == 0xff {
		p.pos++
		return true
	}
	return false
}

func (p *P) list(nd int, count uint64, open bool) *Node {
	node := &Node{kind: kList}
	for i := uint64(0); !p.atEnd(open, i, count); i++ {
		node.items = append(node.items, p.value(nd))
	}
	return node
}

func (p *P) dict(nd int, count uint64, open bool) *Node {
	node := &Node{kind: kMap}
	seen := map[string]bool{}
	for i := uint64(0); !p.atEnd(open, i, count); i++ {
		kpos := p.pos
		p.values++
		ktag := p.next()
		kt := ktag >> 5
		if kt != 0 && kt != 1 && kt != 3 {
			p.fail(kpos, "bad key")
		}
		k := p.body(kpos, ktag, nd)
		ks := keyString(k)
		if seen[ks] {
			p.fail(kpos, "duplicate key")
		}
		seen[ks] = true
		v := p.value(nd)
		node.keys = append(node.keys, k)
		node.vals = append(node.vals, v)
	}
	return node
}

func (p *P) body(tagPos int, tag byte, depth int) *Node {
	typ := tag >> 5
	info := tag & 31
	switch typ {
	case 0, 1:
		v := p.intOf(typ, p.readArg(info))
		p.sum.Add(p.sum, v)
		return &Node{kind: kInt, num: v}
	case 2, 3:
		a := p.readArg(info)
		rem := len(p.data) - p.pos
		if a.over || a.small > uint64(rem) {
			p.fail(len(p.data), "truncated")
		}
		n := int(a.small)
		b := p.data[p.pos : p.pos+n]
		kind := kBytes
		if typ == 3 {
			for i, c := range b {
				if c < 0x20 || c > 0x7e {
					p.fail(p.pos+i, "bad text")
				}
			}
			kind = kText
		}
		p.pos += n
		node := &Node{kind: kind, str: b}
		p.strs = append(p.strs, node)
		return node
	case 4, 5:
		nd := p.enter(tagPos, depth)
		a := p.readArg(info)
		count := a.small
		if a.over {
			count = ^uint64(0)
		}
		if typ == 4 {
			return p.list(nd, count, false)
		}
		return p.dict(nd, count, false)
	case 6:
		a := p.readArg(info)
		if a.over || a.small > 1000 {
			p.fail(tagPos, "bad scale")
		}
		dpos := p.pos
		dtag := p.next()
		dt := dtag >> 5
		if dt != 0 && dt != 1 {
			p.fail(dpos, "bad digits")
		}
		d := p.intOf(dt, p.readArg(dtag&31))
		return &Node{kind: kDec, num: d, scale: int(a.small)}
	case 7:
		switch info {
		case 0:
			return &Node{kind: kSimple, name: "false"}
		case 1:
			return &Node{kind: kSimple, name: "true"}
		case 2:
			return &Node{kind: kSimple, name: "null"}
		case 3:
			r := p.readVarint()
			if r.over || r.small >= uint64(len(p.strs)) {
				p.fail(tagPos, "bad reference")
			}
			return p.strs[r.small]
		case 4:
			nd := p.enter(tagPos, depth)
			return p.list(nd, 0, true)
		case 5:
			nd := p.enter(tagPos, depth)
			return p.dict(nd, 0, true)
		case 6:
			lpos := p.pos
			ltag := p.next()
			if ltag>>5 != 3 {
				p.fail(lpos, "bad label")
			}
			label := p.body(lpos, ltag, depth)
			val := p.value(depth)
			return &Node{kind: kLabel, label: label, val: val}
		}
		p.fail(tagPos, "bad simple value")
	}
	return nil
}

func spaces(sb *strings.Builder, k int) {
	sb.WriteString(strings.Repeat(" ", k))
}

func keyLess(a, b *Node) bool {
	if a.kind == kInt && b.kind == kText {
		return true
	}
	if a.kind == kText && b.kind == kInt {
		return false
	}
	if a.kind == kInt {
		return a.num.Cmp(b.num) < 0
	}
	return bytes.Compare(a.str, b.str) < 0
}

func renderDec(sb *strings.Builder, n *Node) {
	neg := n.num.Sign() < 0
	s := new(big.Int).Abs(n.num).String()
	a := n.scale
	if neg {
		sb.WriteString("-")
	}
	if a == 0 {
		sb.WriteString(s)
		return
	}
	if len(s) < a+1 {
		s = strings.Repeat("0", a+1-len(s)) + s
	}
	sb.WriteString(s[:len(s)-a])
	sb.WriteString(".")
	sb.WriteString(s[len(s)-a:])
}

func render(sb *strings.Builder, n *Node, ind int) {
	switch n.kind {
	case kInt:
		sb.WriteString(n.num.String())
	case kBytes:
		sb.WriteString("<" + hex.EncodeToString(n.str) + ">")
	case kText:
		sb.WriteByte('"')
		for _, c := range n.str {
			if c == '"' || c == '\\' {
				sb.WriteByte('\\')
			}
			sb.WriteByte(c)
		}
		sb.WriteByte('"')
	case kSimple:
		sb.WriteString(n.name)
	case kDec:
		renderDec(sb, n)
	case kLabel:
		render(sb, n.label, ind)
		sb.WriteString("@")
		render(sb, n.val, ind)
	case kList:
		if len(n.items) == 0 {
			sb.WriteString("[]")
			return
		}
		sb.WriteString("[")
		for _, it := range n.items {
			sb.WriteString("\n")
			spaces(sb, ind+2)
			render(sb, it, ind+2)
		}
		sb.WriteString("\n")
		spaces(sb, ind)
		sb.WriteString("]")
	case kMap:
		if len(n.keys) == 0 {
			sb.WriteString("{}")
			return
		}
		idx := make([]int, len(n.keys))
		for i := range idx {
			idx[i] = i
		}
		sort.Slice(idx, func(x, y int) bool {
			return keyLess(n.keys[idx[x]], n.keys[idx[y]])
		})
		sb.WriteString("{")
		for _, i := range idx {
			sb.WriteString("\n")
			spaces(sb, ind+2)
			render(sb, n.keys[i], ind+2)
			sb.WriteString(": ")
			render(sb, n.vals[i], ind+2)
		}
		sb.WriteString("\n")
		spaces(sb, ind)
		sb.WriteString("}")
	}
}

func process(data []byte) (res string, errStr string) {
	p := &P{data: data, sum: new(big.Int)}
	defer func() {
		if r := recover(); r != nil {
			e, ok := r.(decErr)
			if !ok {
				panic(r)
			}
			res = ""
			errStr = fmt.Sprintf("error at byte %d: %s", e.pos, e.msg)
		}
	}()
	root := p.value(0)
	if p.pos < len(data) {
		p.fail(p.pos, "trailing bytes")
	}
	var sb strings.Builder
	render(&sb, root, 0)
	sb.WriteString(fmt.Sprintf("\nok values=%d depth=%d sum=%s", p.values, p.maxDepth, p.sum.String()))
	res = sb.String()
	return
}

func main() {
	input, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(input), "\n")
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	for k := 1; k <= n; k++ {
		line := ""
		if k < len(lines) {
			line = strings.TrimSpace(lines[k])
		}
		data, _ := hex.DecodeString(line)
		fmt.Fprintf(w, "message %d:\n", k)
		res, errStr := process(data)
		if errStr != "" {
			fmt.Fprintln(w, errStr)
		} else {
			fmt.Fprintln(w, res)
		}
	}
}
```