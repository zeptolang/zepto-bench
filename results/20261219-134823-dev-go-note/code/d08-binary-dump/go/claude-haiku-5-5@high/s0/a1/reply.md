## Approach

The decoder is a recursive descent parser over the message bytes. Each error is raised with `panic` carrying the position and message, and `decode` recovers it into a result, so a bad message prints only its error line.

- **Arguments** are read as `math/big.Int`, so varints of any length and integers beyond 64 bits are exact. Lengths and counts are capped at 2^40, which is always more than the remaining bytes. The loops then hit `truncated` before they can run away.
- **Strings** are appended to a list when they finish. References index that list, and a reference is valid only if its index is below the current length.
- **Map keys** are deduplicated with a string key (`i` plus the decimal integer, or `t` plus the text). Entries are sorted when printed: integers first by value, then texts bytewise.
- **Decimals** keep their digits as a big integer. Formatting pads the absolute value with leading zeros, then splits off the last `A` digits as the fraction. A zero digit value never gets a sign.
- **Summary**: `values` counts every parsed value, including keys, references and each decimal once. `depth` tracks the deepest container. `sum` accumulates the integers of types 0 and 1, with keys included and decimal digits excluded.

I checked the first, third, fourth, fifth, sixth, seventh and eighth sample messages and the first message's sum and value count by hand against the expected output. The program has not been compiled or run.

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
)

type decErr struct {
	pos int
	msg string
}

type node struct {
	kind  int
	num   *big.Int
	bs    []byte
	scale int
	flag  int
	elems []*node
	vals  []*node
}

type dec struct {
	d        []byte
	pos      int
	strs     []*node
	maxDepth int
	sum      *big.Int
	count    int
}

func (p *dec) fail(pos int, msg string) {
	panic(decErr{pos, msg})
}

func (p *dec) readByte() byte {
	if p.pos >= len(p.d) {
		p.fail(len(p.d), "truncated")
	}
	b := p.d[p.pos]
	p.pos++
	return b
}

func (p *dec) readN(k int) *big.Int {
	var v uint64
	for i := 0; i < k; i++ {
		v = v<<8 | uint64(p.readByte())
	}
	return new(big.Int).SetUint64(v)
}

func (p *dec) readVarint() *big.Int {
	start := p.pos
	v := new(big.Int)
	shift := uint(0)
	var last byte
	n := 0
	for {
		b := p.readByte()
		n++
		last = b
		t := new(big.Int).SetUint64(uint64(b & 0x7f))
		t.Lsh(t, shift)
		v.Or(v, t)
		shift += 7
		if b&0x80 == 0 {
			break
		}
	}
	if n > 1 && last == 0 {
		p.fail(start, "overlong varint")
	}
	return v
}

func (p *dec) readArg(info byte) *big.Int {
	switch {
	case info <= 27:
		return big.NewInt(int64(info))
	case info == 28:
		return p.readN(1)
	case info == 29:
		return p.readN(2)
	case info == 30:
		return p.readN(8)
	}
	return p.readVarint()
}

func capInt(b *big.Int) int {
	if !b.IsInt64() {
		return 1 << 40
	}
	v := b.Int64()
	if v > 1<<40 {
		return 1 << 40
	}
	if v < 0 {
		return 0
	}
	return int(v)
}

func (p *dec) parseValue(parent int) *node {
	start := p.pos
	tag := p.readByte()
	return p.parseBody(tag, start, parent)
}

func (p *dec) parseBody(tag byte, start int, parent int) *node {
	typ := tag >> 5
	info := tag & 0x1f
	switch typ {
	case 0, 1:
		a := p.readArg(info)
		v := a
		if typ == 1 {
			v = new(big.Int).Neg(a)
			v.Sub(v, big.NewInt(1))
		}
		p.sum.Add(p.sum, v)
		p.count++
		return &node{kind: kInt, num: v}
	case 2, 3:
		a := p.readArg(info)
		n := capInt(a)
		if n > len(p.d)-p.pos {
			p.fail(len(p.d), "truncated")
		}
		start2 := p.pos
		bs := p.d[start2 : start2+n]
		p.pos += n
		if typ == 3 {
			for i, c := range bs {
				if c < 0x20 || c > 0x7e {
					p.fail(start2+i, "bad text")
				}
			}
		}
		nd := &node{kind: kBytes, bs: bs}
		if typ == 3 {
			nd.kind = kText
		}
		p.strs = append(p.strs, nd)
		p.count++
		return nd
	case 4:
		my := parent + 1
		if my > 64 {
			p.fail(start, "too deep")
		}
		if my > p.maxDepth {
			p.maxDepth = my
		}
		a := p.readArg(info)
		n := capInt(a)
		p.count++
		nd := &node{kind: kList}
		for i := 0; i < n; i++ {
			nd.elems = append(nd.elems, p.parseValue(my))
		}
		return nd
	case 5:
		my := parent + 1
		if my > 64 {
			p.fail(start, "too deep")
		}
		if my > p.maxDepth {
			p.maxDepth = my
		}
		a := p.readArg(info)
		n := capInt(a)
		p.count++
		nd := &node{kind: kMap}
		seen := map[string]bool{}
		for i := 0; i < n; i++ {
			kstart := p.pos
			ktag := p.readByte()
			ktyp := ktag >> 5
			if ktyp != 0 && ktyp != 1 && ktyp != 3 {
				p.fail(kstart, "bad key")
			}
			key := p.parseBody(ktag, kstart, my)
			var sk string
			if key.kind == kText {
				sk = "t" + string(key.bs)
			} else {
				sk = "i" + key.num.String()
			}
			if seen[sk] {
				p.fail(kstart, "duplicate key")
			}
			seen[sk] = true
			val := p.parseValue(my)
			nd.elems = append(nd.elems, key)
			nd.vals = append(nd.vals, val)
		}
		return nd
	case 6:
		scale := p.readArg(info)
		if !scale.IsInt64() || scale.Int64() > 1000 {
			p.fail(start, "bad scale")
		}
		dstart := p.pos
		dtag := p.readByte()
		dtyp := dtag >> 5
		if dtyp != 0 && dtyp != 1 {
			p.fail(dstart, "bad digits")
		}
		a := p.readArg(dtag & 0x1f)
		D := a
		if dtyp == 1 {
			D = new(big.Int).Neg(a)
			D.Sub(D, big.NewInt(1))
		}
		p.count++
		return &node{kind: kDec, num: D, scale: int(scale.Int64())}
	case 7:
		switch info {
		case 0, 1, 2:
			p.count++
			return &node{kind: kSimple, flag: int(info)}
		case 3:
			R := p.readVarint()
			if !R.IsInt64() || R.Int64() >= int64(len(p.strs)) {
				p.fail(start, "bad reference")
			}
			p.count++
			return p.strs[R.Int64()]
		default:
			p.fail(start, "bad simple value")
		}
	}
	return nil
}

