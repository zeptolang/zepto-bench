---
title: Image editor
tags: easy, 2d, grids, simulation, errors
time_limit: 5
---
Apply a list of edits to a small picture.

A picture is a rectangle of pixels with `W` columns and `H` rows. Every pixel is one character from `A-Z a-z 0-9 .`. The pixel `(x, y)` is in column `x` (from 0, left to right) and row `y` (from 0, top to bottom).

## Input

The first line contains `W H` (1 ≤ W, H ≤ 500). Then `H` lines follow with `W` characters each: the rows of the picture. All lines after that are commands, at most 2000, with tokens separated by single spaces. All numbers are integers from 0 to 10^6 without leading zeros. Commands are always one of these and always have the right number of arguments:

- `rotate D`: rotates the picture clockwise by `D` degrees; D is 90, 180 or 270.
- `flip h` mirrors the picture left to right (the first column becomes the last one); `flip v` mirrors it top to bottom.
- `crop X Y W H`: keeps only the rectangle of `W` columns and `H` rows whose top left pixel is `(X, Y)`. Error if W or H is 0 or the rectangle is not completely inside the picture.
- `scale K`: replaces every pixel by a square of `K` × `K` equal pixels. Error if K is 0 or the new width or height would be greater than 500.
- `fill X Y C`: let `c` be the character at `(X, Y)`. All pixels with the character `c` that can be reached from `(X, Y)` by steps up, down, left and right over pixels with the character `c` get the character `C`. Error if `(X, Y)` is outside the picture.
- `trim`: let `c` be the character at `(0, 0)`. While the picture has more than one row and all pixels of its top row are `c`, removes the top row; then does the same for the bottom row, then for the leftmost column, then for the rightmost column (a column is only removed if there is more than one).
- `stamp X Y`: copies the clipboard onto the picture so that its top left pixel lands on `(X, Y)`. Clipboard pixels with the character `.` change nothing, and neither do those that land outside the picture. It is not an error if nothing lands inside. Error if the clipboard is empty.
- `copy`: the clipboard becomes a copy of the whole picture. (At the start the clipboard is empty.)
- `count C`: prints the number of pixels with the character `C`.
- `print`: prints a line `W H` with the current size, then the rows of the picture.

A command with an error prints `error N`, where `N` is the number of the command (from 1, all commands count), and changes nothing.

## Output

The output of the commands in order. `count` prints one line with the number.

### Example input
```text
5 4
.....
..ab.
.aab.
.....
trim
print
copy
rotate 90
print
fill 0 1 X
stamp 1 1
crop 1 1 2 2
scale 2
print
count a
count X
```

### Example output
```text
3 2
.ab
aab
2 3
a.
aa
bb
error 8
4 6
XX..
XX..
XXXX
XXXX
bbaa
bbaa
4
12
```
