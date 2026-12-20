```zepto
# Team wiki: pages with versions, links between them, and HTML views.

table Page {
    name: str unique
    title: str
    text: str
    author: str
    tags: [str]
    version: int
    updated: str
    locked: bool = false
}

table Revision {
    page: str
    version: int
    title: str
    text: str
    author: str
    tags: [str]
    updated: str
}

struct PageIn {
    title: str(1..100)
    text: str(..50000)
    author: str(1..50)
    tags: [str(1..30, "[a-z0-9-]+")](..10) = []
    version: int?
}

struct RestoreIn {
    version: int
    author: str(1..50)
}

struct LockIn {
    locked: bool
}

struct PageOut {
    name: str
    title: str
    text: str
    author: str
    tags: [str]
    version: int
    updated: str
    locked: bool
}

struct PageSummary {
    name: str
    title: str
    author: str
    tags: [str]
    version: int
    updated: str
    locked: bool
}

struct PageList {
    total: int
    pages: [PageSummary]
}

struct RevisionSummary {
    version: int
    title: str
    author: str
    updated: str
}

struct RevisionOut {
    version: int
    title: str
    text: str
    author: str
    tags: [str]
    updated: str
}

struct TagCount {
    tag: str
    pages: int
}

struct LinkRef {
    name: str
    title: str
}

struct WantedOut {
    name: str
    pages: int
}

# ---------- helpers ----------

fn valid_name(s: str) -> bool {
    if len(s) < 1 or len(s) > 60 {
        return false
    }
    for c in s {
        let ok = ("a" <= c <= "z") or ("0" <= c <= "9") or c == "-"
        if not ok {
            return false
        }
    }
    return true
}

fn check_name(name: str) {
    if not valid_name(name) {
        fail(400, "a page name is 1-60 lower-case letters, digits and hyphens")
    }
}

fn editor_ok(key: str) -> bool {
    let expected = env("EDITOR_KEY") ?? ""
    return expected != "" and key == expected
}

fn require_editor(key: str) {
    if not editor_ok(key) {
        fail(403, "editor key required")
    }
}

fn esc(s: str) -> str {
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;").replace("'", "&#39;")
}

fn page_out(p: Page) -> PageOut {
    return PageOut(name=p.name, title=p.title, text=p.text, author=p.author, tags=p.tags.copy(), version=p.version, updated=p.updated, locked=p.locked)
}

fn summary(p: Page) -> PageSummary {
    return PageSummary(name=p.name, title=p.title, author=p.author, tags=p.tags.copy(), version=p.version, updated=p.updated, locked=p.locked)
}

# Names of the valid pages that the text links to with [[name]] or [[name|text]].
fn link_targets(text: str) -> [str] {
    let out: [str] = []
    let pos = 0
    while true {
        let i = text.find("[[", pos)
        if i < 0 {
            break
        }
        let j = text.find("]]", i + 2)
        if j < 0 {
            break
        }
        let target = text[i + 2:j].split("|")[0].strip()
        if valid_name(target) {
            out.append(target)
        }
        pos = j + 2
    }
    return out
}

# Inline formatting: [[links]], **bold**, [text](https://...). Returns escaped HTML.
fn render_inline(text: str) -> str {
    let out: [str] = []
    let n = len(text)
    let start = 0
    let i = 0
    while i < n {
        if text[i:i + 2] == "[[" {
            let j = text.find("]]", i + 2)
            if j >= 0 {
                let inner = text[i + 2:j]
                let target = inner.split("|")[0].strip()
                if valid_name(target) {
                    let label = target
                    if "|" in inner {
                        label = inner[inner.find("|") + 1:]
                    }
                    let shown = esc(label)
                    out.append(esc(text[start:i]))
                    out.append(f"<a href='/wiki/{target}'>{shown}</a>")
                    i = j + 2
                    start = i
                    continue
                }
            }
        }
        if text[i:i + 2] == "**" {
            let j = text.find("**", i + 2)
            if j >= 0 {
                let bold = esc(text[i + 2:j])
                out.append(esc(text[start:i]))
                out.append(f"<b>{bold}</b>")
                i = j + 2
                start = i
                continue
            }
        }
        if text[i:i + 1] == "[" and text[i + 1:i + 2] != "[" {
            let j = text.find("](", i + 1)
            if j >= 0 {
                let k = text.find(")", j + 2)
                if k >= 0 {
                    let label = text[i + 1:j]
                    let url = text[j + 2:k]
                    if "[" not in label {
                        let shown = esc(label)
                        out.append(esc(text[start:i]))
                        if url.startswith("http://") or url.startswith("https://") {
                            let href = esc(url)
                            out.append(f"<a href='{href}'>{shown}</a>")
                        } else {
                            out.append(shown)
                        }
                        i = k + 1
                        start = i
                        continue
                    }
                }
            }
        }
        i += 1
    }
    out.append(esc(text[start:n]))
    return "".join(out)
}

fn flush_para(blocks: [str], para: [str]) {
    if len(para) > 0 {
        blocks.append("<p>" + "".join(para) + "</p>")
        para.clear()
    }
}

# Blocks: empty line starts a paragraph, "# " starts a heading.
fn render_body(text: str) -> str {
    let blocks: [str] = []
    let para: [str] = []
    for line in text.split("\n") {
        if line.strip() == "" {
            flush_para(blocks, para)
        } elif line.startswith("# ") {
            flush_para(blocks, para)
            let head = render_inline(line[2:])
            blocks.append(f"<h2>{head}</h2>")
        } else {
            if len(para) > 0 {
                para.append(" ")
            }
            para.append(render_inline(line))
        }
    }
    flush_para(blocks, para)
    return "\n".join(blocks)
}

fn page_html(p: Page) -> str {
    let title = esc(p.title)
    let author = esc(p.author)
    let ver = str(p.version)
    let stamp = esc(p.updated)
    let tagline = esc(", ".join(p.tags))
    let content = render_body(p.text)
    return f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title></head><body><h1>{title}</h1><p>By {author}, version {ver}, updated {stamp}</p><p>Tags: {tagline}</p>{content}</body></html>"
}

fn not_found_html() -> str {
    return "<!doctype html><html><head><meta charset='utf-8'><title>Not found</title></head><body><h1>Page not found</h1><p><a href='/wiki'>All pages</a></p></body></html>"
}

# ---------- routes ----------

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route GET "/api/pages/{name}" (name: str) -> PageOut {
    let p = Page.find(name=name) ?? fail(404, "no such page")
    return page_out(p)
}

route PUT "/api/pages/{name}" (name: str, body: PageIn, req: Request) -> Response {
    check_name(name)
    let key = req.header("X-Editor-Key") ?? ""
    let tags = sorted(set(body.tags))
    let stamp = iso_time(now())
    let cur = Page.find(name=name)
    if cur == none {
        let fresh = Page.add(name=name, title=body.title, text=body.text, author=body.author, tags=tags.copy(), version=1, updated=stamp)
        Revision.add(page=name, version=1, title=body.title, text=body.text, author=body.author, tags=tags.copy(), updated=stamp)
        return Response(to_json(page_out(fresh)), status=201, type="application/json")
    }
    let p = cur!
    if p.locked and not editor_ok(key) {
        fail(403, "this page is locked")
    }
    let sent = body.version ?? -1
    if sent != p.version {
        fail(409, "this is not the current version")
    }
    p.title = body.title
    p.text = body.text
    p.author = body.author
    p.tags = tags.copy()
    p.version = p.version + 1
    p.updated = stamp
    Revision.add(page=name, version=p.version, title=body.title, text=body.text, author=body.author, tags=tags.copy(), updated=stamp)
    return Response(to_json(page_out(p)), status=200, type="application/json")
}

route DELETE "/api/pages/{name}" (name: str, req: Request) {
    let key = req.header("X-Editor-Key") ?? ""
    require_editor(key)
    let p = Page.find(name=name) ?? fail(404, "no such page")
    for r in Revision.all(page=name) {
        r.delete()
    }
    p.delete()
}

route GET "/api/pages" (tag: str = "", q: str = "", sort: str("name" | "title" | "-version") = "name", limit: int(1..100) = 20, offset: int(0..) = 0) -> PageList {
    let ql = q.lower()
    let found = [p for p in Page if (tag == "" or tag in p.tags) and (ql == "" or ql in p.title.lower() or ql in p.text.lower())]
    if sort == "title" {
        found.sort(key=p => (p.title, p.name))
    } elif sort == "-version" {
        found.sort(key=p => (-p.version, p.name))
    } else {
        found.sort(key=p => p.name)
    }
    let total = len(found)
    let part = found[offset:offset + limit]
    return PageList(total=total, pages=[summary(p) for p in part])
}

route GET "/api/tags" () -> [TagCount] {
    let counts: {str: int} = {}
    for p in Page {
        for t in p.tags {
            counts[t] = counts.get(t, 0) + 1
        }
    }
    let out = [TagCount(tag=t, pages=n) for t, n in counts.items()]
    out.sort(key=c => (-c.pages, c.tag))
    return out
}

route PUT "/api/pages/{name}/lock" (name: str, body: LockIn, req: Request) -> PageOut {
    let key = req.header("X-Editor-Key") ?? ""
    require_editor(key)
    let p = Page.find(name=name) ?? fail(404, "no such page")
    p.locked = body.locked
    return page_out(p)
}

route GET "/api/pages/{name}/versions" (name: str) -> [RevisionSummary] {
    if Page.find(name=name) == none {
        fail(404, "no such page")
    }
    let revs = Revision.all(page=name)
    revs.sort(key=r => -r.version)
    return [RevisionSummary(version=r.version, title=r.title, author=r.author, updated=r.updated) for r in revs]
}

route GET "/api/pages/{name}/versions/{version}" (name: str, version: int) -> RevisionOut {
    let r = Revision.find(page=name, version=version) ?? fail(404, "no such version")
    return RevisionOut(version=r.version, title=r.title, text=r.text, author=r.author, tags=r.tags.copy(), updated=r.updated)
}

route POST "/api/pages/{name}/restore" (name: str, body: RestoreIn, req: Request) -> PageOut {
    let key = req.header("X-Editor-Key") ?? ""
    let p = Page.find(name=name) ?? fail(404, "no such page")
    if p.locked and not editor_ok(key) {
        fail(403, "this page is locked")
    }
    let old = Revision.find(page=name, version=body.version) ?? fail(404, "no such version")
    p.title = old.title
    p.text = old.text
    p.tags = old.tags.copy()
    p.author = body.author
    p.version = p.version + 1
    p.updated = iso_time(now())
    Revision.add(page=name, version=p.version, title=p.title, text=p.text, author=p.author, tags=p.tags.copy(), updated=p.updated)
    return page_out(p)
}

route GET "/api/pages/{name}/backlinks" (name: str) -> [LinkRef] {
    let found: [LinkRef] = []
    for p in Page {
        if name in link_targets(p.text) {
            found.append(LinkRef(name=p.name, title=p.title))
        }
    }
    found.sort(key=r => r.name)
    return found
}

route GET "/api/wanted" () -> [WantedOut] {
    let counts: {str: int} = {}
    for p in Page {
        for t in set(link_targets(p.text)) {
            counts[t] = counts.get(t, 0) + 1
        }
    }
    let existing = {p.name for p in Page}
    let out: [WantedOut] = []
    for t, n in counts.items() {
        if t not in existing {
            out.append(WantedOut(name=t, pages=n))
        }
    }
    out.sort(key=w => (-w.pages, w.name))
    return out
}

route GET "/wiki/{name}" (name: str) -> Response {
    let p = Page.find(name=name)
    if p == none {
        return Response(not_found_html(), status=404, type="text/html; charset=utf-8")
    }
    return Response(page_html(p!), status=200, type="text/html; charset=utf-8")
}

route GET "/wiki" (q: str = "") -> Response {
    let ql = q.lower()
    let found = [p for p in Page if ql == "" or ql in p.title.lower() or ql in p.text.lower()]
    found.sort(key=p => p.name)
    let items: [str] = []
    for p in found {
        let t = esc(p.title)
        items.append(f"<li><a href='/wiki/{p.name}'>{t}</a></li>")
    }
    let qe = esc(q)
    let lst = "".join(items)
    let doc = f"<!doctype html><html><head><meta charset='utf-8'><title>Wiki</title></head><body><form action='/wiki' method='get'><input type='text' name='q' value='{qe}'><button type='submit'>Search</button></form><ul>{lst}</ul></body></html>"
    return Response(doc, status=200, type="text/html; charset=utf-8")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```