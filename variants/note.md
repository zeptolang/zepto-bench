# Zepto 0.1

Zepto is a small statically typed language that compiles to a native program. It has braces and `fn` like Rust or Swift, and the everyday library of Python. **Where a name below also exists in Python, it behaves as in Python**, unless this sheet says otherwise. There is nothing to import.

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

## Program
- A file holds `fn`, `struct`, `enum`, `type Name = T` and global `let` declarations, in any order. Execution starts at `fn main()`.
- A newline ends a statement, except inside `()` and `[]`, after a binary operator or comma, and before a line that starts with `.`, `and`, `or`.
- Blocks always have braces. Conditions need no parentheses and must be `bool`: write `len(xs) > 0`, `x != none`.

## Types
`int` (64-bit, overflow is a runtime error, never wraps), `big` (integer of any size), `float`, `bool`, `str`, list `[T]`, map `{K: V}`, set `{T}`, tuple `(A, B)`, optional `T?`, function `fn(A, B) -> R`, structs and enums.
- `int` converts to `float` or `big` by itself where one is needed. Every other conversion is explicit: `int(x)`, `float(x)`, `big(x)`, `str(x)`. `int(big)` fails if the value does not fit, and `wrap64(x)` turns a `big` into an `int` modulo 2^64, like C.
- Every integer operator, format and function (`trunc_div`, `gcd`, `pow`, ...) also works on `big`. A literal too large for `int` is a `big`.
- Lists, maps, sets and structs are references, as in Python: assigning or passing one does not copy it. Use `.copy()`. `str`, tuples and enum values are immutable.
- Map keys and set elements: `int`, `float`, `bool`, `str`, enums without payloads, and tuples of these.
- Maps and sets keep insertion order.
- `==` compares contents, except for structs, where it means "the same object". `<` works on numbers, strings (by byte), bools, lists and tuples.

## Variables and functions
- `let x = 1` declares a variable, and `x = 2` changes it. Every variable can be changed. `let xs: [int] = []` gives the type when it is not clear. `let a, b = pair`, `let x, y = line.split()` and `a, b = b, a` work.
- `fn add(a: int, b: int = 0) -> int { return a + b }`. Parameter types are required. Leave out `-> T` when nothing is returned.
- Function values: `x => x + 1`, `(a, b) => a + b`, `(a: int) => { ...; return a }`. They can read and change the variables around them. So can an `fn` declared inside another `fn`.
- There are no user-defined generics, classes, inheritance, operator overloading or modules.

## Structs and enums
- Create structs like function calls: `Item("pen", qty=3)`. Fields without a default are required, but a `T?` field defaults to `none`. A default such as `[]` or `{}` is made anew for each struct.
- Methods are written inside the `struct` or `enum` body: `fn total(self, price: int) -> int { return self.qty * price }`, called as `it.total(5)`.
- Create enum values by variant name: `Circle(2.0)`, `Empty` (or `Shape.Empty`).

## Control flow
- `if a { } elif b { } else { }`, `while c { }`, `for x in xs { }`, `for a, b in pairs { }`, `break`, `continue`. `for` goes over lists, strings (characters), maps (keys), sets and `range(...)`.
- `if` and `match` are also expressions: `let m = if a > b { a } else { b }`. Python's `a if a > b else b` works too. The value of a block is its last expression.
- `match x { pattern => result, ... }`, with arms separated by newlines or commas. The result is an expression, a statement or a `{ block }`. Patterns: literals, `Variant(p, q)`, tuples `(p, q)`, `none`, a name (matches anything else and binds it), `_`, alternatives `"a" | "b"`, and a guard: `n if n > 9 => ...`. A `match` on an enum must cover every variant or have `_`.

## Optionals
`T?` is either a `T` or `none`. `x!` takes the value (runtime error if `none`), and `x ?? d` uses `d` instead of `none`. After a check such as `if x != none { ... }` or `if x == none { return }`, `x` can be used as a plain `T`. This also works for fields such as `node.next`.

