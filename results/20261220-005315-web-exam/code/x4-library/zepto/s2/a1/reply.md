```zepto
# Town library service: readers, books, loans and reservations.
# Dates are stored as "YYYY-MM-DD" text and turned into day numbers for arithmetic.

table Reader { name: str, email: str, email_key: str unique, password: str, owed: int = 0 }
table Book { isbn: str unique, title: str, author: str, copies: int }
table Loan { book_id: int, reader_id: int, date: str, due: str, returned: str?, fine: int, renewals: int }
table Reservation { book_id: int, reader_id: int, status: str }
table Session { token: str unique, reader_id: int }

struct NewReader { name: str(1..80), email: str(1..100), password: str(8..100) }
struct LoginIn { email: str, password: str }
struct NewBook { isbn: str(1..40), title: str(1..200), author: str(1..200), copies: int(1..100) }
struct NewLoan { book_id: int, reader_id: int, date: str }
struct DateIn { date: str }
struct Payment { amount: int(1..) }
struct NewRes { book_id: int }

struct ReaderOut { id: int, name: str, email: str }
struct BookOut { id: int, isbn: str, title: str, author: str, copies: int, available: int }
struct LoanOut { id: int, book_id: int, reader_id: int, date: str, due: str, returned: str?, fine: int }
struct ResOut { id: int, book_id: int, status: str }
struct MeOut { id: int, name: str, email: str, owed: int, loans: [LoanOut], reservations: [ResOut] }

# ---------- dates ----------

fn day_number(y: int, m: int, d: int) -> int {
    let yy = y
    if m <= 2 { yy = yy - 1 }
    let era = yy // 400
    let yoe = yy - era * 400
    let mp = (m + 9) % 12
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

fn civil(z: int) -> (int, int, int) {
    let zz = z + 719468
    let era = zz // 146097
    let doe = zz - era * 146097
    let yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    let doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    let mp = (5 * doy + 2) // 153
    let d = doy - (153 * mp + 2) // 5 + 1
    let m = if mp < 10 { mp + 3 } else { mp - 9 }
    let y = yoe + era * 400
    if m <= 2 { y = y + 1 }
    return (y, m, d)
}

fn ymd(z: int) -> str {
    let y, m, d = civil(z)
    return f"{y:04d}-{m:02d}-{d:02d}"
}

fn dn(s: str) -> int {
    return day_number(int(s[0:4]), int(s[5:7]), int(s[8:10]))
}

# Accepts only the canonical form YYYY-MM-DD of a real calendar date.
fn norm_date(text: str) -> str {
    if len(text) != 10 { fail(400, "date must look like 2031-05-20") }
    let y = parse_int(text[0:4]) ?? fail(400, "date must look like 2031-05-20")
    let m = parse_int(text[5:7]) ?? fail(400, "date must look like 2031-05-20")
    let d = parse_int(text[8:10]) ?? fail(400, "date must look like 2031-05-20")
    let s = ymd(day_number(y, m, d))
    if s != text { fail(400, "date must be a real day like 2031-05-20") }
    return s
}

# ---------- ISBN ----------

fn clean_isbn(text: str) -> str {
    let digits = text.replace("-", "")
    if len(digits) != 13 or not digits.isdigit() { fail(400, "ISBN must have 13 digits") }
    let total = 0
    for i in range(13) {
        let v = int(digits[i])
        if i % 2 == 0 { total += v } else { total += 3 * v }
    }
    if total % 10 != 0 { fail(400, "the ISBN check digit is wrong") }
    return digits
}

# ---------- helpers ----------

fn lent_count(book_id: int) -> int {
    return len([l for l in Loan.all(book_id=book_id) if l.returned == none])
}

fn ready_count(book_id: int) -> int {
    return len([x for x in Reservation.all(book_id=book_id) if x.status == "ready"])
}

fn available_of(b: Book) -> int {
    return b.copies - lent_count(b.id) - ready_count(b.id)
}

fn book_out(b: Book) -> BookOut {
    return BookOut(b.id, b.isbn, b.title, b.author, b.copies, available_of(b))
}

fn loan_out(l: Loan) -> LoanOut {
    return LoanOut(l.id, l.book_id, l.reader_id, l.date, l.due, l.returned, l.fine)
}

# Sets copies aside for the longest waiting readers while copies are free.
fn assign_ready(book_id: int) {
    let b = Book.get(book_id)!
    let lent = lent_count(book_id)
    let ready = ready_count(book_id)
    let waiting = [x for x in Reservation.all(book_id=book_id) if x.status == "waiting"]
    for x in waiting {
        if b.copies - lent - ready <= 0 { break }
        x.status = "ready"
        ready += 1
    }
}

fn auth(req: Request) -> Reader {
    let s = Session.find(token=req.bearer())
    if s == none { fail(401, "log in first") }
    return Reader.get(s.reader_id)!
}

fn require_staff(req: Request) -> bool {
    let key = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if key == "" or given != key { fail(403, "staff only") }
    return true
}

# ---------- readers and login ----------

route POST "/readers" (admin: bool = require_staff, body: NewReader) -> 201 ReaderOut {
    if "@" not in body.email { fail(400, "the e-mail needs an @") }
    let key = body.email.lower()
    if Reader.find(email_key=key) != none { fail(409, "this e-mail is already registered") }
    let r = Reader.add(name=body.name, email=body.email, email_key=key, password=hash_password(body.password))
    return ReaderOut(r.id, r.name, r.email)
}

route POST "/login" (body: LoginIn) -> {str: str} {
    let r = Reader.find(email_key=body.email.lower())
    if r == none or not check_password(body.password, r.password) { fail(401, "wrong e-mail or password") }
    let s = Session.add(token=random_token(), reader_id=r.id)
    return {"token": s.token}
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

# ---------- books ----------

route POST "/books" (admin: bool = require_staff, body: NewBook) -> 201 BookOut {
    let isbn = clean_isbn(body.isbn)
    if Book.find(isbn=isbn) != none { fail(409, "this ISBN is already in the library") }
    let b = Book.add(isbn=isbn, title=body.title, author=body.author, copies=body.copies)
    return book_out(b)
}

route GET "/books" (q: str = "", sort: str("title" | "author") = "title", available: bool = false) -> [BookOut] {
    let needle = q.lower()
    let found = [b for b in Book if needle in b.title.lower() or needle in b.author.lower()]
    if sort == "author" {
        found.sort(key=b => (b.author, b.id))
    } else {
        found.sort(key=b => (b.title, b.id))
    }
    let out: [BookOut] = []
    for b in found {
        if available and available_of(b) <= 0 { continue }
        out.append(book_out(b))
    }
    return out
}

# ---------- loans ----------

route POST "/loans" (admin: bool = require_staff, body: NewLoan) -> 201 LoanOut {
    let b = Book.get(body.book_id) ?? fail(404, "no such book")
    let r = Reader.get(body.reader_id) ?? fail(404, "no such reader")
    let date = norm_date(body.date)
    let active = [l for l in Loan.all(reader_id=r.id) if l.returned == none]
    for l in active {
        if l.book_id == b.id { fail(409, "the reader already has this book") }
    }
    if len(active) >= 5 { fail(409, "the reader already has 5 books") }
    if r.owed > 500 { fail(409, "the reader owes more than 500 cents") }
    let mine = [x for x in Reservation.all(book_id=b.id) if x.reader_id == r.id]
    let ready = [x for x in Reservation.all(book_id=b.id) if x.status == "ready"]
    let my_ready = len([x for x in mine if x.status == "ready"])
    if my_ready == 0 and b.copies - lent_count(b.id) - len(ready) <= 0 {
        fail(409, "no copy is available")
    }
    # Lending to this reader ends their reservation.
    for x in mine { x.delete() }
    let loan = Loan.add(book_id=b.id, reader_id=r.id, date=date, due=ymd(dn(date) + 21), returned=none, fine=0, renewals=0)
    return loan_out(loan)
}

route POST "/loans/{id}/return" (admin: bool = require_staff, id: int, body: DateIn) -> LoanOut {
    let l = Loan.get(id) ?? fail(404, "no such loan")
    if l.returned != none { fail(409, "this book is already back") }
    let date = norm_date(body.date)
    if dn(date) < dn(l.date) { fail(400, "the return date is before the loan date") }
    let late = dn(date) - dn(l.due)
    let fine = 0
    if late > 0 { fine = min(1000, 20 * late) }
    l.returned = date
    l.fine = fine
    if fine > 0 {
        let r = Reader.get(l.reader_id)!
        r.owed = r.owed + fine
    }
    assign_ready(l.book_id)
    return loan_out(l)
}

route POST "/loans/{id}/renew" (me: Reader = auth, id: int) -> LoanOut {
    let l = Loan.get(id) ?? fail(404, "no such loan")
    if l.reader_id != me.id { fail(404, "no such loan") }
    if l.returned != none { fail(409, "this book is already back") }
    if l.renewals >= 2 { fail(409, "this loan was already renewed twice") }
    let waiting = [x for x in Reservation.all(book_id=l.book_id) if x.status == "waiting"]
    if len(waiting) > 0 { fail(409, "somebody is waiting for this book") }
    l.due = ymd(dn(l.due) + 21)
    l.renewals = l.renewals + 1
    return loan_out(l)
}

route POST "/readers/{id}/payments" (admin: bool = require_staff, id: int, body: Payment) -> {str: int} {
    let r = Reader.get(id) ?? fail(404, "no such reader")
    if body.amount > r.owed { fail(409, "the payment is more than the amount owed") }
    r.owed = r.owed - body.amount
    return {"owed": r.owed}
}

# ---------- reservations ----------

route POST "/reservations" (me: Reader = auth, body: NewRes) -> 201 ResOut {
    let b = Book.get(body.book_id) ?? fail(404, "no such book")
    if available_of(b) > 0 { fail(409, "a copy is available, borrow it") }
    let lent_to_me = [l for l in Loan.all(book_id=b.id) if l.reader_id == me.id and l.returned == none]
    if len(lent_to_me) > 0 { fail(409, "you already have this book") }
    let reserved = [x for x in Reservation.all(book_id=b.id) if x.reader_id == me.id]
    if len(reserved) > 0 { fail(409, "you already reserved this book") }
    let res = Reservation.add(book_id=b.id, reader_id=me.id, status="waiting")
    return ResOut(res.id, res.book_id, res.status)
}

route DELETE "/reservations/{id}" (me: Reader = auth, id: int) {
    let x = Reservation.get(id) ?? fail(404, "no such reservation")
    if x.reader_id != me.id { fail(404, "no such reservation") }
    let was_ready = x.status == "ready"
    let book_id = x.book_id
    x.delete()
    if was_ready { assign_ready(book_id) }
}

route GET "/me" (me: Reader = auth) -> MeOut {
    let loans = [loan_out(l) for l in Loan.all(reader_id=me.id) if l.returned == none]
    let res = [ResOut(x.id, x.book_id, x.status) for x in Reservation.all(reader_id=me.id)]
    return MeOut(me.id, me.name, me.email, me.owed, loans, res)
}

fn main() {
    let a = args()
    serve(port=int(a[0]), data=a[1])
}
```