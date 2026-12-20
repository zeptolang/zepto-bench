---
title: Route table
tags: easy, bits, parsing, errors, sorting
time_limit: 5
---
Keep the routing table of an IPv4 router and look up where packets go.

An *address* is four decimal numbers from 0 to 255 separated by dots, without leading zeros (`0` itself is fine), such as `10.0.200.7`. It stands for a 32-bit number, the first of the four numbers being the highest 8 bits. A *network* is `ADDRESS/LENGTH`, where LENGTH is a decimal number from 0 to 32 without leading zeros. It contains all addresses whose first (highest) LENGTH bits are equal to those of ADDRESS. All other bits of ADDRESS must be 0.

## Input

The input is ASCII. Every line is one command, at most 20 000 in total, with tokens separated by single spaces. The command names and the number of tokens are always right, but networks and addresses can be wrong: any sequence of 1 to 40 characters other than spaces.

- `add NETWORK HOP`: routes the network to HOP (a name of 1 to 10 characters from `a-z 0-9`). If there already is a route for exactly this network, its HOP is replaced and the line `replaced OLD` is printed, where OLD is the previous HOP. Otherwise nothing is printed.
- `del NETWORK`: deletes the route for exactly this network. Print `no route` if there is none.
- `get ADDRESS`: among the networks with a route that contain the address, take the one with the largest LENGTH. Print `NETWORK HOP`, or `unreachable` if there is none.
- `split NETWORK`: replaces the route for exactly this network by routes for its two halves (the networks with a LENGTH one greater), both with the same HOP. If there already is a route for one of the halves, that route stays as it is. Print `no route` if there is no route for NETWORK, otherwise `cannot split` if its LENGTH is 32.
- `list`: prints all routes as `NETWORK HOP`, ordered by address (as a number), then by LENGTH, both ascending, and after them a line `total N` with the number of routes. There are at most 20 `list` commands.

## Errors

If the argument of `get` is not an address, print `bad address`. For a wrong network, print the first of these that applies:

- `bad network` if it is not of the form `X/Y`, where X contains no `/` and Y consists of one or more decimal digits;
- `bad address` if X is not an address;
- `bad length` if Y has a leading zero (and is not just `0`) or is greater than 32;
- `host bits set` if one of the other bits of the address is not 0.

A command with an error prints only the message and changes nothing.

### Example input
```text
add 10.0.0.0/8 core
add 10.1.0.0/16 lab
add 0.0.0.0/0 uplink
get 10.1.2.3
get 10.2.2.3
get 192.168.1.1
get 10.01.2.3
add 10.1.0.0/8 x
add 10.1.0.0/33 x
add 10.1.0/16 x
add 10.1.0.0 x
split 10.1.0.0/16
get 10.1.127.255
get 10.1.128.0
add 10.0.0.0/8 main
del 10.1.0.0/16
list
```

### Example output
```text
10.1.0.0/16 lab
10.0.0.0/8 core
0.0.0.0/0 uplink
bad address
host bits set
bad length
bad address
bad network
10.1.0.0/17 lab
10.1.128.0/17 lab
replaced core
no route
0.0.0.0/0 uplink
10.0.0.0/8 main
10.1.0.0/17 lab
10.1.128.0/17 lab
total 4
```