## Errors
`fail("message")` stops the program with that message, unless a surrounding `try { ... } catch e { ... }` handles it. `e` is the message, a `str`. Runtime errors (bad index, missing key, overflow, division by zero, `int("x")`) can be caught in the same way.

## Operators
`+ - * / // % **`, `== != < <= > >=`, `and or not`, `in`, `not in`, `& | ^ ~ << >>`, `??`, and `+=` and the like, with Python's precedence. Chains such as `a <= x < b` work.
- `/` always gives a `float`. `//` and `%` on integers round down, as in Python: `-7 // 2 == -4`, `-7 % 2 == 1`. For rounding toward zero, as in C, use `trunc_div(a, b)` and `trunc_mod(a, b)`.
- `+` joins strings and lists. `"ab" * 3` and `[0] * n` repeat. For nested lists write `[[0] * w for _ in range(h)]`.

## Strings
- `"..."` or `'...'` with escapes `\n \t \\ \" \' \0 \xHH \u{1F600}`. Multi-line: `"""..."""`. There is no separate character type.
- `f"{x} {y:>8} {z:.2f} {n:05d} {m:+d} {h:x}"` uses Python's format rules. Write `{{` for a literal brace. Plain strings do not interpolate.
- A `str` is UTF-8 bytes. `len(s)`, `s[i]` and `s[a:b]` count **bytes**, and `s[i]` is a one-byte `str`. `for c in s` and `list(s)` go over whole characters. `ord(c)` gives the code point, `chr(n)` the character, `s.bytes()` a `[int]`.
- Methods: `split strip lstrip rstrip splitlines join replace find rfind count startswith endswith removeprefix removesuffix upper lower isdigit isalpha isalnum isspace isupper islower ljust rjust center zfill`. The `is...` methods look only at ASCII.

## Lists, maps, sets
- Index and slice as in Python: `xs[0]`, `xs[-1]`, `xs[a:b]`, `xs[::-1]`. A slice is a copy. A negative index must be written literally: an index that is computed and turns out negative is a runtime error.
- Lists: `append extend insert pop remove index count sort reverse copy clear`. `pop(0)` is fast, so a list is also a queue.
- Maps: `m[k]` fails if `k` is missing, `m.get(k)` gives `V?`, `m.get(k, d)` gives `V`. Also `keys values items pop setdefault update copy clear` and `k in m`. `keys()`, `values()` and `items()` return lists.
- Sets: `{1, 2}`, `set()`, `set(xs)`, `add remove discard`, `| & - ^`, `x in s`.
- Comprehensions: `[x * 2 for x in xs if x > 0]`, `{k: v for k, v in pairs}`, `{x for x in xs}`.

## Built-in functions
- Input: `read_all() -> str`, `read_lines() -> [str]` (without line ends), `read_line() -> str?` (`none` at the end of input).
- Output: `print(a, b, sep=" ", end="\n")`. Values print as in Python, except `true`, `false` and `none`. Output is buffered, so `print` is fast. `eprint` writes to stderr. `exit(code)`.
- `len range enumerate zip sorted reversed min max sum any all abs round divmod pow ord chr list set str int float big bool`. `sorted`, `sort`, `min` and `max` take `key=`, and the sorts take `reverse=true`. Sorting is stable.
- `parse_int(s) -> int?` and `parse_float(s) -> float?` give `none` for bad input, where `int(s)` fails. `int(s, 16)` reads another base.
- `sqrt floor ceil sin cos tan atan2 exp log isqrt gcd`, and the constants `pi` and `inf`. `floor` and `ceil` return `int`.
- Priority queue on a list, smallest first: `heappush(h, x)`, `heappop(h)`. Use tuples to set the order.

## How to work

Plan the algorithm, then write the program once. Do not draft it twice and do not re-check its syntax against this sheet: the compiler finds such mistakes and says how to fix them, and you get another attempt.
