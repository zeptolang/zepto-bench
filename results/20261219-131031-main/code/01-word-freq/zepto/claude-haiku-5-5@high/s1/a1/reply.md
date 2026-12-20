```zepto
# Word frequency: count ASCII-letter words case-insensitively,
# print the top K by count (descending), then word (ascending).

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
    let start = -1
    let i = 0
    while i <= n {
        let is_l = false
        if i < n {
            let b = bs[i]
            is_l = (b >= 65 and b <= 90) or (b >= 97 and b <= 122)
        }
        if is_l {
            if start < 0 {
                start = i
            }
        } else {
            if start >= 0 {
                let w = text[start:i].lower()
                counts[w] = counts.get(w, 0) + 1
                start = -1
            }
        }
        i += 1
    }

    let pairs = counts.items()
    pairs.sort(key=p => (-p[1], p[0]))
    let m = min(k, len(pairs))
    for j in range(m) {
        let w, c = pairs[j]
        print(w, c)
    }
}
```