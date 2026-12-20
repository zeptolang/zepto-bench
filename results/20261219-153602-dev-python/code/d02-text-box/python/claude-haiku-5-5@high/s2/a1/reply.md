```python
import sys


def main():
    data = sys.stdin.buffer.read().decode('utf-8')
    if '\n' in data:
        header, text = data.split('\n', 1)
    else:
        header, text = data, ''
    parts = header.split()
    W = int(parts[0])
    A = parts[1].upper()

    # Collect paragraphs as lists of words.
    paragraphs = []
    cur_words = []
    for line in text.split('\n'):
        tokens = [t for t in line.split(' ') if t != '']
        if not tokens:
            if cur_words:
                paragraphs.append(cur_words)
                cur_words = []
        else:
            cur_words.extend(tokens)
    if cur_words:
        paragraphs.append(cur_words)

    all_words = [w for p in paragraphs for w in p]
    word_count = len(all_words)
    char_count = sum(len(w) for w in all_words)
    byte_count = sum(len(w.encode('utf-8')) for w in all_words)

    def wrap(words):
        lines = []
        cur = ""
        for word in words:
            n = len(word)
            if n <= W:
                if cur == "":
                    cur = word
                elif len(cur) + 1 + n <= W:
                    cur = cur + " " + word
                else:
                    lines.append(cur)
                    cur = word
            else:
                if cur != "":
                    lines.append(cur)
                    cur = ""
                rest = word
                while len(rest) > W:
                    lines.append(rest[:W])
                    rest = rest[W:]
                cur = rest
        if cur != "":
            lines.append(cur)
        return lines

    def fmt(content):
        total = W - len(content)
        if A == 'R':
            left = total
            right = 0
        elif A == 'C':
            left = total // 2
            right = total - left
        else:
            left = 0
            right = total
        return "\u2502 " + " " * left + content + " " * right + " \u2502"

    out = []
    out.append("\u250c" + "\u2500" * (W + 2) + "\u2510")
    for idx, p in enumerate(paragraphs):
        if idx > 0:
            out.append(fmt(" " * W))
        for ln in wrap(p):
            out.append(fmt(ln))
    out.append("\u2514" + "\u2500" * (W + 2) + "\u2518")
    out.append("words=%d chars=%d bytes=%d" % (word_count, char_count, byte_count))

    sys.stdout.write("\n".join(out) + "\n")
    sys.exit(0)


main()
```