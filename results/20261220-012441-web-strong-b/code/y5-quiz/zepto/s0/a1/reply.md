```zepto
# Quiz platform: accounts, quizzes with questions, games, rankings and a public page.

table User { username: str unique, password: str }
table Session { hash: str unique, user_id: int }
table Quiz { author_id: int, title: str, category: str, status: str, plays: int = 0 }
table Question { quiz_id: int, text: str, options: [str], correct: int, points: int }
table Game {
    quiz_id: int
    player_id: int
    status: str
    score: int
    streak: int
    answered: int
    finished_seq: int = 0
}
table Counter { name: str unique, value: int }

let CATEGORIES = ["history", "science", "sport", "music", "other"]

struct RegisterIn { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct LoginIn { username: str, password: str }
struct NewQuiz { title: str(1..80), category: str("history" | "science" | "sport" | "music" | "other") }
struct NewQuestion {
    text: str(1..300)
    options: [str(1..100)](2..6)
    correct: int
    points: int(1..10) = 1
}
struct AnswerIn { question_id: int, answer: int }

struct UserOut { id: int, username: str }
struct TokenOut { token: str }
struct QuizOut {
    id: int
    title: str
    category: str
    status: str
    author: str
    questions: int
    plays: int
}
struct QuestionOut { id: int, text: str, options: [str], correct: int, points: int }
struct PlayQuestion { id: int, text: str, options: [str], points: int }
struct GameOut { id: int, quiz_id: int, status: str, score: int, question: PlayQuestion? }
struct AnswerOut { correct: bool, game: GameOut }
struct RankRow { rank: int, player: str, score: int }

fn auth(req: Request) -> User {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

# The quiz, if the caller may manage it (author only).
fn quiz_of_author(me: User, id: int) -> Quiz {
    let q = Quiz.get(id) ?? fail(404, "no such quiz")
    if q.author_id != me.id {
        if q.status == "draft" { fail(404, "no such quiz") }
        fail(403, "this is not your quiz")
    }
    return q
}

# The quiz, if the caller may see it: published, or the caller is the author.
fn visible_quiz(me: User, id: int) -> Quiz {
    let q = Quiz.get(id) ?? fail(404, "no such quiz")
    if q.status == "draft" and q.author_id != me.id { fail(404, "no such quiz") }
    return q
}

fn quiz_out(q: Quiz) -> QuizOut {
    let author = User.get(q.author_id)!
    let count = len(Question.all(quiz_id=q.id))
    return QuizOut(q.id, q.title, q.category, q.status, author.username, count, q.plays)
}

fn question_out(x: Question) -> QuestionOut {
    return QuestionOut(x.id, x.text, x.options, x.correct, x.points)
}

fn game_out(g: Game) -> GameOut {
    let question: PlayQuestion? = none
    if g.status == "playing" {
        let qs = Question.all(quiz_id=g.quiz_id)
        let cur = qs[g.answered]
        question = PlayQuestion(cur.id, cur.text, cur.options, cur.points)
    }
    return GameOut(g.id, g.quiz_id, g.status, g.score, question)
}

# Counter for the order in which games finish.
fn next_seq() -> int {
    let c = Counter.find(name="finish") ?? Counter.add(name="finish", value=0)
    c.value += 1
    return c.value
}

fn ranking_of(q: Quiz) -> [RankRow] {
    let done: [Game] = []
    for g in Game.all(quiz_id=q.id) {
        if g.status == "finished" { done.append(g) }
    }
    done.sort(key=g => (-g.score, g.finished_seq))
    let rows: [RankRow] = []
    for i, g in enumerate(done) {
        let rank = i + 1
        if i > 0 and g.score == done[i - 1].score {
            rank = rows[i - 1].rank
        }
        let name = User.get(g.player_id)!.username
        rows.append(RankRow(rank, name, g.score))
    }
    return rows
}

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: RegisterIn) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "username taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: LoginIn) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong username or password") }
    if not check_password(body.password, u.password) { fail(401, "wrong username or password") }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return TokenOut(token)
}

route POST "/logout" (req: Request, me: User = auth) {
    let s = Session.find(hash=sha256(req.bearer()))
    if s != none { s.delete() }
}

route POST "/quizzes" (me: User = auth, body: NewQuiz) -> 201 QuizOut {
    let q = Quiz.add(author_id=me.id, title=body.title, category=body.category, status="draft")
    return quiz_out(q)
}

route GET "/quizzes" (me: User = auth, category: str = "", q: str = "", sort: str = "title") -> [QuizOut] {
    if category != "" and category not in CATEGORIES { fail(400, "no such category") }
    if sort != "title" and sort != "plays" { fail(400, "sort must be title or plays") }
    let needle = q.lower()
    let found: [Quiz] = []
    for quiz in Quiz.all(status="published") {
        if category != "" and quiz.category != category { continue }
        if needle in quiz.title.lower() {
            found.append(quiz)
        }
    }
    if sort == "plays" {
        found.sort(key=x => (-x.plays, x.title))
    } else {
        found.sort(key=x => x.title)
    }
    return [quiz_out(x) for x in found]
}

route GET "/quizzes/mine" (me: User = auth) -> [QuizOut] {
    return [quiz_out(x) for x in Quiz.all(author_id=me.id)]
}

route POST "/quizzes/{id}/questions" (me: User = auth, id: int, body: NewQuestion) -> 201 QuestionOut {
    let q = quiz_of_author(me, id)
    if q.status != "draft" { fail(409, "the quiz is already published") }
    if len(set(body.options)) != len(body.options) { fail(400, "the options must be different") }
    if body.correct < 0 or body.correct >= len(body.options) {
        fail(400, "correct must be the position of an option")
    }
    let x = Question.add(quiz_id=q.id, text=body.text, options=body.options, correct=body.correct, points=body.points)
    return question_out(x)
}

route GET "/quizzes/{id}/questions" (me: User = auth, id: int) -> [QuestionOut] {
    let q = quiz_of_author(me, id)
    return [question_out(x) for x in Question.all(quiz_id=q.id)]
}

route DELETE "/quizzes/{id}/questions/{question_id}" (me: User = auth, id: int, question_id: int) {
    let q = quiz_of_author(me, id)
    let x = Question.get(question_id)
    if x == none { fail(404, "no such question") }
    if x.quiz_id != q.id { fail(404, "no such question") }
    if q.status != "draft" { fail(409, "the quiz is already published") }
    x.delete()
}

route POST "/quizzes/{id}/publish" (me: User = auth, id: int) -> QuizOut {
    let q = quiz_of_author(me, id)
    if q.status != "draft" { fail(409, "the quiz is already published") }
    if len(Question.all(quiz_id=q.id)) == 0 { fail(409, "the quiz has no questions") }
    q.status = "published"
    return quiz_out(q)
}

route DELETE "/quizzes/{id}" (me: User = auth, id: int) {
    let q = quiz_of_author(me, id)
    for x in Question.all(quiz_id=q.id) {
        x.delete()
    }
    for g in Game.all(quiz_id=q.id) {
        g.delete()
    }
    q.delete()
}

route POST "/quizzes/{id}/games" (me: User = auth, id: int) -> 201 GameOut {
    let q = Quiz.get(id) ?? fail(404, "no such quiz")
    if q.author_id == me.id {
        if q.status == "draft" { fail(404, "no such quiz") }
        fail(409, "you cannot play your own quiz")
    }
    if q.status == "draft" { fail(404, "no such quiz") }
    if Game.find(quiz_id=q.id, player_id=me.id) != none {
        fail(409, "you have already played this quiz")
    }
    let g = Game.add(quiz_id=q.id, player_id=me.id, status="playing", score=0, streak=0, answered=0)
    return game_out(g)
}

route POST "/games/{id}/answers" (me: User = auth, id: int, body: AnswerIn) -> AnswerOut {
    let g = Game.get(id) ?? fail(404, "no such game")
    if g.player_id != me.id { fail(403, "this is not your game") }
    if g.status == "finished" { fail(409, "the game is finished") }
    let questions = Question.all(quiz_id=g.quiz_id)
    let cur = questions[g.answered]
    if body.question_id != cur.id { fail(409, "this is not the question to answer now") }
    if body.answer < 0 or body.answer >= len(cur.options) { fail(400, "no such option") }
    let right = body.answer == cur.correct
    if right {
        g.streak += 1
        g.score += cur.points
        if g.streak >= 3 { g.score += 1 }
    } else {
        g.streak = 0
    }
    g.answered += 1
    if g.answered == len(questions) {
        g.status = "finished"
        g.finished_seq = next_seq()
        let quiz = Quiz.get(g.quiz_id)!
        quiz.plays += 1
    }
    return AnswerOut(right, game_out(g))
}

route GET "/games/{id}" (me: User = auth, id: int) -> GameOut {
    let g = Game.get(id) ?? fail(404, "no such game")
    if g.player_id != me.id { fail(403, "this is not your game") }
    return game_out(g)
}

route GET "/games" (me: User = auth) -> [GameOut] {
    let mine = Game.all(player_id=me.id)
    mine.reverse()
    return [game_out(g) for g in mine]
}

route GET "/quizzes/{id}/ranking" (me: User = auth, id: int) -> [RankRow] {
    let q = visible_quiz(me, id)
    return ranking_of(q)
}

route GET "/quizzes/{id}/page" (id: int) -> Html {
    let q = Quiz.get(id) ?? fail(404, "no such quiz")
    if q.status != "published" { fail(404, "no such quiz") }
    let author = User.get(q.author_id)!
    let top = ranking_of(q)[:10]
    let rows = [html"<li>{r.rank}. {r.player}: {r.score}</li>" for r in top]
    return html"<!doctype html><title>{q.title}</title><h1>{q.title}</h1><p>{q.category}, by {author.username}</p><ol>{rows}</ol>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```