I haven't compiled or run this, so treat it as untested. I checked the logic by hand against the sample queries. The engine parses each query into a node graph, resolves columns in text order to produce the first error, then evaluates joins, WHERE, grouping, HAVING, DISTINCT, a stable ORDER BY, and LIMIT/OFFSET.

```zepto
struct Tok {
    k: str
    t: str
}

struct V {
    k: int
    n: int
    s: str
}

struct Node {
    kind: str
    s: str = ""
    t: str = ""
    n: int = 0
    l: int = -1
    r: int = -1
    args: [int] = []
    flag: bool = false
}

struct Src {
    tname: str
    al: str
    isleft: bool = false
    onnode: int = -1
}

struct Table {
    name: str
    cols: [str]
    types: [str]
    rows: [[V]]
}

struct Q {
    distinct: bool = false
    star: bool = false
    items: [int] = []
    aliases: [str] = []
    srcs: [Src] = []
    wh: int = -1
    hav: int = -1
    grp: [int] = []
    keys: [int] = []
    kdesc: [bool] = []
    limit: int = -1
    offset: int = 0
    tidx: [int] = []
    offs: [int] = []
    grouped: bool = false
}

struct P {
    toks: [Tok]
    pos: int
    onlim: int
}

let NODES: [Node] = []
let COLREFS: [int] = []
let KWS: [str] = ["SELECT", "DISTINCT", "FROM", "JOIN", "LEFT", "ON", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "LIMIT", "OFFSET", "AS", "AND", "OR", "NOT", "IN", "IS", "NULL", "BETWEEN", "LIKE", "ASC", "DESC"]

fn nul() -> V {
    return V(0, 0, "")
}

fn tv(b: bool) -> V {
    if b {
        return V(3, 1, "")
    }