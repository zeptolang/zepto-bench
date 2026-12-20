# Zepto 0.2

Zepto is a statically typed subset of Python 3.14 that compiles to a fast native program. Every Zepto program is also valid Python syntax. **Everything this sheet mentions behaves exactly as in Python, except where it says otherwise.** Write normal, simple, fully annotated Python.

```python
import sys

class Stars:
    n: int

class Unrated:
    pass

type Rating = Stars | Unrated

class Song:
    title: str
    secs: int
    rating: Rating
    tags: list[str] = []

def describe(r: Rating) -> str:
    match r:
        case Stars(5):
            return "best"
        case Stars(n):
            return "*" * n
        case Unrated():
            return "-"

def parse(line: str) -> Song:
    parts = line.split(";")
    if len(parts) != 3:
        raise ValueError(f"bad line: {line}")
    rating: Rating = Unrated()
    if parts[2].isdigit():
        rating = Stars(int(parts[2]))
    return Song(parts[0].strip(), int(parts[1]), rating)

def main() -> None:
    songs: list[Song] = []
    skipped = 0
    for i, line in enumerate(sys.stdin.read().splitlines()):
        try:
            songs.append(parse(line))
        except ValueError as e:
            print(f"line {i + 1}: {e}")
            skipped += 1
    songs.sort(key=lambda s: (-s.secs, s.title))
    for s in songs:
        print(f"{s.title:<12}{s.secs // 60:>3}:{s.secs % 60:02d} {describe(s.rating)}")
    total = sum(s.secs for s in songs)
    print(total, songs[0].title if songs else "nothing", skipped)

main()
```

## What differs from Python
1. **Static types.** Parameters and results need annotations. Types of variables are inferred from the first assignment; write `xs: list[int] = []` or `d: dict[str, int] = {}` when it is not clear. A type error stops the compilation.
2. **`int` is 64-bit.** Overflow raises `OverflowError`, it never wraps. `big` is an integer of any size: `big(x)`, `big("123")`. All integer operators, functions and formats work on `big`, an `int` converts to `big` by itself, and `int(b)` raises `OverflowError` if the value does not fit. `wrap64(b)` keeps the low 64 bits as a signed `int`, like C.
3. **`None` is checked.** A `T | None` must be checked before use: after `if x is None: return` or `if x is not None:`, `x` is a `T`. This also works for fields such as `node.next`, and with `and`, `or` and `while`. `if x:` is not allowed for an `int | None`, `float | None` or `str | None`.
4. **Classes are like dataclasses.** Declare the fields with types; objects are created with `Song("a", 60, rating=r)`, there is no `__init__` to write. Defaults such as `[]` are made anew for each object. `==` compares fields, `is` compares identity. There is no inheritance, except for exceptions.
5. **Unions replace inheritance.** `type Expr = Num | Add | Neg`, also with `int`, `str`, `list[Expr]` and so on. Take them apart with `match` or `isinstance(x, Num)`. A `match` on a union must handle every case or have `case _:`.

## Available
- Types: `int big float bool str list[T] dict[K, V] set[T] tuple[A, B] T | None`, `Callable[[A, B], R]`, classes, unions, `class Color(Enum)` with members `RED = 1`.
- Statements: `if while for` (also with `else`) `break continue return pass match try except finally raise assert del global nonlocal`, nested functions, `lambda`, unpacking `a, b = pair` and `first, *rest = xs`, `a = b = 0`, `x += 1`, `:=`.
- Expressions: all Python operators, chained comparisons, slices with negative indexes and steps, conditional expressions, comprehensions and generator expressions as arguments, f-strings with all format specs, `print(*xs)`.
- Exceptions: `Exception ValueError KeyError IndexError ZeroDivisionError OverflowError RuntimeError AssertionError EOFError`, your own `class ParseError(Exception): pass` (with fields if needed), `except (A, B) as e`, `str(e)`.
- Built-ins: `abs all any bool chr divmod enumerate filter float input int isinstance len list map max min ord pow print range reversed round set sorted str sum tuple zip dict hex bin repr`, with `key=`, `reverse=` and `default=`.
- All common methods of `str`, `list`, `dict` and `set`. Lists: `pop(0)` is fast.
- Modules (import them as usual): `sys` (`stdin.read()`, `stdin.readline()`, looping over `sys.stdin`, `stdout.write()`, `exit()`), `math`, `heapq`, `collections` (`deque`, `defaultdict`, `Counter`), `bisect`, `functools` (`cache`, `cmp_to_key`).

## Not available
`*args`, `**kwargs`, decorators other than `@dataclass`, `@property`, `@staticmethod` and `@cache`, `yield`, `with`, `async`, `eval`, `getattr`, operator methods other than `__str__`, `__eq__`, `__lt__`, changing a variable's type in a loop, other modules (`re`, `json`, `datetime`, `decimal`, `fractions`, `itertools` and so on).
