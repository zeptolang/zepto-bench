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

## Details people ask about

- A block has its own scope: a `let` inside `{ }` is not visible after it. A `let` may reuse an outer name and then hides it. Declare a variable before the `if` or loop when it is needed afterwards.
- Functions, structs, enums and globals can be used before they are declared, and functions can call each other recursively. Functions can read and change globals directly.
- Changing a struct or list that is stored in a list or map changes it there: `accounts[id].sum += 5`, `for p in people { p.age += 1 }`, `grid[y][x] = "#"`, `groups.setdefault(k, []).append(v)` and `m[k] += 1` (if `k` exists) all work.
- A list may grow while a `for` goes over it. A map or set may not change size during a loop over it: use `for k in list(m)`.
- Assigning to a tuple element or a character of a string is not possible. Build a new value.
- `return` works inside a loop, a `match` arm and a `try` block. `break` and `continue` work inside `match` and `try` too.
- `fail` has no result type, so it can stand where a value is expected: `let n = parse_int(s) ?? fail("not a number")`.
- A struct can contain optional references to its own type (`next: Node?`), and an enum variant can contain its own type (`Add(l: Expr, r: Expr)`), without any wrapper.
- Deep recursion (a million calls) is fine. Programs run about as fast as Go.
- `print()` prints an empty line. `print(x, end="")` prints no line end.

## Checked examples

Each line is an expression and its value.

**Strings and numbers**

    "a b  c ".split()  # ["a", "b", "c"]
    "a,,b".split(",")  # ["a", "", "b"]
    "k=v=w".split("=", 1)  # ["k", "v=w"]
    "  hi\n".strip()  # "hi"
    "a-b".replace("-", "")  # "ab"
    "abc".find("z")  # -1
    "héllo"[0] + str(len("héllo"))  # "h6"
    list("né")  # ["n", "é"]
    len(list("né"))  # 2
    "abc"[::-1]  # "cba"
    "".isdigit()  # false
    chr(ord("a") + 1)  # "b"
    int(" -12 ")  # -12
    int("ff", 16)  # 255
    parse_int("12x")  # none
    parse_int("-3") ?? 0  # -3
    str(1.0) + str(true)  # "1.0true"
    str([1, 2]) + str(("a", 1.5))  # "[1, 2]('a', 1.5)"
    7 / 2  # 3.5
    -7 // 2  # -4
    trunc_mod(-7, 2)  # -1
    int(3.9)  # 3
    round(2.5)  # 2
    round(2.345, 1)  # 2.3
    int(big(2) ** 62)  # 4611686018427387904
    wrap64(big(2) ** 63)  # -9223372036854775808
    (big(2) ** 64) % 10  # big(6)
    max(3, 7, 5)  # 7
    min([4, 2, 8])  # 2
    sum([x * 2 for x in [1, 2, 3]])  # 12

**Formatting**

    f"[{42:5}] [{42:<5}] [{"ab":5}] [{"ab":>5}] [{"ab":^6}]"  # "[   42] [42   ] [ab   ] [   ab] [  ab  ]"
    f"{7:03d} {-7:03d} {7:+d} {1234567:,}"  # "007 -07 +7 1,234,567"
    f"{2.5:.2f} {2.5:8.2f} {-0.5:+.1f} {0.256:.1%}"  # "2.50     2.50 -0.5 25.6%"
    f"{255:x} {255:08b} {255:#x} {255:04X}"  # "ff 11111111 0xff 00FF"
    f"{"x":*^5} {3:>{2 + 2}} {{}}"  # "**x**    3 {}"

**Lists, maps, sets, tuples**

    [1, 2, 3, 4][1:3]  # [2, 3]
    [1, 2, 3][-1]  # 3
    [1, 2] + [3]  # [1, 2, 3]
    [0] * 3  # [0, 0, 0]
    [3, 1, 2].index(1)  # 1
    2 in [1, 2] and "b" not in {"a": 1}  # true
    sorted(["b", "a"], reverse=true)  # ["b", "a"]
    sorted([(1, "z"), (1, "a"), (0, "q")])  # [(0, "q"), (1, "a"), (1, "z")]
    sorted(["bb", "a", "cc"], key=s => (-len(s), s))  # ["bb", "cc", "a"]
    sorted({"b": 1, "a": 2})  # ["a", "b"]
    {"a": 1}.get("z", 0)  # 0
    {"a": 1}.get("z")  # none
    [k for k, v in {"a": 1, "b": 2}.items() if v > 1]  # ["b"]
    len({1, 2} | {2, 3})  # 3
    (1, "a") < (1, "b")  # true
    (5, 6).1  # 6
    list(range(5, 0, -2))  # [5, 3, 1]
    list(enumerate(["x", "y"]))  # [(0, "x"), (1, "y")]
    list(zip([1, 2], ["a", "b"]))  # [(1, "a"), (2, "b")]
    reversed([1, 2, 3])  # [3, 2, 1]
    " ".join([str(n) for n in [1, 2]])  # "1 2"
    [[0] * 2 for _ in range(2)]  # [[0, 0], [0, 0]]
