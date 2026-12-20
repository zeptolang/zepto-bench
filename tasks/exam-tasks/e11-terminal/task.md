---
title: Terminal screen
tags: hard, simulation, state, parsing, 2d, strings
time_limit: 5
---
Simulate a text terminal: process everything that a program has sent to it, then print what the screen looks like.

## Input

The first line contains `W H`, the number of columns and rows of the screen (1 ≤ W ≤ 200, 1 ≤ H ≤ 100). All lines after it, joined without anything between them, are the *stream*, at most 200 000 characters. The line breaks of the input have no meaning. The stream consists of printable ASCII characters (from the space to `~`). Some pairs of characters in it stand for one character: `\e` for ESC, `\n` for LF, `\r` for CR, `\b` for BS, `\t` for TAB, `\a` for BEL and `\\` for one backslash. A backslash always begins one of these pairs, and a pair is never split between two lines. No line ends with a space. ESC, LF, CR, BS, TAB and BEL are called *control characters*, all others (also the backslash) *printable*.

## State

Columns are numbered from 0 to W-1, rows from 0 to H-1 (from the top). Every cell of the screen has a character and a *style*: bold, underline and reverse (each on or off), a foreground colour and a background colour (each a number from 0 to 255, or *default*). The state of the terminal is, with the values at the start:

- the screen: all cells contain a space in the default style (everything off, both colours default);
- the cursor position: column 0, row 0;
- the *wrap flag*: off;
- the current style: the default style;
- the *region*, a range of rows from `top` to `bottom`: from 0 to H-1;
- the saved state of `ESC 7`: column 0, row 0, wrap flag off, default style;
- autowrap: on; cursor visible: yes;
- the *history*, a list of lines: empty; the number of bells: 0.

A *blank* is a space whose style has the current background colour; everything else in it is off or default.

**Scrolling up by k lines**: the rows of the region move up by `k`; the upper `k` rows of the region disappear and `k` rows of blanks appear at its bottom. If `top` is 0, the lines that disappear are added to the end of the history, in their order from the top. **Scrolling down by k lines**: the rows of the region move down, the lower `k` rows disappear (never into the history), and `k` rows of blanks appear at its top. If `k` is larger than the number of rows of the region, it counts as this number. The cursor does not move.

**Line down**: if the cursor is in the row `bottom`, scroll up by 1 line; otherwise, if it is not in the last row of the screen, it moves one row down. **Line up**: if the cursor is in the row `top`, scroll down by 1 line; otherwise, if it is not in row 0, it moves one row up. The column stays the same.

## Characters

- A printable character: if the wrap flag is on, first set the column to 0, do a *line down* and turn the flag off. Then the cell at the cursor gets the character with the current style. If the cursor is not in the last column, it moves right by one. If it is in the last column, it stays there, and the wrap flag is turned on if autowrap is on.
- CR: column 0. LF: line down. BS: one column to the left, if the column is not 0. TAB: to the next column that is greater than the current one and divisible by 8, but at most to the last column.
- BEL: the number of bells grows by 1.
- ESC begins a sequence.

The wrap flag is turned off by everything that is described here as setting or moving the cursor (CR, LF, BS, TAB, and the sequences marked with † below), even if the position remains the same. Nothing else changes it, except where this is stated.

## Sequences

If the character after ESC is not `[`, the sequence consists of these two characters:

- `ESC 7`: saves the cursor position, the wrap flag and the current style. `ESC 8`: restores them from the saved state, which does not change.
- `ESC D` †: line down. `ESC M` †: line up. `ESC E` †: column 0, then line down.
- `ESC c`: everything goes back to the state at the start, except for the history and the number of bells.
- With any other printable character: no effect.

If the character after ESC is `[`, then zero or more characters from the space to `?` (ASCII codes 32 to 63) follow, the *parameter part*, and then one character from `@` to `~` (codes 64 to 126), the *command*. The parameter part is normally a list of numbers separated by `;`. Numbers have at most 9 digits and can be missing: an empty parameter part is a list of one missing number, and `;5` is a list of a missing number and 5. Sequences with any other parameter part have no effect, except for `?` as described below. Numbers that a command does not need are ignored.

If a control character appears before a sequence is complete, the sequence ends there without any effect, and the control character is processed as usual. If the stream ends inside a sequence, the sequence has no effect.

