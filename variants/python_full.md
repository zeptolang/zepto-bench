# Zepto 0.1

Zepto is a small statically typed language that compiles to a native program. It has the syntax and the everyday library of Python. **Whatever also exists in Python behaves as in Python**, unless this sheet says otherwise. There is nothing to import.

```
# Comments start with a hash. This program reads a playlist, one "title;seconds;rating" per line.
enum Rating:
    Stars(n: int)
    Unrated

    def text(self) -> str:
        match self:
            case Stars(5): return "best"
            case Stars(n): return "*" * n
            case Unrated: return "-"

class Song:
    title: str
    secs: int
    rating: Rating = Unrated
    tags: list[str] = []

def parse(line: str) -> Song:
    parts = line.split(";")
    if len(parts) != 3:
        fail(f"bad line: {line}")
    song = Song(parts[0].strip(), int(parts[1]))
    n = parse_int(parts[2])          # int | None: None if it is not a number
    if n is not None:
        song.rating = Stars(n)
    return song

def main():
    songs: list[Song] = []
    skipped = 0
    for i, line in enumerate(read_lines()):
        try:
            songs.append(parse(line))
        except e:
            print(f"line {i + 1}: {e}")
            skipped += 1
    songs.sort(key=lambda s: (-s.secs, s.title))
    for s in songs:
        print(f"{s.title:<12}{s.secs // 60:>3}:{s.secs % 60:02d} {s.rating.text()}")
    total = sum(s.secs for s in songs)
    longest = songs[0].title if len(songs) > 0 else "nothing"
    print(total, longest, skipped)
```

## Program
- A file holds `def`, `class`, `enum` and global variables, in any order. Execution starts at `def main()`.
- Layout is as in Python: blocks are indented after `:`. Conditions must be `bool`: write `len(xs) > 0`, `x is not None`.

## Types
`int` (64-bit, overflow is a runtime error, never wraps), `big` (integer of any size), `float`, `bool`, `str`, `list[T]`, `dict[K, V]`, `set[T]`, `tuple[A, B]`, optional `T | None`, function `Callable[[A, B], R]`, classes and enums.
- `int` converts to `float` or `big` by itself where one is needed. Every other conversion is explicit: `int(x)`, `float(x)`, `big(x)`, `str(x)`. `int(big)` fails if the value does not fit, and `wrap64(x)` turns a `big` into an `int` modulo 2^64, like C.
- Every integer operator, format and function (`trunc_div`, `gcd`, `pow`, ...) also works on `big`. A literal too large for `int` is a `big`.
- Lists, dicts, sets and class objects are references, as in Python: assigning or passing one does not copy it. Use `.copy()`. `str`, tuples and enum values are immutable.
- Dict keys and set elements: `int`, `float`, `bool`, `str`, enums without payloads, and tuples of these.
- Dicts and sets keep insertion order.
- `==` compares contents, except for class objects, where it means "the same object". `<` works on numbers, strings (by byte), bools, lists and tuples.

## Variables and functions
- `x = 1` creates a variable, whose type never changes. `xs: list[int] = []` gives the type when it is not clear. `a, b = pair`, `x, y = line.split()` and `a, b = b, a` work. A variable belongs to the whole function, as in Python.
- `def add(a: int, b: int = 0) -> int:`. Parameter types are required. Leave out `-> T` when nothing is returned.
- `lambda x: x + 1`, and a `def` inside another `def`, can read and change the variables around them; `global` and `nonlocal` are not needed.
- There are no user-defined generics, inheritance, operator overloading, decorators, generators, `*args` or modules.

## Classes and enums
- Classes work like dataclasses. Create objects with `Item("pen", qty=3)`; there is no `__init__`. Fields without a default are required, but a `T | None` field defaults to `None`. A default such as `[]` or `{}` is made anew for each object.
- Methods are written inside the `class` or `enum` body: `def total(self, price: int) -> int:`, called as `it.total(5)`.
- Create enum values by variant name: `Circle(2.0)`, `Empty` (or `Shape.Empty`).

