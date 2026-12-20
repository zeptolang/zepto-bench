```zepto
# Short links: users register, create short links, follow them, and see who did.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Link { slug: str unique, owner_id: int, url: str, title: str, clicks: int = 0, max_clicks: int?, created_at: int, expires_at: int? }
table Ref { link_id: int, referrer: str, clicks: int = 0 }

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Registered { id: int, username: str }
struct Credentials { username: str, password: str }
struct NewLink { url: str, slug: str = "", title: str = "", max_clicks: int?, expires_in: int? }
struct LinkPatch { url: str, title: str, max_clicks: int?, expires_in: int? }
struct LinkOut { slug: str, url: str, title: str, clicks: int, max_clicks: int?, created_at: str, expires_at: str? }
struct RefCount { referrer: str, clicks: int }
struct Stats { clicks: int, referrers: [RefCount] }

let SLUG_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"

# Number of characters (not bytes) in a string.
fn char_len(s: str) -> int {
    return len(list(s))
}

# The first n characters of s.
fn clip(s: str, n: int) -> str {
    let chars = list(s)
    if len(chars) <= n { return s }
    return "".join(chars[:n])
}

fn valid_slug(s: str) -> bool {
    if len(s) < 3 or len(s) > 30 { return false }
    for c in s {
        if not (c in SLUG_CHARS) { return false }
    }
    return true
}

fn check_url(url: str) {
    let ok = (url.startswith("http://") and len(url) > 7) or (url.startswith("https://") and len(url) > 8)
    if not ok or char_len(url) > 2000 {
        fail(400, "url must be a web address starting with http:// or https://, up to 2000 characters")
    }
}

fn check_title(title: str) {
    if char_len(title) > 100 { fail(400, "title must be at most 100 characters") }
}

fn check_max_clicks(m: int?) {
    if m != none and (m! < 1 or m! > 1000000) { fail(400, "max_clicks must be from 1 to 1000000") }
}

fn check_expires_in(e: int?) {
    if e != none and (e! < 1 or e! > 31536000) { fail(400, "expires_in must be from 1 to 31536000") }
}

fn link_out(l: Link) -> LinkOut {
    let exp: str? = none
    if l.expires_at != none { exp = iso_time(l.expires_at!) }
    return LinkOut(l.slug, l.url, l.title, l.clicks, l.max_clicks, iso_time(l.created_at), exp)
}

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

# The link if it belongs to me; otherwise 404.
fn own_link(me: User, slug: str) -> Link {
    let l = Link.find(slug=slug)
    if l == none or l.owner_id != me.id { fail(404, "no such link") }
    return l
}

# Referrers of a link, most frequent first.
fn ref_list(l: Link) -> [RefCount] {
    let rows = Ref.all(link_id=l.id)
    rows.sort(key=r => (-r.clicks, r.referrer))
    return [RefCount(r.referrer, r.clicks) for r in rows]
}

# A referrer as a table cell: clickable when it is a web address.
fn ref_cell(referrer: str) -> Html {
    if referrer.startswith("http://") or referrer.startswith("https://") {
        return html'<a href="{referrer}">{referrer}</a>'
    }
    return html'{referrer}'
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: Register) -> 201 Registered {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return Registered(u.id, u.username)
}

route POST "/login" (body: Credentials) -> {str: str} {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return {"token": s.token}
}

route POST "/links" (me: User = auth, body: NewLink) -> 201 LinkOut {
    check_url(body.url)
    check_title(body.title)
    check_max_clicks(body.max_clicks)
    check_expires_in(body.expires_in)
    let slug = body.slug
    if slug == "" {
        slug = random_token(length=8)
        while Link.find(slug=slug) != none {
            slug = random_token(length=8)
        }
    } else {
        if not valid_slug(slug) { fail(400, "slug must be 3-30 letters, digits, _ or -") }
        if Link.find(slug=slug) != none { fail(409, "this slug is taken") }
    }
    let expires: int? = none
    if body.expires_in != none { expires = now() + body.expires_in! }
    let l = Link.add(slug=slug, owner_id=me.id, url=body.url, title=body.title, max_clicks=body.max_clicks, created_at=now(), expires_at=expires)
    return link_out(l)
}

route GET "/links" (me: User = auth, sort: str("created" | "clicks" | "slug") = "created", q: str = "") -> [LinkOut] {
    let found = [l for l in Link.all(owner_id=me.id) if q.lower() in l.title.lower()]
    if sort == "created" {
        found.sort(key=l => (-l.created_at, -l.id))
    } elif sort == "clicks" {
        found.sort(key=l => (-l.clicks, l.slug))
    } else {
        found.sort(key=l => l.slug)
    }
    return [link_out(l) for l in found]
}

route GET "/links/{slug}" (me: User = auth, slug: str) -> LinkOut {
    return link_out(own_link(me, slug))
}

route PATCH "/links/{slug}" (me: User = auth, slug: str, body: partial LinkPatch) -> LinkOut {
    let l = own_link(me, slug)
    if body.has("url") {
        check_url(body.url)
        l.url = body.url
    }
    if body.has("title") {
        check_title(body.title)
        l.title = body.title
    }
    if body.has("max_clicks") {
        check_max_clicks(body.max_clicks)
        l.max_clicks = body.max_clicks
    }
    if body.has("expires_in") {
        check_expires_in(body.expires_in)
        let e = body.expires_in
        if e == none {
            l.expires_at = none
        } else {
            l.expires_at = now() + e!
        }
    }
    return link_out(l)
}

route DELETE "/links/{slug}" (me: User = auth, slug: str) {
    let l = own_link(me, slug)
    for r in Ref.all(link_id=l.id) {
        r.delete()
    }
    l.delete()
}

route GET "/links/{slug}/stats" (me: User = auth, slug: str) -> Stats {
    let l = own_link(me, slug)
    return Stats(l.clicks, ref_list(l))
}

route GET "/links/{slug}/page" (me: User = auth, slug: str) -> Html {
    let l = own_link(me, slug)
    let rows: [Html] = []
    for r in ref_list(l) {
        let cell = ref_cell(r.referrer)
        rows.append(html'<tr><td>{cell}</td><td>{r.clicks}</td></tr>')
    }
    return html'<!doctype html><title>{l.title}</title><h1>{l.title}</h1><p><a href="{l.url}">{l.url}</a></p><p>Clicks: {l.clicks}</p><table><tr><th>Referrer</th><th>Clicks</th></tr>{rows}</table>'
}

route GET "/s/{slug}" (slug: str, req: Request) -> Response {
    let l = Link.find(slug=slug)
    if l == none { fail(404, "no such link") }
    if l.expires_at != none and now() >= l.expires_at! { fail(410, "this link has expired") }
    if l.max_clicks != none and l.clicks >= l.max_clicks! { fail(410, "this link has reached its click limit") }
    let referrer = clip(req.header("Referer") ?? "", 500)
    l.clicks += 1
    let r = Ref.find(link_id=l.id, referrer=referrer)
    if r == none {
        Ref.add(link_id=l.id, referrer=referrer, clicks=1)
    } else {
        r.clicks += 1
    }
    return redirect(l.url, status=302)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```