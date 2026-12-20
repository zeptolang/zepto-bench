```zepto
# Quiz platform: accounts, quizzes with questions, games with answers, rankings.

table User { username: str unique, password: str }
table Session { hash: str unique, user_id: int }
table Quiz { author_id: int, title: str, category: str, status: str, plays: int = 0 }
table Question { quiz_id: int, text: str, options: [str], correct: int, points: int }
table Game {
    quiz_id: int
    user_id: int
    status: str
    score: int
    answered: int
    streak: int
    finish_seq: int = 0
}
table Counter { name: str unique, value: int }

let CATEGORIES = ["history", "science", "sport", "music", "other"]

struct Register { username: str(3..30, "[A-Za-z0-9_-]+"), password: str(8..100) }
struct Credentials { username: str, password: str }
struct UserOut { id: int, username: str }
struct TokenOut { token: str }

struct NewQuiz { title: str(1..80), category: str("history" | "science" | "sport" | "music" | "other") }
struct QuizOut { id: int, title: str, category: str, status: str, author: str, questions: int, plays: int }

struct NewQuestion {
    text: str(1..300)
    options: [str(1..100)](2..6)
    correct: int
    points: int(1..10) = 1
}
struct QuestionOut { id: int, text: str, options: [str], correct: int, points: int }

struct PlayQuestion { id: int, text: str, options: [str], points: int }
struct GameOut { id: int, quiz_id: int, status: str, score: int, question: PlayQuestion? }
struct Answer { question_id: int, answer: int }
struct AnswerOut { correct: bool, game: GameOut }
struct RankRow { rank: int, player: str, score: int }

fn current_session(req: Request) -> Session {
    let s = Session.find(hash=sha256(req.bearer()))
    if s == none { fail(401, "log in first") }
    return s
}

fn auth(req: Request) -> User {
    let s = current_session(req)
    return User.get(s.user_id) ?? fail(401, "log in first")
}

fn next_seq() -> int {
    let c = Counter.find(name="finish")
    if c == none {
        Counter.add(name="finish", value=1)
        return 1
    }
    c.value = c.value + 1
    return c.value
}

fn visible_quiz(me: User, id: int) -> Quiz {
    let quiz = Quiz.get(id) ?? fail(404, "no such quiz")
    if quiz.status == "draft" and quiz.author_id != me.id {
        fail(404, "no such quiz")
    }
    return quiz
}

fn own_quiz(me: User, id: int) -> Quiz {
    let quiz = visible_quiz(me, id)
    if quiz.author_id != me.id { fail(403, "this is not your quiz") }
    return quiz
}

fn own_game(me: User, id: int) -> Game {
    let g = Game.get(id) ?? fail(404, "no such game")
    if g.user_id != me.id { fail(403, "this is not your game") }
    return g
}

fn sorted_questions(quiz_id: int) -> [Question] {
    let qs = Question.all(quiz_id=quiz_id)
    qs.sort(key=q => q.id)
    return qs
}

fn quiz_out(quiz: Quiz) -> QuizOut {
    let author = User.get(quiz.author_id)!
    let count = len(Question.all(quiz_id=quiz.id))
    return QuizOut(quiz.id, quiz.title, quiz.category, quiz.status, author.username, count, quiz.plays)
}

fn question_out(q: Question) -> QuestionOut {
    return QuestionOut(q.id, q.text, q.options, q.correct, q.points)
}

fn game_out(g: Game) -> GameOut {
    let current: PlayQuestion? = none
    if g.status == "playing" {
        let qs = sorted_questions(g.quiz_id)
        let q = qs[g.answered]
        current = PlayQuestion(q.id, q.text, q.options, q.points)
    }
    return GameOut(g.id, g.quiz_id, g.status, g.score, current)
}

fn ranking(quiz_id: int) -> [RankRow] {
    let done = Game.all(quiz_id=quiz_id, status="finished")
    done.sort(key=g => (-g.score, g.finish_seq))
    let rows: [RankRow] = []
    let rank = 0
    for i, g in enumerate(done) {
        if i == 0 or g.score != done[i - 1].score {
            rank = i + 1
        }
        rows.append(RankRow(rank, User.get(g.user_id)!.username, g.score))
    }
    return rows
}

# ---------- health and accounts ----------

route GET "/health" () -> {str: str} {
    return {"status": "ok"}
}

route POST "/register" (body: Register) -> 201 UserOut {
    if User.find(username=body.username) != none {
        fail(409, "this name is taken")
    }
    let u = User.add(username=body.username, password=hash_password(body.password))
    return UserOut(u.id, u.username)
}

route POST "/login" (body: Credentials) -> TokenOut {
    let u = User.find(username=body.username)
    if u == none or not check_password(body.password, u.password) {
        fail(401, "wrong name or password")
    }
    let token = random_token()
    Session.add(hash=sha256(token), user_id=u.id)
    return TokenOut(token)
}

route POST "/logout" (req: Request) {
    let s = current_session(req)
    s.delete()
}

# ---------- quizzes ----------

route POST "/quizzes" (me: User = auth, body: NewQuiz) -> 201 QuizOut {
    let quiz = Quiz.add(author_id=me.id, title=body.title, category=body.category, status="draft")
    return quiz_out(quiz)
}

route GET "/quizzes" (me: User = auth, category: str = "", q: str = "", sort: str("title" | "plays") = "title") -> [QuizOut] {
    if category != "" and category not in CATEGORIES {
        fail(400, "no such category")
    }
    let needle = q.lower()
    let found: [Quiz] = []
    for quiz in Quiz.all(status="published") {
        if category != "" and quiz.category != category { continue }
        if needle in quiz.title.lower() { found.append(quiz) }
    }
    if sort == "plays" {
        found.sort(key=quiz => (-quiz.plays, quiz.title))
    } else {
        found.sort(key=quiz => (quiz.title, quiz.id))
    }
    return [quiz_out(x) for x in found]
}

route GET "/quizzes/mine" (me: User = auth) -> [QuizOut] {
    let mine = Quiz.all(author_id=me.id)
    mine.sort(key=quiz => quiz.id)
    return [quiz_out(x) for x in mine]
}

route POST "/quizzes/{id}/questions" (me: User = auth, id: int, body: NewQuestion) -> 201 QuestionOut {
    let quiz = own_quiz(me, id)
    if quiz.status == "published" {
        fail(409, "the quiz is already published")
    }
    if body.correct < 0 or body.correct >= len(body.options) {
        fail(400, "correct must be the position of an option")
    }
    if len(set(body.options)) != len(body.options) {
        fail(400, "the options must be different")
    }
    let q = Question.add(quiz_id=id, text=body.text, options=body.options, correct=body.correct, points=body.points)
    return question_out(q)
}

route GET "/quizzes/{id}/questions" (me: User = auth, id: int) -> [QuestionOut] {
    let quiz = own_quiz(me, id)
    let qs = sorted_questions(quiz.id)
    return [question_out(q) for q in qs]
}

route DELETE "/quizzes/{id}/questions/{question_id}" (me: User = auth, id: int, question_id: int) {
    let quiz = own_quiz(me, id)
    if quiz.status == "published" {
        fail(409, "the quiz is already published")
    }
    let q = Question.get(question_id) ?? fail(404, "no such question")
    if q.quiz_id != id { fail(404, "no such question") }
    q.delete()
}

route POST "/quizzes/{id}/publish" (me: User = auth, id: int) -> QuizOut {
    let quiz = own_quiz(me, id)
    if quiz.status == "published" {
        fail(409, "the quiz is already published")
    }
    if len(Question.all(quiz_id=id)) == 0 {
        fail(409, "the quiz has no questions")
    }
    quiz.status = "published"
    return quiz_out(quiz)
}

route DELETE "/quizzes/{id}" (me: User = auth, id: int) {
    let quiz = own_quiz(me, id)
    for g in Game.all(quiz_id=id) {
        g.delete()
    }
    for q in Question.all(quiz_id=id) {
        q.delete()
    }
    quiz.delete()
}

# ---------- games ----------

route POST "/quizzes/{id}/games" (me: User = auth, id: int) -> 201 GameOut {
    let quiz = visible_quiz(me, id)
    if quiz.author_id == me.id {
        fail(409, "you cannot play your own quiz")
    }
    if Game.find(quiz_id=id, user_id=me.id) != none {
        fail(409, "you have already played this quiz")
    }
    let g = Game.add(quiz_id=id, user_id=me.id, status="playing", score=0, answered=0, streak=0, finish_seq=0)
    return game_out(g)
}

route POST "/games/{id}/answers" (me: User = auth, id: int, body: Answer) -> AnswerOut {
    let g = own_game(me, id)
    if g.status == "finished" {
        fail(409, "the game is finished")
    }
    let qs = sorted_questions(g.quiz_id)
    let q = qs[g.answered]
    if body.question_id != q.id {
        fail(409, "this is not the question to answer now")
    }
    if body.answer < 0 or body.answer >= len(q.options) {
        fail(400, "no such option")
    }
    let right = body.answer == q.correct
    if right {
        g.streak = g.streak + 1
        g.score = g.score + q.points
        if g.streak >= 3 {
            g.score = g.score + 1
        }
    } else {
        g.streak = 0
    }
    g.answered = g.answered + 1
    if g.answered == len(qs) {
        g.status = "finished"
        g.finish_seq = next_seq()
        let quiz = Quiz.get(g.quiz_id)!
        quiz.plays = quiz.plays + 1
    }
    return AnswerOut(right, game_out(g))
}

route GET "/games/{id}" (me: User = auth, id: int) -> GameOut {
    return game_out(own_game(me, id))
}

route GET "/games" (me: User = auth) -> [GameOut] {
    let mine = Game.all(user_id=me.id)
    mine.sort(key=g => -g.id)
    return [game_out(g) for g in mine]
}

# ---------- ranking and page ----------

route GET "/quizzes/{id}/ranking" (me: User = auth, id: int) -> [RankRow] {
    let quiz = visible_quiz(me, id)
    return ranking(quiz.id)
}

route GET "/quizzes/{id}/page" (id: int) -> Html {
    let quiz = Quiz.get(id) ?? fail(404, "no such quiz")
    if quiz.status != "published" {
        fail(404, "no such quiz")
    }
    let author = User.get(quiz.author_id)!
    let top = ranking(id)[:10]
    let rows = [html"<li>{r.player}: {r.score}</li>" for r in top]
    return html"<!doctype html><title>{quiz.title}</title><h1>{quiz.title}</h1><p>Category: {quiz.category}</p><p>By {author.username}</p><ol>{rows}</ol>"
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```