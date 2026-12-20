This reads the two non-empty lines, converts each with `big(...)`, and prints the product. It relies on the reference's `big` type for arbitrary-precision arithmetic and on `big(str)` parsing a decimal string, which the reference implies but does not spell out. I have not compiled it.

```zepto
# Multiply two arbitrarily large signed integers, one per line.
fn main() {
    let nums: [str] = []
    for line in read_lines() {
        let t = line.strip()
        if len(t) > 0 {
            nums.append(t)
        }
    }
    let a = big(nums[0])
    let b = big(nums[1])
    print(a * b)
}
```