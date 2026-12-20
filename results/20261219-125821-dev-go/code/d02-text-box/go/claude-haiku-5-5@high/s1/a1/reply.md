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

func main() {
	data, _ := io.ReadAll(os.Stdin)
	s := string(data)
	var header string
	rest := ""
	if idx := strings.IndexByte(s, '\n'); idx >= 0 {
		header = s[:idx]
		rest = s[idx+1:]
	} else {
		header = s
	}
	fields := strings.Fields(header)
	W := 1
	align := "L"
	if len(fields) >= 1 {
		if v, err := strconv.Atoi(fields[0]); err == nil {
			W = v
		}
	}
	if len(fields) >= 2 {
		align = fields[1]
	}

	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	// Split into paragraphs.
	var paragraphs [][]string
	var curWords []string
	lines := strings.Split(rest, "\n")
	totalWords := 0
	totalChars := 0
	totalBytes := 0
	for _, line := range lines {
		parts := strings.Split(line, " ")
		var lineWords []string
		for _, p := range parts {
			if p != "" {
				lineWords = append(lineWords, p)
			}
		}
		if len(lineWords) == 0 {
			if len(curWords) > 0 {
				paragraphs = append(paragraphs, curWords)
				curWords = nil
			}
			continue
		}
		for _, w := range lineWords {
			curWords = append(curWords, w)
			totalWords++
			totalChars += utf8.RuneCountInString(w)
			totalBytes += len(w)
		}
	}
	if len(curWords) > 0 {
		paragraphs = append(paragraphs, curWords)
	}

	// Wrap each paragraph.
	var wrapped [][]string
	for _, para := range paragraphs {
		var res []string
		cur := ""
		curLen := 0
		for _, w := range para {
			rs := []rune(w)
			n := len(rs)
			if n <= W {
				if curLen == 0 {
					cur = w
					curLen = n
				} else if curLen+1+n <= W {
					cur += " " + w
					curLen += 1 + n
				} else {
					res = append(res, cur)
					cur = w
					curLen = n
				}
			} else {
				if curLen > 0 {
					res = append(res, cur)
					cur = ""
					curLen = 0
				}
				for len(rs) > W {
					res = append(res, string(rs[:W]))
					rs = rs[W:]
				}
				cur = string(rs)
				curLen = len(rs)
			}
		}
		if curLen > 0 {
			res = append(res, cur)
		}
		wrapped = append(wrapped, res)
	}

	writeRow := func(content string, clen int) {
		gap := W - clen
		if gap < 0 {
			gap = 0
		}
		var left, right int
		switch align {
		case "R":
			left = gap
			right = 0
		case "C":
			left = gap / 2
			right = gap - left
		default:
			left = 0
			right = gap
		}
		out.WriteString("│ ")
		out.WriteString(strings.Repeat(" ", left))
		out.WriteString(content)
		out.WriteString(strings.Repeat(" ", right))
		out.WriteString(" │\n")
	}

	border := func(l, r string) {
		out.WriteString(l)
		out.WriteString(strings.Repeat("─", W+2))
		out.WriteString(r)
		out.WriteString("\n")
	}

	border("┌", "┐")
	for i, para := range wrapped {
		if i > 0 {
			writeRow(strings.Repeat(" ", W), W)
		}
		for _, line := range para {
			writeRow(line, utf8.RuneCountInString(line))
		}
	}
	border("└", "┘")
	fmt.Fprintf(out, "words=%d chars=%d bytes=%d\n", totalWords, totalChars, totalBytes)
}
```