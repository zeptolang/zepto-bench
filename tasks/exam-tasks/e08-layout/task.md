---
title: Screen layout
tags: hard, trees, recursion, geometry, parsing, formatting
time_limit: 5
---
Compute the layout of text-mode screens built from nested rows and columns, and draw them.

## Input

The input is ASCII without tabs and consists of one or more screens, with at most 5000 lines in total. A screen begins with a line `screen W H` (1 ≤ W, H ≤ 300), its size in characters. The lines after it, up to the next `screen` line or the end of the input, describe a tree of nodes, one node per line. A node is indented by two spaces per level; the children of a node are the nodes one level deeper that follow it before the next node of the same or a higher level. There is exactly one node at level 0, the *root*, and there are at most 40 levels. The input is always well-formed.

A node line consists of a kind and attributes, separated by single spaces. The kind is `row` (children side by side, from left to right), `col` (children one below the other, from top to bottom) or `text` (no children). Rows and columns are called *containers*; they can have no children. Attributes come in any order, each at most once:

- for all nodes: `id=NAME` (1 to 10 characters from `A-Z a-z 0-9`), `w=N` (fixed width), `h=N` (fixed height), `grow=N` (default 0), `min=N` (default 0), `max=N` (default: no limit);
- for containers: `pad=N` (default 0), `gap=N` (default 0), `border`, `justify=X` where X is `start` (default), `center`, `end` or `between`, and `align=X` where X is `stretch` (default), `start`, `center` or `end`;
- for texts: `align=X` where X is `start` (default), `center` or `end`.

All N are integers from 0 to 1000. A text node has one more part at the end of its line after another space: its content in double quotes. The content consists of printable characters other than `"`. `\n` in it starts a new line; there are no other backslashes. So the content always has at least one line, and lines can be empty.

## Step 1: natural sizes

Every node has a natural width and height:

- Text: the length of its longest line and the number of its lines.
- Container: let `edge` be `pad`, plus 1 if it has a border. For a row, the natural width is the sum of the natural widths of its children, plus `gap` between every two neighbouring children, plus 2 × `edge`; the natural height is the largest natural height of its children (0 without children), plus 2 × `edge`. For a column, width and height change roles.

If a node has `w=N`, its natural width is N instead, and with `h=N` its natural height is N.

## Step 2: boxes

Every node gets a *box*: position of the top left corner (x from 0 to the right, y from 0 downwards), width and height. The box of the root is the whole screen, whatever its attributes `w` and `h` are. The *inner box* of a container is its box without `edge` cells on each of the four sides: it begins at (x + edge, y + edge), and its width and height are those of the box minus 2 × `edge`, but at least 0.

The boxes of the children follow from the inner box of their parent. The *main* direction is horizontal in a row and vertical in a column; the *cross* direction is the other one. Let `M` be the main size of the inner box minus all gaps between the children (it can be negative). Every child begins with its natural main size as its size. Let `rest` be `M` minus the sum of these sizes.

**Growing.** If `rest` > 0, call those children *active* that have `grow` > 0 and a size smaller than their `max`. As long as there are active children and `rest` > 0:

1. Let `G` be the sum of `grow` over the active children. The share of an active child is `rest × grow / G`, rounded down.
2. If there are active children for which size + share ≥ `max`, all of these get the size `max` and are no longer active. `rest` is reduced by the cells they got. Begin again with 1.
3. Otherwise every active child grows by its share. The cells that are still left over go to the active children in their order, one to each, until there are none left. Growing is finished.

**Shrinking.** If `rest` < 0, do this until the sum of the sizes is at most `M`: among the children that have no fixed main size (`w` in a row, `h` in a column) and whose size is greater than both 0 and their `min`, reduce the size of the largest one by 1. If several are equally large, take the last one. Stop if there is no such child.

`min` and `max` have no other effect than this.

**Positions in the main direction.** Let `free` be `M` minus the sum of the final sizes. The first child begins at the beginning of the inner box, and every other child begins right after the previous child and the `gap`. If `free` > 0, `justify` changes this:

- `center`: all children are moved by `free / 2`, rounded down;
- `end`: all children are moved by `free`;
- `between`: if there are at least two children, the space between neighbouring children becomes larger by `free` in total: with `k` gaps, every gap grows by `free / k` rounded down, and the first `free mod k` gaps grow by 1 more.

**Cross direction.** Let `C` be the cross size of the inner box. The cross size of a child is its fixed cross size if it has one (even if it is larger than `C`); otherwise it is `C` if the parent has `align=stretch`, and the smaller one of `C` and its natural cross size for all other values of `align`. The child begins at the beginning of the inner box; but if its cross size is smaller than `C`, the difference `d` moves it by `d / 2` rounded down for `align=center` and by `d` for `align=end`.

## Step 3: drawing

At first every cell of the screen is `.`. Every node only draws cells that are inside the inner boxes of all its ancestors and on the screen; everything else is cut off. First a node is drawn, then its children in order.

- A container with a border and a box of at least 2 × 2 cells draws the outermost cells of its box: `+` at the four corners, `-` at the top and bottom, `|` at the left and right. If the box is smaller in at least one direction, it draws `#` on all cells of its box instead, and nothing inside it is drawn.
- A container without a border draws nothing itself.
- A text draws its lines into its box from the top, as many as the box has rows. A line that is longer than the box is wide is replaced by its first characters and a `~`, together as long as the box is wide (nothing if the width is 0). A shorter line is moved to the right by the difference (`align=end`) or half the difference rounded down (`align=center`). Spaces in the line are drawn as spaces; cells beside the line are not changed.

## Output

For every screen print the line `screen W H`, then the H rows of the screen, then one line `NAME X Y W H` for every node with an `id`, in the order of the input: the position and the size of its box, also if it is partly or completely cut off.

### Example input
```text
screen 30 9
col border id=main
  row gap=2 align=center
    text id=title "Report"
    text grow=1 align=end "page 1\nof 12"
  row grow=1 gap=1 id=body
    col border grow=1 max=9
      text "a rather long line"
    col border grow=3 align=end justify=between id=list
      text "one"
      text "two"
      row border h=1 w=3 id=tiny
screen 12 3
row justify=center gap=1
  text id=a "abcdefgh"
  text id=b "ABCDEF"
  text id=c min=3 "xyz"
```

### Example output
```text
screen 30 9
+----------------------------+
|Report................page 1|
|.......................of 12|
|+------------------+.+-----+|
||a rather long line|.|..one||
||..................|.|..two||
||..................|.|..###||
|+------------------+.+-----+|
+----------------------------+
main 0 0 30 9
title 1 1 6 1
body 1 3 28 5
list 22 3 7 5
tiny 25 6 3 1
screen 12 3
abc~.AB~.xyz
............
............
a 0 0 4 3
b 5 0 3 3
c 9 0 3 3
```
