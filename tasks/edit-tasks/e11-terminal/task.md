---
title: Terminal screen, change request
tags: edit
time_limit: 5
---
# Change request: tab stops and the alternate screen

**Tab stops** are a set of columns, at the start all columns divisible by 8. TAB now moves to the next tab stop to the right of the cursor, or to the last column if there is none. New sequences, which do not change the cursor or the wrap flag:

- `ESC H`: makes the column of the cursor a tab stop.
- Command `g`: if the first number is 0 or missing, removes the tab stop in the column of the cursor; if it is 3, removes all tab stops. Other numbers have no effect.

**Alternate screen.** With `?`, the commands `h` and `l` also know the number 1049:

- `h`: if the alternate screen is not active, all cells, the cursor position, the wrap flag and the current style are put aside (separately from `ESC 7`). Then only the cells change: all become blanks. The alternate screen is now active.
- `l`: if it is active, everything put aside comes back, and it is no longer active.

Otherwise they have no effect. Both screens share all other state. While the alternate screen is active, nothing is added to the history.

`ESC c` also resets the tab stops and makes the alternate screen inactive, without bringing anything back.

**Output.** If the alternate screen is active at the end, the line `cursor ...` ends with ` alt` (after ` wrap`, if present).

Everything not mentioned here stays as it is.

### Example input
```text
20 3
\e[1mab\ta\e[3g\r\e[5C\eH\r\n
one\e[?1049h\tX\n\n\n\e[44m\e[2Jlost\e[?1049l\tY\tZ
```

### Example output
```text
cursor 19 1 visible wrap
bells 0
history 0
screen
|ab      a           |
|one  Y             Z|
|                    |
styles
0 0-1: bold
0 8-8: bold
1 0-2: bold
1 5-5: bold
1 19-19: bold
```
