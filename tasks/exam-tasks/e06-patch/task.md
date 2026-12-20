---
title: Patch tool
tags: hard, parsing, strings, errors, simulation
time_limit: 5
---
Apply a patch in the unified diff format to a set of text files.

## Input

The input is ASCII without tabs. First come the files, at most 100, each as a line `file NAME COUNT` followed by exactly COUNT lines, the contents of the file (COUNT ≥ 0; the lines can be empty). All file names are different. NAME consists of 1 to 60 characters other than spaces and is never `/dev/null`. After the files comes one line which is `patch` or `patch reverse`. All lines after it, up to the end of the input, are the patch. This part can be empty or malformed; everything before it is well-formed. All files and the patch have at most 20 000 lines in total.

## Format of the patch

A patch is a sequence of zero or more *sections*. A section consists of these lines, in this order:

1. zero or more lines beginning with `diff ` or `index `; they are ignored;
2. a line `--- NAME` and then a line `+++ NAME`, the old and the new name. A name consists of one or more characters other than spaces, and nothing may follow it. If the old name begins with `a/`, these two characters are removed; the same holds for the new name and `b/`. (In the input this never leaves an empty name.) At most one of the two names can be `/dev/null`;
3. one or more *hunks*.

A hunk begins with a header `@@ -S,C +T,D @@`. After it the line may end, or a space and any text may follow, which is ignored. S, C, T and D are numbers of 1 to 7 digits without leading zeros (`0` itself is allowed). `,C` can be missing, then C is 1; the same holds for `,D`. S can only be 0 if C is 0, T can only be 0 if D is 0, and C and D are not both 0.

After the header come the hunk's lines. Their first character tells what they are, the rest (possibly empty) is the text: a *context* line begins with a space, a *deleted* line with `-`, an *added* line with `+`. The hunk ends as soon as it has exactly C lines that are context or deleted (the *old lines*) and exactly D lines that are context or added (the *new lines*). So within a hunk, a line `--- x` is a deleted line with the text `-- x`. A line that would make one of the two numbers too large does not fit the format.

Every complete hunk in the input has at least one added or deleted line.

If the patch does not have this format, print only `malformed patch at line N` and stop, without printing anything else. N is the number of the first line that does not fit (the first line of the patch is line 1). If all lines fit but more lines would have to follow, N is the number of the last line plus 1.

## Applying a section

In reverse mode (`patch reverse`) the sections are handled from the last to the first, and in every section the old and the new side are exchanged: the two names, S,C and T,D, and added and deleted lines. The order of the hunks in a section does not change. The rules below then apply to the exchanged section.

Every section first prints one line and checks the names against the files that exist at this moment:

- `create NEW` if the old name is `/dev/null`. Print `error: file exists` if NEW exists.
- `delete OLD` if the new name is `/dev/null`. Print `error: no such file` if OLD does not exist.
- `rename OLD NEW` if the names are different. Print `error: no such file` if OLD does not exist, otherwise `error: file exists` if NEW exists.
- `modify OLD` if they are equal. Print `error: no such file` if OLD does not exist.

After an error the section is skipped. Otherwise its hunks are applied in order to the contents of the old file, or to a file without lines in case of `create`.

## Applying a hunk

All line numbers here refer to the contents of the file before this section, with `n` lines numbered from 1. Two variables are used per section: `low`, the first line that may still be changed (at first 1), and `shift` (at first 0).

The *nominal position* of a hunk is S if C > 0, and S + 1 if C = 0. The hunk is tried with *fuzz* 0, then 1, then 2, until it can be placed:

- With fuzz `f`, take the hunk's lines and remove up to `f` context lines at the beginning and up to `f` at the end: only context lines before the first added or deleted line, or after the last one, can be removed; if there are fewer than `f`, all of these are removed. Let `a` be the number of lines removed at the beginning, and `m` the number of old lines that remain.
- The remaining hunk can be placed at line `q` if `low ≤ q`, `q + m - 1 ≤ n` and the `m` file lines from line `q` on are exactly equal to the remaining old lines. (So if `m` is 0, it can be placed at any `q` from `low` to `n + 1`.)
- Of all such `q` take the one closest to `e = nominal position + shift + a`; if two are equally close, the smaller one. Note that `e` itself can lie outside the file.

If a place was found, the `m` lines from line `q` on are replaced by the remaining new lines; if `m` is 0, the new lines are inserted before line `q` (at the end of the file if `q = n + 1`). Then `low` becomes `q + m`, and `shift` becomes `q - a - nominal position`. If no place was found with fuzz 0, 1 or 2, the hunk fails and changes nothing, not even `low` and `shift`.

Print one line for each hunk, where K is its number in the section (from 1): `hunk K failed` or `hunk K ok`, followed by ` offset X` if the new `shift` X is not 0, followed by ` fuzz F` if it was placed with fuzz F > 0.

## After the hunks

- `create`: if the result has at least one line, the file NEW now exists with it. Otherwise print `not created`.
- `delete`: if no hunk failed and the result has no lines, the file is removed. Otherwise print `not deleted`, and the file OLD gets the result as its contents.
- `rename`: the file OLD is removed and NEW gets the result, even if hunks failed.
- `modify`: the file gets the result.

## Output

The lines described above, then all files that exist at the end, ordered by name (byte order), in the same form as in the input: `file NAME COUNT` and the contents.

### Example input
```text
file poem.txt 7
zero
one
two
three
four
five
six
file old.cfg 1
-- x
patch
diff --git a/poem.txt b/poem.txt
--- a/poem.txt
+++ b/poem.txt
@@ -1,3 +1,3 @@ first hunk
 one
-two
+TWO
 three
@@ -5,2 +5,3 @@
 5
+five and a half
 six
--- a/old.cfg
+++ /dev/null
@@ -1 +0,0 @@
--- x
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+hello
+
--- nothing.txt
+++ nothing.txt
@@ -1 +1 @@
-a
+b
```

### Example output
```text
modify poem.txt
hunk 1 ok offset 1
hunk 2 ok offset 1 fuzz 1
delete old.cfg
hunk 1 ok
create new.txt
hunk 1 ok
modify nothing.txt
error: no such file
file new.txt 2
hello

file poem.txt 8
zero
one
TWO
three
four
five
five and a half
six
```

### Example input
```text
file a.txt 2
1
2
patch
--- a.txt
+++ a.txt
@@ -1,2 +1,2 @@
 1
-2
--- a.txt
```

### Example output
```text
malformed patch at line 6
```
