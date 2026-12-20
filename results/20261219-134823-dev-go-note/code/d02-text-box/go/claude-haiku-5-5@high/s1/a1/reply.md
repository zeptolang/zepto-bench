```go
package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"unicode/utf8"
)

// splitSpaces splits a line only on U+0020 and drops empty pieces.
func splitSpaces(line string) []string {
	parts := strings.Split(line, " ")
	res := make([]string, 0, len(parts))
	for _, p := range parts {
		if p != "" {
			res = append(res, p)
		}
	}
	return res
}

func spaces(k int) string {
	if k <= 0 {
		return ""
	}
	return strings.Repeat(" ", k)
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	s := string(data)

	var first, text string
	idx := strings.IndexByte(s, '\n')
	if idx < 0 {
		first = s
		text = ""
	} else {
		first = s[:idx]
		text = s[idx+1:]
	}

	f := strings.Fields(first)
	W := 1
	if len(f) > 0 {
		if v, err := strconv.Atoi(f[0]); err == nil {
			W = v
		}
	}
	align := byte('L')
	if len(f) > 1 && len(f[1]) > 0 {
		align = f[1][0]
	}

	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	// Collect paragraphs as lists of words.
	var paras [][]string
	var cur []string
	for _, line := range strings.Split(text, "\n") {
		words := splitSpaces(line)
		if len(words) == 0 {
			if len(cur) > 0 {
				paras = append(paras, cur)
				cur = nil
			}
			continue
		}
		cur = append(cur, words...)
	}
	if len(cur) > 0 {
		paras = append(paras, cur)
	}

	// Statistics.
	totalWords := 0
	totalChars := 0
	totalBytes := 0
	for _, p := range paras {
		for _, w := range p {
			totalWords++
			totalChars += utf8.RuneCountInString(w)
			totalBytes += len(w)
		}
	}

	// Wrap each paragraph.
	var groups [][]string
	for _, p := range paras {
		var lines []string
		curLine := ""
		curLen := 0
		emit := func(l string) {
			lines = append(lines, l)
		}
		for _, w := range p {
			wr := []rune(w)
			n := len(wr)
			if n <= W {
				if curLen == 0 {
					curLine = w
					curLen = n
				} else if curLen+1+n <= W {
					curLine += " " + w
					curLen += 1 + n
				} else {
					emit(curLine)
					curLine = w
					curLen = n
				}
			} else {
				if curLen > 0 {
					emit(curLine)
					curLine = ""
					curLen = 0
				}
				rest := wr
				for len(rest) > W {
					emit(string(rest[:W]))
					rest = rest[W:]
				}
				curLine = string(rest)
				curLen = len(rest)
			}
		}
		if curLen > 0 {
			emit(curLine)
		}
		groups = append(groups, lines)
	}

	// Output.
	out.WriteString("┌" + strings.Repeat("─", W+2) + "┐\n")

	renderLine := func(line string) {
		l := utf8.RuneCountInString(line)
		total := W - l
		if total < 0 {
			total = 0
		}
		var left, right int
		switch align {
		case 'R':
			left = total
			right = 0
		case 'C':
			left = total / 2
			right = total - left
		default:
			left = 0
			right = total
		}
		out.WriteString("│ ")
		out.WriteString(spaces(left))
		out.WriteString(line)
		out.WriteString(spaces(right))
		out.WriteString(" │\n")
	}

	for gi, lines := range groups {
		if gi > 0 {
			out.WriteString("│ " + spaces(W) + " │\n")
		}
		for _, l := range lines {
			renderLine(l)
		}
	}

	out.WriteString("└" + strings.Repeat("─", W+2) + "┘\n")
	fmt.Fprintf(out, "words=%d chars=%d bytes=%d\n", totalWords, totalChars, totalBytes)
}
```