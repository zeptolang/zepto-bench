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

func main() {
	data, _ := io.ReadAll(os.Stdin)
	content := string(data)

	var firstLine, text string
	if idx := strings.IndexByte(content, '\n'); idx >= 0 {
		firstLine = content[:idx]
		text = content[idx+1:]
	} else {
		firstLine = content
		text = ""
	}
	fields := strings.Fields(firstLine)
	W := 1
	align := byte('L')
	if len(fields) >= 1 {
		if v, err := strconv.Atoi(fields[0]); err == nil {
			W = v
		}
	}
	if len(fields) >= 2 && len(fields[1]) > 0 {
		align = fields[1][0]
	}

	// Split into paragraphs of words; split only on ASCII space.
	var paragraphs [][]string
	var cur []string
	for _, line := range strings.Split(text, "\n") {
		var words []string
		for _, w := range strings.Split(line, " ") {
			if w != "" {
				words = append(words, w)
			}
		}
		if len(words) == 0 {
			if len(cur) > 0 {
				paragraphs = append(paragraphs, cur)
				cur = nil
			}
		} else {
			cur = append(cur, words...)
		}
	}
	if len(cur) > 0 {
		paragraphs = append(paragraphs, cur)
	}

	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	formatLine := func(s string, n int) string {
		total := W - n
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
		return "│ " + strings.Repeat(" ", left) + s + strings.Repeat(" ", right) + " │\n"
	}

	out.WriteString("┌" + strings.Repeat("─", W+2) + "┐\n")

	totalWords := 0
	totalChars := 0
	totalBytes := 0

	for pi, para := range paragraphs {
		if pi > 0 {
			out.WriteString("│ " + strings.Repeat(" ", W) + " │\n")
		}
		var lines []string
		var curLine string
		curLen := 0
		emit := func() {
			lines = append(lines, curLine)
			curLine = ""
			curLen = 0
		}
		for _, word := range para {
			totalWords++
			wlen := utf8.RuneCountInString(word)
			totalChars += wlen
			totalBytes += len(word)
			if wlen <= W {
				if curLen == 0 {
					curLine = word
					curLen = wlen
				} else if curLen+1+wlen <= W {
					curLine += " " + word
					curLen += 1 + wlen
				} else {
					emit()
					curLine = word
					curLen = wlen
				}
			} else {
				if curLen > 0 {
					emit()
				}
				rs := []rune(word)
				for len(rs) > W {
					lines = append(lines, string(rs[:W]))
					rs = rs[W:]
				}
				curLine = string(rs)
				curLen = len(rs)
			}
		}
		if curLen > 0 {
			emit()
		}
		for _, l := range lines {
			out.WriteString(formatLine(l, utf8.RuneCountInString(l)))
		}
	}

	out.WriteString("└" + strings.Repeat("─", W+2) + "┘\n")
	out.WriteString("words=" + strconv.Itoa(totalWords) +
		" chars=" + strconv.Itoa(totalChars) +
		" bytes=" + strconv.Itoa(totalBytes) + "\n")
}
```