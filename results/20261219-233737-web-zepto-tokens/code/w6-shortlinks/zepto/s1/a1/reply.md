```zepto
# Short links: registered users create short links, everybody can follow them,
# and the owner sees how often that happened.

table User { username: str unique, password: str }
table Session { token: str unique, user_id: int }
table Link { slug: str unique, owner_id: int, url: str, title: str, clicks: int = 0, max_clicks: int?, created_ms: int, expires_at: int? }
table RefStat { link_id: int, referrer: str, clicks: int }

struct RegisterIn { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Credentials { username: str, password: str }
struct UserOut { id: int, username: str }
struct TokenOut { token: str }
struct NewLink { url: str(1..2000), slug: str?, title: str(..100) = "", max_clicks: int(1..1000000)?, expires_in: int(1..31536000)? }
struct LinkPatch { url: str(1..2000), title: str(..100), max_clicks: int(1..1000000)?, expires_in: int(1..31536000)? }
struct LinkOut { slug: str, url: str, title: str, clicks: int, max_clicks: int?, created_at: str, expires_at: str? }
struct RefCount { referrer: str, clicks: int }
struct StatsOut { clicks: int, referrers: [RefCount] }

fn auth(req: Request) -> User {
    let s = Session.find(token=req.bearer()) ?? fail(401, "log in first")
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn valid_slug(s: str) -> bool {
    if len(s) < 3 or len(s) > 30 { return false }
    for c in s {
        if not (c.isalnum() or c == "_" or c == "-") { return false }
    }
    return true
}

fn check_url(u: str) -> str {
    if len(u) > 2000 { fail(400, "url is too long") }
    if not (u.startswith("http://") or u.startswith("https://")) {
        fail(400, "url must start with http:// or https://")
    }
    return u
}

fn expiry_from(secs: int?) -> int? {
    if secs == none { return none }
    return now() + secs!
}

fn free_slug(wanted: str?) -> str {
    if wanted == none {
        let s = random_token(length=8)
        while Link.find(slug=s) != none {
            s = random_token(length=8)
        }
        return s
    }
    let w = wanted!
    if not valid_slug(w) { fail(400, "slug must be 3-30 letters, digits, _ or -") }
    if Link.find(slug=w) != none { fail(409, "this slug is taken") }
    return w
}

fn own_link(me: User, slug: str) -> Link {
    let l = Link.find(slug=slug) ?? fail(404, "no such link")
    if l.owner_id != me.id { fail(404, "no such link") }
    return l
}

fn link_out(l: Link) -> LinkOut {
    let exp: str? = none
    if l.expires_at != none {
        exp = iso_time(l.expires_at!)
    }
    return LinkOut(l.slug, l.url, l.title, l.clicks, l.max_clicks, iso_time(l.created_ms // 1000), exp)
}

fn dead(l: Link) -> bool {
    if l.expires_at != none and now() >= l.expires_at! { return true }
    if l.max_clicks != none and l.clicks >= l.max_clicks! { return true }
    return false
}

fn ref_list(l: Link) -> [RefCount] {
    let rows = RefStat.all(link_id=l.id)
    rows.sort(key=r => (-r.clicks, r.referrer))
    return [RefCount(r.referrer, r.clicks) for r in rows]
}

fn ref_html(r: str) -> Html {
    if r.startswith("http://") or r.startswith("https://") {
        return html"<a href=\"{r}\">{r}</a>"
    }
    return html"{r}"
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: RegisterIn) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Credentials) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong name or password") }
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(token=token, user_id=u.id)
    return TokenOut(token)
}

route POST "/links" (me: User = auth, body: NewLink) -> 201 LinkOut {
    check_url(body.url)
    let slug = free_slug(body.slug)
    let l = Link.add(slug=slug, owner_id=me.id, url=body.url, title=body.title, max_clicks=body.max_clicks, created_ms=now_ms(), expires_at=expiry_from(body.expires_in))
    return link_out(l)
}

route GET "/links" (me: User = auth, sort: str("created" | "clicks" | "slug") = "created", q: str = "") -> [LinkOut] {
    let mine = Link.all(owner_id=me.id)
    let found = [l for l in mine if q.lower() in l.title.lower()]
    if sort == "created" {
        found.reverse()
    } elif sort == "clicks" {
        found.sort(key=l => (-l.clicks, -l.id))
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
    if body.has("url") { l.url = check_url(body.url!) }
    if body.has("title") { l.title = body.title! }
    if body.has("max_clicks") { l.max_clicks = body.max_clicks }
    if body.has("expires_in") { l.expires_at = expiry_from(body.expires_in) }
    return link_out(l)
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
    return StatsOut(l.clicks, ref_list(l))
}

route GET "/links/{slug}/page" (me: User = auth, slug: str) -> Html {
    let l = own_link(me, slug)
    let rows: [Html] = []
    for rc in ref_list(l) {
        let cell = ref_html(rc.referrer)
        rows.append(html"<tr><td>{cell}</td><td>{rc.clicks}</td></tr>")
    }
    let target = html"<a href=\"{l.url}\">{l.url}</a>"
    return html"<!doctype html><html><head><title>{l.title}</title></head><body><h1>{l.title}</h1><p>Target: {target}</p><p>Clicks: {l.clicks}</p><table><tr><th>Referrer</th><th>Clicks</th></tr>{rows}</table></body></html>"
}

route GET "/s/{slug}" (slug: str, req: Request) -> Response {
    let l = Link.find(slug=slug) ?? fail(404, "no such link")
    if dead(l) { fail(410, "this link is no longer available") }
    l.clicks += 1
    let referer = req.header("Referer") ?? ""
    let cut = "".join(list(referer)[:500])
    let r = RefStat.find(link_id=l.id, referrer=cut)
    if r == none {
        RefStat.add(link_id=l.id, referrer=cut, clicks=1)
    } else {
        r.clicks += 1
    }
    return redirect(l.url)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```