The approach: parse each number into a `big` in 18-digit chunks, which keeps every intermediate value within `int` range, then multiply the two `big` values and print the product. I haven't compiled this, so the `big(...)` and `10 ** take` usages are based on the reference sheet rather than a test run.

```zepto
fn parse_big(s: str) -> big {
    let t = s
    let neg = false
    if t.startswith("-") {
        neg = true
        t = t[1:]
    }
    let n = len(t)
    let acc: big = big(0)
    let first = n % 18
    if first == 0 {
        first = 18
    }
    let pos = 0
    let take = first
    while pos < n {
        let chunk = int(t[pos:pos + take])
        acc = acc * (10 ** take) + big(chunk)
        pos += take
        take = 18
    }
    if neg {
        acc = -acc
    }
    return acc
}

fn main() {
    let lines = read_lines()
    let a = parse_big(lines[0].strip())
    let b = parse_big(lines[1].strip())
    let p = a * b
    print(p)
}
```