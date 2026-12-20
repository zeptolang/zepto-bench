---
title: Stack machine, change request
tags: edit
time_limit: 5
---
# Change request: named constants

A program line can now define a constant: `const NAME VALUE`, also after a label on the same line. Such a line is not an instruction: it is never executed and counts no step, and a label on it stands for the next instruction.

NAME has the form of a label name; constants and labels are separate and can have the same names. VALUE is a decimal integer as for `push`. The operand of `push`, `load` and `store` can now also be the name of a constant, and then means its value. Constants can be used before the line that defines them.

**Errors.** A line still has at most one error. For a `const` line, after `bad label` and `duplicate label X`, in this order:

1. `wrong operand count`: there are not exactly two operands.
2. `bad operand X` for a wrong NAME, then for a wrong VALUE.
3. `duplicate constant X`: an earlier line has defined the constant X.

Only a `const` line without an error defines its constant.

If the operand X of `push`, `load` or `store` has the form of a label name, its errors are:

1. `undefined constant X`: no line defines it.
2. `bad operand X`: for `load` and `store`, the value of the constant is not from 0 to 255.

These errors have the same place in the order as `undefined label X`. All other operands are checked as before.

Everything not mentioned here stays as it is.

### Example input
```text
const big 1000
top: const slot 7
 push big
 store slot
 load slot
 push -1000
 add
 jz top2
 halt
top2: push top
 const top -5
---
```

### Example output
```text
halted
steps 7 max 2
stack: -5
memory: 7=1000
```
