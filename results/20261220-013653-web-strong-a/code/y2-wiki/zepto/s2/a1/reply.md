```zepto
# Team wiki: pages with versions, links between pages, and an HTML view.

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

table Version {
    page: str
    version: int
    title: str
    text: str
    author: str
    tags: [str]
    updated: str
}

struct PageOut { name: str, title: str, text: str, author: str, tags: [str], version: int, updated: str, locked: bool }
struct PageSummary { name: str, title: str, author: str, tags: [str], version: int, updated: str, locked: bool }
struct PageList { total: int, pages: [PageSummary] }
struct VersionSummary { version: int, title: str, author: str, updated: str }
struct VersionOut { version: int, title: str, text: str, author: str, tags: [str], updated: str }
struct TagCount { tag: str, pages: int }
struct WantedItem { name: str, pages: int }
struct Ref { name: str, title: str }
struct PageIn { title: str(1..100), text: str(..50000), author: str(1..50), tags: [str] = [], version: int? = none }
struct LockIn { locked: bool }
struct RestoreIn { version: int, author: str(1..50) }

fn valid_slug(s: str, maxlen: int) -> bool {
    if len(s) < 1 or len(s) > maxlen { return false }
    for c in s {
        let o = ord(c)
        let ok = (o >= 97 and o <= 122) or (o >= 48 and o <= 57) or o == 45
        if not ok { return false }
    }
    return true
}

fn clean_tags(tags: [str]) -> [str] {
    if len(tags) > 10 { fail(400, "at most 10 tags") }
    let out: [str] = []
    for t in tags {
        if not valid_slug(t, 30) { fail(400, "tags are 1-30 lower-case letters, digits and hyphens") }
        if t not in out { out.append(t) }
    }
    out.sort()
    return out
}

fn is_editor(req: Request) -> bool {
    let key = env("EDITOR_KEY")
    let given = req.header("X-Editor-Key")
    if key == none or given == none { return false }
    return given! == key!
}

fn require_editor(req: Request) {
    if not is_editor(req) { fail(403, "editor key required") }
}

fn page_out(p: Page) -> PageOut {
    return PageOut(p.name, p.title, p.text, p.author, p.tags, p.version, p.updated, p.locked)
}

fn page_summary(p: Page) -> PageSummary {
    return PageSummary(p.name, p.title, p.author, p.tags, p.version, p.updated, p.locked)
}

fn matches_filter(p: Page, needle: str, tag: str) -> bool {
    if tag != "" and tag not in p.tags { return false }
    if needle == "" { return true }
    return needle in p.title.lower() or needle in p.text.lower()
}

# Valid page names linked from a text, each once, in order of appearance.
fn link_targets(text: str) -> [str] {
    let out: [str] = []
    let rest = text
    while true {
        let i = rest.find("[[")
        if i < 0 { break }
        let after = rest[i + 2:]
        let j = after.find("]]")
        if j < 0 { break }
        let inner = after[:j]
        let bar = inner.find("|")
        let target = inner
        if bar >= 0 { target = inner[:bar] }
        if valid_slug(target, 60) and target not in out { out.append(target) }
        rest = after[j + 2:]
    }
    return out
}

fn esc(s: str) -> str {
    let out = s.replace("&", "&amp;")
    out = out.replace("<", "&lt;")
    out = out.replace(">", "&gt;")
    out = out.replace("\"", "&quot;")
    out = out.replace("'", "&#39;")
    return out
}

fn safe_url(u: str) -> bool {
    let low = u.lower()
    if low.startswith("http://") or low.startswith("https://") or low.startswith("mailto:") { return true }
    let colon = u.find(":")
    if colon < 0 { return true }
    let head = u[:colon]
    return "/" in head or "?" in head or "#" in head
}

# Turns [[name]] and [[name|text]] into links on already escaped text.
fn wiki_links(s: str) -> str {
    let out = ""
    let rest = s
    while true {
        let i = rest.find("[[")
        if i < 0 { break }
        let after = rest[i + 2:]
        let j = after.find("]]")
        if j < 0 { break }
        let inner = after[:j]
        let bar = inner.find("|")
        let target = inner
        let label = inner
        if bar >= 0 {
            target = inner[:bar]
            label = inner[bar + 1:]
        }
        if label == "" { label = target }
        out += rest[:i]
        if valid_slug(target, 60) {
            out += "<a href=\"/wiki/" + target + "\">" + label + "</a>"
        } else {
            out += "[[" + inner + "]]"
        }
        rest = after[j + 2:]
    }
    return out + rest
}

# Turns [label](url) into links on already escaped text. Unsafe addresses leave only the label.
fn md_links(s: str) -> str {
    let out = ""
    let rest = s
    while true {
        let i = rest.find("[")
        if i < 0 { break }
        let after = rest[i + 1:]
        let j = after.find("](")
        if j < 0 { break }
        let label = after[:j]
        if "[" in label or "]" in label {
            out += rest[:i + 1]
            rest = after
            continue
        }
        let tail = after[j + 2:]
        let k = tail.find(")")
        if k < 0 { break }
        let url = tail[:k]
        out += rest[:i]
        if safe_url(url) {
            out += "<a href=\"" + url + "\">" + label + "</a>"
        } else {
            out += label
        }
        rest = tail[k + 1:]
    }
    return out + rest
}

# Bold with ** and links, on already escaped text.
fn wiki_inline(s: str) -> str {
    let parts = s.split("**")
    if len(parts) % 2 == 0 {
        # an unmatched "**" stays as text
        let joined = parts[len(parts) - 2] + "**" + parts[len(parts) - 1]
        parts = parts[:len(parts) - 2]
        parts.append(joined)
    }
    let out = ""
    for i in range(len(parts)) {
        let piece = md_links(wiki_links(parts[i]))
        if i % 2 == 1 {
            out += "<strong>" + piece + "</strong>"
        } else {
            out += piece
        }
    }
    return out
}

fn para_html(lines: [str]) -> str {
    return "<p>" + wiki_inline("<br>".join(lines)) + "</p>"
}

fn render_body(text: str) -> str {
    let blocks: [str] = []
    let para: [str] = []
    for line in text.splitlines() {
        if line.strip() == "" {
            if len(para) > 0 {
                blocks.append(para_html(para))
                para.clear()
            }
        } elif line.startswith("# ") {
            if len(para) > 0 {
                blocks.append(para_html(para))
                para.clear()
            }
            blocks.append("<h2>" + wiki_inline(esc(line[2:])) + "</h2>")
        } else {
            para.append(esc(line))
        }
    }
    if len(para) > 0 {
        blocks.append(para_html(para))
    }
    return "\n".join(blocks)
}

fn layout(title: str, body: str) -> str {
    return "<!doctype html>\n<html><head><meta charset=\"utf-8\"><title>" + esc(title) + "</title></head>\n<body>\n" + body + "\n</body></html>\n"
}

fn page_html(p: Page) -> str {
    let tags = ""
    for t in p.tags {
        tags += "<span class=\"tag\">" + esc(t) + "</span> "
    }
    let head = "<h1>" + esc(p.title) + "</h1>\n"
    let meta = "<p class=\"meta\">by " + esc(p.author) + ", version " + str(p.version) + "</p>\n"
    let tagline = "<p class=\"tags\">" + tags + "</p>\n"
    return layout(p.title, head + meta + tagline + render_body(p.text))
}

fn clean_slug_or_fail(name: str) {
    if not valid_slug(name, 60) { fail(400, "page names are 1-60 lower-case letters, digits and hyphens") }
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route GET "/api/pages/{name}" (name: str) -> PageOut {
    let p = Page.find(name=name) ?? fail(404, "no such page")
    return page_out(p)
}

route PUT "/api/pages/{name}" (req: Request, name: str, body: PageIn) -> Response {
    clean_slug_or_fail(name)
    let tags = clean_tags(body.tags)
    let stamp = iso_time(now())
    let found = Page.find(name=name)
    let status = 201
    if found == none {
        Page.add(name=name, title=body.title, text=body.text, author=body.author, tags=tags, version=1, updated=stamp, locked=false)
    } else {
        let cur = found!
        if cur.locked and not is_editor(req) { fail(403, "this page is locked") }
        let seen = body.version ?? 0
        if seen != cur.version { fail(409, "the page has changed since you read it") }
        cur.title = body.title
        cur.text = body.text
        cur.author = body.author
        cur.tags = tags
        cur.version = cur.version + 1
        cur.updated = stamp
        status = 200
    }
    let saved = Page.find(name=name)!
    Version.add(page=name, version=saved.version, title=saved.title, text=saved.text, author=saved.author, tags=saved.tags.copy(), updated=saved.updated)
    return Response(to_json(page_out(saved)), status=status, type="application/json")
}

route GET "/api/pages" (q: str = "", tag: str = "", sort: str("name" | "title" | "-version") = "name", limit: int(1..100) = 20, offset: int(0..) = 0) -> PageList {
    let needle = q.lower()
    let found = [p for p in Page if matches_filter(p, needle, tag)]
    if sort == "title" {
        found.sort(key=p => (p.title, p.name))
    } elif sort == "-version" {
        found.sort(key=p => (-p.version, p.name))
    } else {
        found.sort(key=p => p.name)
    }
    let part = found[offset:offset + limit]
    return PageList(len(found), [page_summary(p) for p in part])
}

route GET "/api/tags" () -> [TagCount] {
    let counts: {str: int} = {}
    for p in Page {
        for t in p.tags {
            counts[t] = counts.get(t, 0) + 1
        }
    }
    let items = [TagCount(t, n) for t, n in counts.items()]
    items.sort(key=x => (-x.pages, x.tag))
    return items
}

route DELETE "/api/pages/{name}" (req: Request, name: str) {
    require_editor(req)
    let p = Page.find(name=name) ?? fail(404, "no such page")
    for v in Version.all(page=name) {
        v.delete()
    }
    p.delete()
}

route PUT "/api/pages/{name}/lock" (req: Request, name: str, body: LockIn) -> PageOut {
    require_editor(req)
    let p = Page.find(name=name) ?? fail(404, "no such page")
    p.locked = body.locked
    return page_out(p)
}

route GET "/api/pages/{name}/versions" (name: str) -> [VersionSummary] {
    if Page.find(name=name) == none { fail(404, "no such page") }
    let rows = Version.all(page=name)
    rows.sort(key=v => v.version, reverse=true)
    return [VersionSummary(v.version, v.title, v.author, v.updated) for v in rows]
}

route GET "/api/pages/{name}/versions/{version}" (name: str, version: int) -> VersionOut {
    let v = Version.find(page=name, version=version) ?? fail(404, "no such version")
    return VersionOut(v.version, v.title, v.text, v.author, v.tags, v.updated)
}

route POST "/api/pages/{name}/restore" (req: Request, name: str, body: RestoreIn) -> PageOut {
    let p = Page.find(name=name) ?? fail(404, "no such page")
    if p.locked and not is_editor(req) { fail(403, "this page is locked") }
    let old = Version.find(page=name, version=body.version) ?? fail(404, "no such version")
    let stamp = iso_time(now())
    p.title = old.title
    p.text = old.text
    p.tags = old.tags.copy()
    p.author = body.author
    p.version = p.version + 1
    p.updated = stamp
    Version.add(page=name, version=p.version, title=p.title, text=p.text, author=p.author, tags=p.tags.copy(), updated=p.updated)
    return page_out(p)
}

route GET "/api/pages/{name}/backlinks" (name: str) -> [Ref] {
    let found: [Ref] = []
    for p in Page {
        if name in link_targets(p.text) {
            found.append(Ref(p.name, p.title))
        }
    }
    found.sort(key=r => r.name)
    return found
}

route GET "/api/wanted" () -> [WantedItem] {
    let counts: {str: int} = {}
    for p in Page {
        for t in link_targets(p.text) {
            if Page.find(name=t) == none {
                counts[t] = counts.get(t, 0) + 1
            }
        }
    }
    let items = [WantedItem(t, n) for t, n in counts.items()]
    items.sort(key=x => (-x.pages, x.name))
    return items
}

route GET "/wiki/{name}" (name: str) -> Response {
    let p = Page.find(name=name)
    if p == none {
        return Response(layout("Not found", "<h1>Not found</h1>\n<p>There is no such page.</p>"), status=404, type="text/html; charset=utf-8")
    }
    return Response(page_html(p!), status=200, type="text/html; charset=utf-8")
}

route GET "/wiki" (q: str = "") -> Response {
    let needle = q.lower()
    let found = [p for p in Page if matches_filter(p, needle, "")]
    found.sort(key=p => p.name)
    let items = ""
    for p in found {
        items += "<li><a href=\"/wiki/" + p.name + "\">" + esc(p.title) + "</a></li>\n"
    }
    let form = "<form action=\"/wiki\" method=\"get\"><input name=\"q\" value=\"" + esc(q) + "\"> <button>Search</button></form>\n"
    let body = form + "<ul>\n" + items + "</ul>"
    return Response(layout("Wiki", body), status=200, type="text/html; charset=utf-8")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```