---
title: Falling blocks, change request
tags: edit
time_limit: 5
---
# Change request: holding a piece, and a bomb

**Hold.** MOVES can now also contain `h`. One piece can be *held*; at the start none is. The first `h` in a `drop` command takes the falling piece off the board and holds it.

- If no piece was held before, the command ends here: nothing locks, and the combo counter stays the same.
- Otherwise the piece that was held before now falls instead: unrotated, at its start position, and the rest of MOVES is executed with it. If its start position is not legal, the game is over (with the two pieces already exchanged).

Every further `h` in the same command does nothing. Points for earlier moves of the command are kept.

**Bomb.** There is an eighth piece `B`, with a box of 1x1 cell, which is filled. It is dropped, moved, rotated and held like the others. When it locks, it is not written to the board. Instead, all filled cells in the 3x3 cells around it become empty; no cells move. With N as the number of cells that became empty, it scores 10 * N * level, with the level that `stats` would print, and `blast N` is printed, also if N is 0. The bomb counts in `pieces`. It removes no rows, so the combo counter becomes 0.

**Output.** `stats` prints a fourth line: `held P` with the letter of the held piece, or `held -`.

Everything not mentioned here stays as it is.

### Example input
```text
6 6
drop O vh
drop I !
drop B h<!
show
drop T h<<!
show
stats
```

### Example output
```text
|.OO...|
|.OO...|
|.IIII.|
+------+
blast 2
|.OO...|
|..O...|
|..III.|
+------+
score 45 rows 0 level 1 pieces 3
heights 0 3 3 1 1 0
holes 2
held T
```
