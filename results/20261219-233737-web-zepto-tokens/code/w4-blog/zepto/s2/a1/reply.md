```zepto
# Blog with guestbook: public posts and comments, HTML pages for readers,
# a JSON API for the app, and an administrator who may delete.

table Post { title: str, author: str, text: str, website: str?, email: str?, created_at: int }
table Comment { post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }

struct NewPost { title: str(1..200), author: str(1..50), text: str(1..10000), website: str?, email: str? }
struct NewComment { author: str(1..50), text: str(1..2000), website: str?, email: str? }

# Public shapes (no email).
struct PostPub { id: int, title: str, author: str, text: str, website: str?, created_at: int }
struct CommentPub { id: int, post_id: int, author: str, text: str, website: str?, created_at: int }
struct PostDetailPub { id: int, title: str, author: str, text: str, website: str?, created_at: int, comments: [CommentPub] }
struct PostListPub { posts: [PostPub] }

# Administrator shapes (with email).
struct PostAdm { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int }
struct CommentAdm { id: int, post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }
struct PostDetailAdm { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int, comments: [CommentAdm] }
struct PostListAdm { posts: [PostAdm] }

# ---------- helpers ----------

fn esc(s: str) -> str {
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;").replace("'", "&#39;")
}

fn json_for_script(s: str) -> str {
    return s.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
}

fn json_reply(body: str, status: int) -> Response {
    return Response(body, status=status, type="application/json")
}

fn html_reply(body: str, status: int) -> Response {
    return Response(body, status=status, type="text/html; charset=utf-8")
}

fn layout(title: str, head: str, body: str) -> str {
    let te = esc(title)
    return f"<!doctype html><html><head><meta charset='utf-8'><title>{te}</title>{head}</head><body>{body}</body></html>"
}

fn is_admin(req: Request) -> bool {
    let want = env("ADMIN_PASSWORD") ?? ""
    if want == "" { return false }
    let got = req.header("X-Admin-Password") ?? ""
    return got == want
}

fn require_admin(req: Request) {
    if not is_admin(req) { fail(401, "administrator password required") }
}

fn check_extra(website: str?, email: str?) {
    if website != none {
        let w = website!
        if not (w.startswith("http://") or w.startswith("https://")) or len(list(w)) > 300 {
            fail(400, "website must begin with http:// or https:// and be at most 300 characters")
        }
    }
    if email != none {
        if len(list(email!)) > 100 { fail(400, "email must be at most 100 characters") }
    }
}

fn pub_post(p: Post) -> PostPub {
    return PostPub(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, created_at=p.created_at)
}

fn adm_post(p: Post) -> PostAdm {
    return PostAdm(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, email=p.email, created_at=p.created_at)
}

fn pub_comment(c: Comment) -> CommentPub {
    return CommentPub(id=c.id, post_id=c.post_id, author=c.author, text=c.text, website=c.website, created_at=c.created_at)
}

fn adm_comment(c: Comment) -> CommentAdm {
    return CommentAdm(id=c.id, post_id=c.post_id, author=c.author, text=c.text, website=c.website, email=c.email, created_at=c.created_at)
}

fn detail_json(p: Post, admin: bool) -> str {
    if admin {
        let acs = [adm_comment(c) for c in Comment.all(post_id=p.id)]
        return to_json(PostDetailAdm(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, email=p.email, created_at=p.created_at, comments=acs))
    }
    let pcs = [pub_comment(c) for c in Comment.all(post_id=p.id)]
    return to_json(PostDetailPub(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, created_at=p.created_at, comments=pcs))
}

fn matches_filter(p: Post, author: str?, ql: str) -> bool {
    if author != none and p.author != author! { return false }
    return ql in p.title.lower() or ql in p.text.lower()
}

# Text with line breaks as <br>, every piece escaped.
fn with_breaks(text: str) -> str {
    let t = text.replace("\x0d\x0a", "\n").replace("\x0d", "\n")
    let parts = [esc(x) for x in t.split("\n")]
    return "<br>".join(parts)
}

fn author_html(author: str, website: str?) -> str {
    let a = esc(author)
    if website == none { return a }
    let w = esc(website!)
    return f"<a href='{w}'>{a}</a>"
}

fn comment_html(c: Comment) -> str {
    let au = author_html(c.author, c.website)
    let tx = with_breaks(c.text)
    return f"<div class='comment'><p><b>{au}</b></p><p>{tx}</p></div>"
}

fn post_row(p: Post) -> str {
    let te = esc(p.title)
    let ae = esc(p.author)
    return f"<li><a href='/posts/{p.id}'>{te}</a> by {ae}</li>"
}

# ---------- API ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/api/posts" (body: NewPost) -> Response {
    check_extra(body.website, body.email)
    let p = Post.add(title=body.title, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return json_reply(to_json(pub_post(p)), 201)
}

route POST "/api/posts/{id}/comments" (id: int, body: NewComment) -> Response {
    check_extra(body.website, body.email)
    let p = Post.get(id) ?? fail(404, "no such post")
    let c = Comment.add(post_id=p.id, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return json_reply(to_json(pub_comment(c)), 201)
}

route GET "/api/posts" (req: Request, author: str? = none, q: str = "", sort: str("created_at" | "title" | "author") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 20, offset: int(0..) = 0) -> Response {
    let found = [p for p in Post if matches_filter(p, author, q.lower())]
    let descending = order == "desc"
    if sort == "title" {
        found.sort(key=p => (p.title, p.id), reverse=descending)
    } elif sort == "author" {
        found.sort(key=p => (p.author, p.id), reverse=descending)
    } else {
        found.sort(key=p => (p.created_at, p.id), reverse=descending)
    }
    let rest = found[offset:]
    let page = rest[:limit]
    if is_admin(req) {
        let adm_items = [adm_post(p) for p in page]
        return json_reply(to_json(PostListAdm(posts=adm_items)), 200)
    }
    let pub_items = [pub_post(p) for p in page]
    return json_reply(to_json(PostListPub(posts=pub_items)), 200)
}

route GET "/api/posts/{id}" (req: Request, id: int) -> Response {
    let p = Post.get(id) ?? fail(404, "no such post")
    return json_reply(detail_json(p, is_admin(req)), 200)
}

route DELETE "/api/posts/{id}" (req: Request, id: int) {
    require_admin(req)
    let p = Post.get(id) ?? fail(404, "no such post")
    for c in Comment.all(post_id=p.id) {
        c.delete()
    }
    p.delete()
}

route DELETE "/api/comments/{id}" (req: Request, id: int) {
    require_admin(req)
    let c = Comment.get(id) ?? fail(404, "no such comment")
    c.delete()
}

# ---------- Pages ----------

route GET "/" (q: str = "") -> Response {
    let ql = q.lower()
    let found = [p for p in Post if matches_filter(p, none, ql)]
    found.reverse()
    let rows = "".join([post_row(p) for p in found[:20]])
    let qe = esc(q)
    let info = ""
    if q != "" {
        info = f"<p>Results for: {qe}</p>"
    }
    let body = f"<h1><a href='/'>Blog</a></h1><form method='get' action='/'><input name='q' value='{qe}'> <button>Search</button></form>{info}<ul>{rows}</ul>"
    return html_reply(layout("Blog", "", body), 200)
}

route GET "/posts/{id}" (id: int) -> Response {
    let p = Post.get(id)
    if p == none {
        return html_reply(layout("Not found", "", "<h1>Not found</h1><p><a href='/'>Back to the blog</a></p>"), 404)
    }
    let cs = Comment.all(post_id=p.id)
    let crows = "".join([comment_html(c) for c in cs])
    let te = esc(p.title)
    let au = author_html(p.author, p.website)
    let tx = with_breaks(p.text)
    let stamp = esc(iso_time(p.created_at // 1000))
    let desc = esc("".join(list(p.text)[:150]))
    let meta = f"<meta name='description' content='{desc}'>"
    let js = json_for_script(detail_json(p, false))
    let body = f"<p><a href='/'>Back to the blog</a></p><h1>{te}</h1><p>by {au} <small>{stamp}</small></p><div class='text'>{tx}</div><h2>Comments</h2>{crows}<script type='application/json' id='post-data'>{js}</script>"
    return html_reply(layout(p.title, meta, body), 200)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```