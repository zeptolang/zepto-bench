This reads the two lines, converts them to `big` integers, multiplies them, and prints the result. I haven't compiled it. It assumes `big(str)` parses a decimal string, which the reference sheet implies but doesn't state explicitly.

```zepto
fn main() {
    let lines = read_lines()
    let a = big(lines[0].strip())
    let b = big(lines[1].strip())
    let p = a * b
    print(str(p))
}
```