The crash comes from the `sort` parameter annotation in `list_quizzes`, which uses `SortBy` but the file never defines it. I added the alias next to `Category`. The rest of the file is unchanged.

```python
import hashlib, hmac, os, re, secrets, sys, time
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints, model_validator
from sqlalchemy import JSON, UniqueConstraint, event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]
os.makedirs(DATADIR, exist_ok=True)

Category = Literal["history", "science", "sport", "music", "other"]
SortBy = Literal["title", "plays"]

# --- models

class Input(SQLModel):
    model_config = {"strict": True}

class Credentials(Input):
    username: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,30}$")]
    password: str = Field(min_length=8, max_length=100)

class Login(Input):
    username: str
    password: str

class QuizInput(Input):
    title: str = Field(min_length=1, max_length=80)
    category: Category

OptionText = Annotated[str, StringConstraints(min_length=1, max_length=100)]

class QuestionInput(Input):
    text: str = Field(min_length=1, max_length=300)
    options: list[OptionText] = Field(min_length=2, max_length=6)
    correct: int = Field(ge=0)
    points: int = Field(default=1, ge=1, le=10)

    @model_validator(mode="after")
    def check(self):
        if len(set(self.options)) != len(self.options):
            raise ValueError("options must be different")
        if self.correct >= len(self.options):
            raise ValueError("correct must be the position of an option")
        return self

class AnswerInput(Input):
    question_id: int = Field(ge=1, lt=2**63)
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

class Question(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    text: str
    options: list[str] = Field(sa_type=JSON)
    correct: int
    points: int

class Game(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("quiz_id", "player_id"),)
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    player_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    status: str = "playing"
    score: int = 0
    streak: int = 0
    step: int = 0
    finished_at: int | None = None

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
        user = db.exec(
            select(User).join(Token, Token.user_id == User.id)
            .where(Token.hash == sha(authorization.removeprefix("Bearer ")))
        ).first()
    if not user: raise HTTPException(401, "log in first")
    return user

Me = Annotated[User, Depends(current_user)]
Id = Annotated[int, Path(ge=1, lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def visible(db: Session, quiz_id: int, me: User) -> Quiz:
    quiz = db.get(Quiz, quiz_id)
    if quiz is None or (quiz.status != "published" and quiz.author_id != me.id):
        raise HTTPException(404, "unknown quiz")
    return quiz

def owned(db: Session, quiz_id: int, me: User) -> Quiz:
    quiz = visible(db, quiz_id, me)
    if quiz.author_id != me.id: raise HTTPException(403, "not your quiz")
    return quiz

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()

def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, hash_password(password, bytes.fromhex(stored[:32])))

NOBODY = hash_password("nobody")

def quiz_out(db: Session, quizzes) -> list[dict]:
    if not quizzes: return []
    ids = [q.id for q in quizzes]
    authors = {i: n for i, n in db.exec(
        select(User.id, User.name).where(User.id.in_(list({q.author_id for q in quizzes})))).all()}
    questions = {i: n for i, n in db.exec(
        select(Question.quiz_id, func.count()).where(Question.quiz_id.in_(ids)).group_by(Question.quiz_id)).all()}
    plays = {i: n for i, n in db.exec(
        select(Game.quiz_id, func.count())
        .where(Game.quiz_id.in_(ids), Game.status == "finished").group_by(Game.quiz_id)).all()}
    return [{"id": q.id, "title": q.title, "category": q.category, "status": q.status,
             "author": authors[q.author_id], "questions": questions.get(q.id, 0),
             "plays": plays.get(q.id, 0)} for q in quizzes]

def question_out(q: Question) -> dict:
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}

def question_at(db: Session, quiz_id: int, step: int) -> Question | None:
    return db.exec(select(Question).where(Question.quiz_id == quiz_id)
                   .order_by(Question.id).offset(step).limit(1)).first()

def game_outs(db: Session, games) -> list[dict]:
    quiz_ids = list({g.quiz_id for g in games if g.status == "playing"})
    questions: dict[int, list[Question]] = {}
    if quiz_ids:
        for qu in db.exec(select(Question).where(Question.quiz_id.in_(quiz_ids)).order_by(Question.id)).all():
            questions.setdefault(qu.quiz_id, []).append(qu)
    out = []
    for g in games:
        question = None
        if g.status == "playing":
            qs = questions.get(g.quiz_id, [])
            if g.step < len(qs):
                qu = qs[g.step]
                question = {"id": qu.id, "text": qu.text, "options": qu.options, "points": qu.points}
        out.append({"id": g.id, "quiz_id": g.quiz_id, "status": g.status, "score": g.score, "question": question})
    return out

def ranking_rows(db: Session, quiz_id: int, limit: int | None = None) -> list[dict]:
    stmt = (select(User.name, Game.score).select_from(Game)
            .join(User, User.id == Game.player_id)
            .where(Game.quiz_id == quiz_id, Game.status == "finished")
            .order_by(Game.score.desc(), Game.finished_at, Game.id))
    if limit: stmt = stmt.limit(limit)
    rows, rank, prev = [], 0, None
    for position, (player, score) in enumerate(db.exec(stmt).all(), start=1):
        if score != prev:
            rank, prev = position, score
        rows.append({"rank": rank, "player": player, "score": score})
    return rows

# --- app

app = FastAPI(openapi_url=None, redirect_slashes=False)

@app.exception_handler(StarletteHTTPException)
def http_error(request, e): return JSONResponse({"error": e.detail}, e.status_code)

@app.exception_handler(RequestValidationError)
def invalid(request, e):
    first = e.errors()[0]
    loc = first["loc"]
    if loc and loc[0] == "path": return JSONResponse({"error": "not found"}, 404)
    name = next((str(part) for part in reversed(loc) if part not in ("body", "query", "header")), "body")
    return JSONResponse({"error": f"{name}: {first['msg']}"}, 400)

@app.exception_handler(Exception)
def crash(request, e): return JSONResponse({"error": "internal error"}, 500)

@app.get("/health")
def health(): return {"ok": True}

# --- accounts

@app.post("/register", status_code=201)
def register(d: Credentials, db: DB):
    user = User(name=d.username, password=hash_password(d.password))
    db.add(user)
    try: db.flush()
    except IntegrityError: raise HTTPException(409, "username is taken")
    return {"id": user.id, "username": user.name}

@app.post("/login")
def login(d: Login, db: DB):
    row = db.exec(select(User.id, User.password).where(User.name == d.username)).first()
    db.commit()                                         # hashing is slow: give the lock back
    user_id, stored = (row[0], row[1]) if row is not None else (None, NOBODY)
    ok = check_password(d.password, stored)
    if row is None or not ok: raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=user_id))
    return {"token": token}

@app.post("/logout", status_code=204)
def logout(me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    tok = db.get(Token, sha(authorization.removeprefix("Bearer ")))
    if tok is not None: db.delete(tok)

# --- quizzes

@app.post("/quizzes", status_code=201)
def create_quiz(d: QuizInput, me: Me, db: DB):
    quiz = Quiz(**d.model_dump(), author_id=me.id)
    db.add(quiz)
    db.flush()
    return quiz_out(db, [quiz])[0]

@app.get("/quizzes")
def list_quizzes(me: Me, db: DB, category: Category | None = None, q: str = "",
                 sort: SortBy = "title"):
    stmt = select(Quiz).where(Quiz.status == "published")
    if category: stmt = stmt.where(Quiz.category == category)
    if q: stmt = stmt.where(Quiz.title.regexp_match("(?i)" + re.escape(q)))
    rows = quiz_out(db, db.exec(stmt.order_by(Quiz.id)).all())
    if sort == "plays": rows.sort(key=lambda r: (-r["plays"], r["title"]))
    else: rows.sort(key=lambda r: r["title"])
    return rows

@app.get("/quizzes/mine")
def my_quizzes(me: Me, db: DB):
    return quiz_out(db, db.exec(select(Quiz).where(Quiz.author_id == me.id).order_by(Quiz.id)).all())

@app.post("/quizzes/{id}/questions", status_code=201)
def add_question(id: Id, d: QuestionInput, me: Me, db: DB):
    quiz = owned(db, id, me)
    if quiz.status == "published": raise HTTPException(409, "quiz is published")
    question = Question(**d.model_dump(), quiz_id=quiz.id)
    db.add(question)
    db.flush()
    return question_out(question)

@app.get("/quizzes/{id}/questions")
def list_questions(id: Id, me: Me, db: DB):
    quiz = owned(db, id, me)
    rows = db.exec(select(Question).where(Question.quiz_id == quiz.id).order_by(Question.id)).all()
    return [question_out(q) for q in rows]

@app.delete("/quizzes/{id}/questions/{question_id}", status_code=204)
def delete_question(id: Id, question_id: Id, me: Me, db: DB):
    quiz = owned(db, id, me)
    if quiz.status == "published": raise HTTPException(409, "quiz is published")
    question = db.get(Question, question_id)
    if question is None or question.quiz_id != quiz.id: raise HTTPException(404, "unknown question")
    db.delete(question)

@app.post("/quizzes/{id}/publish")
def publish(id: Id, me: Me, db: DB):
    quiz = owned(db, id, me)
    if quiz.status == "published": raise HTTPException(409, "already published")
    count = db.exec(select(func.count()).select_from(Question).where(Question.quiz_id == quiz.id)).one()
    if count == 0: raise HTTPException(409, "quiz has no questions")
    quiz.status = "published"
    return quiz_out(db, [quiz])[0]

@app.delete("/quizzes/{id}", status_code=204)
def delete_quiz(id: Id, me: Me, db: DB):
    quiz = owned(db, id, me)
    db.delete(quiz)

# --- games

@app.post("/quizzes/{id}/games", status_code=201)
def start_game(id: Id, me: Me, db: DB):
    quiz = visible(db, id, me)
    if quiz.author_id == me.id: raise HTTPException(409, "you cannot play your own quiz")
    if db.exec(select(Game).where(Game.quiz_id == quiz.id, Game.player_id == me.id)).first():
        raise HTTPException(409, "you have played this quiz before")
    game = Game(quiz_id=quiz.id, player_id=me.id)
    db.add(game)
    try: db.flush()
    except IntegrityError: raise HTTPException(409, "you have played this quiz before")
    return game_outs(db, [game])[0]

@app.post("/games/{id}/answers")
def answer(id: Id, d: AnswerInput, me: Me, db: DB):
    game = find(db, Game, id)
    if game.player_id != me.id: raise HTTPException(403, "not your game")
    if game.status == "finished": raise HTTPException(409, "game is finished")
    current = question_at(db, game.quiz_id, game.step)
    if current is None or d.question_id != current.id:
        raise HTTPException(409, "not the question to answer now")
    if d.answer >= len(current.options): raise HTTPException(400, "no such option")
    correct = d.answer == current.correct
    if correct:
        game.streak += 1
        game.score += current.points + (1 if game.streak >= 3 else 0)
    else:
        game.streak = 0
    game.step += 1
    if question_at(db, game.quiz_id, game.step) is None:
        game.status = "finished"
        game.finished_at = time.time_ns()
    return {"correct": correct, "game": game_outs(db, [game])[0]}

@app.get("/games")
def my_games(me: Me, db: DB):
    games = db.exec(select(Game).where(Game.player_id == me.id).order_by(Game.id.desc())).all()
    return game_outs(db, games)

@app.get("/games/{id}")
def get_game(id: Id, me: Me, db: DB):
    game = find(db, Game, id)
    if game.player_id != me.id: raise HTTPException(403, "not your game")
    return game_outs(db, [game])[0]

# --- ranking and page

@app.get("/quizzes/{id}/ranking")
def ranking(id: Id, me: Me, db: DB):
    visible(db, id, me)
    return ranking_rows(db, id)

@app.get("/quizzes/{id}/page", response_class=HTMLResponse)
def page(id: Id, db: DB):
    quiz = db.get(Quiz, id)
    if quiz is None or quiz.status != "published": raise HTTPException(404, "unknown quiz")
    info = quiz_out(db, [quiz])[0]
    rows = "".join(
        f"<tr><td>{r['rank']}</td><td>{escape(r['player'])}</td><td>{r['score']}</td></tr>"
        for r in ranking_rows(db, id, limit=10))
    title = escape(info["title"])
    body = (f'<!doctype html><meta charset="utf-8"><title>{title}</title><h1>{title}</h1>'
            f'<p>Category: {escape(info["category"])}</p><p>Author: {escape(info["author"])}</p>'
            f'<table><tr><th>Rank</th><th>Player</th><th>Score</th></tr>{rows}</table>')
    return HTMLResponse(body, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```