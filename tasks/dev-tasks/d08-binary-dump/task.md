---
title: Binary message dump
tags: hard, parsing, bytes, bigint, recursion, errors
time_limit: 5
---
Decode messages in a compact binary format and print them as indented text. Some integers in this task do not fit in 64 bits (some have hundreds of digits) and must be handled exactly.

## Input

The first line contains the number of messages `n` (1 ≤ n ≤ 5000). Then `n` lines follow, one message each: the bytes of the message, each as two hexadecimal digits (upper or lower case), with nothing between them. An empty line is a message of 0 bytes. The digits are always valid and their number is even. Bytes of a message are numbered from 0.

## The format

A message is exactly one *value*. A value starts with a *tag byte*. Its upper 3 bits are the type (0 to 7), its lower 5 bits are called `info` (0 to 31).

For types 0 to 6, a non-negative integer called the *argument* follows from `info`:

- `info` 0 to 27: the argument is `info` itself; no more bytes are used.
- 28, 29, 30: the argument is the unsigned integer in the next 1, 2 or 8 bytes, most significant byte first.
- 31: the argument is a *varint* that starts at the next byte. A varint is a sequence of bytes; all but the last have the upper bit set, the last has it clear. The lower 7 bits of the bytes are the digits of the number in base 128, **least** significant digit first. A varint can be arbitrarily long. A varint of more than one byte whose last byte is `00` is an error.

The same argument may be encoded in different ways, and this is allowed.

The types, with argument A:

- 0: the integer A.
- 1: the integer -1 - A.
- 2: a byte string; its A bytes follow.
- 3: a text; its A bytes follow. Each must be a printable ASCII character (hexadecimal 20 to 7e).
- 4: a list; its A elements follow, each a value.
- 5: a map; A entries follow, each a key (a value) followed by its value. A key must be of type 0, 1 or 3. Two keys of a map are equal if both are integers with the same value or both are texts with the same characters; equal keys in one map are an error.
- 6: a decimal number with scale A, at most 1000. A value of type 0 or 1 follows, its *digits* D. The number is D / 10^A.

Type 7 has no argument; `info` selects the value:

- 0: `false`; 1: `true`; 2: `null`.
- 3: a *reference*. A varint R follows. The value is a copy of the R-th (counting from 0) byte string or text of this message, where byte strings and texts, including texts used as keys, are counted in the order in which they end in the message. References are not counted. A reference to a string that has not ended before the reference's tag byte is an error.
- any other `info` is an error.

Lists and maps can be nested at most 64 deep: the outermost list or map has depth 1, a list or map that is an element, or the value of an entry, of one with depth d has depth d + 1.

## Errors

Decoding reads the bytes from first to last and stops at the first error. The message then is bad, and the output for it is only the line `error at byte P: TEXT`. The errors, with their position P:

- `truncated`: a byte is needed but the message has ended. P is always the length of the message. For types 2 and 3 this error is reported when fewer than A bytes are left, before looking at the content.
- `overlong varint`: the error described above. P is the position of the first byte of the varint.
- `too deep`: a list or map at depth 65. P is the position of its tag byte. It is reported as soon as the tag byte has been read (before its argument).
- `bad key`: a key with a type other than 0, 1 and 3. P is the position of its tag byte; reported as soon as the tag byte has been read.
- `duplicate key`: P is the position of the tag byte of the second of the two keys; reported when this key has been read completely (before its value).
- `bad text`: P is the position of the first byte in a text that is not printable.
- `bad scale`: the scale is more than 1000. P is the position of the tag byte of the decimal; reported as soon as the argument has been read.
- `bad digits`: the value after a scale is not of type 0 or 1. P is the position of the tag byte of that value; reported as soon as it has been read.
- `bad simple value`: type 7 with `info` from 4 to 31. P is the position of the tag byte.
- `bad reference`: there is no such string yet. P is the position of the tag byte of the reference; reported after its varint has been read.
- `trailing bytes`: the value is complete but the message has more bytes. P is the position of the first extra byte.

## Output

For every message, print the line `message K:` (K counts from 1). For a bad message, print the error line next. For a good one, print its value and then the summary line.

A value is printed like this; nested lines are indented by 2 more spaces than the line on which their list or map starts:

- Integers in decimal. Byte strings as `<`, two lowercase hexadecimal digits per byte, `>`. Texts between double quotes, with a backslash added before every `"` and every `\` in the text. `false`, `true`, `null` as such. References like the string they stand for.
- Decimals with exactly A digits after the point and at least one digit before it, for example `-0.05` for D = -5 and A = 2. If A is 0, without a point. If D is 0, zeros without a sign, for example `0.00`.
- An empty list is `[]`. Other lists: `[`, then every element starting on its own indented line, then `]` on its own line with the indentation of the line on which the list starts.
- An empty map is `{}`. Other maps: `{`, then every entry on its own indented line as the key, a colon, a space and the value, then `}` like for lists. The entries are sorted: first those with integer keys by increasing value, then those with text keys in byte order.

The summary line is `ok values=V depth=D sum=S`. V is the number of values in the message: every value counts 1, including lists, maps, keys and references; a decimal together with its digits counts 1. D is the greatest depth of a list or map, 0 if there is none. S is the sum of all integers (types 0 and 1) in the message including keys, but not including the digits of decimals.

### Example input
```text
8
a4646e616d656741646120225c221f85808080808080808002a06269643d012b0786e1e300e301c2244201ff1c05
1EFFFFFFFFFFFFFFFF
a2613101613102
83006261
1f8100
8201e300
c240
0505
```

### Example output
```text
message 1:
{
  7: [
    true
    "name"
    "Ada \"\\\""
    -0.05
    <01ff>
    5
  ]
  18446744073709551621: {}
  "id": -300
  "name": "Ada \"\\\""
}
ok values=15 depth=2 sum=18446744073709551333
message 2:
18446744073709551615
ok values=1 depth=0 sum=18446744073709551615
message 3:
error at byte 4: duplicate key
message 4:
error at byte 4: truncated
message 5:
error at byte 1: overlong varint
message 6:
error at byte 2: bad reference
message 7:
error at byte 1: bad digits
message 8:
error at byte 1: trailing bytes
```
