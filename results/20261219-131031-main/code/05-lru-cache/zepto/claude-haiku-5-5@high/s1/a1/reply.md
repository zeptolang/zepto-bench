This uses a hash map from key to slot, plus a doubly linked list over slots with a sentinel. Each operation is O(1). The list order gives the recency order. Eviction reuses the tail slot.

```zepto
fn unlink(nxt: [int], prv: [int], x: int) {
    let p = prv[x]
    let q = nxt[x]
    nxt[p] = q
    prv[q] = p
}

fn push_front(nxt: [int], prv: [int], s: int, x: int) {
    let f = nxt[s]
    nxt[x] = f
    prv[x] = s
    prv[f] = x
    nxt[s] = x
}

fn main() {
    let lines = read_lines()
    let first = lines[0].split()
    let cap = int(first[0])
    let q = int(first[1])
    let sen = cap
    let prv: [int] = [0] * (cap + 1)
    let nxt: [int] = [0] * (cap + 1)
    prv[sen] = sen
    nxt[sen] = sen
    let keyOf: [int] = [0] * cap
    let valOf: [int] = [0] * cap
    let idx: {int: int} = {}
    let size = 0
    let out: [str] = []
    for i in range(q) {
        let parts = lines[i + 1].split()
        if parts[0] == "PUT" {
            let k = int(parts[1])
            let v = int(parts[2])
            if k in idx {
                let slot = idx[k]
                valOf[slot] = v
                unlink(nxt, prv, slot)
                push_front(nxt, prv, sen, slot)
            } else {
                let slot = 0
                if size == cap {
                    let tail = prv[sen]
                    let oldk = keyOf[tail]
                    out.append("EVICT " + str(oldk))
                    idx.pop(oldk)
                    unlink(nxt, prv, tail)
                    slot = tail
                } else {
                    slot = size
                    size += 1
                }
                keyOf[slot] = k
                valOf[slot] = v
                idx[k] = slot
                push_front(nxt, prv, sen, slot)
            }
        } else {
            let k = int(parts[1])
            if k in idx {
                let slot = idx[k]
                out.append(str(valOf[slot]))
                unlink(nxt, prv, slot)
                push_front(nxt, prv, sen, slot)
            } else {
                out.append("NONE")
            }
        }
    }
    let ks: [str] = []
    let x = nxt[sen]
    while x != sen {
        ks.append(str(keyOf[x]))
        x = nxt[x]
    }
    out.append(" ".join(["STATE"] + ks))
    print("\n".join(out))
}
```