```go
package main

import (
	"bufio"
	"io"
	"os"
	"strconv"
	"strings"
	"unicode/utf8"
)

func wrap(words []string, W int) [][]rune {
	var out [][]rune
	var cur []rune
	for _, w := range words {
		wr := []rune(w)
		if len(wr) <= W {
			if len(cur) == 0 {
				cur = wr
			} else if len(cur)+1+len(wr) <= W {
				nc := make([]rune, 0, len(cur)+1+len(wr))
				nc = append(nc, cur...)
				nc = append(nc, ' ')
				nc = append(nc, wr...)
				cur = nc
			} else {
				out = append(out, cur)
				cur = wr
			}
		} else {
			if len(cur) > 0 {
				out = append(out, cur)
				cur = nil
			}
			rest := wr
			for len(rest) > W {
				part := make([]rune, W)
				copy(part, rest[:W])
				out = append(out, part)
				rest = rest[W:]
			}
			nr := make([]rune, len(rest))
			copy(nr, rest)
			cur = nr
		}
	}
	if len(cur) > 0 {
		out = append(out, cur)
	}
	return out
}

func formatLine(line []rune, W int, A string) string {
	pad := W - len(line)
	if pad < 0 {
		pad = 0
	}
	var left, right int
	switch A {
	case "R":
		left, right = pad, 0
	case "C":
		left = pad / 2
		right = pad - left
	default:
		left, right = 0, pad
	}
	var sb strings.Builder
	sb.WriteString("│ ")
	sb.WriteString(strings.Repeat(" ", left))
	sb.WriteString(string(line))
	sb.WriteString(strings.Repeat(" ", right))
	sb.WriteString(" │")
	return sb.String()
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	s := string(data)
	var header, rest string
	idx := strings.IndexByte(s, '\n')
	if idx < 0 {
		header = s
	} else {
		header = s[:idx]
		rest = s[idx+1:]
	}
	f := strings.Fields(header)
	W := 1
	if len(f) > 0 {
		if v, err := strconv.Atoi(f[0]); err == nil {
			W = v
		}
	}
	A := "L"
	if len(f) > 1 {
		A = strings.ToUpper(f[1])
	}

	// Collect paragraphs.
	var paras [][]string
	var cur []string
	for _, line := range strings.Split(rest, "\n") {
		parts := strings.Split(line, " ")
		var words []string
		for _, p := range parts {
			if p != "" {
				words = append(words, p)
			}
		}
		if len(words) == 0 {
			if len(cur) > 0 {
				paras = append(paras, cur)
				cur = nil
			}
		} else {
			cur = append(cur, words...)
		}
	}
	if len(cur) > 0 {
		paras = append(paras, cur)
	}

	wr := bufio.NewWriter(os.Stdout)
	defer wr.Flush()

	nWords, nChars, nBytes := 0, 0, 0
	for _, p := range paras {
		for _, w := range p {
			nWords++
			nChars += utf8.RuneCountInString(w)
			nBytes += len(w)
		}
	}

	wr.WriteString("┌")
	wr.WriteString(strings.Repeat("─", W+2))
	wr.WriteString("┐\n")

	for pi, p := range paras {
		if pi > 0 {
			wr.WriteString("│ ")
			wr.WriteString(strings.Repeat(" ", W))
			wr.WriteString(" │\n")
		}
		lines := wrap(p, W)
		for _, ln := range lines {
			wr.WriteString(formatLine(ln, W, A))
			wr.WriteString("\n")
		}
	}

	wr.WriteString("└")
	wr.WriteString(strings.Repeat("─", W+2))
	wr.WriteString("┘\n")

	wr.WriteString("words=" + strconv.Itoa(nWords) +
		" chars=" + strconv.Itoa(nChars) +
		" bytes=" + strconv.Itoa(nBytes) + "\n")
}
```