The failing test expects `GET /quizzes` to require a token. The spec says everything except `/health`, `/register`, `/login` and the HTML page needs `Authorization: Bearer`, but I had left `GET /quizzes` without the `auth` parameter. I've added it. I also removed a stray `POST /health` route that the spec does not define.

```zepto
# Quiz platform: accounts, quizzes with questions, games with scoring, rankings.

table User { username: str unique, password: str }
table Session { hash: str unique, user_id: int }
table Quiz { author_id: int, title: str, category: str, status: str, plays: int = 0 }
table Question { quiz_id: int, text: str, options: [str], correct: int, points: int }
table Game {
    quiz_id: int
    player_id: int
    status: str
    score: int = 0
    streak: int = 0
    asked: int = 0
    finish_no: int = 0
}

let CATEGORIES = ["history", "science", "sport", "music", "other"]

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Login { username: str, password: str }
struct UserOut { id: int, username: str }
struct TokenOut { token: str }

struct QuizIn { title: str(1..80), category: str("history" | "science" | "sport" | "music" | "other") }
struct QuizOut { id: int, title: str, category: str, status: str, author: str, questions: int, plays: int }

struct QuestionIn {
    text: str(1..300)
    options: [str(1..100)](2..6)
    correct: int
    points: int(1..10) = 1
}
struct QuestionOut { id: int, text: str, options: [str], correct: int, points: int }

struct GameQuestion { id: int, text: str, options: [str], points: int }
struct GameOut { id: int, quiz_id: int, status: str, score: int, question: GameQuestion? }

struct AnswerIn { question_id: int, answer: int }
struct AnswerOut { correct: bool, game: GameOut }

struct RankRow { rank: int, player: str, score: int }

fn auth(req: Request) -> User {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    return User.get(s.user_id)!
}

# A quiz the user may see: drafts exist only for their author.
fn visible_quiz(me: User, id: int) -> Quiz {
    let quiz = Quiz.get(id) ?? fail(404, "no such quiz")
    if quiz.status == "draft" and quiz.author_id != me.id { fail(404, "no such quiz") }
    return quiz
}

# A quiz the user may change: only its author; drafts of others do not exist.
fn own_quiz(me: User, id: int) -> Quiz {
    let quiz = Quiz.get(id) ?? fail(404, "no such quiz")
    if quiz.author_id != me.id {
        if quiz.status == "draft" { fail(404, "no such quiz") }
        fail(403, "this is not your quiz")
    }
    return quiz
}

fn quiz_out(q: Quiz) -> QuizOut {
    let author = User.get(q.author_id)!
    return QuizOut(q.id, q.title, q.category, q.status, author.username, len(Question.all(quiz_id=q.id)), q.plays)
}

fn questions_of(quiz_id: int) -> [Question] {
    let qs = Question.all(quiz_id=quiz_id)
    qs.sort(key=qn => qn.id)
    return qs
}

fn game_out(g: Game) -> GameOut {
    let question: GameQuestion? = none
    if g.status == "playing" {
        let qn = questions_of(g.quiz_id)[g.asked]
        question = GameQuestion(qn.id, qn.text, qn.options, qn.points)
    }
    return GameOut(g.id, g.quiz_id, g.status, g.score, question)
}

fn ranking_of(quiz_id: int) -> [RankRow] {
    let done = Game.all(quiz_id=quiz_id, status="finished")
    done.sort(key=g => (-g.score, g.finish_no))
    let rows: [RankRow] = []
    for i, g in enumerate(done) {
        let rank = i + 1
        if i > 0 and g.score == done[i - 1].score {
            rank = rows[i - 1].rank
        }
        rows.append(RankRow(rank, User.get(g.player_id)!.username, g.score))
    }
    return rows
}

# ---------- accounts ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none { fail(409, "this name is taken") }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Login) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none { fail(401, "wrong name or password") }
    if not check_password(body.password, u.password) { fail(401, "wrong name or password") }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return TokenOut(token)
}

route POST "/logout" (req: Request) {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    s.delete()
}

# ---------- quizzes ----------

route POST "/quizzes" (me: User = auth, body: QuizIn) -> 201 QuizOut {
    let q = Quiz.add(author_id=me.id, title=body.title, category=body.category, status="draft", plays=0)
    return quiz_out(q)
}

route GET "/quizzes" (me: User = auth, q: str = "", category: str = "", sort: str("title" | "plays") = "title") -> [QuizOut] {
    if category != "" and category not in CATEGORIES { fail(400, "unknown category") }
    let found = [quiz for quiz in Quiz.all(status="published") if (category == "" or quiz.category == category) and q.lower() in quiz.title.lower()]
    if sort == "plays" {
        found.sort(key=quiz => (-quiz.plays, quiz.title))
    } else {
        found.sort(key=quiz => quiz.title)
    }
    return [quiz_out(quiz) for quiz in found]
}

route GET "/quizzes/mine" (me: User = auth) -> [QuizOut] {
    let mine = Quiz.all(author_id=me.id)
    mine.sort(key=quiz => quiz.id)
    return [quiz_out(quiz) for quiz in mine]
}

route POST "/quizzes/{id}/questions" (me: User = auth, id: int, body: QuestionIn) -> 201 QuestionOut {
    let quiz = own_quiz(me, id)
    if quiz.status != "draft" { fail(409, "the quiz is published") }
    if len(set(body.options)) != len(body.options) { fail(400, "the options must differ") }
    if body.correct < 0 or body.correct >= len(body.options) {
        fail(400, "correct must be the position of an option")
    }
    let qn = Question.add(quiz_id=quiz.id, text=body.text, options=body.options, correct=body.correct, points=body.points)
    return QuestionOut(qn.id, qn.text, qn.options, qn.correct, qn.points)
}

route GET "/quizzes/{id}/questions" (me: User = auth, id: int) -> [QuestionOut] {
    let quiz = own_quiz(me, id)
    let qs = questions_of(quiz.id)
    return [QuestionOut(qn.id, qn.text, qn.options, qn.correct, qn.points) for qn in qs]
}

route DELETE "/quizzes/{id}/questions/{question_id}" (me: User = auth, id: int, question_id: int) {
    let quiz = own_quiz(me, id)
    if quiz.status != "draft" { fail(409, "the quiz is published") }
    let qn = Question.get(question_id) ?? fail(404, "no such question")
    if qn.quiz_id != quiz.id { fail(404, "no such question") }
    qn.delete()
}

route POST "/quizzes/{id}/publish" (me: User = auth, id: int) -> QuizOut {
    let quiz = own_quiz(me, id)
    if quiz.status != "draft" { fail(409, "the quiz is already published") }
    if len(Question.all(quiz_id=quiz.id)) == 0 { fail(409, "the quiz has no questions") }
    quiz.status = "published"
    return quiz_out(quiz)
}

route DELETE "/quizzes/{id}" (me: User = auth, id: int) {
    let quiz = own_quiz(me, id)
    for qn in Question.all(quiz_id=quiz.id) {
        qn.delete()
    }
    for g in Game.all(quiz_id=quiz.id) {
        g.delete()
    }
    quiz.delete()
}

# ---------- games ----------

route POST "/quizzes/{id}/games" (me: User = auth, id: int) -> 201 GameOut {
    let quiz = visible_quiz(me, id)
    if quiz.author_id == me.id { fail(409, "you cannot play your own quiz") }
    if Game.find(quiz_id=quiz.id, player_id=me.id) != none {
        fail(409, "you have already played this quiz")
    }
    let g = Game.add(quiz_id=quiz.id, player_id=me.id, status="playing")
    return game_out(g)
}

route POST "/games/{id}/answers" (me: User = auth, id: int, body: AnswerIn) -> AnswerOut {
    let g = Game.get(id) ?? fail(404, "no such game")
    if g.player_id != me.id { fail(403, "this is not your game") }
    if g.status == "finished" { fail(409, "the game is finished") }
    let qs = questions_of(g.quiz_id)
    let qn = qs[g.asked]
    if body.question_id != qn.id { fail(409, "this is not the question to answer now") }
    if body.answer < 0 or body.answer >= len(qn.options) { fail(400, "no such option") }
    let right = body.answer == qn.correct
    if right {
        g.streak += 1
        g.score += qn.points
        if g.streak >= 3 { g.score += 1 }
    } else {
        g.streak = 0
    }
    g.asked += 1
    if g.asked == len(qs) {
        let quiz = Quiz.get(g.quiz_id)!
        g.finish_no = quiz.plays + 1
        quiz.plays += 1
        g.status = "finished"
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
    mine.sort(key=g => g.id)
    mine.reverse()
    return [game_out(g) for g in mine]
}

# ---------- ranking ----------

route GET "/quizzes/{id}/ranking" (me: User = auth, id: int) -> [RankRow] {
    let quiz = visible_quiz(me, id)
    return ranking_of(quiz.id)
}

route GET "/quizzes/{id}/page" (id: int) -> Html {
    let quiz = Quiz.get(id) ?? fail(404, "no such quiz")
    if quiz.status != "published" { fail(404, "no such quiz") }
    let author = User.get(quiz.author_id)!
    let top = ranking_of(quiz.id)[:10]
    let rows = [html"<li>{r.player}: {r.score}</li>" for r in top]
    return html"<!doctype html><title>{quiz.title}</title><h1>{quiz.title}</h1><p>Category: {quiz.category}</p><p>By {author.username}</p><ol>{rows}</ol>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```