## Control flow
- `if`, `elif`, `else`, `while`, `for x in xs:`, `for a, b in pairs:`, `break`, `continue`. `for` goes over lists, strings (characters), dicts (keys), sets and `range(...)`. `a if a > b else b` works.
- `match x:` with `case pattern:`. Patterns: literals, `Variant(p, q)`, tuples `(p, q)`, `None`, a name (matches anything else and binds it), `_`, alternatives `"a" | "b"`, and a guard: `case n if n > 9:`. A `match` on an enum must cover every variant or have `case _`.

## Optionals
`T | None` is either a `T` or `None`. `x!` takes the value (runtime error if `None`), and `x ?? d` uses `d` instead of `None`. After a check such as `if x is not None:` or `if x is None: return`, `x` can be used as a plain `T`. This also works for fields such as `node.next`.

## Errors
`fail("message")` stops the program with that message, unless a surrounding `try: ... except e: ...` handles it. `e` is the message, a `str`. Runtime errors (bad index, missing key, overflow, division by zero, `int("x")`) can be caught in the same way.

## Operators
`+ - * / // % **`, `== != < <= > >=`, `and or not`, `in`, `not in`, `& | ^ ~ << >>`, `??`, and `+=` and the like, with Python's precedence. Chains such as `a <= x < b` work.
- `/` always gives a `float`. `//` and `%` on integers round down, as in Python: `-7 // 2 == -4`, `-7 % 2 == 1`. For rounding toward zero, as in C, use `trunc_div(a, b)` and `trunc_mod(a, b)`.
- `+` joins strings and lists. `"ab" * 3` and `[0] * n` repeat. For nested lists write `[[0] * w for _ in range(h)]`.

## Strings
- `"..."` or `'...'` with escapes `\n \t \\ \" \' \0 \xHH \u{1F600}`. Multi-line: `"""..."""`. There is no separate character type.
- `f"{x} {y:>8} {z:.2f} {n:05d} {m:+d} {h:x}"` uses Python's format rules. Write `{{` for a literal brace. Plain strings do not interpolate.
- A `str` is UTF-8 bytes. `len(s)`, `s[i]` and `s[a:b]` count **bytes**, and `s[i]` is a one-byte `str`. `for c in s` and `list(s)` go over whole characters. `ord(c)` gives the code point, `chr(n)` the character, `s.bytes()` a `list[int]`.
- Methods: `split strip lstrip rstrip splitlines join replace find rfind count startswith endswith removeprefix removesuffix upper lower isdigit isalpha isalnum isspace isupper islower ljust rjust center zfill`. The `is...` methods look only at ASCII.

## Lists, dicts, sets
- Index and slice as in Python: `xs[0]`, `xs[-1]`, `xs[a:b]`, `xs[::-1]`. A slice is a copy. A negative index must be written literally: an index that is computed and turns out negative is a runtime error.
- Lists: `append extend insert pop remove index count sort reverse copy clear`. `pop(0)` is fast, so a list is also a queue.
- Dicts: `m[k]` fails if `k` is missing, `m.get(k)` gives `V | None`, `m.get(k, d)` gives `V`. Also `keys values items pop setdefault update copy clear` and `k in m`. `keys()`, `values()` and `items()` return lists.
- Sets: `{1, 2}`, `set()`, `set(xs)`, `add remove discard`, `| & - ^`, `x in s`.
- Comprehensions: `[x * 2 for x in xs if x > 0]`, `{k: v for k, v in pairs}`, `{x for x in xs}`.

## Built-in functions
- Input: `read_all() -> str`, `read_lines() -> list[str]` (without line ends), `read_line() -> str | None` (`None` at the end of input).
- Output: `print(a, b, sep=" ", end="\n")`. Values print as in Python. Output is buffered, so `print` is fast. `eprint` writes to stderr. `exit(code)`.
- `len range enumerate zip sorted reversed min max sum any all abs round divmod pow ord chr list set str int float big bool`. `sorted`, `sort`, `min` and `max` take `key=`, and the sorts take `reverse=True`. Sorting is stable.
- `parse_int(s) -> int | None` and `parse_float(s) -> float | None` give `None` for bad input, where `int(s)` fails. `int(s, 16)` reads another base.
- `sqrt floor ceil sin cos tan atan2 exp log isqrt gcd`, and the constants `pi` and `inf`. `floor` and `ceil` return `int`.
- Priority queue on a list, smallest first: `heappush(h, x)`, `heappop(h)`. Use tuples to set the order.