In these commands `n` is the first number and `m` the second one; if they are missing or 0, they count as 1:

- `A` †: cursor up by `n` rows, but not beyond the row `top` if it was in this row or below it, and otherwise not beyond row 0.
- `B` †: cursor down by `n` rows, but not beyond the row `bottom` if it was in this row or above it, and otherwise not beyond the last row.
- `C` †, `D` †: cursor right, left by `n` columns, but not beyond the last or first column.
- `E` †, `F` †: like `B` and `A`, and then to column 0.
- `G` †: to column `n - 1`. `d` †: to row `n - 1`. `H` † and `f` †: to row `n - 1` and column `m - 1`. Columns and rows that are too large count as the last ones.
- `@`: the characters from the cursor to the end of the row move right by `n` cells; blanks appear at the cursor, and what moves beyond the last column is lost.
- `P`: deletes `n` cells from the cursor on; the rest of the row moves left, and blanks appear at the end of the row.
- `X`: replaces `n` cells from the cursor on by blanks, at most to the end of the row.
- `L` †: if the cursor is inside the region, the rows from the cursor to `bottom` scroll down by `n` lines, as if the region began at the cursor, and the cursor moves to column 0. `M` † is the same with scrolling up, but nothing is added to the history. If the cursor is outside the region, they have no effect at all.
- `S`, `T`: scroll up, scroll down by `n` lines.

The other commands:

- `J`, `K`: erase, that is, replace by blanks. `K` erases in the row of the cursor: with 0 or a missing number from the cursor to the end, with 1 from the beginning to the cursor (including its cell), with 2 the whole row. `J` does the same with the whole screen in reading order: with 0 from the cursor to the end of the screen, with 1 from the beginning of the screen to the cursor, with 2 everything. Other numbers have no effect.
- `r` †: sets the region. The first number is `top + 1`, 1 if it is missing or 0. The second one is `bottom + 1`, H if it is missing, 0 or greater than H. If now `top < bottom`, the region is changed and the cursor goes to column 0, row 0. Otherwise the command has no effect at all.
- `m`: changes the current style. The numbers are processed from left to right, a missing one counts as 0: 0 default style; 1 bold, 4 underline, 7 reverse on; 22 bold, 24 underline, 27 reverse off; 30 to 37 foreground colour 0 to 7; 90 to 97 foreground colour 8 to 15; 39 default foreground; 40 to 47, 100 to 107 and 49 the same for the background. If 38 is followed by 5 and one more number `c`, the foreground colour becomes `c` (if `c` is greater than 255, nothing happens), and these three numbers are done. 48 is the same for the background. If 38 or 48 is followed by anything else or by too few numbers, the rest of the sequence, including the 38 or 48, is ignored. Other numbers have no effect.
- `h` and `l` only have an effect if the parameter part is a `?` followed by a list of numbers as above. For every number in the list, 7 turns autowrap on (`h`) or off (`l`; this also turns the wrap flag off), and 25 makes the cursor visible (`h`) or invisible (`l`). Other numbers have no effect.

All other commands have no effect, and so do all other commands than `h` and `l` with a `?`.

## Output

1. `cursor X Y visible` or `cursor X Y hidden`: column and row of the cursor, followed by ` wrap` if the wrap flag is on.
2. `bells N`.
3. `history N`, followed by the N lines of the history.
4. `screen`, followed by the H rows of the screen. These rows and the lines of the history are printed as `|`, the W characters, `|`.
5. `styles`, followed by one line for every maximal group of neighbouring cells in one row that have the same style, if it is not the default style; from top to bottom, in each row from left to right. The line is `Y X1-X2:` with the row, the first and the last column, followed by those of these words that apply, in this order, each after a space: `bold`, `underline`, `reverse`, `fg=N`, `bg=N`.

### Example input
```text
12 4
\e[1;31mError:\e[0m disk full!\r\n
\e[44mretry\e[Kok?\a\e7\n
\e[0mlast\\line\e[1A\e[3D\e[4mX\e8!\n
```

### Example output
```text
cursor 9 3 visible
bells 1
history 1
|Error: disk |
screen
|full!       |
|retryok?    |
|  X     !ast|
|\line       |
styles
1 0-11: bg=4
2 2-2: underline
2 8-8: bg=4
```
