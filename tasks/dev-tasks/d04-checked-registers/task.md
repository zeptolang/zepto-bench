---
title: Checked registers
tags: easy, integers, overflow, bits, errors
time_limit: 5
---
Simulate a small register machine with 64-bit integers and three ways of handling overflow.

There are 26 registers `a` to `z`. Each holds a signed 64-bit integer (from -9223372036854775808 to 9223372036854775807, called MIN and MAX below) and starts at 0. The *mode* is `trap` at the start.

## Input

Up to 60 000 lines, one command per line, all valid, with tokens separated by single spaces. `r` is a register; `x` is a register or a decimal integer between MIN and MAX with an optional leading `-`.

- `mode m`: set the mode; `m` is `trap`, `wrap` or `sat`.
- `set r x`: r = x.
- `add r x`, `sub r x`, `mul r x`: r = r + x, r - x, r * x.
- `div r x`: r = r / x, truncated toward zero.
- `rem r x`: r = r - x * (r / x) with the same truncated division, so the result is zero or has the sign of the old r.
- `neg r`: r = -r.
- `shl r k`, `shr r k`: `k` is an integer literal from 0 to 63. `shl` shifts the 64-bit pattern of r left by k bits, filling with zeros and dropping the bits that leave the word. `shr` shifts it right by k bits, filling with copies of the sign bit.
- `and r x`, `xor r x`: bitwise operations on the two's complement 64-bit patterns.
- `print r`: print the value in decimal.
- `hex r`: print the 64-bit pattern as exactly 16 lowercase hexadecimal digits.

Both operands are read before the result is stored, so `sub a a` gives 0.

## Overflow

The exact mathematical result of `add`, `sub`, `mul`, `div` and `neg` may lie outside MIN..MAX (for `div` only when MIN is divided by -1). Then:

- in mode `trap`, the register keeps its old value and the line `line N: overflow` is printed, where N is the number of the input line (from 1);
- in mode `wrap`, the result is reduced modulo 2^64 into the range MIN..MAX;
- in mode `sat`, the result is MAX if the exact result is greater than MAX, and MIN if it is less than MIN.

`rem` never overflows: MIN rem -1 is 0. `shl` never counts as an overflow in any mode.

`div` and `rem` with x = 0 print `line N: division by zero` in every mode and leave the register unchanged.

## Output

Print the lines described above in the order of the commands. After the last command print `errors: E`, where E is the number of error lines (of both kinds) printed.

### Example input
```text
set a 9223372036854775807
add a 1
print a
mode wrap
add a 1
hex a
mode sat
neg a
print a
div a b
set c -7
rem c 4
print c
```

### Example output
```text
line 2: overflow
9223372036854775807
8000000000000000
9223372036854775807
line 10: division by zero
-3
errors: 2
```
