```python
import hashlib, hmac, re, secrets, sys
from html import escape
from typing import Annotated, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import StringConstraints, model_validator
from sqlalchemy import JSON, event, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, UniqueConstraint, create_engine, select
from starlette.exceptions import HTTPException as StarletteHTTPException

PORT, DATADIR = int(sys.argv[1]), sys.argv[2]

# --- input classes: limits live here; strict types reject "1" for 1 and true for 1

class Input(SQLModel):
    model_config = {"strict": True}

class Account(Input):
    username: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,30}$")]
    password: str = Field(min_length=8, max_length=100)

class Login(Input):
    username: str
    password: str

Category = Literal["history", "science", "sport", "music", "other"]

class QuizInput(Input):
    title: str = Field(min_length=1, max_length=80)
    category: Category

class QuestionInput(Input):
    text: str = Field(min_length=1, max_length=300)
    options: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = Field(min_length=2, max_length=6)
    correct: int = Field(ge=0)
    points: int = Field(1, ge=1, le=10)

    @model_validator(mode="after")
    def check_options(self):
        if len(set(self.options)) != len(self.options): raise ValueError("options must be different")
        if self.correct >= len(self.options): raise ValueError("correct must be the position of an option")
        return self

class AnswerInput(Input):
    question_id: int = Field(ge=1, lt=2**63)
    answer: int = Field(ge=0, lt=2**63)

# --- tables

class User(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    name: str = Field(unique=True)
    password: str

class Token(SQLModel, table=True):
    hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")

class Quiz(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    title: str
    category: str
    status: str = "draft"
    plays: int = 0

class Question(SQLModel, table=True):
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    text: str
    options: list[str] = Field(sa_type=JSON)
    correct: int
    points: int

class Game(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("quiz_id", "user_id"),)
    id: int | None = Field(None, primary_key=True)
    quiz_id: int = Field(foreign_key="quiz.id", ondelete="CASCADE", index=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    status: str = "playing"
    score: int = 0
    streak: int = 0
    step: int = 0
    finish_seq: int | None = None

# --- helpers

engine = create_engine(f"sqlite:///{DATADIR}/data.db", connect_args={"timeout": 20})

@event.listens_for(engine, "connect")
def connect(conn, _):
    conn.isolation_level = None                         # we send BEGIN ourselves
    for pragma in ["journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON"]: conn.execute("PRAGMA " + pragma)

@event.listens_for(engine, "begin")
def begin(conn): conn.exec_driver_sql("BEGIN IMMEDIATE" if conn.get_execution_options().get("write") else "BEGIN")

def session(request: Request):
    """One transaction per request, committed before the answer is sent. Writers queue at their first query."""
    with Session(engine.execution_options(write=request.method != "GET")) as db:
        yield db
        db.commit()

DB = Annotated[Session, Depends(session, scope="function")]

def sha(token: str): return hashlib.sha256(token.encode()).hexdigest()

def current_user(authorization: Annotated[str, Header()] = "") -> User:
    with Session(engine) as db:                         # its own session: must not hold the write lock
        user = db.exec(select(User).join(Token).where(Token.hash == sha(authorization.removeprefix("Bearer ")))).first()
    if not user: raise HTTPException(401, "log in first")
    return user

Me = Annotated[User, Depends(current_user)]
Id = Annotated[int, Path(ge=1, lt=2**63)]

def find(db: Session, model, id):
    if not (row := db.get(model, id)): raise HTTPException(404, f"unknown {model.__name__.lower()}")
    return row

def owned_quiz(db: Session, id: int, me: User) -> Quiz:
    """Author-only: strangers get 404 for drafts, 403 for published quizzes."""
    quiz = find(db, Quiz, id)
    if quiz.owner_id != me.id:
        if quiz.status == "draft": raise HTTPException(404, "unknown quiz")
        raise HTTPException(403, "not your quiz")
    return quiz

def visible_quiz(db: Session, id: int, me: User) -> Quiz:
    """Public read: a draft exists only for its author."""
    quiz = find(db, Quiz, id)
    if quiz.status == "draft" and quiz.owner_id != me.id: raise HTTPException(404, "unknown quiz")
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

# --- views

def quiz_views(db: Session, rows) -> list[dict]:
    """rows: (Quiz, author username) pairs; one grouped query for question counts."""
    ids = [quiz.id for quiz, _ in rows]
    counts = {qid: n for qid, n in db.exec(
        select(Question.quiz_id, func.count()).where(Question.quiz_id.in_(ids)).group_by(Question.quiz_id)).all()}
    return [{"id": quiz.id, "title": quiz.title, "category": quiz.category, "status": quiz.status,
             "author": author, "questions": counts.get(quiz.id, 0), "plays": quiz.plays}
            for quiz, author in rows]

def question_view(q: Question) -> dict:
    return {"id": q.id, "text": q.text, "options": q.options, "correct": q.correct, "points": q.points}

def game_views(db: Session, games: list[Game]) -> list[dict]:
    quiz_ids = list({g.quiz_id for g in games if g.status == "playing"})
    questions: dict[int, list[Question]] = {}
    if quiz_ids:
        for q in db.exec(select(Question).where(Question.quiz_id.in_(quiz_ids)).order_by(Question.id)).all():
            questions.setdefault(q.quiz_id, []).append(q)
    views = []
    for g in games:
        qs = questions.get(g.quiz_id, [])
        current = None
        if g.status == "playing" and g.step < len(qs):
            q = qs[g.step]
            current = {"id": q.id, "text": q.text, "options": q.options, "points": q.points}
        views.append({"id": g.id, "quiz_id": g.quiz_id, "status": g.status, "score": g.score, "question": current})
    return views

def ranking_rows(db: Session, quiz_id: int) -> list[dict]:
    rows = db.exec(select(Game.score, User.name).join(User, User.id == Game.user_id)
                   .where(Game.quiz_id == quiz_id, Game.status == "finished")
                   .order_by(Game.score.desc(), Game.finish_seq)).all()
    result, rank = [], 0
    for i, (score, player) in enumerate(rows):
        if i == 0 or score != rows[i - 1][0]: rank = i + 1          # ties share a rank, next is skipped
        result.append({"rank": rank, "player": player, "score": score})
    return result

# --- endpoints

NOBODY = hash_password(secrets.token_urlsafe(16))

@app.get("/health")
def health(): return {"ok": True}

@app.post("/register", status_code=201)
def register(d: Account, db: DB):
    user = User(name=d.username, password=hash_password(d.password))
    db.add(user)
    try: db.flush()
    except IntegrityError: raise HTTPException(409, "username is taken")
    return {"id": user.id, "username": user.name}

@app.post("/login")
def login(d: Login, db: DB):
    id, stored = db.exec(select(User.id, User.password).where(User.name == d.username)).first() or (None, NOBODY)
    db.commit()                                         # hashing is slow: give the lock back
    if id is None or not check_password(d.password, stored): raise HTTPException(401, "wrong username or password")
    token = secrets.token_urlsafe(32)
    db.add(Token(hash=sha(token), user_id=id))
    return {"token": token}

@app.post("/logout", status_code=204)
def logout(_me: Me, db: DB, authorization: Annotated[str, Header()] = ""):
    if token := db.get(Token, sha(authorization.removeprefix("Bearer "))): db.delete(token)

@app.post("/quizzes", status_code=201)
def create_quiz(d: QuizInput, me: Me, db: DB):
    quiz = Quiz(**d.model_dump(), owner_id=me.id)
    db.add(quiz)
    db.flush()
    return quiz_views(db, [(quiz, me.name)])[0]

@app.get("/quizzes")
def list_quizzes(db: DB, _me: Me, q: str = "", category: Category | None = None,
                 sort: Literal["title", "plays"] = "title"):
    query = (select(Quiz, User.name).join(User, User.id == Quiz.owner_id)
             .where(Quiz.status == "published"))
    if category is not None: query = query.where(Quiz.category == category)
    if q: query = query.where(Quiz.title.regexp_match("(?i)" + re.escape(q)))
    if sort == "plays": query = query.order_by(Quiz.plays.desc(), Quiz.title, Quiz.id)
    else: query = query.order_by(Quiz.title, Quiz.id)
    return quiz_views(db, db.exec(query).all())

@app.get("/quizzes/mine")
def my_quizzes(me: Me, db: DB):
    rows = db.exec(select(Quiz, User.name).join(User, User.id == Quiz.owner_id)
                   .where(Quiz.owner_id == me.id).order_by(Quiz.id)).all()
    return quiz_views(db, rows)

@app.post("/quizzes/{id}/questions", status_code=201)
def add_question(id: Id, d: QuestionInput, me: Me, db: DB):
    quiz = owned_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "quiz is published")
    question = Question(**d.model_dump(), quiz_id=quiz.id)
    db.add(question)
    db.flush()
    return question_view(question)

@app.get("/quizzes/{id}/questions")
def list_questions(id: Id, me: Me, db: DB):
    quiz = owned_quiz(db, id, me)
    rows = db.exec(select(Question).where(Question.quiz_id == quiz.id).order_by(Question.id)).all()
    return [question_view(q) for q in rows]

@app.delete("/quizzes/{id}/questions/{question_id}", status_code=204)
def delete_question(id: Id, question_id: Id, me: Me, db: DB):
    quiz = owned_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "quiz is published")
    question = find(db, Question, question_id)
    if question.quiz_id != quiz.id: raise HTTPException(404, "unknown question")
    db.delete(question)

@app.post("/quizzes/{id}/publish")
def publish(id: Id, me: Me, db: DB):
    quiz = owned_quiz(db, id, me)
    if quiz.status != "draft": raise HTTPException(409, "already published")
    if db.exec(select(Question.id).where(Question.quiz_id == quiz.id).limit(1)).first() is None:
        raise HTTPException(409, "quiz has no questions")
    quiz.status = "published"
    db.add(quiz)
    return quiz_views(db, [(quiz, me.name)])[0]

@app.delete("/quizzes/{id}", status_code=204)
def delete_quiz(id: Id, me: Me, db: DB):
    db.delete(owned_quiz(db, id, me))                   # questions and games cascade

@app.post("/quizzes/{id}/games", status_code=201)
def start_game(id: Id, me: Me, db: DB):
    quiz = visible_quiz(db, id, me)
    if quiz.owner_id == me.id or quiz.status != "published": raise HTTPException(409, "cannot play this quiz")
    if db.exec(select(Game.id).where(Game.quiz_id == quiz.id, Game.user_id == me.id)).first() is not None:
        raise HTTPException(409, "you have played this quiz before")
    game = Game(quiz_id=quiz.id, user_id=me.id)
    db.add(game)
    db.flush()
    return game_views(db, [game])[0]

@app.post("/games/{id}/answers")
def answer_question(id: Id, d: AnswerInput, me: Me, db: DB):
    game = find(db, Game, id)
    if game.user_id != me.id: raise HTTPException(403, "not your game")
    if game.status != "playing": raise HTTPException(409, "game is finished")
    current = db.exec(select(Question).where(Question.quiz_id == game.quiz_id)
                      .order_by(Question.id).offset(game.step).limit(1)).first()
    if current is None or d.question_id != current.id: raise HTTPException(409, "not the question to answer now")
    if d.answer >= len(current.options): raise HTTPException(400, "no such option")
    correct = d.answer == current.correct
    if correct:
        game.streak += 1
        game.score += current.points + (1 if game.streak >= 3 else 0)
    else:
        game.streak = 0
    game.step += 1
    if db.exec(select(Question.id).where(Question.quiz_id == game.quiz_id)
               .order_by(Question.id).offset(game.step).limit(1)).first() is None:
        game.status = "finished"
        game.finish_seq = (db.exec(select(func.max(Game.finish_seq))).one() or 0) + 1
        db.get(Quiz, game.quiz_id).plays += 1
    db.add(game)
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

@app.get("/quizzes/{id}/ranking")
def ranking(id: Id, me: Me, db: DB):
    visible_quiz(db, id, me)
    return ranking_rows(db, id)

@app.get("/quizzes/{id}/page", response_class=HTMLResponse)
def page(id: Id, db: DB):
    quiz = find(db, Quiz, id)
    if quiz.status != "published": raise HTTPException(404, "unknown quiz")
    author = db.exec(select(User.name).where(User.id == quiz.owner_id)).one()
    rows = "".join(f"<tr><td>{r['rank']}</td><td>{escape(r['player'])}</td><td>{r['score']}</td></tr>"
                   for r in ranking_rows(db, id)[:10])
    title = escape(quiz.title)
    html = (f'<!doctype html><meta charset="utf-8"><title>{title}</title>'
            f'<h1>{title}</h1><p>Category: {escape(quiz.category)}</p><p>Author: {escape(author)}</p>'
            f'<table><tr><th>Rank</th><th>Player</th><th>Score</th></tr>{rows}</table>')
    return HTMLResponse(html, headers={"Content-Security-Policy": "default-src 'none'"})

if __name__ == "__main__":
    SQLModel.metadata.create_all(engine)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
```