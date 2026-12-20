```python
import hashlib, hmac, secrets, sys, time
from collections import defaultdict
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints
from sqlalchemy import JSON, delete, event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, UniqueConstraint, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- input classes (validation) and tables

Category = Literal["history", "science", "sport", "music", "other"]
Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,30}$")]
Text100 = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Id = Annotated[int, Path(lt=2**63)]


class Input(SQLModel):
    model_config = {"strict": True}                     # no "1" for 1, no true for 1


class Credentials(Input):
    username: str
    password: str


class Register(Input):
    username: Username
    password: str = Field(min_length=8, max_length=100)


class QuizInput(Input):
    title: str = Field(min_length=1, max_length=80)
    category: Category


class QuestionInput(Input):
    text: str = Field(min_length=1, max_length=300)
    options: list[Text100] = Field(min_length=2, max_length=6)
    correct: int = Field(ge=0, lt=2**63)
    points: int = Field(1, ge=1, le=10)


class AnswerInput(Input):
    question_id: int = Field(ge=0, lt=2**63)
    answer: int = Field(ge=0, lt=2**63)


class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str = Field(unique=True)
    password: str


class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")


class Quiz(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    title: str
    category: str
    status: str = "draft"
    author_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    plays: int = 0


class Question(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    text: str
    options: list[str] = Field(sa_type=JSON)
    correct: int
    points: int


class Game(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    status: str = "playing"
    score: int = 0
    streak: int = 0
    answered: int = 0
    finished_at: int | None = None
    __table_args__ = (UniqueConstraint("quiz_id", "user_id"),)


# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})


@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]:
        conn.execute("PRAGMA " + pragma)


@event.listens_for(engine, "begin")
def begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")


def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()


DB = Annotated[Session, Depends(session, scope="function")]


def sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: Annotated[str, Header()] = "") -> User:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        user = db.exec(select(User).join(Token, Token.user_id == User.id)
                       .where(Token.hash == sha(authorization.removeprefix("Bearer ")))).first()
    if not user: raise HTTPException(401, "log in first")
    return user


Me = Annotated[User, Depends(current_user)]


def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row


def visible_quiz(db: Session, id: int, me: User) -> Quiz:
    quiz = db.get(Quiz, id)
    if quiz is None or (quiz.status == "draft" and quiz.author_id != me.id):
        raise HTTPException(404, "unknown quiz")
    return quiz


def own_quiz(db: Session, id: int, me: User) -> Quiz:
    quiz = visible_quiz(db, id, me)
    if quiz.author_id != me.id: raise HTTPException(403, "not your quiz")
    return quiz


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()


def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))


def body_limit(app, limit=1 << 20):
    async def wrapped(scope, receive, send):
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit: raise HTTPException(413, "body over 1 MB")
            return message
        await app(scope, counted, send)
    return wrapped


def quiz_views(db: Session, quizzes: list[Quiz]) -> list[dict]:
    if not quizzes: return []
    ids = [q.id for q in quizzes]
    counts = dict(db.exec(select(Question.quiz_id, func.count())
                          .where(Question.quiz_id.in_(ids)).group_by(Question.quiz_id)).all())
    authors = dict(db.exec(select(User.id, User.name)
                           .where(User.id.in_([q.author_id for q in quizzes]))).all())
    return [{"id": q.id, "title": q.title, "category": q.category, "status": q.status,
             "author": authors[q.author_id], "questions": counts.get(q.id, 0), "plays": q.plays}
            for q in quizzes]


def question_view(q: Question) -> dict:
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}


def game_views(db: Session, games: list[Game]) -> list[dict]:
    questions: dict[int, list[Question]] = defaultdict(list)
    playing = [g for g in games if g.status == "playing"]
    if playing:
        quiz_ids = list({g.quiz_id for g in playing})
        for q in db.exec(select(Question).where(Question.quiz_id.in_(quiz_ids))
                         .order_by(Question.id)).all():
            questions[q.quiz_id].append(q)
    out = []
    for g in games:
        current = None
        if g.status == "playing":
            q = questions[g.quiz_id][g.answered]
            current = {"id": q.id, "text": q.text, "options": q.options, "points": q.points}
        out.append({"id": g.id, "quiz_id": g.quiz_id, "status": g.status,
                    "score": g.score, "question": current})
    return out


def ranking_rows(db: Session, quiz_id: int) -> list[dict]:
    rows = db.exec(select(Game.score, User.name)
                   .join(User, User.id == Game.user_id)
                   .where(Game.quiz_id == quiz_id, Game.status == "finished")
                   .order_by(Game.score.desc(), Game.finished_at, Game.id)).all()
    result, rank, prev = [], 0, None
    for i, (score, player) in enumerate(rows, 1):
        if score != prev:
            rank, prev = i, score
        result.append({"rank": rank, "player": player, "score": score})
    return result


# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)
app.add_middleware(body_limit)


@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)


@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    if first["loc"][0] == "path": return JSONResponse({"error": "not found"}, 404)
    return JSONResponse({"error": f"{first['loc'][-1]}: {first['msg']}"}, 400)


@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)


NOBODY = hash_password("nobody")


@app.get("/health")
def health(): return {"ok": True}


# --- accounts

@app.post("/register", status_code=201)
def register(d: Register, db: DB):
    user = User(name=d.username, password=hash_password(d.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "username is taken")
    return {"id": user.id, "username": user.name}


@app.post("/login")
def login(d: Credentials, db: DB):
    with Session(engine) as reader:                     # hashing is slow: no write lock here
        row = reader.exec(select(User.id, User.password).where(User.name == d.username)).first()
    stored = row[1] if row else NOBODY
    ok = check_password(d.password, stored)
    if row is None or not ok: raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=row[0]))
    return {"token": token}


@app.post("/logout", status_code=204)
def logout(me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    db.execute(delete(Token).where(Token.hash == sha(authorization.removeprefix("Bearer "))))


# --- quizzes

@app.post("/quizzes", status_code=201)
def create_quiz(d: QuizInput, me: Me, db: DB):
    quiz = Quiz(title=d.title, category=d.category, status="draft", author_id=me.id, plays=0)
    db.add(quiz)
    db.flush()
    return quiz_views(db, [quiz])[0]


@app.get("/quizzes")
def list_quizzes(me: Me, db: DB, category: Category | None = None, q: str = "",
                 sort: Literal["title", "plays"] = "title"):
    query = select(Quiz).where(Quiz.status == "published")
    if category is not None:
        query = query.where(Quiz.category == category)
    if sort == "plays":
        query = query.order_by(Quiz.plays.desc(), Quiz.title, Quiz.id)
    else:
        query = query.order_by(Quiz.title, Quiz.id)
    quizzes = db.exec(query).all()
    if q:
        needle = q.casefold()
        quizzes = [z for z in quizzes if needle in z.title.casefold()]
    return quiz_views(db, quizzes)


@app.get("/quizzes/mine")
def my_quizzes(me: Me, db: DB):
    return quiz_views(db, db.exec(select(Quiz).where(Quiz.author_id == me.id).order_by(Quiz.id)).all())


@app.post("/quizzes/{id}/questions", status_code=201)
def add_question(id: Id, d: QuestionInput, me: Me, db: DB):
    quiz = own_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "quiz is published")
    if d.correct >= len(d.options): raise HTTPException(400, "correct: no such option")
    if len(set(d.options)) != len(d.options): raise HTTPException(400, "options: must be different")
    question = Question(quiz_id=quiz.id, text=d.text, options=d.options,
                        correct=d.correct, points=d.points)
    db.add(question)
    db.flush()
    return question_view(question)


@app.get("/quizzes/{id}/questions")
def list_questions(id: Id, me: Me, db: DB):
    quiz = own_quiz(db, id, me)
    rows = db.exec(select(Question).where(Question.quiz_id == quiz.id).order_by(Question.id)).all()
    return [question_view(q) for q in rows]


@app.delete("/quizzes/{id}/questions/{question_id}", status_code=204)
def delete_question(id: Id, question_id: Id, me: Me, db: DB):
    quiz = own_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "quiz is published")
    question = db.get(Question, question_id)
    if question is None or question.quiz_id != quiz.id: raise HTTPException(404, "unknown question")
    db.delete(question)


@app.post("/quizzes/{id}/publish")
def publish(id: Id, me: Me, db: DB):
    quiz = own_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "already published")
    count = db.exec(select(func.count()).select_from(Question).where(Question.quiz_id == quiz.id)).one()
    if count == 0: raise HTTPException(409, "quiz has no questions")
    quiz.status = "published"
    return quiz_views(db, [quiz])[0]


@app.delete("/quizzes/{id}", status_code=204)
def delete_quiz(id: Id, me: Me, db: DB):
    quiz = own_quiz(db, id, me)
    db.execute(delete(Game).where(Game.quiz_id == quiz.id))
    db.execute(delete(Question).where(Question.quiz_id == quiz.id))
    db.delete(quiz)


# --- games

@app.post("/quizzes/{id}/games", status_code=201)
def start_game(id: Id, me: Me, db: DB):
    quiz = visible_quiz(db, id, me)
    if quiz.author_id == me.id: raise HTTPException(409, "you cannot play your own quiz")
    if db.exec(select(Game).where(Game.quiz_id == quiz.id, Game.user_id == me.id)).first():
        raise HTTPException(409, "you have played this quiz before")
    game = Game(quiz_id=quiz.id, user_id=me.id, status="playing", score=0, streak=0, answered=0)
    db.add(game)
    db.flush()
    return game_views(db, [game])[0]


@app.post("/games/{id}/answers")
def answer_question(id: Id, d: AnswerInput, me: Me, db: DB):
    game = find(db, Game, id)
    if game.user_id != me.id: raise HTTPException(403, "not your game")
    if game.status == "finished": raise HTTPException(409, "game is finished")
    questions = db.exec(select(Question).where(Question.quiz_id == game.quiz_id)
                        .order_by(Question.id)).all()
    question = questions[game.answered]
    if d.question_id != question.id: raise HTTPException(409, "not the question to answer now")
    if d.answer >= len(question.options): raise HTTPException(400, "no such option")
    correct = d.answer == question.correct
    if correct:
        game.streak += 1
        game.score += question.points + (1 if game.streak >= 3 else 0)
    else:
        game.streak = 0
    game.answered += 1
    if game.answered == len(questions):
        game.status = "finished"
        game.finished_at = time.time_ns()
        quiz = db.get(Quiz, game.quiz_id)
        quiz.plays += 1
    return {"correct": correct, "game": game_views(db, [game])[0]}


@app.get("/games/{id}")
def get_game(id: Id, me: Me, db: DB):
    game = find(db, Game, id)
    if game.user_id != me.id: raise HTTPException(403, "not your game")
    return game_views(db, [game])[0]


@app.get("/games")
def my_games(me: Me, db: DB):
    games = db.exec(select(Game).where(Game.user_id == me.id).order_by(Game.id.desc())).all()
    return game_views(db, games)


# --- ranking and page

@app.get("/quizzes/{id}/ranking")
def ranking(id: Id, me: Me, db: DB):
    visible_quiz(db, id, me)
    return ranking_rows(db, id)


@app.get("/quizzes/{id}/page", response_class=HTMLResponse)
def page(id: Id, db: DB):
    quiz = db.get(Quiz, id)
    if quiz is None or quiz.status != "published": raise HTTPException(404, "unknown quiz")
    author = db.get(User, quiz.author_id).name
    rows = "".join(f"<li>{escape(r['player'])}: {r['score']}</li>" for r in ranking_rows(db, id)[:10])
    title = escape(quiz.title)
    html = (f'<!doctype html><meta charset="utf-8"><title>{title}</title><h1>{title}</h1>'
            f'<p>Category: {escape(quiz.category)}</p><p>Author: {escape(author)}</p>'
            f'<ol>{rows}</ol>')
    return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})


if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```