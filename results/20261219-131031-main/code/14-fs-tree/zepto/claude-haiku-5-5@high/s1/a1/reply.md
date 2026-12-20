```zepto
# In-memory file system simulator.

struct Node {
    name: str
    is_dir: bool
    size: int
    parent: Node?
    children: {str: Node}
}

struct Loc {
    node: Node?
    parent: Node?
    name: str
    newslash: bool
}

struct FS {
    root: Node
    cwd: Node
}

fn new_node(name: str, is_dir: bool, size: int, parent: Node?) -> Node {
    let m: {str: Node} = {}
    return Node(name, is_dir, size, parent, m)
}

fn comps(p: str) -> [str] {
    let out: [str] = []
    for c in p.split("/") {
        if c != "" {
            out.append(c)
        }
    }
    return out
}

fn valid_comp(c: str) -> bool {
    if c == "." or c == ".." {
        return true
    }
    if len(c) > 32 or c[0] == "-" {
        return false
    }
    for ch in c {
        let o = ord(ch)
        let ok = (o >= 48 and o <= 57) or (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or o == 46 or o == 45 or o == 95
        if not ok {
            return false
        }
    }
    return true
}

fn check_path(p: str) {
    for c in comps(p) {
        if not valid_comp(c) {
            fail("invalid path")
        }
    }
}

fn parse_size(s: str) -> int {
    if len(s) < 1 or len(s) > 10 {
        fail("invalid size")
    }
    let v = 0
    for ch in s {
        let o = ord(ch)
        if o < 48 or o > 57 {
            fail("invalid size")
        }
        v = v * 10 + (o - 48)
    }
    if v > 1000000000 {
        fail("invalid size")
    }
    return v
}

fn abs_path(n: Node) -> str {
    if n.parent == none {
        return "/"
    }
    let names: [str] = []
    let cur = n
    while cur.parent != none {
        names.append(cur.name)
        cur = cur.parent!
    }
    names.reverse()
    return "/" + "/".join(names)
}

# true when b is a or a descendant of a
fn is_within(a: Node, b: Node) -> bool {
    let cur = b
    while cur != a {
        if cur.parent == none {
            return false
        }
        cur = cur.parent!
    }
    return true
}

fn locate(st: FS, p: str) -> Loc {
    let cur = st.root if p.startswith("/") else st.cwd
    let parts = comps(p)
    let trailing = p.endswith("/")
    let n = len(parts)
    for i, c in enumerate(parts) {
        if not cur.is_dir {
            fail("not a directory")
        }
        if c == "." {
            continue
        }
        if c == ".." {
            if cur.parent != none {
                cur = cur.parent!
            }
            continue
        }
        if c in cur.children {
            cur = cur.children[c]
        } else {
            if i == n - 1 {
                return Loc(none, cur, c, trailing)
            }
            fail("no such file or directory")
        }
    }
    if trailing and not cur.is_dir {
        fail("not a directory")
    }
    return Loc(cur, none, "", false)
}

fn resolve(st: FS, p: str) -> Node {
    let loc = locate(st, p)
    if loc.node == none {
        fail("no such file or directory")
    }
    return loc.node!
}

fn mkdir_p(st: FS, p: str) {
    let cur = st.root if p.startswith("/") else st.cwd
    for c in comps(p) {
        if c == "." {
            continue
        }
        if c == ".." {
            if cur.parent != none {
                cur = cur.parent!
            }
            continue
        }
        if c in cur.children {
            let ch = cur.children[c]
            if not ch.is_dir {
                fail("not a directory")
            }
            cur = ch
        } else {
            let nd = new_node(c, true, 0, cur)
            cur.children[c] = nd
            cur = nd
        }
    }
}

fn copy_node(n: Node, name: str, parent: Node?) -> Node {
    let c = new_node(name, n.is_dir, n.size, parent)
    for k in n.children.keys() {
        c.children[k] = copy_node(n.children[k], k, c)
    }
    return c
}

fn subtree_size(n: Node) -> int {
    if not n.is_dir {
        return n.size
    }
    let total = 0
    for c in n.children.values() {
        total += subtree_size(c)
    }
    return total
}

fn find_rec(n: Node) {
    let s = abs_path(n)
    if n.is_dir and n.parent != none {
        s += "/"
    }
    print(s)
    if n.is_dir {
        for name in sorted(n.children.keys()) {
            find_rec(n.children[name])
        }
    }
}

fn do_transfer(st: FS, sp: str, dp: str, mv: bool, rec: bool) {
    let src = resolve(st, sp)
    if not mv and not rec and src.is_dir {
        fail("is a directory")
    }
    let dl = locate(st, dp)
    let t = st.root
    let n = ""
    if dl.node != none {
        let d = dl.node!
        if d.is_dir {
            t = d
            n = src.name
        } else {
            t = d.parent!
            n = d.name
        }
    } else {
        if dl.newslash {
            fail("no such file or directory")
        }
        t = dl.parent!
        n = dl.name
    }
    if src.is_dir and is_within(src, t) {
        fail("into own subtree")
    }
    if n in t.children {
        let ex = t.children[n]
        if ex == src {
            return
        }
        if ex.is_dir or src.is_dir {
            fail("already exists")
        }
    }
    if mv {
        if n in t.children {
            t.children.pop(n)
        }
        let old = src.parent!
        old.children.pop(src.name)
        src.name = n
        src.parent = t
        t.children[n] = src
    } else {
        let c = copy_node(src, n, t)
        t.children[n] = c
    }
}

fn dispatch(st: FS, cmd: str, rest: [str]) {
    let known = ["pwd", "cd", "mkdir", "touch", "rm", "mv", "cp", "ls", "du", "find"]
    if cmd not in known {
        fail("unknown command")
    }
    let args = rest
    let opt = false
    if cmd == "mkdir" and len(args) > 0 and args[0] == "-p" {
        opt = true
        args = args[1:]
    }
    if (cmd == "rm" or cmd == "cp") and len(args) > 0 and args[0] == "-r" {
        opt = true
        args = args[1:]
    }

    if cmd == "pwd" {
        if len(args) != 0 {
            fail("usage")
        }
        print(abs_path(st.cwd))
    } elif cmd == "cd" {
        if len(args) != 1 {
            fail("usage")
        }
        check_path(args[0])
        let n = resolve(st, args[0])
        if not n.is_dir {
            fail("not a directory")
        }
        st.cwd = n
    } elif cmd == "mkdir" {
        if len(args) != 1 {
            fail("usage")
        }
        check_path(args[0])
        if opt {
            mkdir_p(st, args[0])
        } else {
            let loc = locate(st, args[0])
            if loc.node != none {
                fail("already exists")
            }
            let par = loc.parent!
            let nd = new_node(loc.name, true, 0, par)
            par.children[loc.name] = nd
        }
    } elif cmd == "touch" {
        if len(args) != 2 {
            fail("usage")
        }
        check_path(args[0])
        let size = parse_size(args[1])
        let loc = locate(st, args[0])
        if loc.node != none {
            let n = loc.node!
            if n.is_dir {
                fail("is a directory")
            }
            n.size = size
        } else {
            if loc.newslash {
                fail("no such file or directory")
            }
            let par = loc.parent!
            let nd = new_node(loc.name, false, size, par)
            par.children[loc.name] = nd
        }
    } elif cmd == "rm" {
        if len(args) != 1 {
            fail("usage")
        }
        check_path(args[0])
        let n = resolve(st, args[0])
        if opt {
            if n.is_dir and is_within(n, st.cwd) {
                fail("busy")
            }
        } else {
            if n.is_dir {
                fail("is a directory")
            }
        }
        let par = n.parent!
        par.children.pop(n.name)
    } elif cmd == "mv" {
        if len(args) != 2 {
            fail("usage")
        }
        check_path(args[0])
        check_path(args[1])
        do_transfer(st, args[0], args[1], true, false)
    } elif cmd == "cp" {
        if len(args) != 2 {
            fail("usage")
        }
        check_path(args[0])
        check_path(args[1])
        do_transfer(st, args[0], args[1], false, opt)
    } elif cmd == "ls" {
        if len(args) > 1 {
            fail("usage")
        }
        let p = "."
        if len(args) == 1 {
            p = args[0]
        }
        check_path(p)
        let n = resolve(st, p)
        if n.is_dir {
            for name in sorted(n.children.keys()) {
                let c = n.children[name]
                if c.is_dir {
                    print(name + "/")
                } else {
                    print(f"{name} {c.size}")
                }
            }
        } else {
            print(f"{n.name} {n.size}")
        }
    } elif cmd == "du" {
        if len(args) > 1 {
            fail("usage")
        }
        let p = "."
        if len(args) == 1 {
            p = args[0]
        }
        check_path(p)
        let n = resolve(st, p)
        print(subtree_size(n))
    } elif cmd == "find" {
        if len(args) > 1 {
            fail("usage")
        }
        let p = "."
        if len(args) == 1 {
            p = args[0]
        }
        check_path(p)
        let n = resolve(st, p)
        find_rec(n)
    }
}

fn main() {
    let root = new_node("", true, 0, none)
    let st = FS(root, root)
    for line in read_lines() {
        let toks = line.split()
        if len(toks) == 0 {
            continue
        }
        let cmd = toks[0]
        try {
            dispatch(st, cmd, toks[1:])
        } catch e {
            print(f"error: {cmd}: {e}")
        }
    }
}
```