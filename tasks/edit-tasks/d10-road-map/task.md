---
title: Road map, change request
tags: edit
time_limit: 5
---
# Change request: weight limits

A road can now have a *weight limit*, an integer from 1 to 10^9. A vehicle whose load is greater than the limit cannot use the road. Roads without a limit can be used with every load.

**Changing limits**

- `road` can have `limit=W` as its last token, after `toll` if this is there: `road A B LEN limit=W` or `road A B LEN toll limit=W`. The errors are the same as before.
- New command `limit A B W`: sets the limit of the road, open or closed, or replaces the limit it has. `limit A B none` removes the limit, if there is one. Both print nothing if they succeed, and `error: no road A B` if there is no such road, like `close`.

`close` and `open` do not change the limit. A road that is removed and added again only has the limit given in the new `road` command.

**Questions.** All five questions (`route`, `near`, `regions`, `critical` and `network`) can have `load=W` (an integer from 1 to 10^9) as their last token, for example `route A B K load=W`, `route A B load=W` or `regions load=W`. Then they also ignore all roads with a limit less than W, exactly as they ignore closed roads. So `critical load=W` prints the roads usable with this load whose closing would increase the number of regions for this load. Without `load`, limits have no influence.

Everything not mentioned here stays as it is.

### Example input
```text
road Oslo Bergen 460 limit=20
road Oslo Hamar 120 toll limit=50
road Hamar Bergen 400
route Oslo Bergen
route Oslo Bergen load=20
route Oslo Bergen 1 load=21
route Oslo Bergen 0 load=21
critical
critical load=30
limit Bergen Hamar 25
regions load=30
limit Oslo Bergen none
network load=30
near Oslo 500 load=51
limit Oslo Lom 5
```

### Example output
```text
460: Oslo > Bergen
460: Oslo > Bergen
520: Oslo > Hamar > Bergen
no route
none
Bergen-Hamar Hamar-Oslo
regions 2: 2/Hamar 1/Bergen
network 2 580
Bergen=460
error: no road Oslo Lom
```
