This program reads the lines, treats every non-ASCII-letter byte as a separator, and counts lowercased words in a map. It sorts by descending count, then ascending word, and prints the top K. Each word is taken as a slice of its line, so a very long word is not rebuilt character by character. I have not compiled it.

```zepto
fn main() {
    let lines = read_lines()
    if len(lines) == 0 {
        return
    }
    let k = int(lines[0].strip())
    let counts: {str: int} = {}
    for line in lines[1:] {
        let b = line.bytes()
        let n = len(b)
        let start = -1
        for i in range(n + 1) {
            let c = 0
            if i < n {
                c = b[i]
            }
            let alpha = (c >= 65 and c <= 90) or (c >= 97 and c <= 122)
            if alpha {
                if start < 0 {
                    start = i
                }
            } else {
                if start >= 0 {
                    let w = line[start:i].lower()
                    counts[w] = counts.get(w, 0) + 1
                    start = -1
                }
            }
        }
    }
    let items: [(str, int)] = []
    for w in counts.keys() {
        items.append((w, counts[w]))
    }
    items.sort(key=p => (-p[1], p[0]))
    for i in range(min(k, len(items))) {
        let p = items[i]
        print(p[0], p[1])
    }
}
```