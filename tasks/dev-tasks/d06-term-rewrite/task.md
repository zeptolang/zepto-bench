---
title: Term rewriting
tags: hard, parsing, recursion, trees, errors, pattern-matching
time_limit: 5
---
Write a term rewriting system: the user defines rules that replace one pattern by another, and the program applies them to terms until nothing changes.

## Terms

A line of input is split into tokens. `(` and `)` are tokens on their own; spaces separate tokens; every maximal run of other characters is one token, called an *atom*. The input is ASCII and contains no tabs.

A *term* is an atom or a list `( t1 t2 ... tn )` of n ≥ 0 terms.

Atoms that start with `?` are variables. `?` followed by one or more characters from `a-z 0-9` is a *single variable*. `?*` followed by one or more characters from `a-z 0-9` is a *sequence variable*. `?x` and `?*x` are different variables. Any other atom that starts with `?` is an error.

An atom is an *integer* if it is `0`, or an optional `-` followed by a digit 1-9 and then any digits, and its value is between -2^63 and 2^63-1. So `-0`, `007`, `+1` and `9223372036854775808` are ordinary atoms without a numeric meaning.

Terms are always printed in canonical form: no space after `(` or before `)`, one space between the elements of a list; the empty list is `()`.

## Matching

A *pattern* matches a term like this:

- An atom that is not a variable matches only the same atom.
- A single variable matches any term. If the same variable occurs several times in the pattern, all the matched terms must be equal.
- A list pattern without a sequence variable among its elements matches a list of the same length whose elements match one by one.
- A list pattern whose last element is a sequence variable matches a list that has at least as many elements as the pattern has before the variable; those elements match one by one, and the sequence variable stands for the sequence of all remaining elements (possibly none). If the same sequence variable occurs several times, all its sequences must be equal.

## Rewriting

A rule `L => R` can be applied to a term that L matches. The result is R with every single variable replaced by its term and every sequence variable replaced by the elements of its sequence, inserted into the surrounding list.

There are also built-in reductions: a list `(+ a b)`, `(- a b)` or `(* a b)` where a and b are both integers is replaced by the sum, difference or product, provided the exact result is between -2^63 and 2^63-1 (otherwise the built-in reduction cannot be applied); `(< a b)` with integers a and b is replaced by the atom `true` or `false`.

One *step* changes a term T as follows. Visit T and all terms inside it in this order: first the term itself, then, if it is a list, its elements from left to right (including the first), each with everything inside it before the next one. At the first visited term where anything can be applied, apply it and end the step. At one term, a built-in reduction is preferred over rules, and a rule with a smaller number over a rule with a larger number. A term where no step is possible is in *normal form*.

## Commands

Each line is one command; blank lines (empty or only spaces) are skipped. The first token is the command name, followed by the arguments. Only the commands below occur, and the first token is never glued to a parenthesis.

- `rule L => R`: adds a rule. Rules are numbered 1, 2, 3, ... in the order in which they are added; numbers of dropped rules are not used again, and commands that fail do not use up a number. Prints `rule N`.
- `drop N`: removes rule N and prints `dropped N`, or prints `error: no rule N` if there is no such rule now. The argument is always one integer from 1 to 1000000 without leading zeros.
- `rules`: prints every rule as `N: L => R`, by increasing number, or `no rules`.
- `match P T`: matches pattern P against term T. Prints `no match`, or `match` followed by the variables of P with their values, sorted by name in byte order (so `?*b` comes before `?a`), each preceded by a space: `?x=TERM` for a single variable and `?*x=[T1 T2 ...]` for a sequence variable (`[]` if it is empty).
- `eval T`: rewrites T step by step, at most 300 steps. Then prints one line:
  - `N: TERM` when the normal form TERM is reached after N steps (0 if T already is in normal form);
  - `too large after N steps` if the term after step N has a size of more than 1000. The size of a term is the number of atoms and lists in it, each list counting 1 in addition to its elements (so `(a ())` has size 3). Stop as soon as this happens. The size of T itself is not checked;
  - `no normal form after 300 steps` if the term after 300 steps is not too large and not in normal form.
- `trace T`: like `eval`, but for every step whose result is not too large it first prints a line `WHAT TERM`: WHAT is `#N` if rule N was applied or `builtin`, and TERM is the whole term after the step.

## Errors

A command with an error prints `error: MESSAGE` and does nothing else. The first error in the following order is reported.

1. `bad variable X`: X is the first token of the arguments that starts with `?` but is not a valid variable.
2. Syntax errors, found by reading the tokens from left to right. Where a term must start: `unexpected end` if there are no more tokens, `unexpected )` if the token is `)`. Inside a list, if the tokens end before the closing `)`: `unexpected end`. For `rule`, after the complete term L: `expected =>` if the next token is anything else than the atom `=>` or is missing. After the complete last argument, if tokens are left: `trailing input`. (The atom `=>` is an ordinary atom wherever a term or an element is expected.)
3. For `rule`: `bad left side` if L is a single variable or a sequence variable on its own.
4. `misplaced sequence variable X`: in a pattern (L of a rule, P of `match`), a sequence variable may occur only as the last element of a list. In R it may be any element of a list, but not R as a whole. X is the first offending occurrence from left to right (L before R).
5. For `rule`: `unbound variable X`: X is the first variable in R, from left to right, that does not occur in L.
6. For `match`, `eval` and `trace`: `variable in term X`: T contains a variable; X is the first one.

### Example input
```text
rule (len ()) => 0
rule (len (?x ?*rest)) => (+ 1 (len (?*rest)))
trace (len (a (b c)))
match (f ?a ?*b) (f (x  y) 1 ( ))
eval ((+ 2 3) (* 4611686018427387904 2) (- -7 01))
rule (dup ?x) => (pair ?x ?y)
eval (a (b c)
drop 2
rules
```

### Example output
```text
rule 1
rule 2
#2 (+ 1 (len ((b c))))
#2 (+ 1 (+ 1 (len ())))
#1 (+ 1 (+ 1 0))
builtin (+ 1 1)
builtin 2
5: 2
match ?*b=[1 ()] ?a=(x y)
1: (5 (* 4611686018427387904 2) (- -7 01))
error: unbound variable ?y
error: unexpected end
dropped 2
1: (len ()) => 0
```
