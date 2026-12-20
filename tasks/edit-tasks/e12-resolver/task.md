---
title: Package resolver, change request
tags: edit
time_limit: 5
---
# Change request: optional dependencies

In `publish`, a dependency can now also be written `DEP?@CONSTRAINT`, with a `?` after the name. This is an *optional* dependency: the version works without the package DEP, but if DEP is installed, it has to be in a version that fits. All names DEP in one command are still different, whether optional or not.

**Solutions.** For every version in the set and every optional dependency of it: either DEP is not in the set, or it is there in a version that fits CONSTRAINT. An optional dependency never makes a package needed: a package that is only an optional dependency of others in the set, and not required, must not be in the set. The order of the packages, the comparison of solutions, `conflict` and the output of `resolve` and `upgrade` stay the same. DEP does not have to be published.

**`list`.** If the installed version of a package has NAME as an optional dependency, that package also appears in WHO of NAME, with a `?` after its name, for example `project,app,editor?`. It has its usual place in the order by name; the `?` does not count for the order.

So a package can be listed although it is only there because nothing was resolved since the last change, with a WHO such as `editor?`; the `-` is only printed if WHO would be empty.

Everything not mentioned here stays as it is.

### Example input
```text
publish app 1.0.0 log@* theme?@<2.0.0
publish log 1.0.0
publish log 2.0.0 theme@>=2.0.0
publish theme 1.5.0
publish theme 2.0.0
require app *
resolve
list
require theme *
resolve
list
drop theme
list
resolve
require theme >=2.0.0
resolve
```

### Example output
```text
ok 2
+ app 1.0.0
+ log 1.0.0
app 1.0.0 by project
log 1.0.0 by app (2.0.0 available)
ok 3
+ theme 1.5.0
app 1.0.0 by project
log 1.0.0 by app (2.0.0 available)
theme 1.5.0 by project,app? (2.0.0 available)
app 1.0.0 by project
log 1.0.0 by app (2.0.0 available)
theme 1.5.0 by app? (2.0.0 available)
ok 2
- theme 1.5.0
conflict theme
```