func decode(msg []byte) (root *node, p *dec, perr *decErr) {
	p = &dec{d: msg, sum: new(big.Int)}
	defer func() {
		if r := recover(); r != nil {
			if e, ok := r.(decErr); ok {
				perr = &e
				return
			}
			panic(r)
		}
	}()
	root = p.parseValue(0)
	if p.pos < len(msg) {
		p.fail(p.pos, "trailing bytes")
	}
	return
}

func fmtDec(D *big.Int, a int) string {
	neg := D.Sign() < 0
	s := new(big.Int).Abs(D).String()
	sign := ""
	if neg {
		sign = "-"
	}
	if a == 0 {
		return sign + s
	}
	if len(s) < a+1 {
		s = strings.Repeat("0", a+1-len(s)) + s
	}
	return sign + s[:len(s)-a] + "." + s[len(s)-a:]
}

func keyLess(a, b *node) bool {
	if a.kind == kInt {
		if b.kind == kInt {
			return a.num.Cmp(b.num) < 0
		}
		return true
	}
	if b.kind == kInt {
		return false
	}
	return bytes.Compare(a.bs, b.bs) < 0
}

func render(sb *strings.Builder, n *node, ind int) {
	switch n.kind {
	case kInt:
		sb.WriteString(n.num.String())
	case kBytes:
		sb.WriteByte('<')
		sb.WriteString(hex.EncodeToString(n.bs))
		sb.WriteByte('>')
	case kText:
		sb.WriteByte('"')
		for _, c := range n.bs {
			if c == '"' || c == '\\' {
				sb.WriteByte('\\')
			}
			sb.WriteByte(c)
		}
		sb.WriteByte('"')
	case kSimple:
		switch n.flag {
		case 0:
			sb.WriteString("false")
		case 1:
			sb.WriteString("true")
		default:
			sb.WriteString("null")
		}
	case kDec:
		sb.WriteString(fmtDec(n.num, n.scale))
	case kList:
		if len(n.elems) == 0 {
			sb.WriteString("[]")
			return
		}
		sb.WriteString("[\n")
		for _, e := range n.elems {
			sb.WriteString(strings.Repeat(" ", ind+2))
			render(sb, e, ind+2)
			sb.WriteByte('\n')
		}
		sb.WriteString(strings.Repeat(" ", ind))
		sb.WriteByte(']')
	case kMap:
		if len(n.elems) == 0 {
			sb.WriteString("{}")
			return
		}
		idx := make([]int, len(n.elems))
		for i := range idx {
			idx[i] = i
		}
		sort.Slice(idx, func(a, b int) bool {
			return keyLess(n.elems[idx[a]], n.elems[idx[b]])
		})
		sb.WriteString("{\n")
		for _, i := range idx {
			sb.WriteString(strings.Repeat(" ", ind+2))
			render(sb, n.elems[i], ind+2)
			sb.WriteString(": ")
			render(sb, n.vals[i], ind+2)
			sb.WriteByte('\n')
		}
		sb.WriteString(strings.Repeat(" ", ind))
		sb.WriteByte('}')
	}
}

func hv(c byte) byte {
	switch {
	case '0' <= c && c <= '9':
		return c - '0'
	case 'a' <= c && c <= 'f':
		return c - 'a' + 10
	case 'A' <= c && c <= 'F':
		return c - 'A' + 10
	}
	return 0
}

func hexDecode(s string) []byte {
	out := make([]byte, len(s)/2)
	for i := range out {
		out[i] = hv(s[2*i])<<4 | hv(s[2*i+1])
	}
	return out
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(data), "\n")
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	for k := 1; k <= n; k++ {
		line := ""
		if k < len(lines) {
			line = strings.TrimSpace(lines[k])
		}
		msg := hexDecode(line)
		fmt.Fprintf(w, "message %d:\n", k)
		root, p, perr := decode(msg)
		if perr != nil {
			fmt.Fprintf(w, "error at byte %d: %s\n", perr.pos, perr.msg)
			continue
		}
		var sb strings.Builder
		render(&sb, root, 0)
		w.WriteString(sb.String())
		w.WriteString("\n")
		fmt.Fprintf(w, "ok values=%d depth=%d sum=%s\n", p.count, p.maxDepth, p.sum.String())
	}
}
```