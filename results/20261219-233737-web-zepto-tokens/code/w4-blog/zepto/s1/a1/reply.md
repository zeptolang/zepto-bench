```zepto
# Blog with guestbook: public posts and comments, HTML pages, JSON API.
# Only the administrator (ADMIN_PASSWORD) may delete.

table Post { title: str, author: str, text: str, website: str?, email: str?, created_at: int }
table Comment { post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }

struct PostIn { title: str, author: str, text: str, website: str?, email: str? }
struct CommentIn { author: str, text: str, website: str?, email: str? }

struct PostOut { id: int, title: str, author: str, text: str, website: str?, created_at: int }
struct PostAdminOut { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int }
struct CommentOut { id: int, post_id: int, author: str, text: str, website: str?, created_at: int }
struct CommentAdminOut { id: int, post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }
struct PostsOut { posts: [PostOut] }
struct PostsAdminOut { posts: [PostAdminOut] }
struct DetailOut { id: int, title: str, author: str, text: str, website: str?, created_at: int, comments: [CommentOut] }
struct DetailAdminOut { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int, comments: [CommentAdminOut] }

# ---------- validation ----------

fn chars(s: str) -> int {
    return len(list(s))
}

fn check_len(value: str, low: int, high: int, what: str) {
    let n = chars(value)
    if n < low or n > high {
        fail(400, f"{what} must be {low} to {high} characters long")
    }
}

fn check_website(w: str?) {
    if w == none {
        return
    }
    let v = w!
    if not (v.startswith("http://") or v.startswith("https://")) or chars(v) > 300 {
        fail(400, "website must start with http:// or https:// and be at most 300 characters")
    }
}

fn check_email(e: str?) {
    if e == none {
        return
    }
    let v = e!
    if chars(v) > 100 {
        fail(400, "email must be at most 100 characters")
    }
}

# ---------- admin ----------

fn is_admin(req: Request) -> bool {
    let pw = env("ADMIN_PASSWORD") ?? ""
    if pw == "" {
        return false
    }
    let given = req.header("X-Admin-Password") ?? ""
    return given == pw
}

fn require_admin(req: Request) {
    if not is_admin(req) {
        fail(401, "administrator password required")
    }
}

# ---------- conversions ----------

fn post_out(p: Post) -> PostOut {
    return PostOut(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, created_at=p.created_at)
}

fn post_admin_out(p: Post) -> PostAdminOut {
    return PostAdminOut(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, email=p.email, created_at=p.created_at)
}

fn comment_out(c: Comment) -> CommentOut {
    return CommentOut(id=c.id, post_id=c.post_id, author=c.author, text=c.text, website=c.website, created_at=c.created_at)
}

fn comment_admin_out(c: Comment) -> CommentAdminOut {
    return CommentAdminOut(id=c.id, post_id=c.post_id, author=c.author, text=c.text, website=c.website, email=c.email, created_at=c.created_at)
}

fn detail_out(p: Post, cs: [Comment]) -> DetailOut {
    let outs = [comment_out(c) for c in cs]
    return DetailOut(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, created_at=p.created_at, comments=outs)
}

fn detail_admin_out(p: Post, cs: [Comment]) -> DetailAdminOut {
    let outs = [comment_admin_out(c) for c in cs]
    return DetailAdminOut(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, email=p.email, created_at=p.created_at, comments=outs)
}

fn json_resp(body: str) -> Response {
    return Response(body, type="application/json")
}

# ---------- queries ----------

fn comments_of(post_id: int) -> [Comment] {
    let cs = Comment.all(post_id=post_id)
    cs.sort(key=c => c.id)
    return cs
}

fn list_posts(author: str?, q: str, sort_by: str, order: str, limit: int, offset: int) -> [Post] {
    let rows: [Post] = []
    if author != none {
        rows = Post.all(author=author!)
    } else {
        rows = [p for p in Post]
    }
    let needle = q.lower()
    if needle != "" {
        rows = [p for p in rows if needle in p.title.lower() or needle in p.text.lower()]
    }
    let desc = (order == "desc")
    if sort_by == "title" {
        rows.sort(key=p => (p.title, p.id), reverse=desc)
    } elif sort_by == "author" {
        rows.sort(key=p => (p.author, p.id), reverse=desc)
    } else {
        rows.sort(key=p => (p.created_at, p.id), reverse=desc)
    }
    return rows[offset:offset + limit]
}

# ---------- html helpers ----------

fn esc(s: str) -> str {
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")
}

fn nl(s: str) -> str {
    let lines = [esc(line) for line in s.split("\n")]
    return "<br>".join(lines)
}

fn author_html(author: str, website: str?) -> str {
    let name = esc(author)
    let w = website ?? ""
    if w == "" {
        return name
    }
    return '<a href="' + esc(w) + '">' + name + "</a>"
}

fn html_resp(title: str, extra: str, body: str, status: int) -> Response {
    let doc = '<!doctype html><html><head><meta charset="utf-8"><title>' + esc(title) + "</title>" + extra + "</head><body>" + body + "</body></html>"
    return Response(doc, status=status, type="text/html; charset=utf-8")
}

# ---------- JSON API ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/api/posts" (body: PostIn) -> 201 PostOut {
    check_len(body.title, 1, 200, "title")
    check_len(body.author, 1, 50, "author")
    check_len(body.text, 1, 10000, "text")
    check_website(body.website)
    check_email(body.email)
    let p = Post.add(title=body.title, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return post_out(p)
}

route POST "/api/posts/{id}/comments" (id: int, body: CommentIn) -> 201 CommentOut {
    check_len(body.author, 1, 50, "author")
    check_len(body.text, 1, 2000, "text")
    check_website(body.website)
    check_email(body.email)
    if Post.get(id) == none {
        fail(404, "no such post")
    }
    let c = Comment.add(post_id=id, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return comment_out(c)
}

route GET "/api/posts" (req: Request, author: str? = none, q: str = "", sort: str("created_at" | "title" | "author") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 20, offset: int(0..) = 0) -> Response {
    let found = list_posts(author, q, sort, order, limit, offset)
    if is_admin(req) {
        let admin_outs = [post_admin_out(p) for p in found]
        return json_resp(to_json(PostsAdminOut(posts=admin_outs)))
    }
    let outs = [post_out(p) for p in found]
    return json_resp(to_json(PostsOut(posts=outs)))
}

route GET "/api/posts/{id}" (id: int, req: Request) -> Response {
    let p = Post.get(id) ?? fail(404, "no such post")
    let cs = comments_of(id)
    if is_admin(req) {
        return json_resp(to_json(detail_admin_out(p, cs)))
    }
    return json_resp(to_json(detail_out(p, cs)))
}

route DELETE "/api/posts/{id}" (id: int, req: Request) {
    require_admin(req)
    let p = Post.get(id) ?? fail(404, "no such post")
    for c in Comment.all(post_id=id) {
        c.delete()
    }
    p.delete()
}

route DELETE "/api/comments/{id}" (id: int, req: Request) {
    require_admin(req)
    let c = Comment.get(id) ?? fail(404, "no such comment")
    c.delete()
}

# ---------- HTML pages ----------

route GET "/" (q: str = "") -> Response {
    let found = list_posts(none, q, "created_at", "desc", 20, 0)
    let items: [str] = []
    for p in found {
        items.append('<li><a href="/posts/' + str(p.id) + '">' + esc(p.title) + "</a> by " + esc(p.author) + "</li>")
    }
    let results = ""
    if q != "" {
        results = "<p>Results for: " + esc(q) + "</p>"
    }
    let body = "<h1>Blog</h1>" + '<form method="get" action="/"><input name="q" value="' + esc(q) + '"> <button>Search</button></form>' + results + "<ul>" + "".join(items) + "</ul>"
    return html_resp("Blog", "", body, 200)
}

route GET "/posts/{id}" (id: int) -> Response {
    let found = Post.get(id)
    if found == none {
        return html_resp("Not found", "", "<h1>Not found</h1><p>There is no such post.</p>", 404)
    }
    let p = found!
    let cs = comments_of(id)
    let items: [str] = []
    for c in cs {
        items.append("<li><p><b>" + author_html(c.author, c.website) + "</b></p><p>" + nl(c.text) + "</p></li>")
    }
    let body = "<h1>" + esc(p.title) + "</h1><p>by " + author_html(p.author, p.website) + "</p><div>" + nl(p.text) + "</div><h2>Comments</h2><ul>" + "".join(items) + "</ul>"
    let desc = "".join(list(p.text)[:150])
    let extra = '<meta name="description" content="' + esc(desc) + '">'
    let data = to_json(detail_out(p, cs))
    let safe = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    let script = '<script type="application/json" id="post-data">' + safe + "</script>"
    return html_resp(p.title, extra, body + script, 200)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```