---
title: Stack machine
tags: hard, parsing, simulation, stack, errors, integers
time_limit: 5
---
Write an assembler and simulator for a small stack machine. The input is one program followed by its input data. First check the whole program; if it has errors, report all of them. Otherwise run it, then print how it ended and the final state of the machine.

## Input

The input is ASCII. The program consists of all lines before the first line that is exactly `---` (this line is always present). Program lines are numbered from 1. After the `---` line come zero or more integers between -2^63 and 2^63-1, separated by spaces and newlines: the *input data*.

## Program syntax

Each program line is handled like this:

1. Everything from the first `;` to the end of the line is a comment and is removed.
2. The rest is split into tokens separated by spaces and tabs.
3. If the first token ends with `:`, it defines a label; the label's name is the token without this final `:`. The remaining tokens, if any, are the instruction. If the first token does not end with `:`, all tokens are the instruction.
4. The first token of the instruction is its name (case-sensitive); the others are its operands. A line may have no instruction.

A valid label name is an ASCII letter or `_` followed by any number of ASCII letters, digits and `_`. Labels may be used before they are defined. Labels and instruction names do not conflict: `add: add` is fine. A label stands for the first instruction on its own line or a later line; if there is none, it stands for the end of the program.

## Errors in the program

A line has at most one error: the first one that applies in this order.

1. `bad label`: the line defines a label whose name is not valid.
2. `duplicate label X`: label X was already defined on an earlier line.
3. `unknown instruction X`.
4. `wrong operand count`: `push`, `load`, `store`, `jmp`, `jz`, `jnz` and `call` take exactly one operand, all other instructions take none.
5. `bad operand X`: the operand of `push` must be a decimal integer (one or more digits, with an optional leading `-`; leading zeros are allowed) between -2^63 and 2^63-1; the operand of `load` and `store` must consist of digits only and have a value from 0 to 255; the operand of the jumps and `call` must be a valid label name.
6. `undefined label X`: no line defines the label X used by a jump or `call`.

A valid label that is not a duplicate is defined even if its line has one of the errors 3 to 6. If there are errors, print one line `error line N: <message>` for each bad line, in line order, then `failed: K` where K is the number of bad lines, and nothing else.

## The machine

The machine has a stack of at most 1000 signed 64-bit integers, a separate call stack of at most 100 return positions, and 256 memory cells, numbered 0 to 255, each a signed 64-bit integer that starts at 0. Execution starts at the first instruction and continues with the next one unless stated otherwise.

In the table, `a b -> c` means that the instruction takes b (the top of the stack) and a (below it) from the stack and puts c on it; the rightmost value is always the top.

| instruction | stack | effect |
|---|---|---|
| `push n` | `-> n` | |
| `pop` | `a ->` | |
| `dup` | `a -> a a` | |
| `swap` | `a b -> b a` | |
| `over` | `a b -> a b a` | |
| `rot` | `a b c -> b c a` | |
| `add` `sub` `mul` | `a b -> r` | r = a + b, a - b, a * b |
| `div` | `a b -> r` | r = a / b, truncated toward zero |
| `mod` | `a b -> r` | r = a - b * (a / b), with the same truncated division |
| `neg` | `a -> r` | r = -a |
| `eq` `lt` `gt` | `a b -> r` | r = 1 if a = b, a < b, a > b, otherwise 0 |
| `not` | `a -> r` | r = 1 if a = 0, otherwise 0 |
| `depth` | `-> n` | n is the number of values on the stack before this instruction |
| `load k` | `-> v` | v is the value of cell k |
| `store k` | `v ->` | cell k becomes v |
| `loadi` | `k -> v` | like `load`, with the cell number from the stack |
| `storei` | `v k ->` | like `store`, with the cell number from the stack |
| `jmp L` | | continue at label L |
| `jz L` | `a ->` | continue at L if a = 0 |
| `jnz L` | `a ->` | continue at L if a is not 0 |
| `call L` | | put the position of the next instruction on the call stack, continue at L |
| `ret` | | take the top position from the call stack and continue there |
| `print` | `a ->` | output a in decimal and a newline |
| `emit` | `a ->` | output the character with code a (and no newline) |
| `read` | `-> v` | v is the next unused integer of the input data |
| `halt` | | stop |

The run ends normally when `halt` is executed or when execution reaches the end of the program (for example by running past the last instruction, or by a jump to a label that stands for the end).

## Runtime errors

An instruction that fails stops the run and changes nothing: its operands stay on the stack. If several errors apply to one instruction, the first in this list counts:

1. `stack underflow`: the stack has fewer values than the instruction takes.
2. `division by zero` (`div`, `mod`); `integer overflow`: the exact result of `add`, `sub`, `mul`, `div` or `neg` does not fit in a signed 64-bit integer (`mod` never overflows: -2^63 mod -1 is 0); `bad address` (`loadi`, `storei`): the cell number is not in 0..255; `bad character` (`emit`): the code is neither 10 nor in 32..126; `call stack overflow` (`call`): there are already 100 positions on the call stack; `return without call` (`ret`): the call stack is empty; `end of input` (`read`): no integer is left.
3. `stack overflow`: the stack would have more than 1000 values after the instruction.

There is also a limit on the running time: when an instruction is about to be executed and 100000 instructions have been executed already, the run stops with the error `step limit` at that instruction.

## Output of a run

First everything the program outputs. If that is not empty and does not end with a newline, add a newline. Then four lines:

- `halted` if the run ended normally, otherwise `error line N: <message>`, where N is the line of the instruction that failed (or that was about to be executed at the step limit).
- `steps S max M`: S is the number of executed instructions, including `halt` and including an instruction that failed, but not the one stopped by the step limit. M is the largest number of values that were on the stack at any moment between instructions.
- `stack:` followed by a space and the values on the stack from bottom to top, separated by spaces, or `stack: empty`.
- `memory:` followed by a space and `k=v` for every cell with a non-zero value, by increasing k, separated by spaces, or `memory: empty`.

### Example input
```text
; sum the numbers until a zero
loop:  read
       dup
       jz done
       load 0      ; running sum
       add
       store 0
       jmp loop
done:  push 61
       emit
       load 0
       print
       div
---
5 -7
12 0
```

### Example output
```text
=10
error line 13: stack underflow
steps 29 max 2
stack: 0
memory: 0=10
```

### Example input
```text
start: push 1 2
9lives: push 1
 jmp nowhere
 Push 3
start: frob
 load 256
---
```

### Example output
```text
error line 1: wrong operand count
error line 2: bad label
error line 3: undefined label nowhere
error line 4: unknown instruction Push
error line 5: duplicate label start
error line 6: bad operand 256
failed: 6
```
