```go
package main

import (
	"bufio"
	"bytes"
	"encoding/hex"
	"fmt"
	"math/big"
	"os"
	"sort"
	"strconv"
	"strings"
)

type node struct {
	typ    int // 0 int, 1 bytes, 2 text, 3 list, 4 map, 5 decimal, 6 simple
	ival   *big.Int
	data   []byte
	elems  []*node
	keys   []*node
	vals   []*node
	scale  int
	digits *big.Int
	simple string
}

type perr struct {
	pos int
	msg string
}

type parser struct {
	msg      []byte
	pos      int
	strs     []*node
	count    int
	maxDepth int
	sum      *big.Int
}

func (p *parser) fail(pos int, m string) {
	panic(perr{pos, m})
}

func (p *parser) readByte() byte {
	if p.pos >= len(p.msg) {
		p.fail(len(p.msg), "truncated")
	}
	b := p.msg[p.pos]
	p.pos++
	return b
}

func (p *parser) varint() *big.Int {
	start := p.pos
	var digs []byte
	var last byte
	for {
		b := p.readByte()
		digs = append(digs, b&0x7f)
		last = b
		if b&0x80 == 0 {
			break
		}
	}
	if len(digs) > 1 && last == 0 {
		p.fail(start, "overlong varint")
	}
	v := new(big.Int)
	base := big.NewInt(128)
	for i := len(digs) - 1; i >= 0; i-- {
		v.Mul(v, base)
		v.Add(v, big.NewInt(int64(digs[i])))
	}
	return v
}

func (p *parser) arg(info byte) *big.Int {
	if info <= 27 {
		return big.NewInt(int64(info))
	}
	if info == 31 {
		return p.varint()
	}
	n := 1
	switch info {
	case 29:
		n = 2
	case 30:
		n = 8
	}
	b := make([]byte, n)
	for i := range b {
		b[i] = p.readByte()
	}
	return new(big.Int).SetBytes(b)
}

func clampLen(a *big.Int) int64 {
	if a.IsInt64() {
		return a.Int64()
	}
	return 1 << 62
}

func (p *parser) takeBytes(a *big.Int) []byte {
	L := clampLen(a)
	if L > int64(len(p.msg)-p.pos) {
		p.fail(len(p.msg), "truncated")
	}
	s := p.msg[p.pos : p.pos+int(L)]
	p.pos += int(L)
	return s
}

func (p *parser) value(depth int) *node {
	tagPos := p.pos
	tag := p.readByte()
	return p.afterTag(tagPos, tag, depth)
}

func (p *parser) afterTag(tagPos int, tag byte, depth int) *node {
	p.count++
	typ := tag >> 5
	info := tag & 31
	switch typ {
	case 0:
		a := p.arg(info)
		p.sum.Add(p.sum, a)
		return &node{typ: 0, ival: a}
	case 1:
		a := p.arg(info)
		v := new(big.Int).Neg(a)
		v.Sub(v, big.NewInt(1))
		p.sum.Add(p.sum, v)
		return &node{typ: 0, ival: v}
	case 2:
		a := p.arg(info)
		d := p.takeBytes(a)
		n := &node{typ: 1, data: d}
		p.strs = append(p.strs, n)
		return n
	case 3:
		a := p.arg(info)
		start := p.pos
		d := p.takeBytes(a)
		for i, c := range d {
			if c < 0x20 || c > 0x7e {
				p.fail(start+i, "bad text")
			}
		}
		n := &node{typ: 2, data: d}
		p.strs = append(p.strs, n)
		return n
	case 4:
		d := depth + 1
		if d > 64 {
			p.fail(tagPos, "too deep")
		}
		if d > p.maxDepth {
			p.maxDepth = d
		}
		a := p.arg(info)
		cnt := clampLen(a)
		n := &node{typ: 3}
		for i := int64(0); i < cnt; i++ {
			n.elems = append(n.elems, p.value(d))
		}
		return n
	case 5:
		d := depth + 1
		if d > 64 {
			p.fail(tagPos, "too deep")
		}
		if d > p.maxDepth {
			p.maxDepth = d
		}
		a := p.arg(info)
		cnt := clampLen(a)
		n := &node{typ: 4}
		seen := map[string]bool{}
		for i := int64(0); i < cnt; i++ {
			kTagPos := p.pos
			kTag := p.readByte()
			kt := kTag >> 5
			if kt != 0 && kt != 1 && kt != 3 {
				p.fail(kTagPos, "bad key")
			}
			k := p.afterTag(kTagPos, kTag, d)
			var ks string
			if k.typ == 0 {
				ks = "i" + k.ival.String()
			} else {
				ks = "t" + string(k.data)
			}
			if seen[ks] {
				p.fail(kTagPos, "duplicate key")
			}
			seen[ks] = true
			v := p.value(d)
			n.keys = append(n.keys, k)
			n.vals = append(n.vals, v)
		}
		return n
	case 6:
		a := p.arg(info)
		sc := clampLen(a)
		if sc > 1000 {
			p.fail(tagPos, "bad scale")
		}
		dTagPos := p.pos
		dTag := p.readByte()
		dt := dTag >> 5
		if dt != 0 && dt != 1 {
			p.fail(dTagPos, "bad digits")
		}
		da := p.arg(dTag & 31)
		var digits *big.Int
		if dt == 0 {
			digits = da
		} else {
			digits = new(big.Int).Neg(da)
			digits.Sub(digits, big.NewInt(1))
		}
		return &node{typ: 5, scale: int(sc), digits: digits}
	default: // typ 7
		switch info {
		case 0:
			return &node{typ: 6, simple: "false"}
		case 1:
			return &node{typ: 6, simple: "true"}
		case 2:
			return &node{typ: 6, simple: "null"}
		case 3:
			r := p.varint()
			rv := clampLen(r)
			if rv >= int64(len(p.strs)) {
				p.fail(tagPos, "bad reference")
			}
			return p.strs[rv]
		default:
			p.fail(tagPos, "bad simple value")
		}
	}
	return nil
}

func decodeMsg(msg []byte) (root *node, p *parser, e *perr) {
	p = &parser{msg: msg, sum: new(big.Int)}
	defer func() {
		if r := recover(); r != nil {
			if pe, ok := r.(perr); ok {
				e = &pe
				root = nil
				return
			}
			panic(r)
		}
	}()
	root = p.value(0)
	if p.pos < len(msg) {
		p.fail(p.pos, "trailing bytes")
	}
	return root, p, nil
}

func writeIndent(b *strings.Builder, ind int) {
	for i := 0; i < ind; i++ {
		b.WriteByte(' ')
	}
}

func formatDec(D *big.Int, A int) string {
	neg := D.Sign() < 0
	s := new(big.Int).Abs(D).String()
	if A > 0 {
		for len(s) < A+1 {
			s = "0" + s
		}
		s = s[:len(s)-A] + "." + s[len(s)-A:]
	}
	if neg {
		s = "-" + s
	}
	return s
}

func printNode(b *strings.Builder, n *node, ind int) {
	switch n.typ {
	case 0:
		b.WriteString(n.ival.String())
	case 1:
		b.WriteByte('<')
		b.WriteString(hex.EncodeToString(n.data))
		b.WriteByte('>')
	case 2:
		b.WriteByte('"')
		for _, c := range n.data {
			if c == '"' || c == '\\' {
				b.WriteByte('\\')
			}
			b.WriteByte(c)
		}
		b.WriteByte('"')
	case 3:
		if len(n.elems) == 0 {
			b.WriteString("[]")
			return
		}
		b.WriteString("[\n")
		for _, e := range n.elems {
			writeIndent(b, ind+2)
			printNode(b, e, ind+2)
			b.WriteByte('\n')
		}
		writeIndent(b, ind)
		b.WriteByte(']')
	case 4:
		if len(n.keys) == 0 {
			b.WriteString("{}")
			return
		}
		order := make([]int, len(n.keys))
		for i := range order {
			order[i] = i
		}
		sort.Slice(order, func(x, y int) bool {
			ka := n.keys[order[x]]
			kb := n.keys[order[y]]
			if ka.typ != kb.typ {
				return ka.typ < kb.typ
			}
			if ka.typ == 0 {
				return ka.ival.Cmp(kb.ival) < 0
			}
			return bytes.Compare(ka.data, kb.data) < 0
		})
		b.WriteString("{\n")
		for _, idx := range order {
			writeIndent(b, ind+2)
			printNode(b, n.keys[idx], ind+2)
			b.WriteString(": ")
			printNode(b, n.vals[idx], ind+2)
			b.WriteByte('\n')
		}
		writeIndent(b, ind)
		b.WriteByte('}')
	case 5:
		b.WriteString(formatDec(n.digits, n.scale))
	case 6:
		b.WriteString(n.simple)
	}
}

func main() {
	reader := bufio.NewReaderSize(os.Stdin, 1<<20)
	out := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer out.Flush()

	line, _ := reader.ReadString('\n')
	cnt, _ := strconv.Atoi(strings.TrimSpace(line))

	for k := 1; k <= cnt; k++ {
		l, _ := reader.ReadString('\n')
		s := strings.TrimSpace(l)
		msg, _ := hex.DecodeString(s)
		fmt.Fprintf(out, "message %d:\n", k)
		root, p, e := decodeMsg(msg)
		if e != nil {
			fmt.Fprintf(out, "error at byte %d: %s\n", e.pos, e.msg)
			continue
		}
		var sb strings.Builder
		printNode(&sb, root, 0)
		sb.WriteByte('\n')
		out.WriteString(sb.String())
		fmt.Fprintf(out, "ok values=%d depth=%d sum=%s\n", p.count, p.maxDepth, p.sum.String())
	}
}
```