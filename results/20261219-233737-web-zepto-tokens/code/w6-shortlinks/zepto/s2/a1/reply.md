```zepto
# Short links: users register, log in, create short links,
# and the owners see how often the links were followed.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Link { slug: str unique, owner_id: int, url: str, title: str, clicks: int = 0, max_clicks: int?, created_at: int, expires_at: int? }
table RefStat { link_id: int, referrer: str, clicks: int = 0 }

struct Credentials { username: str, password: str }
struct TokenOut { token: str }
struct UserOut { id: int, username: str }
struct NewLink { url: str, slug: str?, title: str?, max_clicks: int?, expires_in: int? }
struct LinkPatch { url: str?, title: str?, max_clicks: int?, expires_in: int? }
struct LinkOut { slug: str, url: str, title: str, clicks: int, max_clicks: int?, created_at: str, expires_at: str? }
struct RefOut { referrer: str, clicks: int }
struct StatsOut { clicks: int, referrers: [RefOut] }
struct HealthOut { status: str }

fn chars(s: str) -> int {
    return len(list(s))
}

fn valid_name(s: str) -> bool {
    let n = chars(s)
    if n < 3 or n > 30 { return false }
    for c in s {
        if not (c.isalnum() or c == "_" or c == "-") { return false }
    }
    return true
}

fn valid_password(p: str) -> bool {
    let n = chars(p)
    return n >= 8 and n <= 100
}

fn valid_url(u: str) -> bool {
    if chars(u) > 2000 { return false }
    let rest = ""
    if u.startswith("https://") {
        rest = u.removeprefix("https://")
    } elif u.startswith("http://") {
        rest = u.removeprefix("http://")
    } else {
        return false
    }
    return len(rest.split()) == 1
}

fn in_range(v: int?, lo: int, hi: int) -> bool {
    if v == none { return true }
    let x = v!
    return x >= lo and x <= hi
}

fn cut(s: str, n: int) -> str {
    let cs = list(s)
    if len(cs) <= n { return s }
    return "".join(cs[:n])
}

fn random_slug() -> str {
    let s = random_token(8)
    while Link.find(slug=s) != none {
        s = random_token(8)
    }
    return s
}

fn to_out(l: Link) -> LinkOut {
    let exp: str? = none
    if l.expires_at != none {
        exp = iso_time(l.expires_at!)
    }
    return LinkOut(l.slug, l.url, l.title, l.clicks, l.max_clicks, iso_time(l.created_at), exp)
}

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn own_link(me: User, slug: str) -> Link {
    let l = Link.find(slug=slug) ?? fail(404, "no such link")
    if l.owner_id != me.id { fail(404, "no such link") }
    return l
}

fn ranked(l: Link) -> [RefOut] {
    let rows = [RefOut(r.referrer, r.clicks) for r in RefStat.all(link_id=l.id)]
    rows.sort(key=r => -r.clicks)
    return rows
}

fn ref_row(r: RefOut) -> Html {
    if r.referrer.startswith("http://") or r.referrer.startswith("https://") {
        return html"<tr><td><a href='{r.referrer}'>{r.referrer}</a></td><td>{r.clicks}</td></tr>"
    }
    return html"<tr><td>{r.referrer}</td><td>{r.clicks}</td></tr>"
}

route GET "/health" () -> HealthOut {
    return HealthOut("ok")
}

route POST "/register" (body: Credentials) -> 201 UserOut {
    if not valid_name(body.username) { fail(400, "username must be 3-30 letters, digits, _ or -") }
    if not valid_password(body.password) { fail(400, "password must be 8-100 characters") }
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Credentials) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let s = Session.add(token=random_token(), user_id=u.id)
    return TokenOut(s.token)
}

route POST "/links" (me: User = auth, body: NewLink) -> 201 LinkOut {
    if not valid_url(body.url) { fail(400, "url must start with http:// or https://") }
    let slug = body.slug ?? random_slug()
    if not valid_name(slug) { fail(400, "slug must be 3-30 letters, digits, _ or -") }
    if Link.find(slug=slug) != none { fail(409, "this slug is taken") }
    let title = body.title ?? ""
    if chars(title) > 100 { fail(400, "title can be at most 100 characters") }
    if not in_range(body.max_clicks, 1, 1000000) { fail(400, "max_clicks must be 1 to 1000000") }
    if not in_range(body.expires_in, 1, 31536000) { fail(400, "expires_in must be 1 to 31536000") }
    let expires_at: int? = none
    if body.expires_in != none {
        expires_at = now() + body.expires_in!
    }
    let l = Link.add(slug=slug, owner_id=me.id, url=body.url, title=title, max_clicks=body.max_clicks, created_at=now(), expires_at=expires_at)
    return to_out(l)
}

route GET "/links" (me: User = auth, sort: str("created" | "clicks" | "slug") = "created", q: str = "") -> [LinkOut] {
    let needle = q.lower()
    let found = [l for l in Link.all(owner_id=me.id) if needle in l.title.lower()]
    if sort == "clicks" {
        found.sort(key=l => (-l.clicks, -l.id))
    } elif sort == "slug" {
        found.sort(key=l => l.slug)
    } else {
        found.sort(key=l => -l.id)
    }
    return [to_out(l) for l in found]
}

route GET "/links/{slug}" (me: User = auth, slug: str) -> LinkOut {
    return to_out(own_link(me, slug))
}

route PATCH "/links/{slug}" (me: User = auth, slug: str, body: partial LinkPatch) -> LinkOut {
    let l = own_link(me, slug)
    if body.has("url") {
        let u = body.url ?? fail(400, "url must be text")
        if not valid_url(u) { fail(400, "url must start with http:// or https://") }
        l.url = u
    }
    if body.has("title") {
        let t = body.title ?? fail(400, "title must be text")
        if chars(t) > 100 { fail(400, "title can be at most 100 characters") }
        l.title = t
    }
    if body.has("max_clicks") {
        if not in_range(body.max_clicks, 1, 1000000) { fail(400, "max_clicks must be 1 to 1000000") }
        l.max_clicks = body.max_clicks
    }
    if body.has("expires_in") {
        if not in_range(body.expires_in, 1, 31536000) { fail(400, "expires_in must be 1 to 31536000") }
        l.expires_at = none
        if body.expires_in != none {
            l.expires_at = now() + body.expires_in!
        }
    }
    return to_out(l)
}

route DELETE "/links/{slug}" (me: User = auth, slug: str) {
    let l = own_link(me, slug)
    for r in RefStat.all(link_id=l.id) {
        r.delete()
    }
    l.delete()
}

route GET "/links/{slug}/stats" (me: User = auth, slug: str) -> StatsOut {
    let l = own_link(me, slug)
    return StatsOut(l.clicks, ranked(l))
}

route GET "/links/{slug}/page" (me: User = auth, slug: str) -> Html {
    let l = own_link(me, slug)
    let rows = [ref_row(r) for r in ranked(l)]
    return html"<!doctype html><title>{l.title}</title><h1>{l.title}</h1><p>Target: <a href='{l.url}'>{l.url}</a></p><p>Clicks: {l.clicks}</p><table><tr><th>Referrer</th><th>Clicks</th></tr>{rows}</table>"
}

route GET "/s/{slug}" (slug: str, req: Request) -> Response {
    let l = Link.find(slug=slug) ?? fail(404, "no such link")
    if l.expires_at != none and now() >= l.expires_at! { fail(410, "this link has expired") }
    if l.max_clicks != none and l.clicks >= l.max_clicks! { fail(410, "this link has reached its click limit") }
    let referer = cut(req.header("Referer") ?? "", 500)
    l.clicks = l.clicks + 1
    let stat = RefStat.find(link_id=l.id, referrer=referer)
    if stat == none {
        RefStat.add(link_id=l.id, referrer=referer, clicks=1)
    } else {
        stat.clicks = stat.clicks + 1
    }
    return redirect(l.url)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```