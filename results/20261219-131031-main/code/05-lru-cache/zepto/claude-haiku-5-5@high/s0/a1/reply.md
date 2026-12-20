This uses a hash map from key to node slot, plus a doubly linked list over preallocated slots, so each operation is O(1). The two sentinel nodes `head` and `tail` sit at indices `cap` and `cap + 1`. When the cache is full, the LRU node is reused for the new key.

```zepto
fn unlink(nxt: [int], prv: [int], s: int) {
    let p = prv[s]
    let q = nxt[s]
    nxt[p] = q
    prv[q] = p
}

fn push_front(nxt: [int], prv: [int], s: int, head: int) {
    let f = nxt[head]
    nxt[s] = f
    prv[s] = head
    prv[f] = s
    nxt[head] = s
}

fn main() {
    let data = read_lines()
    let first = data[0].split()
    let cap = int(first[0])
    let q = int(first[1])
    let head = cap
    let tail = cap + 1
    let nxt: [int] = [0] * (cap + 2)
    let prv: [int] = [0] * (cap + 2)
    let keys_of: [int] = [0] * (cap + 2)
    let vals: [int] = [0] * (cap + 2)
    nxt[head] = tail
    prv[tail] = head
    let idx: {int: int} = {}
    let used = 0

    for i in range(q) {
        let parts = data[i + 1].split()
        if parts[0] == "PUT" {
            let k = int(parts[1])
            let v = int(parts[2])
            if k in idx {
                let s = idx[k]
                vals[s] = v
                unlink(nxt, prv, s)
                push_front(nxt, prv, s, head)
            } else {
                let s = 0
                if used == cap {
                    s = prv[tail]
                    unlink(nxt, prv, s)
                    let old = keys_of[s]
                    print(f"EVICT {old}")
                    idx.pop(old)
                } else {
                    s = used
                    used += 1
                }
                keys_of[s] = k
                vals[s] = v
                idx[k] = s
                push_front(nxt, prv, s, head)
            }
        } else {
            let k = int(parts[1])
            if k in idx {
                let s = idx[k]
                print(vals[s])
                unlink(nxt, prv, s)
                push_front(nxt, prv, s, head)
            } else {
                print("NONE")
            }
        }
    }

    let out: [str] = []
    let s = nxt[head]
    while s != tail {
        out.append(str(keys_of[s]))
        s = nxt[s]
    }
    if len(out) == 0 {
        print("STATE")
    } else {
        print("STATE " + " ".join(out))
    }
}
```