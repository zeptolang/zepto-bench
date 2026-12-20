```go
package main

import (
	"bufio"
	"io"
	"os"
	"strconv"
	"strings"
)

func splitWords(line string) []string {
	parts := strings.Split(line, " ")
	res := make([]string, 0, len(parts))
	for _, p := range parts {
		if p != "" {
			res = append(res, p)
		}
	}
	return res
}

func wrap(words []string, W int) [][]rune {
	lines := [][]rune{}
	var cur []rune
	for _, w := range words {
		r := []rune(w)
		if len(r) <= W {
			if len(cur) == 0 {
				cur = r
			} else if len(cur)+1+len(r) <= W {
				cur = append(cur, ' ')
				cur = append(cur, r...)
			} else {
				lines = append(lines, cur)
				cur = r
			}
		} else {
			if len(cur) > 0 {
				lines = append(lines, cur)
				cur = nil
			}
			for len(r) > W {
				lines = append(lines, r[:W])
				r = r[W:]
			}
			cur = r
		}
	}
	if len(cur) > 0 {
		lines = append(lines, cur)
	}
	return lines
}

func main() {
	data, _ := io.ReadAll(os.Stdin)
	s := string(data)
	header := s
	text := ""
	if idx := strings.IndexByte(s, '\n'); idx >= 0 {
		header = s[:idx]
		text = s[idx+1:]
	}
	hf := strings.Fields(header)
	W := 1
	A := "L"
	if len(hf) >= 1 {
		if v, err := strconv.Atoi(hf[0]); err == nil {
			W = v
		}
	}
	if len(hf) >= 2 {
		A = hf[1]
	}

	// Build paragraphs
	var paragraphs [][]string
	var curPara []string
	lines := strings.Split(text, "\n")
	for _, line := range lines {
		ws := splitWords(line)
		if len(ws) == 0 {
			if len(curPara) > 0 {
				paragraphs = append(paragraphs, curPara)
				curPara = nil
			}
		} else {
			curPara = append(curPara, ws...)
		}
	}
	if len(curPara) > 0 {
		paragraphs = append(paragraphs, curPara)
	}

	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	totalWords := 0
	totalChars := 0
	totalBytes := 0
	for _, p := range paragraphs {
		for _, w := range p {
			totalWords++
			totalChars += len([]rune(w))
			totalBytes += len(w)
		}
	}

	out.WriteString("┌" + strings.Repeat("─", W+2) + "┐\n")

	spaces := func(n int) string {
		if n <= 0 {
			return ""
		}
		return strings.Repeat(" ", n)
	}

	writeLine := func(content []rune) {
		pad := W - len(content)
		if pad < 0 {
			pad = 0
		}
		left, right := 0, 0
		switch A {
		case "R":
			left = pad
		case "C":
			left = pad / 2
			right = pad - left
		default:
			right = pad
		}
		out.WriteString("│ " + spaces(left) + string(content) + spaces(right) + " │\n")
	}

	for pi, p := range paragraphs {
		if pi > 0 {
			writeLine(nil)
		}
		wrapped := wrap(p, W)
		for _, l := range wrapped {
			writeLine(l)
		}
	}

	out.WriteString("└" + strings.Repeat("─", W+2) + "┘\n")
	out.WriteString("words=" + strconv.Itoa(totalWords) +
		" chars=" + strconv.Itoa(totalChars) +
		" bytes=" + strconv.Itoa(totalBytes) + "\n")
}
```