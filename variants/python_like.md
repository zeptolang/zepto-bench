# Zepto 0.1

Zepto is a statically typed language with Python's syntax, expressions and library, compiled to a native program. **Write what you would write in Python; these are the differences.** There is nothing to import. If you get something wrong, the compiler says how to fix it.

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

- Execution starts at `def main()`. Conditions must be `bool`: `len(xs) > 0`, `x is not None`.
- Types: `int` (64-bit, overflow is a runtime error), `big` (any size), `float`, `bool`, `str`, `list[T]`, `dict[K, V]`, `set[T]`, `tuple[A, B]`, `T | None`, `Callable[[A], R]`, classes, enums. Types of variables are inferred and a variable keeps its type; parameters and results need annotations. `int` converts to `float` or `big` by itself, everything else explicitly.
- `xs: list[int] = []` when the type is not clear. Inner functions and lambdas can change outer variables without `nonlocal` or `global`.
- Classes work like dataclasses: fields with optional defaults (made anew each time) and methods with `self`; create them with `Item("pen", qty=3)`. There is no `__init__`. `==` on them means the same object. Enum variants can carry values: `Circle(2.0)`, `Empty`.
- `match` patterns: literals, `Variant(a, _)`, tuples, `None`, a name, `_`, `1 | 2`, and guards `case n if n > 9:`. A `match` on an enum must be complete.
- `T | None` may be `None`. After `if x is not None:` or `if x is None: return`, `x` is a plain `T`. `x!` insists on a value, `x ?? d` gives a default. `m.get(k)`, `parse_int(s)`, `parse_float(s)` and `read_line()` return optionals; `m.get(k, d)` does not.
- `fail("message")` raises; `try: ... except e: ...` catches it and every runtime error, with `e` the message.
- `/` gives a `float`; `//` and `%` round down; `trunc_div` and `trunc_mod` round toward zero. `wrap64(x)` reduces a `big` to 64 bits as C does.
- A `str` is UTF-8 bytes: `len(s)`, `s[i]` and `s[a:b]` count bytes, while `for c in s` and `list(s)` give whole characters. `ord`, `chr`, `s.bytes()`. Dict keys can be ints, floats, bools, strs, plain enums and tuples of them. Dicts and sets keep insertion order.
- A negative index works only when written literally (`xs[-1]`). `pop(0)` is fast.
- Input: `read_all()`, `read_lines()` (a list, without line ends), `read_line()`. `print(..., sep=, end=)` is buffered and fast.
- Built in without import: `sqrt floor ceil log exp sin cos atan2 isqrt gcd pi inf heappush heappop exit eprint`.
- Not available: inheritance, generics of your own, `import`, `*args`, generators, `with`.
