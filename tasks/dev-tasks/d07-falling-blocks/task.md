---
title: Falling blocks
tags: hard, simulation, grids, 2d, state
time_limit: 5
---
Simulate a falling-block game on a rectangular board.

## Board and pieces

The board has `W` columns (0 to W-1, from left to right) and `H` rows (0 to H-1, from top to bottom). Every cell is empty or holds a character. There are seven pieces, each given as a square box of cells; `.` is an empty cell of the box:

```
I ....   O OO   T .T.   S .SS   Z ZZ.   J J..   L ..L
  IIII     OO     TTT     SS.     .ZZ     JJJ     LLL
  ....            ...     ...     ...     ...     ...
  ....
```

So the box of I is 4x4, the box of O is 2x2, the others are 3x3. The position of a piece is the board row and column of the top left cell of its box. A position is *legal* if every filled cell of the box is on the board and on an empty board cell. (Empty cells of the box do not matter; they may be outside the board.)

## Dropping a piece

`drop P MOVES` drops piece P. The piece starts unrotated at row 0, column (W - n) / 2 rounded down, where n is the size of its box. If this position is not legal, the game is over (see below).

Otherwise the characters of MOVES are executed from left to right:

- `<` and `>`: move one column to the left or right if that position is legal, otherwise do nothing.
- `r` and `l`: rotate the box by 90 degrees clockwise (`r`) or counterclockwise (`l`). The rotated box is tried at these offsets (rows, columns) from the current position, in this order: (0, 0), (0, -1), (0, +1), (-1, 0), (0, -2), (0, +2), where row -1 means one row up. The first legal one is taken. If none is legal, nothing changes.
- `v`: if the position one row down is legal, move there and score 1 point. Otherwise the piece *locks*.
- `!`: move down as long as the next position down is legal, scoring 2 points for every row moved; then the piece locks.

When the piece locks, the rest of MOVES is ignored. If MOVES ends (or is missing) and the piece has not locked, it moves down as long as possible without scoring, and then locks.

There is no gravity apart from these moves.

## Locking

When a piece locks, its filled cells are written to the board with the letter of the piece. Then:

1. All full rows (rows without an empty cell) are removed at once. Let k be their number. The remaining rows keep their order and move down, and k empty rows are added at the top.
2. The *combo counter*, which is 0 at the start, becomes 0 if k = 0, otherwise it increases by 1.
3. If k > 0, the *level* is 1 + (number of rows removed by all earlier pieces) / 10, rounded down, and this piece scores level * (B + 50 * (c - 1) + E) points, where B is 100, 300, 500, 800 for k = 1, 2, 3, 4, c is the new value of the combo counter, and E is 1000 if the board is now completely empty and 0 otherwise. Print `clear K combo C points X` with k, c and this score (without the points for moving down).

## Garbage

`garbage K C` does the following K times: if row 0 has a filled cell, the game is over, and the rest of the command is skipped. Otherwise all rows move up by one, and the bottom row becomes a row of `#` with an empty cell in column C. Garbage never removes rows and does not change the combo counter.

## Game over

When the game ends, print `game over at command N`, where N is the number of the command that ended it (commands are numbered from 1). The board and the score stay as they are at that moment. After that, `drop` and `garbage` commands are ignored; `show` and `stats` still work.

## Input

The first line contains `W H` (4 ≤ W ≤ 20, 4 ≤ H ≤ 30). Then up to 10 000 commands follow, one per line, with tokens separated by single spaces:

- `drop P` or `drop P MOVES`: MOVES is 1 to 200 characters from `<>rlv!`.
- `garbage K C`: 1 ≤ K ≤ 30, 0 ≤ C < W.
- `show`: print the rows of the board from the highest row that has a filled cell down to the last row, each as `|`, the W cells (`.` for an empty one), `|`. Then print `+`, W times `-`, `+`. For an empty board only this last line is printed.
- `stats`: print three lines:
  - `score S rows R level V pieces P`: the total score, the number of rows removed so far, 1 + R / 10 rounded down, and the number of pieces that have locked.
  - `heights h0 h1 ...`: for every column H minus the row number of its highest filled cell, or 0 if the column is empty.
  - `holes N`: the number of empty cells that have a filled cell somewhere above them in the same column.

### Example input
```text
6 8
drop I <!
drop O >>>>!
show
drop T r<<<!
garbage 2 1
show
stats
drop J l<<vvvvvvvvvvvvv
drop S
show
stats
```

### Example output
```text
clear 1 combo 1 points 100
|....OO|
+------+
|T.....|
|TT....|
|T...OO|
|#.####|
|#.####|
+------+
score 134 rows 1 level 1 pieces 3
heights 5 4 2 2 3 3
holes 3
game over at command 9
|.J....|
|.J....|
|JJ....|
|T.....|
|TT....|
|T...OO|
|#.####|
|#.####|
+------+
score 134 rows 1 level 1 pieces 4
heights 6 8 2 2 3 3
holes 4
```
