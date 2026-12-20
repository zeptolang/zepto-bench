---
title: Package resolver
tags: hard, parsing, backtracking, graphs, sorting, errors
time_limit: 5
---
Write the core of a package manager: it knows which versions of which packages have been published, and it selects versions that fit together for a project.

## Versions

A version is `A.B.C` or `A.B.C-TAG.N`, where A, B, C and N are integers from 0 to 999999 without leading zeros and TAG is `alpha`, `beta` or `rc`. Versions with a TAG are called *previews*. Versions are ordered by A, then B, then C (as numbers). If these are equal, `alpha` previews come before `beta` previews, these before `rc` previews, and the version without a TAG comes last; previews with the same TAG are ordered by N.

## Constraints

A constraint consists of one or more *alternatives* separated by `||`. An alternative consists of one or more *conditions* separated by `,`. There are no spaces. A condition is one of these, where V is a version (`A.B.C` are its first three numbers):

- `*`: always true;
- `=V`, `!=V`, `<V`, `<=V`, `>V`, `>=V`: compares the version with V;
- `~V`: at least V, and less than `A.(B+1).0`;
- `^V`: at least V, and less than `(A+1).0.0` if A > 0, less than `0.(B+1).0` if A = 0 and B > 0, and less than `0.0.(C+1)` if A = B = 0.

A version fits a constraint if it fits at least one of its alternatives. It fits an alternative if all conditions of it are true; but a preview only fits an alternative if, in addition, at least one condition of this alternative contains a preview with the same A, B and C. So `2.0.0-rc.1` does not fit `>=1.0.0` or `*`, but it fits `>=2.0.0-beta.4` and `!=2.0.0-alpha.0`.

## Commands

The input is ASCII with one command per line, at most 3000, with tokens separated by single spaces. All commands are well-formed. A package name consists of 1 to 12 characters from `a-z 0-9 _`; names are compared in byte order.

- `publish NAME VERSION [DEP@CONSTRAINT ...]`: a new version of the package NAME. After it come zero or more dependencies: this version needs the package DEP in a version that fits the CONSTRAINT. The names DEP in one command are all different and different from NAME. They do not have to be published (yet). Error if this version is already published: `error: NAME VERSION exists`.
- `yank NAME VERSION`: withdraws a version. It remains published, but is normally not selected any more. Errors: `error: no NAME VERSION` if it is not published, `error: NAME VERSION is yanked` if it is withdrawn already.
- `require NAME CONSTRAINT`: the project needs the package NAME. If it is already required, only its constraint changes, and it keeps its place in the order of the requirements; otherwise it becomes the last one.
- `drop NAME`: removes the requirement. Error if it is not required: `error: NAME is not required`.
- `resolve` and `upgrade`: select versions for the project (see below).
- `list`: shows the installed packages (see below).

Except for errors, only the last three print something.

## Selecting versions

The project has a list of requirements and a set of *installed* packages with one version each. Both are empty at the start. The installed packages only change when `resolve` or `upgrade` succeeds.

A *solution* is a set of published packages with one version each, such that

- every required package is in the set, in a version that fits its constraint;
- for every version in the set, all its dependencies are in the set, in versions that fit;
- every package in the set is needed: it is required, or it is a dependency of a version in the set whose package is needed;
- no version in the set is withdrawn. Exception: with `resolve`, a withdrawn version is allowed if exactly this version of the package is installed at the moment.

If there are several solutions, the best one is selected. For this, put all packages in an order: first the required ones in the order of the requirements, then all others in the order of their names. To compare two solutions, take the first package in this order that is not treated equally in both. The better solution is the one that treats this package better. From best to worst, the possibilities are:

1. the package is not in the set;
2. only with `resolve`: the package is in the set in the version that is installed at the moment;
3. it is in the set in another version: the greater, the better.

If there is a solution, the packages of the best one are installed and all others are removed. Print `ok N`, where N is the number of packages now installed, then one line for every change, ordered by package name: `+ NAME VERSION` for a package that was not installed before, `- NAME VERSION` for one that is not installed any more, and `~ NAME OLD -> NEW` for another version.

If there is no solution, nothing changes. Print `conflict NAME`, where NAME is the first requirement for which there is no solution for the project with only the requirements up to this one (inclusive).

In the tests there are at most 60 package names in an input and at most 40 versions per package, and the number of `resolve` and `upgrade` commands is at most 150. In theory, a search for a solution can take very long. The tests are not built to cause this: it is fast enough to decide about the packages in the order described above, and to find out by backtracking, always continuing with the needed package that has the fewest fitting versions left, whether the decisions so far can still lead to a solution.

## Output of `list`

Print one line for every installed package, ordered by name: `NAME VERSION by WHO`, where WHO lists, separated by `,`, first `project` if the package is required at the moment, then the names of all installed packages whose installed version has it as a dependency, in order. If nobody is left, WHO is `-`. If there is a published version of this package that is greater than the installed one, not withdrawn and not a preview, the line ends with ` (V available)`, where V is the greatest such version. If nothing is installed, print `nothing installed`.

### Example input
```text
publish app 1.0.0 log@^1.0.0 net@~0.3.1
publish app 1.1.0 log@^1.2.0 net@>=0.4.0,!=0.4.1
publish log 1.1.0
publish log 1.2.0 fmt@*
publish log 2.0.0
publish net 0.3.5
publish net 0.4.1
publish net 0.5.0-beta.2
require app *
resolve
list
publish net 0.4.0 log@<1.2.0||>=2.0.0
resolve
upgrade
publish fmt 3.0.0
publish net 0.4.2
resolve
upgrade
yank net 0.4.2
resolve
drop app
list
require net =0.4.2
require log >=2.0.0-rc.1
resolve
upgrade
publish log 2.0.0
yank log 7.0.0
```

### Example output
```text
ok 3
+ app 1.0.0
+ log 1.1.0
+ net 0.3.5
app 1.0.0 by project (1.1.0 available)
log 1.1.0 by app (2.0.0 available)
net 0.3.5 by app (0.4.1 available)
ok 3
ok 3
ok 3
ok 4
~ app 1.0.0 -> 1.1.0
+ fmt 3.0.0
~ log 1.1.0 -> 1.2.0
~ net 0.3.5 -> 0.4.2
ok 4
app 1.1.0 by -
fmt 3.0.0 by log
log 1.2.0 by app (2.0.0 available)
net 0.4.2 by app
ok 2
- app 1.1.0
- fmt 3.0.0
~ log 1.2.0 -> 2.0.0
conflict net
error: log 2.0.0 exists
error: no log 7.0.0
```
