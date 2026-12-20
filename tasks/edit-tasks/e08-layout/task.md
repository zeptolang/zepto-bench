---
title: Screen layout, change request
tags: edit
time_limit: 5
---
# Change request: margins and hidden nodes

All nodes can have two new optional attributes, in any order with the others.

**`margin=N`** (0 to 1000, default 0) keeps N cells free on each of the four sides of the node's box. The margin is not part of the box; `w`, `h`, `min`, `max`, the printed size and all drawing refer to the box without it.

- Natural size of a container: every child counts with its natural width and height plus 2 × its `margin` each.
- Main direction: `M` is also reduced by 2 × `margin` of every child. Every child begins `margin` cells later than it would otherwise, and what follows it begins `margin` cells after its end.
- Cross direction: for each child, `C` is the cross size of the inner box minus 2 × its `margin`, but at least 0, and the child begins `margin` cells after the beginning of the inner box, before `align` moves it.
- The margin of the root has no effect.

**`hidden`** (without a value) removes the node and everything below it from the screen. Its parent is laid out as if this child did not exist; nothing of it is drawn. In the list after the rows, every node with an `id` that is hidden or is below a hidden node is printed as `NAME hidden`, in its usual place. If the root is hidden, all cells are `.`.

Everything not mentioned here stays as it is.

### Example input
```text
screen 20 10
col border id=main
  row gap=1 margin=1 id=bar
    text id=a "File"
    text hidden id=b "Edit"
    text margin=1 id=c "View"
  col hidden
    text id=d "x"
  text margin=1 align=end id=e "ready"
```

### Example output
```text
screen 20 10
+------------------+
|..................|
|.File.............|
|.......View.......|
|..................|
|..................|
|..................|
|............ready.|
|..................|
+------------------+
main 0 0 20 10
bar 2 2 16 3
a 2 2 4 3
b hidden
c 8 3 4 1
d hidden
e 2 7 16 1
```
