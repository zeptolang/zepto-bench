This reads all input, takes `K` from the first line, and scans the rest byte by byte. Each run of ASCII letters is lowercased and counted in a map. The entries are then sorted by descending count and ascending word, and the first `K` are printed. I have not compiled or run it.

```zepto
fn is_letter(b: int) -> bool {
    return (b >= 65 and b <= 90) or (b >= 97 and b <= 122)
}

fn main() {
    let data = read_all()
    let nl = data.find("\n")
    let k = 0
    let text = ""
    if nl < 0 {
        k = int(data.strip())
    } else {
        k = int(data[0:nl].strip())
        text = data[nl + 1:]
    }

    let bs = text.bytes()
    let n = len(bs)
    let counts: {str: int} = {}
    let i = 0
    while i < n {
        if is_letter(bs[i]) {
            let start = i
            while i < n and is_letter(bs[i]) {
                i += 1
            }
            let w = text[start:i].lower()
            counts[w] = counts.get(w, 0) + 1
        } else {
            i += 1
        }
    }

    let items = counts.items()
    items.sort(key=p => (-p[1], p[0]))
    let limit = min(k, len(items))
    for j in range(limit) {
        let w, c = items[j]
        print(f"{w} {c}")
    }
}
```