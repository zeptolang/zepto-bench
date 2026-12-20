## Approach

The decoder is a recursive descent parser over the byte slice. Each message is decoded into a tree, and the tree is printed afterwards. The main points:

- **Errors** are raised with `panic(decErr{pos, msg})` and recovered in `run`, so the first error stops decoding and is reported with its position.
- **Big integers** use `math/big` throughout. Arguments of every type are `*big.Int`. Varints are collected as 7-bit digits and converted to a big integer by bit packing, which keeps long varints linear in length.
- **Huge counts** for lists and maps are clamped to `MaxInt64`. Each element consumes at least one byte, so the loop ends with a `truncated` error at the message length.
- **References** point at the same node as the string they copy. The string list `strs` gets an entry when a byte string or text ends, so a reference only sees strings that ended before its tag.
- **Decimals** are formatted from the signed digit integer and the scale. The digits are not counted as values and do not add to the sum.
- **Printing** passes an indentation level down. Elements are indented by 2 more than the line on which their container starts. Map entries are sorted with integer keys first, then text keys in byte order.

I have not compiled or run this code.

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
	kTrue
	kFalse
	kNull
	kDec
	kList
	kMap
)

type Node struct {
	kind  int
	ival  *big.Int
	bs    []byte
	scale int
	elems []*Node
	keys  []*Node
	vals  []*Node
}

type decErr struct {
	pos int
	msg string
}

type dec struct {
	data     []byte
	pos      int
	strs     []*Node
	count    int
	sum      *big.Int
	maxDepth int
}

func (d *dec) fail(pos int, msg string) {
	panic(decErr{pos, msg})
}

func (d *dec) readByte() byte {
	if d.pos >= len(d.data) {
		d.fail(len(d.data), "truncated")
	}
	b := d.data[d.pos]
	d.pos++
	return b
}

func (d *dec) readVarint() *big.Int {
	start := d.pos
	var digs []byte
	for {
		b := d.readByte()
		digs = append(digs, b&0x7f)
		if b&0x80 == 0 {
			if len(digs) > 1 && b == 0 {
				d.fail(start, "overlong varint")
			}
			break
		}
	}
	nbits := 7 * len(digs)
	le := make([]byte, (nbits+7)/8)
	for i, dg := range digs {
		for k := 0; k < 7; k++ {
			if ((dg >> uint(k)) & 1) == 1 {
				j := i*7 + k
				le[j>>3] |= 1 << uint(j&7)
			}
		}
	}
	be := make([]byte, len(le))
	for i := range le {
		be[i] = le[len(le)-1-i]
	}
	return new(big.Int).SetBytes(be)
}

func (d *dec) readArg(info byte) *big.Int {
	if info <= 27 {
		return big.NewInt(int64(info))
	}
	if info == 31 {
		return d.readVarint()
	}
	k := 1
	if info == 29 {
		k = 2
	} else if info == 30 {
		k = 8
	}
	var v uint64
	for i := 0; i < k; i++ {
		v = v<<8 | uint64(d.readByte())
	}
	return new(big.Int).SetUint64(v)
}

func (d *dec) lenOf(a *big.Int) int {
	rem := len(d.data) - d.pos
	if !a.IsInt64() || a.Int64() > int64(rem) {
		d.fail(len(d.data), "truncated")
	}
	return int(a.Int64())
}

func limit(a *big.Int) int64 {
	if !a.IsInt64() {
		return math.MaxInt64
	}
	return a.Int64()
}

func (d *dec) value(depth int) *Node {
	tagPos := d.pos
	tag := d.readByte()
	typ := tag >> 5
	info := tag & 31
	d.count++
	switch typ {
	case 0, 1:
		a := d.readArg(info)
		v := a
		if typ == 1 {
			v = new(big.Int).Sub(big.NewInt(-1), a)
		}
		d.sum.Add(d.sum, v)
		return &Node{kind: kInt, ival: v}
	case 2, 3:
		a := d.readArg(info)
		n := d.lenOf(a)
		start := d.pos
		bs := make([]byte, n)
		copy(bs, d.data[start:start+n])
		d.pos += n
		if typ == 2 {
			node := &Node{kind: kBytes, bs: bs}
			d.strs = append(d.strs, node)
			return node
		}
		for i, c := range bs {
			if c < 0x20 || c > 0x7e {
				d.fail(start+i, "bad text")
			}
		}
		node := &Node{kind: kText, bs: bs}
		d.strs = append(d.strs, node)
		return node
	case 4, 5:
		my := depth + 1
		if my > 64 {
			d.fail(tagPos, "too deep")
		}
		if my > d.maxDepth {
			d.maxDepth = my
		}
		a := d.readArg(info)
		cnt := limit(a)
		if typ == 4 {
			node := &Node{kind: kList}
			for i := int64(0); i < cnt; i++ {
				node.elems = append(node.elems, d.value(my))
			}
			return node
		}
		node := &Node{kind: kMap}
		seen := map[string]bool{}
		for i := int64(0); i < cnt; i++ {
			kp := d.pos
			if kp >= len(d.data) {
				d.fail(kp, "truncated")
			}
			kt := d.data[kp] >> 5
			if kt != 0 && kt != 1 && kt != 3 {
				d.fail(kp, "bad key")
			}
			k := d.value(my)
			var ks string
			if k.kind == kInt {
				ks = "i" + k.ival.String()
			} else {
				ks = "t" + string(k.bs)
			}
			if seen[ks] {
				d.fail(kp, "duplicate key")
			}
			seen[ks] = true
			v := d.value(my)
			node.keys = append(node.keys, k)
			node.vals = append(node.vals, v)
		}
		return node
	case 6:
		a := d.readArg(info)
		if !a.IsInt64() || a.Int64() > 1000 {
			d.fail(tagPos, "bad scale")
		}
		dp := d.pos
		if dp >= len(d.data) {
			d.fail(dp, "truncated")
		}
		dt := d.data[dp] >> 5
		if dt != 0 && dt != 1 {
			d.fail(dp, "bad digits")
		}
		dtag := d.readByte()
		da := d.readArg(dtag & 31)
		D := da
		if dt == 1 {
			D = new(big.Int).Sub(big.NewInt(-1), da)
		}
		return &Node{kind: kDec, ival: D, scale: int(a.Int64())}
	case 7:
		switch info {
		case 0:
			return &Node{kind: kFalse}
		case 1:
			return &Node{kind: kTrue}
		case 2:
			return &Node{kind: kNull}
		case 3:
			r := d.readVarint()
			if !r.IsInt64() || r.Int64() >= int64(len(d.strs)) {
				d.fail(tagPos, "bad reference")
			}
			return d.strs[r.Int64()]
		default:
			d.fail(tagPos, "bad simple value")
		}
	}
	return nil
}

