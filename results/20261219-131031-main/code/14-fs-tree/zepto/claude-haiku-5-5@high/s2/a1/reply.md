```zepto
struct Node {
    name: str
    is_dir: bool
    size: int
    parent: Node?
    kids: {str: Node} = {}
}

struct FS {
    root: Node
    cwd: Node
}

struct Loc {
    node: Node?
    parent: Node?
    name: str
}

fn is_name(s: str) -> bool {
    if s == "." or s == ".." {
        return false
    }
    if len(s) < 1 or len(s) > 32 {
        return false
    }
    if s[0] == "-" {
        return false
    }
    for c in s {
        let o = ord(c)
        let ok = (o >= 65 and o <= 90) or (o >= 97 and o <= 122) or (o >= 48 and o <= 57) or o == 46 or o == 95 or o == 45
        if not ok {
            return false
        }
    }
    return true
}

fn split_parts(p: str) -> [str] {
    return [x for x in p.split("/") if x != ""]
}

fn valid_path(p: str) -> bool {
    for c in split_parts(p) {
        if not (c == "." or c == ".." or is_name(c)) {
            return false
        }
    }
    return true
}

fn all_digits(s: str) -> bool {
    for c in s {
        let o = ord(c)
        if o < 48 or o > 57 {
            return false
        }
    }
    return true
}

# Resolves a path. A missing last component in a directory gives a Loc with node none (new path).
fn locate(fs: FS, path: str) -> Loc {
    let parts = split_parts(path)
    let cur = fs.root
    if not path.startswith("/") {
        cur = fs.cwd
    }
    let ends_slash = path.endswith("/")
    let n = len(parts)
    for i in range(n) {
        let comp = parts[i]
        if not cur.is_dir {
            fail("not a directory")
        }
        if comp == "." {
            continue
        }
        if comp == ".." {
            cur = cur.parent ?? cur
            continue
        }
        let child = cur.kids.get(comp)
        if child == none {
            if i == n - 1 {
                return Loc(node=none, parent=cur, name=comp)
            }
            fail("no such file or directory")
        }
        cur = child!
    }
    if ends_slash and not cur.is_dir {
        fail("not a directory")
    }
    return Loc(node=cur, parent=cur.parent, name=cur.name)
}

fn resolve(fs: FS, path: str) -> Node {
    let loc = locate(fs, path)
    if loc.node == none {
        fail("no such file or directory")
    }
    return loc.node!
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

# true if a is b itself or an ancestor of b
fn is_self_or_under(a: Node, b: Node) -> bool {
    let cur = b
    let running = true
    let res = false
    while running {
        if cur == a {
            res = true
            running = false
        } elif cur.parent == none {
            running = false
        } else {
            cur = cur.parent!
        }
    }
    return res
}

fn du_of(n: Node) -> int {
    if not n.is_dir {
        return n.size
    }
    let total = 0
    for child in n.kids.values() {
        total += du_of(child)
    }
    return total
}

fn copy_tree(n: Node, name: str, parent: Node?) -> Node {
    let c = Node(name=name, is_dir=n.is_dir, size=n.size, parent=parent)
    if n.is_dir {
        for child in n.kids.values() {
            c.kids[child.name] = copy_tree(child, child.name, c)
        }
    }
    return c
}

fn find_walk(n: Node) {
    let p = abs_path(n)
    if n.is_dir and p != "/" {
        print(p + "/")
    } else {
        print(p)
    }
    if n.is_dir {
        for k in sorted(n.kids.keys()) {
            find_walk(n.kids[k])
        }
    }
}

fn cmd_mkdir(fs: FS, args: [str]) {
    let rec = false
    let rest = args
    if len(args) > 0 and args[0] == "-p" {
        rec = true
        rest = args[1:]
    }
    if len(rest) != 1 {
        fail("usage")
    }
    let path = rest[0]
    if not valid_path(path) {
        fail("invalid path")
    }
    if rec {
        let cur = fs.root
        if not path.startswith("/") {
            cur = fs.cwd
        }
        for comp in split_parts(path) {
            if not cur.is_dir {
                fail("not a directory")
            }
            if comp == "." {
                continue
            }
            if comp == ".." {
                cur = cur.parent ?? cur
            } else {
                let child = cur.kids.get(comp)
                if child == none {
                    let nd = Node(name=comp, is_dir=true, size=0, parent=cur)
                    cur.kids[comp] = nd
                    cur = nd
                } else {
                    cur = child!
                }
            }
        }
        if not cur.is_dir {
            fail("not a directory")
        }
        return
    }
    let loc = locate(fs, path)
    if loc.node != none {
        fail("already exists")
    }
    let parent = loc.parent!
    parent.kids[loc.name] = Node(name=loc.name, is_dir=true, size=0, parent=parent)
}

fn cmd_touch(fs: FS, args: [str]) {
    if len(args) != 2 {
        fail("usage")
    }
    if not valid_path(args[0]) {
        fail("invalid path")
    }
    let s = args[1]
    if len(s) < 1 or len(s) > 10 or not all_digits(s) {
        fail("invalid size")
    }
    let size = int(s)
    if size > 1000000000 {
        fail("invalid size")
    }
    let loc = locate(fs, args[0])
    if loc.node == none {
        if args[0].endswith("/") {
            fail("no such file or directory")
        }
        let parent = loc.parent!
        parent.kids[loc.name] = Node(name=loc.name, is_dir=false, size=size, parent=parent)
        return
    }
    let n = loc.node!
    if n.is_dir {
        fail("is a directory")
    }
    n.size = size
}

fn cmd_rm(fs: FS, args: [str]) {
    let rec = false
    let rest = args
    if len(args) > 0 and args[0] == "-r" {
        rec = true
        rest = args[1:]
    }
    if len(rest) != 1 {
        fail("usage")
    }
    if not valid_path(rest[0]) {
        fail("invalid path")
    }
    let n = resolve(fs, rest[0])
    if n.is_dir and not rec {
        fail("is a directory")
    }
    if n.is_dir and is_self_or_under(n, fs.cwd) {
        fail("busy")
    }
    let p = n.parent!
    p.kids.pop(n.name)
}

fn cmd_cd(fs: FS, args: [str]) {
    if len(args) != 1 {
        fail("usage")
    }
    if not valid_path(args[0]) {
        fail("invalid path")
    }
    let n = resolve(fs, args[0])
    if not n.is_dir {
        fail("not a directory")
    }
    fs.cwd = n
}

fn cmd_ls(fs: FS, args: [str]) {
    if len(args) > 1 {
        fail("usage")
    }
    let path = "."
    if len(args) == 1 {
        path = args[0]
    }
    if not valid_path(path) {
        fail("invalid path")
    }
    let n = resolve(fs, path)
    if n.is_dir {
        for k in sorted(n.kids.keys()) {
            let c = n.kids[k]
            if c.is_dir {
                print(k + "/")
            } else {
                print(f"{k} {c.size}")
            }
        }
    } else {
        print(f"{n.name} {n.size}")
    }
}

fn cmd_du(fs: FS, args: [str]) {
    if len(args) > 1 {
        fail("usage")
    }
    let path = "."
    if len(args) == 1 {
        path = args[0]
    }
    if not valid_path(path) {
        fail("invalid path")
    }
    let n = resolve(fs, path)
    print(du_of(n))
}

fn cmd_find(fs: FS, args: [str]) {
    if len(args) > 1 {
        fail("usage")
    }
    let path = "."
    if len(args) == 1 {
        path = args[0]
    }
    if not valid_path(path) {
        fail("invalid path")
    }
    let n = resolve(fs, path)
    find_walk(n)
}

fn cmd_pwd(fs: FS, args: [str]) {
    if len(args) != 0 {
        fail("usage")
    }
    print(abs_path(fs.cwd))
}

fn cmd_xfer(fs: FS, rest: [str], is_mv: bool, rec: bool) {
    if len(rest) != 2 {
        fail("usage")
    }
    if not valid_path(rest[0]) {
        fail("invalid path")
    }
    if not valid_path(rest[1]) {
        fail("invalid path")
    }
    let src = resolve(fs, rest[0])
    if not is_mv and not rec and src.is_dir {
        fail("is a directory")
    }
    let dloc = locate(fs, rest[1])
    let t = fs.root
    let nm = src.name
    if dloc.node == none {
        if rest[1].endswith("/") {
            fail("no such file or directory")
        }
        t = dloc.parent!
        nm = dloc.name
    } else {
        let dn = dloc.node!
        if dn.is_dir {
            t = dn
            nm = src.name
        } else {
            t = dn.parent!
            nm = dn.name
        }
    }
    if src.is_dir and is_self_or_under(src, t) {
        fail("into own subtree")
    }
    let ex = t.kids.get(nm)
    if ex != none {
        let e = ex!
        if e == src {
            return
        }
        if e.is_dir or src.is_dir {
            fail("already exists")
        }
    }
    if is_mv {
        if ex != none {
            t.kids.pop(nm)
        }
        let sp = src.parent!
        sp.kids.pop(src.name)
        src.name = nm
        src.parent = t
        t.kids[nm] = src
    } else {
        let c = copy_tree(src, nm, t)
        t.kids[nm] = c
    }
}

fn cmd_cp(fs: FS, args: [str]) {
    if len(args) > 0 and args[0] == "-r" {
        cmd_xfer(fs, args[1:], false, true)
    } else {
        cmd_xfer(fs, args, false, false)
    }
}

fn run(fs: FS, toks: [str]) {
    let cmd = toks[0]
    let args = toks[1:]
    if cmd == "mkdir" {
        cmd_mkdir(fs, args)
    } elif cmd == "touch" {
        cmd_touch(fs, args)
    } elif cmd == "rm" {
        cmd_rm(fs, args)
    } elif cmd == "cd" {
        cmd_cd(fs, args)
    } elif cmd == "ls" {
        cmd_ls(fs, args)
    } elif cmd == "du" {
        cmd_du(fs, args)
    } elif cmd == "find" {
        cmd_find(fs, args)
    } elif cmd == "pwd" {
        cmd_pwd(fs, args)
    } elif cmd == "mv" {
        cmd_xfer(fs, args, true, false)
    } elif cmd == "cp" {
        cmd_cp(fs, args)
    } else {
        fail("unknown command")
    }
}

fn main() {
    let root = Node(name="", is_dir=true, size=0, parent=none)
    let fs = FS(root=root, cwd=root)
    for line in read_lines() {
        let toks = line.split()
        if len(toks) == 0 {
            continue
        }
        let cmd = toks[0]
        try {
            run(fs, toks)
        } catch e {
            print(f"error: {cmd}: {e}")
        }
    }
}
```