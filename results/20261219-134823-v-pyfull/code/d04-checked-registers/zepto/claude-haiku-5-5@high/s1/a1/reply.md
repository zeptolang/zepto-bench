```zepto
MIN_I = -9223372036854775807 - 1
MAX_I = 9223372036854775807
TWO64 = big(18446744073709551616)
TWO63 = big(9223372036854775808)

def wrap(ex: big) -> int:
    u = ex % TWO64
    if u >= TWO63:
        u = u - TWO64
    return int(u)

def store(regs: list[int], cnt: list[int], st: list[str], idx: int, ex: big, ln: int):
    if ex >= MIN_I and ex <= MAX_I:
        regs[idx] = int(ex)
    elif st[0] == "trap":
        print(f"line {ln}: overflow")
        cnt[0] += 1
    elif st[0] == "wrap":
        regs[idx] = wrap(ex)
    else:
        if ex > MAX_I:
            regs[idx] = MAX_I
        else:
            regs[idx] = MIN_I

def val(regs: list[int], tok: str) -> int:
    if tok.isalpha():
        return regs[ord(tok) - 97]
    return int(tok)

def hexw(x: int) -> str:
    hi = (x >> 32) & 4294967295
    lo = x & 4294967295
    return f"{hi:08x}{lo:08x}"

def shl(x: int, k: int) -> int:
    u = (big(x) % TWO64) << k
    u = u % TWO64
    if u >= TWO63:
        u = u - TWO64
    return int(u)

def main():
    regs: list[int] = [0] * 26
    st: list[str] = ["trap"]
    cnt: list[int] = [0]
    for i, raw in enumerate(read_lines()):
        ln = i + 1
        line = raw.strip()
        if line == "":
            continue
        p = line.split(" ")
        op = p[0]
        if op == "mode":
            st[0] = p[1]
        elif op == "print":
            print(regs[ord(p[1]) - 97])
        elif op == "hex":
            print(hexw(regs[ord(p[1]) - 97]))
        elif op == "neg":
            r = ord(p[1]) - 97
            store(regs, cnt, st, r, -big(regs[r]), ln)
        elif op == "set":
            r = ord(p[1]) - 97
            regs[r] = val(regs, p[2])
        elif op == "add":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            store(regs, cnt, st, r, big(regs[r]) + big(v), ln)
        elif op == "sub":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            store(regs, cnt, st, r, big(regs[r]) - big(v), ln)
        elif op == "mul":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            store(regs, cnt, st, r, big(regs[r]) * big(v), ln)
        elif op == "div":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            if v == 0:
                print(f"line {ln}: division by zero")
                cnt[0] += 1
            else:
                store(regs, cnt, st, r, trunc_div(big(regs[r]), big(v)), ln)
        elif op == "rem":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            if v == 0:
                print(f"line {ln}: division by zero")
                cnt[0] += 1
            else:
                regs[r] = int(trunc_mod(big(regs[r]), big(v)))
        elif op == "shl":
            r = ord(p[1]) - 97
            regs[r] = shl(regs[r], int(p[2]))
        elif op == "shr":
            r = ord(p[1]) - 97
            regs[r] = regs[r] >> int(p[2])
        elif op == "and":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            regs[r] = regs[r] & v
        elif op == "xor":
            r = ord(p[1]) - 97
            v = val(regs, p[2])
            regs[r] = regs[r] ^ v
    print(f"errors: {cnt[0]}")

def run():
    main()
```