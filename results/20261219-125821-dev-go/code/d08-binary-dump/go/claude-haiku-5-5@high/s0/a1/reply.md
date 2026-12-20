```go
package main

import (
	"bufio"
	"bytes"
	"encoding/hex"
	"fmt"
	"io"
	"math"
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
	kLit
	kDec
	kList
	kMap
)

type Val struct {
	kind  int
	n     *big.Int
	scale int
	b     []byte
	str   string
	list  []*Val
	ents  []entry
}

type entry struct {
	k, v *Val
}

type decErr struct {
	pos int
	msg string
}

type parser struct {
	b        []byte
	p        int
	strs     []*Val
	count    int
	sum      *big.Int
	maxDepth int
}

var one = big.NewInt(1)

func (ps *parser) fail(pos int, msg string) {
	panic(decErr{pos, msg})
}

func (ps *parser) readByte() byte {
	if ps.p >= len(ps.b) {
		ps.fail(len(ps.b), "truncated")
	}
	c := ps.b[ps.p]
	ps.p++
	return c
}

func (ps *parser) readUint(k int) uint64 {
	var v uint64
	for i := 0; i < k; i++ {
		v = v<<8 | uint64(ps.readByte())
	}
	return v
}

func bigFromDigits(d []byte) *big.Int {
	k := len(d)
	nb := (7*k + 7) / 8
	buf := make([]byte, nb)
	for i, x := range d {
		for j := 0; j < 7; j++ {
			if (x>>j)&1 == 1 {
				bit := 7*i + j
				buf[bit/8] |= 1 << (bit % 8)
			}
		}
	}
	for i, j := 0, nb-1; i < j; i, j = i+1, j-1 {
		buf[i], buf[j] = buf[j], buf[i]
	}
	return new(big.Int).SetBytes(buf)
}

func (ps *parser) varint() *big.Int {
	start := ps.p
	var digits []byte
	for {
		c := ps.readByte()
		digits = append(digits, c&0x7f)
		if c&0x80 == 0 {
			break
		}
	}
	if len(digits) > 1 && digits[len(digits)-1] == 0 {
		ps.fail(start, "overlong varint")
	}
	return bigFromDigits(digits)
}

func (ps *parser) arg(info byte) *big.Int {
	switch info {
	case 28:
		return new(big.Int).SetUint64(ps.readUint(1))
	case 29:
		return new(big.Int).SetUint64(ps.readUint(2))
	case 30:
		return new(big.Int).SetUint64(ps.readUint(8))
	case 31:
		return ps.varint()
	}
	return big.NewInt(int64(info))
}

func (ps *parser) lenOf(a *big.Int) int {
	rem := len(ps.b) - ps.p
	if !a.IsInt64() || a.Int64() > int64(rem) {
		ps.fail(len(ps.b), "truncated")
	}
	return int(a.Int64())
}

func capCount(a *big.Int) int64 {
	if !a.IsInt64() {
		return math.MaxInt64
	}
	return a.Int64()
}

func (ps *parser) value(depth int) *Val {
	tagPos := ps.p
	tag := ps.readByte()
	ps.count++
	typ := tag >> 5
	info := tag & 31
	switch typ {
	case 0:
		a := ps.arg(info)
		ps.sum.Add(ps.sum, a)
		return &Val{kind: kInt, n: a}
	case 1:
		a := ps.arg(info)
		v := new(big.Int).Neg(a)
		v.Sub(v, one)
		ps.sum.Add(ps.sum, v)
		return &Val{kind: kInt, n: v}
	case 2, 3:
		a := ps.arg(info)
		n := ps.lenOf(a)
		s := ps.b[ps.p : ps.p+n]
		if typ == 3 {
			for i, c := range s {
				if c < 0x20 || c > 0x7e {
					ps.fail(ps.p+i, "bad text")
				}
			}
		}
		ps.p += n
		v := &Val{b: s}
		if typ == 2 {
			v.kind = kBytes
		} else {
			v.kind = kText
		}
		ps.strs = append(ps.strs, v)
		return v
	case 4, 5:
		if depth+1 > 64 {
			ps.fail(tagPos, "too deep")
		}
		if depth+1 > ps.maxDepth {
			ps.maxDepth = depth + 1
		}
		cnt := capCount(ps.arg(info))
		if typ == 4 {
			v := &Val{kind: kList}
			for i := int64(0); i < cnt; i++ {
				v.list = append(v.list, ps.value(depth+1))
			}
			return v
		}
		v := &Val{kind: kMap}
		seen := make(map[string]bool)
		for i := int64(0); i < cnt; i++ {
			kp := ps.p
			if ps.p >= len(ps.b) {
				ps.fail(len(ps.b), "truncated")
			}
			kt := ps.b[ps.p] >> 5
			if kt != 0 && kt != 1 && kt != 3 {
				ps.fail(kp, "bad key")
			}
			k := ps.value(depth + 1)
			var ks string
			if k.kind == kText {
				ks = "t" + string(k.b)
			} else {
				ks = "i" + k.n.String()
			}
			if seen[ks] {
				ps.fail(kp, "duplicate key")
			}
			seen[ks] = true
			val := ps.value(depth + 1)
			v.ents = append(v.ents, entry{k, val})
		}
		return v
	case 6:
		scale := ps.arg(info)
		if scale.Cmp(big.NewInt(1000)) > 0 {
			ps.fail(tagPos, "bad scale")
		}
		if ps.p >= len(ps.b) {
			ps.fail(len(ps.b), "truncated")
		}
		dt := ps.b[ps.p] >> 5
		if dt != 0 && dt != 1 {
			ps.fail(ps.p, "bad digits")
		}
		dtag := ps.readByte()
		a := ps.arg(dtag & 31)
		D := a
		if dt == 1 {
			D = new(big.Int).Neg(a)
			D.Sub(D, one)
		}
		return &Val{kind: kDec, n: D, scale: int(scale.Int64())}
	case 7:
		switch info {
		case 0:
			return &Val{kind: kLit, str: "false"}
		case 1:
			return &Val{kind: kLit, str: "true"}
		case 2:
			return &Val{kind: kLit, str: "null"}
		case 3:
			r := ps.varint()
			if !r.IsInt64() || r.Int64() >= int64(len(ps.strs)) {
				ps.fail(tagPos, "bad reference")
			}
			return ps.strs[r.Int64()]
		}
		ps.fail(tagPos, "bad simple value")
	}
	return nil
}

func run(b []byte) (res *Val, ps *parser, e *decErr) {
	ps = &parser{b: b, sum: new(big.Int)}
	defer func() {
		if r := recover(); r != nil {
			if de, ok := r.(decErr); ok {
				e = &de
				res = nil
				return
			}
			panic(r)
		}
	}()
	res = ps.value(0)
	if ps.p < len(b) {
		ps.fail(ps.p, "trailing bytes")
	}
	return res, ps, nil
}

func writeIndent(sb *strings.Builder, n int) {
	for i := 0; i < n; i++ {
		sb.WriteByte(' ')
	}
}

func decString(D *big.Int, A int) string {
	neg := D.Sign() < 0
	s := new(big.Int).Abs(D).String()
	if A == 0 {
		if neg {
			return "-" + s
		}
		return s
	}
	for len(s) < A+1 {
		s = "0" + s
	}
	res := s[:len(s)-A] + "." + s[len(s)-A:]
	if neg {
		res = "-" + res
	}
	return res
}

func render(sb *strings.Builder, v *Val, ind int) {
	switch v.kind {
	case kInt:
		sb.WriteString(v.n.String())
	case kBytes:
		sb.WriteString("<")
		sb.WriteString(hex.EncodeToString(v.b))
		sb.WriteString(">")
	case kText:
		sb.WriteByte('"')
		for _, c := range v.b {
			if c == '"' || c == '\\' {
				sb.WriteByte('\\')
			}
			sb.WriteByte(c)
		}
		sb.WriteByte('"')
	case kLit:
		sb.WriteString(v.str)
	case kDec:
		sb.WriteString(decString(v.n, v.scale))
	case kList:
		if len(v.list) == 0 {
			sb.WriteString("[]")
			return
		}
		sb.WriteString("[\n")
		for _, e := range v.list {
			writeIndent(sb, ind+2)
			render(sb, e, ind+2)
			sb.WriteByte('\n')
		}
		writeIndent(sb, ind)
		sb.WriteByte(']')
	case kMap:
		if len(v.ents) == 0 {
			sb.WriteString("{}")
			return
		}
		sort.SliceStable(v.ents, func(i, j int) bool {
			a := v.ents[i].k
			b := v.ents[j].k
			if a.kind != b.kind {
				return a.kind < b.kind
			}
			if a.kind == kInt {
				return a.n.Cmp(b.n) < 0
			}
			return bytes.Compare(a.b, b.b) < 0
		})
		sb.WriteString("{\n")
		for _, e := range v.ents {
			writeIndent(sb, ind+2)
			render(sb, e.k, ind+2)
			sb.WriteString(": ")
			render(sb, e.v, ind+2)
			sb.WriteByte('\n')
		}
		writeIndent(sb, ind)
		sb.WriteByte('}')
	}
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(data), "\n")
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for k := 1; k <= n; k++ {
		line := ""
		if k < len(lines) {
			line = lines[k]
		}
		line = strings.TrimSpace(line)
		b, err := hex.DecodeString(line)
		if err != nil {
			b = nil
		}
		fmt.Fprintf(out, "message %d:\n", k)
		v, ps, e := run(b)
		if e != nil {
			fmt.Fprintf(out, "error at byte %d: %s\n", e.pos, e.msg)
			continue
		}
		var sb strings.Builder
		render(&sb, v, 0)
		out.WriteString(sb.String())
		out.WriteString("\n")
		fmt.Fprintf(out, "ok values=%d depth=%d sum=%s\n", ps.count, ps.maxDepth, ps.sum.String())
	}
}
```