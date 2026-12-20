This uses a doubly linked list over preallocated arrays, with a map from key to node index. Every operation is O(1), and the sentinel head and tail nodes sit at indices `cap` and `cap + 1`. I haven't compiled it.

```zepto
fn unlink(prv: [int], nxt: [int], i: int) {
    nxt[prv[i]] = nxt[i]
    prv[nxt[i]] = prv[i]
}

fn push_front(prv: [int], nxt: [int], head: int, i: int) {
    nxt[i] = nxt[head]
    prv[i] = head
    prv[nxt[head]] = i
    nxt[head] = i
}

fn main() {
    let lines = read_lines()
    let hdr = lines[0].split()
    let cap = int(hdr[0])
    let n = cap + 2
    let head = cap
    let tail = cap + 1
    let keys: [int] = [0] * n
    let vals: [int] = [0] * n
    let prv: [int] = [0] * n
    let nxt: [int] = [0] * n
    nxt[head] = tail
    prv[tail] = head
    let pos: {int: int} = {}
    let size = 0
    let out: [str] = []
    for li in range(1, len(lines)) {
        let parts = lines[li].split()
        if len(parts) == 0 {
            continue
        }
        if parts[0] == "PUT" {
            let k = int(parts[1])
            let v = int(parts[2])
            if k in pos {
                let i = pos[k]
                vals[i] = v
                unlink(prv, nxt, i)
                push_front(prv, nxt, head, i)
            } else {
                if size == cap {
                    let old = prv[tail]
                    unlink(prv, nxt, old)
                    let oldkey = keys[old]
                    pos.pop(oldkey)
                    out.append("EVICT " + str(oldkey))
                    keys[old] = k
                    vals[old] = v
                    pos[k] = old
                    push_front(prv, nxt, head, old)
                } else {
                    let i = size
                    size += 1
                    keys[i] = k
                    vals[i] = v
                    pos[k] = i
                    push_front(prv, nxt, head, i)
                }
            }
        } else {
            let k = int(parts[1])
            if k in pos {
                let i = pos[k]
                out.append(str(vals[i]))
                unlink(prv, nxt, i)
                push_front(prv, nxt, head, i)
            } else {
                out.append("NONE")
            }
        }
    }
    let st: [str] = ["STATE"]
    let cur = nxt[head]
    while cur != tail {
        st.append(str(keys[cur]))
        cur = nxt[cur]
    }
    out.append(" ".join(st))
    print("\n".join(out))
}
```