"""Build variants/precise.md: SPEC.md plus one-line examples whose results are checked by running them.

    python3 variants/make_precise.py > build/checks.zepto    then run it: every line must print "ok"
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKS = '''
Strings and numbers
"a b  c ".split() | ["a", "b", "c"]
"a,,b".split(",") | ["a", "", "b"]
"k=v=w".split("=", 1) | ["k", "v=w"]
"  hi\\n".strip() | "hi"
"a-b".replace("-", "") | "ab"
"abc".find("z") | -1
"héllo"[0] + str(len("héllo")) | "h6"
list("né") | ["n", "é"]
len(list("né")) | 2
"abc"[::-1] | "cba"
"".isdigit() | false
chr(ord("a") + 1) | "b"
int(" -12 ") | -12
int("ff", 16) | 255
parse_int("12x") | none
parse_int("-3") ?? 0 | -3
str(1.0) + str(true) | "1.0true"
str([1, 2]) + str(("a", 1.5)) | "[1, 2]('a', 1.5)"
7 / 2 | 3.5
-7 // 2 | -4
trunc_mod(-7, 2) | -1
int(3.9) | 3
round(2.5) | 2
round(2.345, 1) | 2.3
int(big(2) ** 62) | 4611686018427387904
wrap64(big(2) ** 63) | -9223372036854775808
(big(2) ** 64) % 10 | big(6)
max(3, 7, 5) | 7
min([4, 2, 8]) | 2
sum([x * 2 for x in [1, 2, 3]]) | 12
Formatting
f"[{42:5}] [{42:<5}] [{"ab":5}] [{"ab":>5}] [{"ab":^6}]" | "[   42] [42   ] [ab   ] [   ab] [  ab  ]"
f"{7:03d} {-7:03d} {7:+d} {1234567:,}" | "007 -07 +7 1,234,567"
f"{2.5:.2f} {2.5:8.2f} {-0.5:+.1f} {0.256:.1%}" | "2.50     2.50 -0.5 25.6%"
f"{255:x} {255:08b} {255:#x} {255:04X}" | "ff 11111111 0xff 00FF"
f"{"x":*^5} {3:>{2 + 2}} {{}}" | "**x**    3 {}"
Lists, maps, sets, tuples
[1, 2, 3, 4][1:3] | [2, 3]
[1, 2, 3][-1] | 3
[1, 2] + [3] | [1, 2, 3]
[0] * 3 | [0, 0, 0]
[3, 1, 2].index(1) | 1
2 in [1, 2] and "b" not in {"a": 1} | true
sorted(["b", "a"], reverse=true) | ["b", "a"]
sorted([(1, "z"), (1, "a"), (0, "q")]) | [(0, "q"), (1, "a"), (1, "z")]
sorted(["bb", "a", "cc"], key=s => (-len(s), s)) | ["bb", "cc", "a"]
sorted({"b": 1, "a": 2}) | ["a", "b"]
{"a": 1}.get("z", 0) | 0
{"a": 1}.get("z") | none
[k for k, v in {"a": 1, "b": 2}.items() if v > 1] | ["b"]
len({1, 2} | {2, 3}) | 3
(1, "a") < (1, "b") | true
(5, 6).1 | 6
list(range(5, 0, -2)) | [5, 3, 1]
list(enumerate(["x", "y"])) | [(0, "x"), (1, "y")]
list(zip([1, 2], ["a", "b"])) | [(1, "a"), (2, "b")]
reversed([1, 2, 3]) | [3, 2, 1]
" ".join([str(n) for n in [1, 2]]) | "1 2"
[[0] * 2 for _ in range(2)] | [[0, 0], [0, 0]]
'''
NOTES = '''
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

'''
lines, code = [], ["fn main() {"]
for l in CHECKS.strip().split("\n"):
    if " | " not in l:
        lines += ["", f"**{l}**", ""] if lines else [f"**{l}**", ""]
        continue
    i = l.rindex(" | ")
    a, b = l[:i], l[i + 3:]
    lines.append(f"    {a}  # {b}")
    code.append(f"    if ({a}) == ({b}) {{ print(\"ok\") }} else {{ print(\"BAD\", {a}) }}")
(HERE / "precise.md").write_text((HERE.parent / "SPEC.md").read_text().rstrip() + "\n" + NOTES + "\n".join(lines) + "\n")
print("\n".join(code + ["}"]))
