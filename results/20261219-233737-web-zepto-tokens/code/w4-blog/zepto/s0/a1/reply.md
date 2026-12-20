```zepto
# Blog with guestbook: public posts and comments, HTML reader pages,
# and a JSON API. Only the administrator may delete.

table Post { title: str, author: str, text: str, website: str?, email: str?, created_at: int }
table Comment { post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }

struct NewPost { title: str(1..200), author: str(1..50), text: str(1..10000), website: str?, email: str? }
struct NewComment { author: str(1..50), text: str(1..2000), website: str?, email: str? }

struct PostOut { id: int, title: str, author: str, text: str, website: str?, created_at: int }
struct PostAdminOut { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int }
struct CommentOut { id: int, post_id: int, author: str, text: str, website: str?, created_at: int }
struct CommentAdminOut { id: int, post_id: int, author: str, text: str, website: str?, email: str?, created_at: int }
struct PostDetail { id: int, title: str, author: str, text: str, website: str?, created_at: int, comments: [CommentOut] }
struct PostDetailAdmin { id: int, title: str, author: str, text: str, website: str?, email: str?, created_at: int, comments: [CommentAdminOut] }
struct PostList { posts: [PostOut] }
struct PostListAdmin { posts: [PostAdminOut] }

# ---------- HTML helpers ----------

fn esc(s: str) -> str {
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;").replace("'", "&#x27;")
}

fn text_html(s: str) -> str {
    return esc(s).replace("\x0d", "").replace("\n", "<br>")
}

fn author_html(name: str, website: str?) -> str {
    let w = website ?? ""
    if w == "" {
        return esc(name)
    }
    return f"<a href=\"{esc(w)}\">{esc(name)}</a>"
}

fn layout(title: str, head: str, body: str) -> str {
    return f"<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<title>{esc(title)}</title>\n{head}</head>\n<body>\n{body}</body>\n</html>\n"
}

# ---------- admin and validation ----------

fn is_admin(req: Request) -> bool {
    let want = env("ADMIN_PASSWORD") ?? ""
    if want == "" {
        return false
    }
    return (req.header("X-Admin-Password") ?? "") == want
}

fn require_admin(req: Request) {
    if not is_admin(req) {
        fail(401, "the administrator password is needed")
    }
}

fn check_website(w: str?) {
    if w == none {
        return
    }
    let s = w ?? ""
    if len(list(s)) > 300 or not (s.startswith("http://") or s.startswith("https://")) {
        fail(400, "website must begin with http:// or https:// and have at most 300 characters")
    }
}

fn check_email(e: str?) {
    let s = e ?? ""
    if e != none and len(list(s)) > 100 {
        fail(400, "email must have at most 100 characters")
    }
}

# ---------- output shapes ----------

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

fn post_detail_json(p: Post, admin: bool) -> str {
    let cs = Comment.all(post_id=p.id)
    cs.sort(key=c => c.id)
    if admin {
        let admin_items: [CommentAdminOut] = []
        for c in cs {
            admin_items.append(comment_admin_out(c))
        }
        return to_json(PostDetailAdmin(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, email=p.email, created_at=p.created_at, comments=admin_items))
    }
    let items: [CommentOut] = []
    for c in cs {
        items.append(comment_out(c))
    }
    return to_json(PostDetail(id=p.id, title=p.title, author=p.author, text=p.text, website=p.website, created_at=p.created_at, comments=items))
}

# ---------- search and sort ----------

fn search_posts(author: str, q: str) -> [Post] {
    let base: [Post] = []
    if author != "" {
        base = Post.all(author=author)
    } else {
        base = [p for p in Post]
    }
    let needle = q.lower()
    return [p for p in base if needle in p.title.lower() or needle in p.text.lower()]
}

fn sort_posts(xs: [Post], by: str, desc: bool) {
    if by == "title" {
        xs.sort(key=p => (p.title, p.id), reverse=desc)
    } elif by == "author" {
        xs.sort(key=p => (p.author, p.id), reverse=desc)
    } else {
        xs.sort(key=p => (p.created_at, p.id), reverse=desc)
    }
}

# ---------- health ----------

route GET "/health" () -> str {
    return "ok"
}

# ---------- JSON API: posts ----------

route POST "/api/posts" (body: NewPost) -> 201 PostOut {
    check_website(body.website)
    check_email(body.email)
    let p = Post.add(title=body.title, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return post_out(p)
}

route GET "/api/posts" (req: Request, author: str = "", q: str = "", sort: str("created_at" | "title" | "author") = "created_at", order: str("desc" | "asc") = "desc", limit: int(1..100) = 20, offset: int(0..) = 0) -> Response {
    let found = search_posts(author, q)
    sort_posts(found, sort, order == "desc")
    let page: [Post] = []
    if offset < len(found) {
        page = found[offset:][:limit]
    }
    if is_admin(req) {
        let admin_out: [PostAdminOut] = []
        for p in page {
            admin_out.append(post_admin_out(p))
        }
        return Response(to_json(PostListAdmin(posts=admin_out)), type="application/json")
    }
    let out: [PostOut] = []
    for p in page {
        out.append(post_out(p))
    }
    return Response(to_json(PostList(posts=out)), type="application/json")
}

route GET "/api/posts/{id}" (req: Request, id: int) -> Response {
    let p = Post.get(id) ?? fail(404, "no such post")
    return Response(post_detail_json(p, is_admin(req)), type="application/json")
}

route DELETE "/api/posts/{id}" (req: Request, id: int) {
    require_admin(req)
    let p = Post.get(id) ?? fail(404, "no such post")
    let cs = Comment.all(post_id=id)
    for c in cs {
        c.delete()
    }
    p.delete()
}

# ---------- JSON API: comments ----------

route POST "/api/posts/{id}/comments" (id: int, body: NewComment) -> 201 CommentOut {
    if Post.get(id) == none {
        fail(404, "no such post")
    }
    check_website(body.website)
    check_email(body.email)
    let c = Comment.add(post_id=id, author=body.author, text=body.text, website=body.website, email=body.email, created_at=now_ms())
    return comment_out(c)
}

route DELETE "/api/comments/{id}" (req: Request, id: int) {
    require_admin(req)
    let c = Comment.get(id) ?? fail(404, "no such comment")
    c.delete()
}

# ---------- HTML pages ----------

route GET "/" (q: str = "") -> Response {
    let found = search_posts("", q)
    sort_posts(found, "created_at", true)
    let top = found[:20]
    let rows = ""
    for p in top {
        rows += f"<li><a href=\"/posts/{p.id}\">{esc(p.title)}</a> by {esc(p.author)}</li>\n"
    }
    let heading = ""
    if q != "" {
        heading = f"<p>Results for: {esc(q)}</p>\n"
    }
    let page_body = f"<h1>Blog</h1>\n<form action=\"/\" method=\"get\">\n<input type=\"text\" name=\"q\" value=\"{esc(q)}\">\n<button type=\"submit\">Search</button>\n</form>\n{heading}<ul>\n{rows}</ul>\n"
    return Response(layout("Blog", "", page_body), type="text/html; charset=utf-8")
}

route GET "/posts/{id}" (id: int) -> Response {
    let found = Post.get(id)
    if found == none {
        return Response(layout("Not found", "", "<h1>Not found</h1>\n<p><a href=\"/\">Back to the blog</a></p>\n"), status=404, type="text/html; charset=utf-8")
    }
    let p = found!
    let cs = Comment.all(post_id=p.id)
    cs.sort(key=c => c.id)
    let items = ""
    for c in cs {
        items += f"<li><p><b>{author_html(c.author, c.website)}</b></p>\n<p>{text_html(c.text)}</p></li>\n"
    }
    let desc = "".join(list(p.text)[:150])
    let head = f"<meta name=\"description\" content=\"{esc(desc)}\">\n"
    let json_text = post_detail_json(p, false).replace("<", "\\u003c")
    let page_body = f"<article>\n<h1>{esc(p.title)}</h1>\n<p>by {author_html(p.author, p.website)}</p>\n<div>{text_html(p.text)}</div>\n</article>\n<h2>Comments</h2>\n<ul>\n{items}</ul>\n<p><a href=\"/\">Back to the blog</a></p>\n<script type=\"application/json\" id=\"post-data\">{json_text}</script>\n"
    return Response(layout(p.title, head, page_body), type="text/html; charset=utf-8")
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=1000000)
}
```