func run(data []byte) (node *Node, d *dec, e *decErr) {
	d = &dec{data: data, sum: new(big.Int)}
	defer func() {
		if r := recover(); r != nil {
			if de, ok := r.(decErr); ok {
				e = &de
				node = nil
				return
			}
			panic(r)
		}
	}()
	node = d.value(0)
	if d.pos < len(data) {
		d.fail(d.pos, "trailing bytes")
	}
	return node, d, nil
}

func decStr(D *big.Int, A int) string {
	if A == 0 {
		return D.String()
	}
	abs := new(big.Int).Abs(D).String()
	if len(abs) < A+1 {
		abs = strings.Repeat("0", A+1-len(abs)) + abs
	}
	s := abs[:len(abs)-A] + "." + abs[len(abs)-A:]
	if D.Sign() < 0 {
		s = "-" + s
	}
	return s
}

func spaces(b *bytes.Buffer, k int) {
	for i := 0; i < k; i++ {
		b.WriteByte(' ')
	}
}

func write(b *bytes.Buffer, n *Node, ind int) {
	switch n.kind {
	case kInt:
		b.WriteString(n.ival.String())
	case kBytes:
		b.WriteByte('<')
		b.WriteString(hex.EncodeToString(n.bs))
		b.WriteByte('>')
	case kText:
		b.WriteByte('"')
		for _, c := range n.bs {
			if c == '"' || c == '\\' {
				b.WriteByte('\\')
			}
			b.WriteByte(c)
		}
		b.WriteByte('"')
	case kTrue:
		b.WriteString("true")
	case kFalse:
		b.WriteString("false")
	case kNull:
		b.WriteString("null")
	case kDec:
		b.WriteString(decStr(n.ival, n.scale))
	case kList:
		if len(n.elems) == 0 {
			b.WriteString("[]")
			return
		}
		b.WriteString("[\n")
		for _, e := range n.elems {
			spaces(b, ind+2)
			write(b, e, ind+2)
			b.WriteByte('\n')
		}
		spaces(b, ind)
		b.WriteByte(']')
	case kMap:
		if len(n.keys) == 0 {
			b.WriteString("{}")
			return
		}
		idx := make([]int, len(n.keys))
		for i := range idx {
			idx[i] = i
		}
		sort.Slice(idx, func(x, y int) bool {
			ka := n.keys[idx[x]]
			kb := n.keys[idx[y]]
			if ka.kind == kInt && kb.kind == kText {
				return true
			}
			if ka.kind == kText && kb.kind == kInt {
				return false
			}
			if ka.kind == kInt {
				return ka.ival.Cmp(kb.ival) < 0
			}
			return bytes.Compare(ka.bs, kb.bs) < 0
		})
		b.WriteString("{\n")
		for _, i := range idx {
			spaces(b, ind+2)
			write(b, n.keys[i], ind+2)
			b.WriteString(": ")
			write(b, n.vals[i], ind+2)
			b.WriteByte('\n')
		}
		spaces(b, ind)
		b.WriteByte('}')
	}
}

func main() {
	input, _ := io.ReadAll(os.Stdin)
	lines := strings.Split(string(input), "\n")
	n, _ := strconv.Atoi(strings.TrimSpace(lines[0]))
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	for k := 1; k <= n; k++ {
		line := ""
		if k < len(lines) {
			line = strings.TrimSpace(lines[k])
		}
		data, _ := hex.DecodeString(line)
		fmt.Fprintf(out, "message %d:\n", k)
		node, d, e := run(data)
		if e != nil {
			fmt.Fprintf(out, "error at byte %d: %s\n", e.pos, e.msg)
			continue
		}
		var b bytes.Buffer
		write(&b, node, 0)
		b.WriteByte('\n')
		out.Write(b.Bytes())
		fmt.Fprintf(out, "ok values=%d depth=%d sum=%s\n", d.count, d.maxDepth, d.sum.String())
	}
}
```