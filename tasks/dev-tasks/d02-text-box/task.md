---
title: Text in a box
tags: easy, strings, unicode, utf-8, formatting
time_limit: 5
---
Wrap a text to a given width and draw a box around it.

The input is valid UTF-8 and contains letters of many scripts and symbols outside ASCII. Every length and width in this task is a number of Unicode code points (so `é` written as U+00E9, `ж`, `漢` and `🙂` all have length 1), except where bytes are mentioned.

## Input

The first line is `W A`: the width `W` (1 ≤ W ≤ 200) and the alignment `A`, one of the letters `L`, `C`, `R`. Everything after the first line is the text (possibly empty, at most 300 000 bytes). The text has no tabs, carriage returns or other control characters except newlines.

Words are separated by spaces (U+0020) and newlines only. Every other character, including other Unicode spaces such as U+00A0 and U+3000, is an ordinary character of a word.

A line of the text is *blank* if it has no characters or only spaces. A *paragraph* is a maximal group of consecutive non-blank lines; its words are the words of these lines in order. Blank lines before the first and after the last paragraph have no effect, and several blank lines in a row count as one separator.

## Wrapping

Each paragraph is wrapped on its own. Keep a current line, empty at first, and take the words in order:

- If the word has at most `W` characters: if the current line is empty, the word becomes the current line. Otherwise, if the current line plus one space plus the word has at most `W` characters, append a space and the word. Otherwise, finish the current line and start a new one with this word.
- If the word has more than `W` characters: finish the current line if it is not empty. Then, while the rest of the word has more than `W` characters, cut off its first `W` characters as a finished line. The rest (1 to `W` characters) becomes the current line; later words may be appended to it as usual.

At the end of the paragraph, finish the current line.

## Output

- The top border: `┌` (U+250C), `W + 2` times `─` (U+2500), `┐` (U+2510).
- Every wrapped line as `│` (U+2502), a space, the line padded with spaces to `W` characters, a space, `│`. With `L` the padding goes to the right of the line, with `R` to the left. With `C` it goes to both sides; if the amount is odd, the right side gets one space more.
- Between two paragraphs, one line of the same form whose content is `W` spaces.
- The bottom border: `└` (U+2514), `W + 2` times `─`, `┘` (U+2518). If the text has no words, it directly follows the top border.
- A last line `words=<w> chars=<c> bytes=<b>`: the number of words in the text, the total number of characters in these words, and the total number of bytes in their UTF-8 encoding. (Words are counted before any cutting.)

### Example input
```text
9 C
Жили-были дед и баба.

naïve 🙂 日本語テキストです ok
```

### Example output
```text
┌───────────┐
│ Жили-были │
│   дед и   │
│   баба.   │
│           │
│  naïve 🙂  │
│ 日本語テキストです │
│    ok     │
└───────────┘
words=8 chars=35 bytes=73
```
