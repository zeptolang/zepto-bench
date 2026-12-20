```python
import sys


def main():
    data = sys.stdin.buffer.read().decode('utf-8')
    parts = data.split('\n', 1)
    header = parts[0].split()
    W = int(header[0])
    A = header[1].upper() if len(header) > 1 else 'L'
    text = parts[1] if len(parts) > 1 else ''

    # Collect paragraphs as lists of words
    paragraphs = []
    cur_words = []
    for line in text.split('\n'):
        if line.strip(' ') == '':
            if cur_words:
                paragraphs.append(cur_words)
                cur_words = []
        else:
            cur_words.extend(w for w in line.split(' ') if w != '')
    if cur_words:
        paragraphs.append(cur_words)

    total_words = 0
    total_chars = 0
    total_bytes = 0
    for para in paragraphs:
        for w in para:
            total_words += 1
            total_chars += len(w)
            total_bytes += len(w.encode('utf-8'))

    def wrap(words):
        lines = []
        cur = ''
        for word in words:
            n = len(word)
            if n <= W:
                if cur == '':
                    cur = word
                elif len(cur) + 1 + n <= W:
                    cur = cur + ' ' + word
                else:
                    lines.append(cur)
                    cur = word
            else:
                if cur != '':
                    lines.append(cur)
                    cur = ''
                rest = word
                while len(rest) > W:
                    lines.append(rest[:W])
                    rest = rest[W:]
                cur = rest
        if cur != '':
            lines.append(cur)
        return lines

    def fmt(line):
        pad = W - len(line)
        if A == 'R':
            body = ' ' * pad + line
        elif A == 'C':
            left = pad // 2
            right = pad - left
            body = ' ' * left + line + ' ' * right
        else:
            body = line + ' ' * pad
        return '\u2502 ' + body + ' \u2502'

    out = []
    out.append('\u250c' + '\u2500' * (W + 2) + '\u2510')
    for idx, para in enumerate(paragraphs):
        if idx > 0:
            out.append('\u2502 ' + ' ' * W + ' \u2502')
        for line in wrap(para):
            out.append(fmt(line))
    out.append('\u2514' + '\u2500' * (W + 2) + '\u2518')
    out.append('words=%d chars=%d bytes=%d' % (total_words, total_chars, total_bytes))

    sys.stdout.write('\n'.join(out) + '\n')


main()
```