---
title: Merging accounts
tags: easy, union-find, hashing, sorting, strings
time_limit: 5
---
Find customer records that belong to the same person and merge them.

## Input

The input is ASCII. The first line contains the number of records `n` (0 ≤ n ≤ 20 000). Then `n` lines follow; line `i` is record `i` (from 1) with this form:

```
NAME: EMAIL, EMAIL, ...
```

NAME consists of one or more words of letters `A-Z a-z`, separated by single spaces, at most 40 characters. It is followed by `:`. Then come zero or more email addresses, each with a space before it and with a comma after every one but the last. The same address can appear several times, even in one record. An address is `LOCAL@DOMAIN`, where LOCAL and DOMAIN consist of 1 to 20 characters from `A-Z a-z 0-9 . - _ +`. LOCAL never begins with `+`.

## Rules

Addresses are compared in a simplified form: all letters become lowercase, and in LOCAL the first `+` and everything after it is removed. If DOMAIN in lowercase is exactly `mail.example`, all dots in LOCAL are removed too (LOCAL always contains other characters than dots before the first `+`).

Two records with a common address (in simplified form) belong to the same person. If records A and B belong to the same person, and B and C too, then so do A and C, even if A and C have no common address. Names do not matter for this: two records with the same name but without such a connection are different persons.

## Output

Print two lines for every person:

```
NAME [RECORDS]
  ADDRESSES
```

- NAME is the most frequent name in the records of this person, compared exactly (case-sensitive). If several names are equally frequent, take the longest one; if there are still several, the smallest in byte order.
- RECORDS are the numbers of the records, ascending, separated by commas. Three or more consecutive numbers are written as a range `FIRST-LAST`: the records 1, 2, 4, 5, 6, 9 become `1,2,4-6,9`.
- ADDRESSES are the different addresses in simplified form, separated by single spaces, preceded by two spaces. Order them by domain, then by local part, both in byte order. If there are none, the line is `  -`.

Persons with more records come first; those with equally many records are ordered by their smallest record number. At the end print a line `N persons` (also if N is 1).

### Example input
```text
7
Ann Lee: ann@corp.example, a.lee@mail.example
Bob Ray: bob@corp.example
A Lee: ALee+shop@Mail.Example
Ann Lee:
Robert Ray: rr@home.example, Bob+x+y@corp.example
Bob Ray: rr@home.example
Cy: ann+cy@home.example, a.lee@home.example, a.lee+2@home.example
```

### Example output
```text
Bob Ray [2,5,6]
  bob@corp.example rr@home.example
Ann Lee [1,3]
  ann@corp.example alee@mail.example
Ann Lee [4]
  -
Cy [7]
  a.lee@home.example ann@home.example
4 persons
```
