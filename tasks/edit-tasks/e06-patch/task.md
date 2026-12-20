---
title: Patch tool, change request
tags: edit
time_limit: 5
---
# Change request: files without a final newline

The last line of a file can now be *unterminated*: no newline follows it. All other lines are *terminated*.

**Files in the input.** A file beginning with `file NAME COUNT open` (COUNT ≥ 1) has an unterminated last line. Without ` open`, all its lines are terminated.

**Patch.** Directly after any line of a hunk (context, deleted or added), also after its last one, there can be one *marker*, which is exactly the line `\ No newline at end of file`. It says that the hunk line above it is unterminated. Markers do not count in C or D, but they do count in the line numbers of error messages. A marker anywhere else, also a second one after the same line, does not fit the format.

**Applying.** Two lines are only equal if their texts are equal and either both or none of them are unterminated. This holds for all compared lines, with every fuzz. New lines are put into the file just as they are in the hunk. In reverse mode, a marker stays with its line. After the last hunk of a section, all lines of the result except the last one become terminated; only then is the result stored.

**Output.** At the end, a file whose last line is unterminated is printed with `file NAME COUNT open`.

Everything not mentioned here stays as it is.

### Example input
```text
file a.txt 2 open
one
two
file b.txt 1
x
patch
--- a.txt
+++ a.txt
@@ -1,2 +1,3 @@
 one
-two
\ No newline at end of file
+two
+three
\ No newline at end of file
--- b.txt
+++ b.txt
@@ -1 +1 @@
-x
\ No newline at end of file
+y
```

### Example output
```text
modify a.txt
hunk 1 ok
modify b.txt
hunk 1 failed
file a.txt 3 open
one
two
three
file b.txt 1
x
```
