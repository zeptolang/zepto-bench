# Zepto 0.1

Zepto is Python's library and expressions in a statically typed language with braces, compiled to a native program. **Write what you would write in Python; these are the differences.** There is nothing to import. If you get something wrong, the compiler says how to fix it.

```
# Comments start with a hash. This program reads a playlist, one "title;seconds;rating" per line.
enum Rating {
    Stars(n: int)
    Unrated

    fn text(self) -> str {
        return match self {
            Stars(5) => "best"
            Stars(n) => "*" * n
            Unrated => "-"
        }
    }
}

struct Song { title: str, secs: int, rating: Rating = Unrated, tags: [str] = [] }

fn parse(line: str) -> Song {
    let parts = line.split(";")
    if len(parts) != 3 { fail(f"bad line: {line}") }
    let song = Song(parts[0].strip(), int(parts[1]))
    let n = parse_int(parts[2])          # int? : none if it is not a number
    if n != none { song.rating = Stars(n) }
    return song
}

fn main() {
    let songs: [Song] = []
    let skipped = 0
    for i, line in enumerate(read_lines()) {
        try {
            songs.append(parse(line))
        } catch e {
            print(f"line {i + 1}: {e}")
            skipped += 1
        }
    }
    songs.sort(key=s => (-s.secs, s.title))
    for s in songs {
        print(f"{s.title:<12}{s.secs // 60:>3}:{s.secs % 60:02d} {s.rating.text()}")
    }
    let total = sum([s.secs for s in songs])
    let longest = songs[0].title if len(songs) > 0 else "nothing"
    print(total, longest, skipped)
}
```

- Blocks use `{ }`, comments `#`. Execution starts at `fn main()`. Conditions must be `bool`: `len(xs) > 0`, `x != none`. The constants are `true`, `false`, `none`.
- Types: `int` (64-bit, overflow is a runtime error), `big` (any size), `float`, `bool`, `str`, `[T]`, `{K: V}`, `{T}`, `(A, B)`, `T?`, `fn(A) -> R`, structs, enums. Types of variables are inferred; parameters and results need them. `int` converts to `float` or `big` by itself, everything else explicitly.
- `let x = 1` declares, `x = 2` assigns. `let xs: [int] = []` when the type is not clear. `let a, b = pair`. Inner functions (`fn` inside `fn`, or `x => x + 1`, `(a, b) => { ... }`) can change outer variables.
- Structs have fields with optional defaults (made anew each time) and methods with `self`; create them with `Item("pen", qty=3)`. They are references, and `==` on them means the same object. Enum variants can carry values: `Circle(2.0)`, `Empty`.
- `if` and `match` are statements or values; a block's value is its last expression. Patterns: literals, `Variant(a, _)`, tuples, `none`, a name, `_`, `1 | 2`, and guards `n if n > 9 =>`. A `match` on an enum must be complete.
- `T?` may be `none`. After `if x != none { ... }` or `if x == none { return }`, `x` is a plain `T`. `x!` insists on a value, `x ?? d` gives a default. `m.get(k)`, `parse_int(s)`, `parse_float(s)` and `read_line()` return optionals; `m.get(k, d)` does not.
- `fail("message")` raises; `try { } catch e { }` catches it and every runtime error, with `e` the message.
- `/` gives a `float`; `//` and `%` round down; `trunc_div` and `trunc_mod` round toward zero. `wrap64(x)` reduces a `big` to 64 bits as C does.
- A `str` is UTF-8 bytes: `len(s)`, `s[i]` and `s[a:b]` count bytes, while `for c in s` and `list(s)` give whole characters. `ord`, `chr`, `s.bytes()`. Map keys can be ints, floats, bools, strs, plain enums and tuples of them. Maps and sets keep insertion order.
- A negative index works only when written literally (`xs[-1]`). `pop(0)` is fast.
- Input: `read_all()`, `read_lines()` (a list, without line ends), `read_line()`. `print(..., sep=, end=)` is buffered and fast.
- Built in without import: `sqrt floor ceil log exp sin cos atan2 isqrt gcd pi inf heappush heappop exit eprint`.
- Not available: classes, inheritance, generics of your own, `import`, `*args`, generators, `with`.

## More programs

```
# Huffman codes: a recursive enum, a priority queue, maps, formatted output.
enum Tree { Leaf(c: str), Node(l: Tree, r: Tree) }

fn codes(t: Tree, prefix: str, out: {str: str}) {
    match t {
        Leaf(c) => { out[c] = prefix if prefix != "" else "0" }
        Node(l, r) => {
            codes(l, prefix + "0", out)
            codes(r, prefix + "1", out)
        }
    }
}

fn main() {
    let text = read_all().strip()
    let freq: {str: int} = {}
    for c in text { freq[c] = freq.get(c, 0) + 1 }
    let heap: [(int, int)] = []          # (weight, index into trees)
    let trees: [Tree] = []
    for c, n in sorted(freq.items()) {
        heappush(heap, (n, len(trees)))
        trees.append(Leaf(c))
    }
    while len(heap) > 1 {
        let n1, a = heappop(heap)
        let n2, b = heappop(heap)
        heappush(heap, (n1 + n2, len(trees)))
        trees.append(Node(trees[a], trees[b]))
    }
    if len(trees) == 0 { print("empty"); return }
    let table: {str: str} = {}
    codes(trees[-1], "", table)
    for c, code in table.items() { print(f"{c} {freq[c]:>4} {code}") }
    let bits = sum([len(table[c]) * n for c, n in freq.items()])
    print(f"{bits} bits, {bits / len(text):.2f} per character")
}
```

```
# Reading tokens by hand: "3h20m15s" to seconds, with errors and an optional.
struct Reader {
    s: str
    pos: int = 0

    fn peek(self) -> str { return self.s[self.pos] if self.pos < len(self.s) else "" }

    fn number(self) -> int? {
        let start = self.pos
        while self.peek().isdigit() { self.pos += 1 }
        if self.pos == start { return none }
        return int(self.s[start:self.pos])
    }
}

let UNITS = {"h": 3600, "m": 60, "s": 1}

fn seconds(s: str) -> int {
    let r = Reader(s)
    let total = 0
    while r.pos < len(s) {
        let n = r.number()
        if n == none { fail(f"number expected at {r.pos + 1}") }
        let unit = r.peek()
        if unit not in UNITS { fail("unknown unit") }
        r.pos += 1
        total += n * UNITS[unit]
    }
    return total
}

fn main() {
    for line in read_lines() {
        let result = ""
        try { result = str(seconds(line.strip())) } catch e { result = "error: " + e }
        print(result)
    }
}
```

```
# Game of life on a grid: nested lists, loops, sets of tuples.
fn main() {
    let lines = read_lines()
    let h, w, steps = [int(x) for x in lines[0].split()]
    let grid = [[c == "#" for c in lines[y + 1]] for y in range(h)]
    let seen: {str} = set()
    for step in range(steps) {
        let next = [[false] * w for _ in range(h)]
        for y in range(h) {
            for x in range(w) {
                let n = 0
                for dy, dx in [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)] {
                    let yy = y + dy
                    let xx = x + dx
                    if 0 <= yy < h and 0 <= xx < w and grid[yy][xx] { n += 1 }
                }
                next[y][x] = n == 3 or grid[y][x] and n == 2
            }
        }
        grid = next
        let key = "".join(["#" if c else "." for row in grid for c in row])
        if key in seen { print("repeats after step", step + 1); break }
        seen.add(key)
    }
    for row in grid { print("".join(["#" if c else "." for c in row])) }
}
```
