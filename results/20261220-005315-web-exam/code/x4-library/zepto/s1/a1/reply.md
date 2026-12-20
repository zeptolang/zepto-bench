```zepto
# Town library service.
# Staff lend books and take them back. Readers look at their loans and reserve books.

table Reader { name: str, email: str, email_key: str unique, password: str, owed: int = 0 }
table Session { token: str unique, reader_id: int }
table Book { isbn: str unique, title: str, author: str, copies: int, lent: int = 0, held: int = 0 }
table Loan { book_id: int, reader_id: int, date_no: int, due_no: int, returned_no: int?, fine: int = 0, renewals: int = 0 }
table Reservation { book_id: int, reader_id: int, status: str }

struct NewReader { name: str(1..80), email: str(1..100), password: str(8..100) }
struct LoginIn { email: str, password: str }
struct NewBook { isbn: str(1..40), title: str(1..200), author: str(1..200), copies: int(1..100) }
struct NewLoan { book_id: int, reader_id: int, date: str }
struct DateIn { date: str }
struct PaymentIn { amount: int(1..) }
struct ReservationIn { book_id: int }

struct ReaderOut { id: int, name: str, email: str }
struct BookOut { id: int, isbn: str, title: str, author: str, copies: int, available: int }
struct LoanOut { id: int, book_id: int, reader_id: int, date: str, due: str, returned: str?, fine: int }
struct ResOut { id: int, book_id: int, status: str }
struct MeOut { id: int, name: str, email: str, owed: int, loans: [LoanOut], reservations: [ResOut] }

# ---------- dates: stored as day numbers since 1970-01-01 ----------

fn days_from_civil(y0: int, m: int, d: int) -> int {
    let y = if m <= 2 { y0 - 1 } else { y0 }
    let era = y // 400
    let yoe = y - era * 400
    let mp = if m > 2 { m - 3 } else { m + 9 }
    let doy = (153 * mp + 2) // 5 + d - 1
    let doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468
}

fn civil_from_days(z0: int) -> (int, int, int) {
    let z = z0 + 719468
    let era = z // 146097
    let doe = z - era * 146097
    let yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    let y = yoe + era * 400
    let doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    let mp = (5 * doy + 2) // 153
    let d = doy - (153 * mp + 2) // 5 + 1
    let m = if mp < 10 { mp + 3 } else { mp - 9 }
    let yr = if m <= 2 { y + 1 } else { y }
    return (yr, m, d)
}

fn fmt_date(n: int) -> str {
    let y, m, d = civil_from_days(n)
    return f"{y:04d}-{m:02d}-{d:02d}"
}

fn parse_day(s: str) -> int? {
    let d = parse_date(s)
    if d == none { return none }
    return days_from_civil(d.year, d.month, d.day)
}

# ---------- helpers ----------

fn available_of(b: Book) -> int {
    return b.copies - b.lent - b.held
}

fn book_out(b: Book) -> BookOut {
    return BookOut(id=b.id, isbn=b.isbn, title=b.title, author=b.author, copies=b.copies, available=available_of(b))
}

fn loan_out(l: Loan) -> LoanOut {
    let ret: str? = none
    if l.returned_no != none {
        ret = fmt_date(l.returned_no!)
    }
    return LoanOut(id=l.id, book_id=l.book_id, reader_id=l.reader_id, date=fmt_date(l.date_no), due=fmt_date(l.due_no), returned=ret, fine=l.fine)
}

fn res_out(r: Reservation) -> ResOut {
    return ResOut(id=r.id, book_id=r.book_id, status=r.status)
}

fn clean_isbn(raw: str) -> str? {
    if raw.startswith("-") or raw.endswith("-") or "--" in raw { return none }
    let digits = raw.replace("-", "")
    if len(digits) != 13 or not digits.isdigit() { return none }
    let total = 0
    for i, c in enumerate(digits) {
        let weight = if i % 2 == 0 { 1 } else { 3 }
        total += weight * (ord(c) - 48)
    }
    if total % 10 != 0 { return none }
    return digits
}

# Staff routes: the X-Admin-Key header must equal the ADMIN_KEY environment variable.
fn staff_only(req: Request) -> bool {
    let key = env("ADMIN_KEY") ?? ""
    let given = req.header("X-Admin-Key") ?? ""
    if key == "" or given != key { fail(403, "staff only") }
    return true
}

# Reader routes: the bearer token must belong to a session.
fn auth(req: Request) -> Reader {
    let tok = req.bearer()
    if tok == "" { fail(401, "log in first") }
    let s = Session.find(token=tok) ?? fail(401, "log in first")
    return Reader.get(s.reader_id) ?? fail(401, "log in first")
}

# ---------- access ----------

route POST "/readers" (staff: bool = staff_only, body: NewReader) -> 201 ReaderOut {
    let email = body.email.strip()
    if "@" not in email { fail(400, "the e-mail needs an @") }
    let key = email.lower()
    if Reader.find(email_key=key) != none { fail(409, "this e-mail is already registered") }
    let r = Reader.add(name=body.name, email=email, email_key=key, password=hash_password(body.password))
    return ReaderOut(id=r.id, name=r.name, email=r.email)
}

route POST "/login" (body: LoginIn) -> {str: str} {
    let r = Reader.find(email_key=body.email.strip().lower()) ?? fail(401, "wrong e-mail or password")
    if not check_password(body.password, r.password) { fail(401, "wrong e-mail or password") }
    let token = random_token(length=32)
    Session.add(token=token, reader_id=r.id)
    return {"token": token}
}

# ---------- books ----------

route POST "/books" (staff: bool = staff_only, body: NewBook) -> 201 BookOut {
    let isbn = clean_isbn(body.isbn) ?? fail(400, "the ISBN is not valid")
    if Book.find(isbn=isbn) != none { fail(409, "this ISBN is already in the library") }
    let b = Book.add(isbn=isbn, title=body.title, author=body.author, copies=body.copies)
    return book_out(b)
}

route GET "/books" (sort: str("title" | "author") = "title", q: str = "", available: bool = false) -> [BookOut] {
    let needle = q.lower()
    let found: [Book] = []
    for b in Book {
        if needle in b.title.lower() or needle in b.author.lower() {
            if not available or available_of(b) > 0 {
                found.append(b)
            }
        }
    }
    if sort == "author" {
        found.sort(key=b => (b.author.lower(), b.id))
    } else {
        found.sort(key=b => (b.title.lower(), b.id))
    }
    return [book_out(b) for b in found]
}

# ---------- loans ----------

route POST "/loans" (staff: bool = staff_only, body: NewLoan) -> 201 LoanOut {
    let date_no = parse_day(body.date) ?? fail(400, "the date is not valid")
    let book = Book.get(body.book_id) ?? fail(404, "no such book")
    let reader = Reader.get(body.reader_id) ?? fail(404, "no such reader")
    if reader.owed > 500 { fail(409, "the reader owes more than 5.00") }
    let open_loans = [l for l in Loan.all(reader_id=reader.id) if l.returned_no == none]
    if len(open_loans) >= 5 { fail(409, "the reader already has 5 books") }
    for l in open_loans {
        if l.book_id == book.id { fail(409, "the reader already has this book") }
    }
    let ready = Reservation.find(book_id=book.id, reader_id=reader.id, status="ready")
    let spare = 0
    if ready != none { spare = 1 }
    if available_of(book) + spare <= 0 { fail(409, "no copy is available") }
    if ready != none {
        ready.delete()
        book.held -= 1
    }
    book.lent += 1
    let l = Loan.add(book_id=book.id, reader_id=reader.id, date_no=date_no, due_no=date_no + 21)
    return loan_out(l)
}

route POST "/loans/{id}/return" (staff: bool = staff_only, id: int, body: DateIn) -> LoanOut {
    let ret = parse_day(body.date) ?? fail(400, "the date is not valid")
    let loan = Loan.get(id) ?? fail(404, "no such loan")
    if loan.returned_no != none { fail(409, "this book is already returned") }
    if ret < loan.date_no { fail(400, "the return date is before the loan date") }
    let book = Book.get(loan.book_id) ?? fail(404, "no such book")
    let reader = Reader.get(loan.reader_id) ?? fail(404, "no such reader")
    let late = ret - loan.due_no
    let fine = 0
    if late > 0 { fine = min(1000, 20 * late) }
    loan.returned_no = ret
    loan.fine = fine
    reader.owed += fine
    book.lent -= 1
    # The returned copy is set aside for the reader who has waited longest.
    let waiting = [w for w in Reservation.all(book_id=book.id) if w.status == "waiting"]
    if len(waiting) > 0 {
        waiting.sort(key=w => w.id)
        let nxt = waiting[0]
        nxt.status = "ready"
        book.held += 1
    }
    return loan_out(loan)
}

route POST "/loans/{id}/renew" (me: Reader = auth, id: int) -> LoanOut {
    let loan = Loan.get(id) ?? fail(404, "no such loan")
    if loan.reader_id != me.id { fail(404, "no such loan") }
    if loan.returned_no != none { fail(409, "this book is already returned") }
    if loan.renewals >= 2 { fail(409, "this loan was already renewed twice") }
    if len(Reservation.all(book_id=loan.book_id)) > 0 { fail(409, "someone is waiting for this book") }
    loan.due_no += 21
    loan.renewals += 1
    return loan_out(loan)
}

route POST "/readers/{id}/payments" (staff: bool = staff_only, id: int, body: PaymentIn) -> {str: int} {
    let reader = Reader.get(id) ?? fail(404, "no such reader")
    if body.amount > reader.owed { fail(409, "the payment is more than the reader owes") }
    reader.owed -= body.amount
    return {"owed": reader.owed}
}

# ---------- reservations ----------

route POST "/reservations" (me: Reader = auth, body: ReservationIn) -> 201 ResOut {
    let book = Book.get(body.book_id) ?? fail(404, "no such book")
    if available_of(book) > 0 { fail(409, "a copy is available, borrow it instead") }
    if Reservation.find(book_id=book.id, reader_id=me.id) != none { fail(409, "you already reserved this book") }
    for l in Loan.all(reader_id=me.id) {
        if l.book_id == book.id and l.returned_no == none { fail(409, "you already have this book") }
    }
    let rv = Reservation.add(book_id=book.id, reader_id=me.id, status="waiting")
    return res_out(rv)
}

route DELETE "/reservations/{id}" (me: Reader = auth, id: int) {
    let rv = Reservation.get(id) ?? fail(404, "no such reservation")
    if rv.reader_id != me.id { fail(404, "no such reservation") }
    if rv.status == "ready" {
        # The set-aside copy goes to the next waiting reader, or back to the shelf.
        let book = Book.get(rv.book_id) ?? fail(404, "no such book")
        let waiting = [w for w in Reservation.all(book_id=book.id) if w.status == "waiting"]
        if len(waiting) > 0 {
            waiting.sort(key=w => w.id)
            let nxt = waiting[0]
            nxt.status = "ready"
        } else {
            book.held -= 1
        }
    }
    rv.delete()
}

route GET "/me" (me: Reader = auth) -> MeOut {
    let loans: [LoanOut] = []
    for l in Loan.all(reader_id=me.id) {
        if l.returned_no == none { loans.append(loan_out(l)) }
    }
    loans.sort(key=l => l.id)
    let rs = [res_out(r) for r in Reservation.all(reader_id=me.id)]
    rs.sort(key=r => r.id)
    return MeOut(id=me.id, name=me.name, email=me.email, owed=me.owed, loans=loans, reservations=rs)
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```