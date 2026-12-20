---
title: Binary message dump, change request
tags: edit
time_limit: 5
---
# Change request: open lists, open maps and labels

Type 7 gets three more meanings of `info`. Only `info` 7 to 31 are now a `bad simple value`.

**`info` 4: open list, `info` 5: open map.** The elements or entries follow directly after the tag byte, and after the last one comes the *end mark*, the byte `ff`. An open list or map is printed and counted exactly like a list or map of type 4 or 5 with the same content, and the same rules hold for depth, keys and errors (`too deep` is reported as soon as its tag byte has been read). The end mark is not a value. It is only recognised where an element of an open list or a key of an open map could begin.

**`info` 6: labelled value.** After the tag byte follows the label, which is a text (type 3), and then any value, possibly labelled itself. It is printed as the label like any text, `@` and the value, for example `"kg"@5`; a list or map begins directly after the `@`. In `values`, the labelled value together with its label counts 1, and the value after it counts in addition. The label counts as a text for references. Labels do not change the depth.

New error `bad label`: the label is not of type 3. P is the position of its tag byte; reported as soon as it has been read.

Everything not mentioned here stays as it is.

### Example input
```text
5
e40182e1e2ff
e50ae66161e4e300ff6162a0ff
e661
e605
e401ffff
```

### Example output
```text
message 1:
[
  1
  [
    true
    null
  ]
]
ok values=5 depth=2 sum=1
message 2:
{
  10: "a"@[
    "a"
  ]
  "b": {}
}
ok values=7 depth=2 sum=10
message 3:
error at byte 2: truncated
message 4:
error at byte 1: bad label
message 5:
error at byte 3: trailing bytes
```
