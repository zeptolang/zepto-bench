```zepto
# In-memory file system: a tree of directories and files driven by shell-like commands.

struct Node {
    name: str
    is_dir: bool
    size: int
    parent: Node?
    children: {str: Node}
}

struct Fs {
    root: Node
    cwd: Node
}

struct Lookup {
    node: Node?
    parent: Node?
    name: str
    trailing: bool
}

fn components(p: str) -> [str] {
    let out: [str] = []
    for part in p.split("/") {
        if part != "" { out.append(part) }
    }
    return out
}

fn is_name(s: str) -> bool {
    if len(s) < 1 or len(s) > 32 { return false }
    if s.startswith("-") { return false }
    for b in s.bytes() {
        let ok = (b >= 48 and b <= 57) or (b >= 65 and b <= 90) or (b >= 97 and b <= 122) or b == 46 or b == 95 or b == 45
        if not ok { return false }
    }
    return true
}

fn valid_path(p: str) -> bool {
    for c in components(p) {
        if c != "." and c != ".." and not is_name(c) { return false }
    }
    return true
}

fn check_path(p: str) {
    if not valid_path(p) { fail("invalid path") }
}

fn size_of(s: str) -> int {
    if len(s) < 1 or len(s) > 10 { return -1 }
    let v = 0
    for b in s.bytes() {
        if b < 48 or b > 57 { return -1 }
        v = v * 10 + (b - 48)
    }
    if v > 1000000000 { return -1 }
    return v
}

fn abs_path(n: Node) -> str {
    if n.parent == none { return "/" }
    let parts: [str] = []
    let cur = n
    while cur.parent != none {
        parts.append(cur.name)
        cur = cur.parent!
    }
    parts.reverse()
    return "/" + "/".join(parts)
}

# true if t is src or lies inside src
fn is_within(t: Node, src: Node) -> bool {
    let cur = t
    let res = false
    let going = true
    while going {
        if cur == src {
            res = true
            going = false
        } elif cur.parent == none {
            going = false
        } else {
            cur = cur.parent!
        }
    }
    return res
}

fn new_child(parent: Node, name: str, is_dir: bool, size: int) -> Node {
    let c = Node(name, is_dir, size, parent, {})
    parent.children[name] = c
    return c
}

fn copy_node(n: Node, parent: Node?, name: str) -> Node {
    let c = Node(name, n.is_dir, n.size, parent, {})
    for k, v in n.children.items() {
        c.children[k] = copy_node(v, c, k)
    }
    return c
}

fn lookup(fs: Fs, path: str) -> Lookup {
    let cur = fs.cwd
    if path.startswith("/") { cur = fs.root }
    let comps = components(path)
    let trailing = path.endswith("/")
    let n = len(comps)
    for i in range(n) {
        if not cur.is_dir { fail("not a directory") }
        let c = comps[i]
        if c == "." { continue }
        if c == ".." {
            if cur.parent != none { cur = cur.parent! }
            continue
        }
        let child = cur.children.get(c)
        if child == none {
            if i == n - 1 {
                return Lookup(none, cur, c, trailing)
            }
            fail("no such file or directory")
        }
        cur = child!
    }
    if trailing and not cur.is_dir { fail("not a directory") }
    return Lookup(cur, none, "", trailing)
}

fn resolve(fs: Fs, path: str) -> Node {
    let l = lookup(fs, path)
    if l.node == none { fail("no such file or directory") }
    return l.node!
}

fn dusum(n: Node) -> int {
    if not n.is_dir { return n.size }
    let total = 0
    for child in n.children.values() {
        total += dusum(child)
    }
    return total
}

fn find_rec(n: Node, out: [str]) {
    let s = abs_path(n)
    if n.is_dir and s != "/" { s = s + "/" }
    out.append(s)
    for name in sorted(n.children.keys()) {
        find_rec(n.children[name], out)
    }
}

fn mkdir_one(fs: Fs, path: str) {
    let l = lookup(fs, path)
    if l.node != none { fail("already exists") }
    new_child(l.parent!, l.name, true, 0)
}

fn mkdir_p(fs: Fs, path: str) {
    let cur = fs.cwd
    if path.startswith("/") { cur = fs.root }
    for c in components(path) {
        if c == "." { continue }
        if c == ".." {
            if cur.parent != none { cur = cur.parent! }
            continue
        }
        let child = cur.children.get(c)
        if child == none {
            cur = new_child(cur, c, true, 0)
        } else {
            let ch = child!
            if not ch.is_dir { fail("not a directory") }
            cur = ch
        }
    }
}

fn transfer(fs: Fs, src: Node, dst: str, is_move: bool) {
    let l = lookup(fs, dst)
    let t = fs.root
    let nm = ""
    if l.node != none {
        let d = l.node!
        if d.is_dir {
            t = d
            nm = src.name
        } else {
            t = d.parent!
            nm = d.name
        }
    } else {
        if l.trailing { fail("no such file or directory") }
        t = l.parent!
        nm = l.name
    }
    if src.is_dir and is_within(t, src) { fail("into own subtree") }
    let e = t.children.get(nm)
    if e != none {
        let ex = e!
        if ex == src { return }
        if ex.is_dir or src.is_dir { fail("already exists") }
        t.children.pop(nm)
    }
    if is_move {
        src.parent!.children.pop(src.name)
        src.name = nm
        src.parent = t
        t.children[nm] = src
    } else {
        let c = copy_node(src, t, nm)
        t.children[nm] = c
    }
}

fn run(fs: Fs, toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:]
    if cmd == "pwd" {
        if len(args) != 0 { fail("usage") }
        print(abs_path(fs.cwd))
    } elif cmd == "cd" {
        if len(args) != 1 { fail("usage") }
        check_path(args[0])
        let n = resolve(fs, args[0])
        if not n.is_dir { fail("not a directory") }
        fs.cwd = n
    } elif cmd == "mkdir" {
        let p_opt = len(args) > 0 and args[0] == "-p"
        let rest = args
        if p_opt { rest = args[1:] }
        if len(rest) != 1 { fail("usage") }
        check_path(rest[0])
        if p_opt {
            mkdir_p(fs, rest[0])
        } else {
            mkdir_one(fs, rest[0])
        }
    } elif cmd == "touch" {
        if len(args) != 2 { fail("usage") }
        check_path(args[0])
        let sz = size_of(args[1])
        if sz < 0 { fail("invalid size") }
        let l = lookup(fs, args[0])
        if l.node != none {
            let n = l.node!
            if n.is_dir { fail("is a directory") }
            n.size = sz
        } else {
            if l.trailing { fail("no such file or directory") }
            new_child(l.parent!, l.name, false, sz)
        }
    } elif cmd == "rm" {
        let r_opt = len(args) > 0 and args[0] == "-r"
        let rest = args
        if r_opt { rest = args[1:] }
        if len(rest) != 1 { fail("usage") }
        check_path(rest[0])
        let n = resolve(fs, rest[0])
        if n.is_dir {
            if not r_opt { fail("is a directory") }
            if is_within(fs.cwd, n) { fail("busy") }
        }
        n.parent!.children.pop(n.name)
    } elif cmd == "mv" {
        if len(args) != 2 { fail("usage") }
        check_path(args[0])
        check_path(args[1])
        let src = resolve(fs, args[0])
        transfer(fs, src, args[1], true)
    } elif cmd == "cp" {
        let r_opt = len(args) > 0 and args[0] == "-r"
        let rest = args
        if r_opt { rest = args[1:] }
        if len(rest) != 2 { fail("usage") }
        check_path(rest[0])
        check_path(rest[1])
        let src = resolve(fs, rest[0])
        if not r_opt and src.is_dir { fail("is a directory") }
        transfer(fs, src, rest[1], false)
    } elif cmd == "ls" {
        if len(args) > 1 { fail("usage") }
        let p = "."
        if len(args) == 1 { p = args[0] }
        check_path(p)
        let n = resolve(fs, p)
        if n.is_dir {
            for name in sorted(n.children.keys()) {
                let ch = n.children[name]
                if ch.is_dir {
                    print(name + "/")
                } else {
                    print(f"{name} {ch.size}")
                }
            }
        } else {
            print(f"{n.name} {n.size}")
        }
    } elif cmd == "du" {
        if len(args) > 1 { fail("usage") }
        let p = "."
        if len(args) == 1 { p = args[0] }
        check_path(p)
        let n = resolve(fs, p)
        print(dusum(n))
    } elif cmd == "find" {
        if len(args) > 1 { fail("usage") }
        let p = "."
        if len(args) == 1 { p = args[0] }
        check_path(p)
        let n = resolve(fs, p)
        let out: [str] = []
        find_rec(n, out)
        for s in out {
            print(s)
        }
    } else {
        fail("unknown command")
    }
}

fn main() {
    let root = Node("", true, 0, none, {})
    let fs = Fs(root, root)
    for line in read_lines() {
        let toks = line.split()
        if len(toks) == 0 { continue }
        let cmd = toks[0]
        try {
            run(fs, toks)
        } catch e {
            print(f"error: {cmd}: {e}")
        }
    }
}
```