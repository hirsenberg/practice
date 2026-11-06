"""2027 考研 · 个人知识与智能复习工作台 (single-user, self-hosted)."""
from __future__ import annotations

import base64
from collections import deque
import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import secrets
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Response, UploadFile, File, Form, HTTPException, Depends
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, HTMLResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "study.sqlite3"
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
PASSWORD_FILE = DATA_DIR / ".password_hash"

def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f"scrypt${salt}${digest}"

def verify_password(password):
    try:
        _, salt, expected = PASSWORD_FILE.read_text().strip().split("$")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        return hmac.compare_digest(actual, expected)
    except (OSError, ValueError):
        return False
SECRET_KEY = os.getenv("SECRET_KEY", "")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() in ("true", "1", "yes")
EXAM_DAY = os.getenv("EXAM_DAY", "2026-12-19")
ALLOWED_SUBJECTS = {"math", "english", "politics", "thermo"}
ALLOWED_KINDS = {"note", "vocab", "phrase", "sentence", "article", "problem", "concept", "essay", "qa", "formula"}
ALLOWED_CARD_TYPES = {"recall", "spelling", "outline", "redo", "formula"}
RATINGS = {"again", "hard", "good", "easy"}

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
if not PASSWORD_FILE.exists() and ADMIN_PASSWORD:
    PASSWORD_FILE.write_text(hash_password(ADMIN_PASSWORD))
    PASSWORD_FILE.chmod(0o600)
ADMIN_PASSWORD = ""
if not SECRET_KEY:
    keyfile = DATA_DIR / ".session_key"
    if keyfile.exists():
        SECRET_KEY = keyfile.read_text().strip()
    else:
        SECRET_KEY = secrets.token_hex(32)
        keyfile.write_text(SECRET_KEY)
        try:
            keyfile.chmod(0o600)
        except OSError:
            pass

if not (DATA_DIR / ".session_nonce").exists():
    (DATA_DIR / ".session_nonce").write_text(secrets.token_hex(32))
    (DATA_DIR / ".session_nonce").chmod(0o600)

app = FastAPI(title="2027考研个人知识工作台", docs_url=None, redoc_url=None, openapi_url=None)


def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def localday():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(os.getenv("TIMEZONE", "Asia/Shanghai"))).date().isoformat()
    except Exception:
        return dt.date.today().isoformat()


def valid_day(value: str):
    try:
        return dt.date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        raise HTTPException(422, "日期必须为 YYYY-MM-DD")


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def decode(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except (ValueError, TypeError):
        return fallback


@contextmanager
def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=30000")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def initialize():
    with db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript("""
          CREATE TABLE IF NOT EXISTS entries (
            id TEXT PRIMARY KEY, subject TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, chapter TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '', question TEXT NOT NULL DEFAULT '', answer TEXT NOT NULL DEFAULT '',
            hints TEXT NOT NULL DEFAULT '', analysis TEXT NOT NULL DEFAULT '',
            personal_block TEXT NOT NULL DEFAULT '', error_type TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '[]', attachment_ids TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS cards (
            id TEXT PRIMARY KEY, entry_id TEXT REFERENCES entries(id) ON DELETE CASCADE,
            subject TEXT NOT NULL, card_type TEXT NOT NULL DEFAULT 'recall',
            front TEXT NOT NULL, back TEXT NOT NULL, hints TEXT NOT NULL DEFAULT '',
            due_date TEXT NOT NULL, interval_days INTEGER NOT NULL DEFAULT 0,
            ease REAL NOT NULL DEFAULT 2.5, reps INTEGER NOT NULL DEFAULT 0,
            lapses INTEGER NOT NULL DEFAULT 0, last_rating TEXT NOT NULL DEFAULT '',
            last_reviewed_at TEXT, suspended INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
          );
          CREATE INDEX IF NOT EXISTS idx_cards_due ON cards(due_date, suspended);
          CREATE TABLE IF NOT EXISTS reviews (
            id TEXT PRIMARY KEY, card_id TEXT REFERENCES cards(id) ON DELETE CASCADE,
            reviewed_at TEXT NOT NULL, review_day TEXT NOT NULL,
            rating TEXT NOT NULL, typed_attempt TEXT NOT NULL DEFAULT '',
            previous_interval INTEGER NOT NULL, next_interval INTEGER NOT NULL,
            next_due_date TEXT NOT NULL
          );
          CREATE INDEX IF NOT EXISTS idx_reviews_day ON reviews(review_day);
          CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
            due_date TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
            completed_at TEXT, notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
          );
          CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date);
          CREATE TABLE IF NOT EXISTS daily (
            day TEXT PRIMARY KEY, mood TEXT NOT NULL DEFAULT '',
            completion_level INTEGER NOT NULL DEFAULT 0,
            checked INTEGER NOT NULL DEFAULT 0,
            win TEXT NOT NULL DEFAULT '', obstacle TEXT NOT NULL DEFAULT '',
            tomorrow TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS exams (
            id TEXT PRIMARY KEY, subject TEXT NOT NULL, title TEXT NOT NULL,
            exam_date TEXT NOT NULL, score REAL, max_score REAL NOT NULL DEFAULT 150,
            minutes INTEGER, independent INTEGER NOT NULL DEFAULT 1,
            mistakes TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
          );
          CREATE TABLE IF NOT EXISTS uploads (
            id TEXT PRIMARY KEY, filename TEXT NOT NULL, mime TEXT NOT NULL,
            saved_name TEXT NOT NULL, created_at TEXT NOT NULL
          );
        """)


        # Additive migration: preserve every existing daily record and manual setting.
        daily_columns = {row["name"] for row in con.execute("PRAGMA table_info(daily)")}
        for name, definition in {
            "reflection": "TEXT NOT NULL DEFAULT ''",
            "mood_mode": "TEXT NOT NULL DEFAULT 'manual'",
            "mood_basis": "TEXT NOT NULL DEFAULT ''",
            "auto_metrics": "INTEGER NOT NULL DEFAULT 0",
            "reflection_chars": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if name not in daily_columns:
                con.execute(f"ALTER TABLE daily ADD COLUMN {name} {definition}")


        for table, fields in {
            'entries': {'article_title': "TEXT NOT NULL DEFAULT ''", 'phrases': "TEXT NOT NULL DEFAULT ''", 'extra_meanings': "TEXT NOT NULL DEFAULT ''", 'rare_meanings': "TEXT NOT NULL DEFAULT ''", 'review_notes': "TEXT NOT NULL DEFAULT ''"},
            'cards': {'review_notes': "TEXT NOT NULL DEFAULT ''", 'mastery_status': "TEXT NOT NULL DEFAULT ''"},
            'reviews': {'review_mode': "TEXT NOT NULL DEFAULT 'recall'", 'result_status': "TEXT NOT NULL DEFAULT ''"},
        }.items():
            columns = {row['name'] for row in con.execute(f'PRAGMA table_info({table})')}
            for name, definition in fields.items():
                if name not in columns: con.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
        con.execute('CREATE TABLE IF NOT EXISTS review_preferences (username TEXT PRIMARY KEY,value TEXT NOT NULL,updated_at TEXT NOT NULL)')


initialize()


def make_token():
    expiry = str(int(dt.datetime.now(dt.timezone.utc).timestamp()) + 30 * 86400)
    payload = f"{ADMIN_USERNAME}:{expiry}"
    signature = hmac.new((SECRET_KEY + PASSWORD_FILE.read_text() + (DATA_DIR / ".session_nonce").read_text()).encode(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{signature}".encode()).decode().rstrip("=")


def valid_token(token: str):
    if not token:
        return False
    try:
        v = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        user, expiry, signature = v.rsplit(":", 2)
        payload = f"{user}:{expiry}"
        expected = hmac.new((SECRET_KEY + PASSWORD_FILE.read_text() + (DATA_DIR / ".session_nonce").read_text()).encode(), payload.encode(), hashlib.sha256).hexdigest()
        return user == ADMIN_USERNAME and int(expiry) > dt.datetime.now(dt.timezone.utc).timestamp() and hmac.compare_digest(signature, expected)
    except (ValueError, UnicodeDecodeError, OSError):
        return False


def require_auth(request: Request):
    if not valid_token(request.cookies.get("study_session", "")):
        raise HTTPException(401, "请先登录")


_failed_logins = deque()


class Credentials(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(data: Credentials, response: Response):
    # Small single-user/global login throttle: password-guessing attacks should not be unlimited.
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    while _failed_logins and _failed_logins[0] < now - 900:
        _failed_logins.popleft()
    if len(_failed_logins) >= 12:
        raise HTTPException(429, "短时间失败次数过多，请15分钟后重试")
    if not PASSWORD_FILE.exists() or (not hmac.compare_digest(data.username.encode(), ADMIN_USERNAME.encode())) or not verify_password(data.password):
        _failed_logins.append(now)
        raise HTTPException(401, "账号或密码错误；请检查管理员凭据")
    _failed_logins.clear()
    response.set_cookie("study_session", make_token(), httponly=True, secure=COOKIE_SECURE,
                        samesite="strict", max_age=30 * 86400, path="/")
    return {"ok": True}


@app.post("/api/logout", dependencies=[Depends(require_auth)])
def logout(response: Response):
    # Single-user logout invalidates all previously issued cookies.
    (DATA_DIR / ".session_nonce").write_text(secrets.token_hex(32))
    response.delete_cookie("study_session", path="/")
    return {"ok": True}


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=256)

@app.post("/api/password", dependencies=[Depends(require_auth)])
def change_password(data: PasswordChange, response: Response):
    if not verify_password(data.current_password):
        raise HTTPException(403, "当前密码错误")
    temp = PASSWORD_FILE.with_suffix(".tmp")
    temp.write_text(hash_password(data.new_password))
    temp.chmod(0o600)
    temp.replace(PASSWORD_FILE)
    response.delete_cookie("study_session", path="/")
    return {"ok": True}

@app.middleware("http")
async def security_headers(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin and request.url.path not in {"/mcp", "/register", "/token", "/revoke"}:
        from urllib.parse import urlsplit
        if urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "拒绝跨站写入"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/me")
def me(request: Request):
    return {"authenticated": valid_token(request.cookies.get("study_session", "")),
            "exam_day": EXAM_DAY, "today": localday()}


class EntryIn(BaseModel):
    subject: str
    kind: str = "note"
    title: str = Field(min_length=1, max_length=300)
    chapter: str = ""
    source: str = ""
    content: str = ""
    question: str = ""
    answer: str = ""
    hints: str = ""
    analysis: str = ""
    personal_block: str = ""
    error_type: str = ""
    tags: list[str] = Field(default_factory=list)
    attachment_ids: list[str] = Field(default_factory=list)
    article_title: str = Field(default="", max_length=2000, description="英语单词出自的文章标题或文章来源")
    phrases: str = Field(default="", max_length=20000, description="相关词组和搭配，支持Markdown")
    extra_meanings: str = Field(default="", max_length=20000, description="补充释义")
    rare_meanings: str = Field(default="", max_length=20000, description="熟词僻义")
    review_notes: str = Field(default="", max_length=20000, description="复习备注，补充说明")
    make_card: bool = False
    card_type: str = "recall"


def check_entry(data: EntryIn):
    if data.subject not in ALLOWED_SUBJECTS or data.kind not in ALLOWED_KINDS:
        raise HTTPException(422, "无效学科或知识类型")
    if data.card_type not in ALLOWED_CARD_TYPES:
        raise HTTPException(422, "无效卡片类型")
    if not data.title.strip() or data.error_type not in {"", "R", "K", "C"}:
        raise HTTPException(422, "标题不能为空，错误类型必须为R/K/C")


def entry_row(row):
    d = dict(row)
    d["tags"] = decode(d["tags"], [])
    d["attachment_ids"] = decode(d["attachment_ids"], [])
    return d


def entry_card_back(data):
    main = data.answer.strip() or data.content.strip() or data.analysis.strip()
    if data.analysis.strip() and data.analysis.strip() != main:
        main += "\n\n### 完整解析 / 辨析\n\n" + data.analysis.strip()
    if data.personal_block.strip():
        main += "\n\n### 我的卡点\n\n" + data.personal_block.strip()
    return main


def insert_entry(con, data: EntryIn):
    check_entry(data)
    ident = uuid.uuid4().hex
    now = utcnow()
    con.execute("""INSERT INTO entries(id,subject,kind,title,chapter,source,content,question,answer,hints,analysis,personal_block,error_type,tags,attachment_ids,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ident, data.subject, data.kind, data.title.strip(), data.chapter, data.source, data.content, data.question,
                 data.answer, data.hints, data.analysis, data.personal_block, data.error_type, encode(data.tags),
                 encode(data.attachment_ids), now, now))
    con.execute('UPDATE entries SET article_title=?,phrases=?,extra_meanings=?,rare_meanings=?,review_notes=? WHERE id=?',
                (data.article_title,data.phrases,data.extra_meanings,data.rare_meanings,data.review_notes,ident))
    if data.make_card:
        front = data.question.strip() or data.title
        back = entry_card_back(data)
        if not back:
            raise HTTPException(422, "创建记忆卡前请填写答案、正文或解析")
        add_card(con, data.subject, front, back, data.hints, data.card_type, ident)
    return ident


@app.get("/api/entries", dependencies=[Depends(require_auth)])
def entries(subject: str = "", kind: str = "", q: str = "", limit: int = 200, offset: int = 0):
    limit = max(1, min(limit, 1000))
    query = "SELECT * FROM entries WHERE 1=1"
    args = []
    if subject:
        query += " AND subject=?"
        args.append(subject)
    if kind:
        query += " AND kind=?"
        args.append(kind)
    if q.strip():
        query += " AND (title LIKE ? OR content LIKE ? OR question LIKE ? OR chapter LIKE ? OR tags LIKE ? OR personal_block LIKE ? OR answer LIKE ? OR analysis LIKE ? OR source LIKE ? OR hints LIKE ? OR article_title LIKE ? OR phrases LIKE ? OR extra_meanings LIKE ? OR rare_meanings LIKE ? OR review_notes LIKE ?)"
        args.extend(["%" + q.strip() + "%"] * 15)
    query += " ORDER BY updated_at DESC, id ASC LIMIT ? OFFSET ?"
    args.extend([limit, max(0, offset)])
    with db() as con:
        return [entry_row(x) for x in con.execute(query, args).fetchall()]


@app.post("/api/entries", dependencies=[Depends(require_auth)])
def create_entry(data: EntryIn):
    with db() as con:
        ident = insert_entry(con, data)
        return entry_row(con.execute("SELECT * FROM entries WHERE id=?", (ident,)).fetchone())


@app.put("/api/entries/{ident}", dependencies=[Depends(require_auth)])
def update_entry(ident: str, data: EntryIn):
    check_entry(data)
    with db() as con:
        if not con.execute("SELECT 1 FROM entries WHERE id=?", (ident,)).fetchone():
            raise HTTPException(404, "知识条目不存在")
        con.execute("""UPDATE entries SET subject=?,kind=?,title=?,chapter=?,source=?,content=?,question=?,answer=?,hints=?,analysis=?,personal_block=?,error_type=?,tags=?,attachment_ids=?,updated_at=? WHERE id=?""",
                    (data.subject, data.kind, data.title, data.chapter, data.source, data.content, data.question,
                     data.answer, data.hints, data.analysis, data.personal_block, data.error_type, encode(data.tags),
                     encode(data.attachment_ids), utcnow(), ident))
        metadata = {key: getattr(data,key) for key in ('article_title','phrases','extra_meanings','rare_meanings','review_notes') if key in data.model_fields_set}
        if metadata:
            con.execute('UPDATE entries SET '+','.join(key+'=?' for key in metadata)+' WHERE id=?', [*metadata.values(),ident])
        # Updating a knowledge source updates its linked recall cards, while preserving due dates/history.
        card_back = entry_card_back(data)
        if card_back:
            con.execute("UPDATE cards SET subject=?, front=?, back=?, hints=? WHERE entry_id=?",
                        (data.subject, data.question.strip() or data.title, card_back, data.hints, ident))
        return entry_row(con.execute("SELECT * FROM entries WHERE id=?", (ident,)).fetchone())


@app.delete("/api/entries/{ident}", dependencies=[Depends(require_auth)])
def delete_entry(ident: str):
    with db() as con:
        con.execute("DELETE FROM entries WHERE id=?", (ident,))
        return {"ok": True}


def add_card(con, subject, front, back, hints="", card_type="recall", entry_id=None):
    if subject not in ALLOWED_SUBJECTS or card_type not in ALLOWED_CARD_TYPES:
        raise HTTPException(422, "卡片学科或类型不正确")
    if entry_id:
        entry = con.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()
        if not entry or entry["subject"] != subject:
            raise HTTPException(422, "关联知识条目不存在或学科不匹配")
        source = EntryIn(**entry_row(entry))
        front = source.question.strip() or source.title
        back = entry_card_back(source)
        hints = source.hints
        existing = con.execute("SELECT id FROM cards WHERE entry_id=? AND card_type=?", (entry_id, card_type)).fetchone()
        if existing:
            return existing["id"]
    ident = uuid.uuid4().hex
    con.execute("""INSERT INTO cards (id,entry_id,subject,card_type,front,back,hints,due_date,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (ident, entry_id, subject, card_type, front, back, hints, localday(), utcnow()))
    return ident


class CardIn(BaseModel):
    entry_id: Optional[str] = None
    subject: str
    card_type: str = "recall"
    front: str = Field(min_length=1)
    back: str = Field(min_length=1)
    hints: str = ""


@app.post("/api/cards", dependencies=[Depends(require_auth)])
def create_card(data: CardIn):
    with db() as con:
        ident = add_card(con, data.subject, data.front, data.back, data.hints, data.card_type, data.entry_id)
        return dict(con.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone())


@app.get("/api/cards", dependencies=[Depends(require_auth)])
def get_cards(subject: str = "", due_only: bool = False, limit: int = 500, kinds: str = "", review_group: str = ""):
    q = "SELECT c.*, e.title AS entry_title, e.attachment_ids, e.question AS entry_question, e.kind AS entry_kind, e.content AS entry_content, e.answer AS entry_answer, e.analysis AS entry_analysis, e.source AS entry_source, e.article_title, e.phrases, e.extra_meanings, e.rare_meanings, e.review_notes AS entry_review_notes FROM cards c LEFT JOIN entries e ON c.entry_id=e.id WHERE c.suspended=0"
    a = []
    if subject:
        q += " AND c.subject=?"
        a.append(subject)
    if kinds:
        selected = [value for value in kinds.split(',') if value]
        if not selected or any(value not in ALLOWED_KINDS for value in selected): raise HTTPException(422, '无效的复习分类')
        q += " AND COALESCE(e.kind,CASE WHEN c.subject='english' THEN 'vocab' ELSE 'note' END) IN ("+','.join('?' for _ in selected)+')'
        a.extend(selected)
    if review_group:
        if subject != 'math' or review_group not in {'knowledge','problems'}: raise HTTPException(422, '数学复习分类无效')
        q += " AND " + ("(e.kind='problem' OR c.card_type='redo')" if review_group=='problems' else "(COALESCE(e.kind,'')!='problem' AND c.card_type!='redo')")
    if due_only:
        q += " AND c.due_date<=?"
        a.append(localday())
    q += " ORDER BY c.due_date ASC, c.created_at ASC, c.rowid ASC LIMIT ?"
    a.append(min(max(1,limit),2000))
    with db() as con:
        return [dict(x) for x in con.execute(q, a)]


@app.delete("/api/cards/{ident}", dependencies=[Depends(require_auth)])
def delete_card(ident: str):
    with db() as con:
        con.execute("DELETE FROM cards WHERE id=?", (ident,))
    return {"ok": True}


class ReviewIn(BaseModel):
    rating: str
    typed_attempt: str = ""
    mode: str = "recall"


@app.post("/api/cards/{ident}/review", dependencies=[Depends(require_auth)])
def review_card(ident: str, data: ReviewIn):
    result_status = data.rating if data.rating in {'needs_review','mastered'} else ''
    rating = {'needs_review':'again','mastered':'easy'}.get(data.rating,data.rating)
    if rating not in RATINGS or data.mode not in {'recall','english_screening','math_problem','math_knowledge'}:
        raise HTTPException(422, '无效的复习评价或模式')
    today = dt.date.fromisoformat(localday())
    with db() as con:
        row = con.execute("SELECT * FROM cards WHERE id=?", (ident,)).fetchone()
        if not row:
            raise HTTPException(404, "卡片不存在")
        if (result_status or data.mode.startswith('math_')) and row['subject']!='math': raise HTTPException(422,'数学状态只能用于数学卡片')
        if data.mode=='english_screening' and row['subject']!='english': raise HTTPException(422,'快速筛查只能用于英语')
        old = row["interval_days"]
        reps = row["reps"]
        lapses = row["lapses"]
        ease = row["ease"]
        if rating == "again":
            interval = 0
            ease = max(1.3, ease - .20)
            reps = 0
            lapses += 1
        elif rating == "hard":
            interval = 1 if old < 1 else max(1, round(old * 1.2))
            ease = max(1.3, ease - .15)
            reps += 1
        elif rating == "good":
            interval = 1 if old == 0 else (3 if old == 1 else max(old + 1, round(old * ease)))
            reps += 1
        else:
            interval = 3 if old == 0 else max(old + 2, round(old * ease * 1.35))
            ease = min(3.2, ease + .12)
            reps += 1
        due_date = (today + dt.timedelta(days=interval)).isoformat()
        # 'again' returns on the same day and stays in the due queue, intentionally.
        con.execute("""UPDATE cards SET interval_days=?,ease=?,reps=?,lapses=?,last_rating=?,last_reviewed_at=?,due_date=? WHERE id=?""",
                    (interval, ease, reps, lapses, rating, utcnow(), due_date, ident))
        con.execute("""INSERT INTO reviews(id,card_id,reviewed_at,review_day,rating,typed_attempt,previous_interval,next_interval,next_due_date)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (uuid.uuid4().hex, ident, utcnow(), today.isoformat(), rating,
                     data.typed_attempt[:3000], old, interval, due_date))
        mastery = ('mastered' if rating=='easy' or (rating=='good' and reps>=3 and lapses<=1) else 'weak' if rating=='again' else 'learning') if row['subject'] in {'english','math'} else ''
        con.execute('UPDATE cards SET mastery_status=? WHERE id=?',(mastery,ident))
        con.execute('UPDATE reviews SET review_mode=?,result_status=? WHERE id=(SELECT id FROM reviews WHERE card_id=? ORDER BY rowid DESC LIMIT 1)',(data.mode,result_status,ident))
        return {"ok": True, "due_date": due_date, "interval_days": interval, "reps": reps, "lapses": lapses, "mastery_status":mastery}


class TaskIn(BaseModel):
    title: str = Field(min_length=1)
    subject: str = ""
    due_date: str
    notes: str = ""
    done: bool = False


@app.get("/api/tasks", dependencies=[Depends(require_auth)])
def get_tasks(start: str = "", end: str = ""):
    query = "SELECT * FROM tasks WHERE 1=1"
    a = []
    if start:
        query += " AND due_date>=?"
        a.append(valid_day(start))
    if end:
        query += " AND due_date<=?"
        a.append(valid_day(end))
    query += " ORDER BY due_date ASC, done ASC, created_at DESC"
    with db() as con:
        return [dict(x) for x in con.execute(query, a)]


@app.post("/api/tasks", dependencies=[Depends(require_auth)])
def create_task(data: TaskIn):
    day = valid_day(data.due_date)
    ident = uuid.uuid4().hex
    with db() as con:
        con.execute("INSERT INTO tasks(id,title,subject,due_date,notes,done,completed_at,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (ident, data.title, data.subject, day, data.notes, int(data.done), utcnow() if data.done else None, utcnow()))
        sync_auto_daily(con, day)
        return dict(con.execute("SELECT * FROM tasks WHERE id=?", (ident,)).fetchone())


class TaskPatch(BaseModel):
    done: Optional[bool] = None
    title: Optional[str] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None
    subject: Optional[str] = None


@app.patch("/api/tasks/{ident}", dependencies=[Depends(require_auth)])
def patch_task(ident: str, data: TaskPatch):
    values = data.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(422, "没有可更新的字段")
    if "done" in values:
        values["completed_at"] = utcnow() if values["done"] else None
        values["done"] = int(values["done"])
    if "due_date" in values:
        values["due_date"] = valid_day(values["due_date"])
    if "title" in values and not values["title"].strip():
        raise HTTPException(422, "任务标题不能为空")
    with db() as con:
        old = con.execute("SELECT due_date FROM tasks WHERE id=?", (ident,)).fetchone()
        con.execute("UPDATE tasks SET " + ", ".join(k + "=?" for k in values) + " WHERE id=?", [*values.values(), ident])
        row = con.execute("SELECT * FROM tasks WHERE id=?", (ident,)).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在")
        for affected in {old["due_date"], row["due_date"]}:
            sync_auto_daily(con, affected)
        return dict(row)


@app.delete("/api/tasks/{ident}", dependencies=[Depends(require_auth)])
def delete_task(ident: str):
    with db() as con:
        old = con.execute("SELECT due_date FROM tasks WHERE id=?", (ident,)).fetchone()
        con.execute("DELETE FROM tasks WHERE id=?", (ident,))
        if old:
            sync_auto_daily(con, old["due_date"])
    return {"ok": True}


class DailyIn(BaseModel):
    mood: str = ""
    completion_level: int = Field(default=0, ge=0, le=4)
    checked: bool = False
    win: str = Field(default="", max_length=20000)
    obstacle: str = Field(default="", max_length=20000)
    tomorrow: str = Field(default="", max_length=20000)
    reflection: str = Field(default="", max_length=20000)
    mood_mode: Optional[str] = None
    auto_metrics: Optional[bool] = None


def task_metrics(total, completed):
    return {
        "task_count": total, "completed_tasks": completed,
        "completion_percent": round(100 * completed / total) if total else None,
        "completion_level": min(4, int(4 * completed / total + .5)) if total else 0,
        "checked": bool(total and completed == total),
        "workload": "未安排" if total == 0 else "少量" if total <= 2 else "适中" if total <= 5 else "较多",
    }


def infer_mood(text):
    """Conservative text cues, not a model or a diagnosis. Length never affects mood."""
    import re
    # Ignore next-day plans and hypothetical wishes; do not score negated emotions.
    clauses = re.split(r"[，。！？；\n]|但是|不过|但", text)
    groups = {
        "great": ("非常开心", "特别开心", "很开心", "非常高兴", "特别高兴", "状态很好", "状态非常好", "太开心", "😄", "😁", "🥳"),
        "good": ("开心", "高兴", "心情不错", "心情很好", "还不错", "挺好", "挺不错", "满意", "轻松", "放松", "踏实", "有成就感", "🙂", "😊"),
        "neutral": ("平静", "心情一般", "状态一般", "还行", "没什么感觉", "普通的一天", "😐"),
        "bad": ("不开心", "心情不好", "状态不好", "不太好", "低落", "烦躁", "焦虑", "郁闷", "沮丧", "疲惫", "好累", "很累", "有点累", "难过", "失落", "烦恼", "😞", "😔", "😟"),
        "sad": ("很难过", "非常难过", "特别难过", "崩溃", "想哭", "哭了", "大哭", "😭", "😢"),
    }
    hits = {m: [] for m in groups}
    cues = sorted(((cue, mood) for mood, words in groups.items() for cue in words), key=lambda x: -len(x[0]))
    for clause in clauses:
        if re.match(r"\s*(明天|后天|希望|但愿|如果|要是|争取明天|期待明天)", clause):
            continue
        occupied = set()
        for cue, mood in cues:
            for match in re.finditer(re.escape(cue), clause):
                span = set(range(match.start(), match.end()))
                if span & occupied:
                    continue
                occupied |= span
                before = clause[max(0, match.start() - 5):match.start()]
                # e.g. 不开心 is negative, but 并不开心/没有不开心 must not reverse twice.
                if re.search(r"(不是|并非|没有|不再|不太|并不|不|没)(很|太|特别|非常|那么|这么|觉得|感到)?$", before):
                    if mood in {"great", "good"}:
                        hits["bad"].append("不" + cue)
                    continue
                hits[mood].append(cue)
    positive = hits['great'] or hits['good']
    negative = hits['sad'] or hits['bad']
    if positive and negative:
        return "neutral", "文字里同时有积极和低落的表达，暂记为感受交织"
    for mood in ("sad", "bad", "great", "good", "neutral"):
        if hits[mood]:
            return mood, "参考了文字中的“" + "、".join(dict.fromkeys(hits[mood])) + "”"
    return "", "暂未读到明确的心情表达，先不判断"


def reflection_text(data):
    return "\n".join(data.get(k, "") or "" for k in ("reflection", "win", "obstacle"))


def daily_summary(record, total, completed):
    record = dict(record) if record else {}
    result = task_metrics(total, completed)
    automatic = bool(record.get("auto_metrics", not record))
    if record and not automatic:
        result["checked"] = bool(record.get("checked"))
        result["completion_level"] = record.get("completion_level", 0)
    result.update({
        "auto_metrics": automatic, "mood": record.get("mood", ""),
        "mood_mode": record.get("mood_mode", "auto"),
        "mood_basis": record.get("mood_basis", "") or ("由你记录的心情" if record.get("mood") else "写下今天的状态后自动参考"),
        "reflection_chars": sum(not c.isspace() for c in reflection_text(record)),
    })
    return result


def sync_auto_daily(con, day):
    row = con.execute("SELECT COUNT(*) total, COALESCE(SUM(done),0) completed FROM tasks WHERE due_date=?", (day,)).fetchone()
    metrics = task_metrics(row['total'], row['completed'])
    con.execute("UPDATE daily SET completion_level=?,checked=? WHERE day=? AND auto_metrics=1",
                (metrics['completion_level'], int(metrics['checked']), day))


def prepare_daily(data, total, completed):
    values = data.model_dump(exclude={"mood_mode", "auto_metrics"})
    # Preserve the old API's explicit manual values; new reflection-only submissions default to automatic.
    mode = data.mood_mode or ("manual" if "mood" in data.model_fields_set else "auto")
    automatic = data.auto_metrics if data.auto_metrics is not None else not bool({"checked", "completion_level"} & data.model_fields_set)
    if mode not in {"auto", "manual"} or data.mood not in {"", "great", "good", "neutral", "bad", "sad"}:
        raise HTTPException(422, "心情或记录方式无效")
    values.update(mood_mode=mode, auto_metrics=int(automatic))
    if mode == 'auto':
        values['mood'], values['mood_basis'] = infer_mood(reflection_text(values))
    else:
        values['mood_basis'] = "由你修正的心情" if data.mood else "你选择了不记录心情"
    values['reflection_chars'] = sum(not c.isspace() for c in reflection_text(values))
    if automatic:
        metrics = task_metrics(total, completed)
        values.update(completion_level=metrics['completion_level'], checked=int(metrics['checked']))
    else:
        values['checked'] = int(data.checked)
    return values


@app.post("/api/daily/{day}/preview", dependencies=[Depends(require_auth)])
def preview_day(day: str, data: DailyIn):
    day = valid_day(day)
    with db() as con:
        counts = con.execute("SELECT COUNT(*) total, COALESCE(SUM(done),0) completed FROM tasks WHERE due_date=?", (day,)).fetchone()
    values = prepare_daily(data, counts['total'], counts['completed'])
    return daily_summary(values, counts['total'], counts['completed'])


@app.put("/api/daily/{day}", dependencies=[Depends(require_auth)])
def save_day(day: str, data: DailyIn):
    day = valid_day(day)
    with db() as con:
        counts = con.execute("SELECT COUNT(*) total, COALESCE(SUM(done),0) completed FROM tasks WHERE due_date=?", (day,)).fetchone()
        values = prepare_daily(data, counts['total'], counts['completed'])
        values.update(day=day, updated_at=utcnow())
        columns = list(values)
        con.execute("INSERT INTO daily (" + ','.join(columns) + ") VALUES (" + ','.join('?' for _ in columns) + ") ON CONFLICT(day) DO UPDATE SET " + ','.join(k+'=excluded.'+k for k in columns if k!='day'), list(values.values()))
        record = dict(con.execute("SELECT * FROM daily WHERE day=?", (day,)).fetchone())
        return {**record, "summary": daily_summary(record, counts['total'], counts['completed'])}


@app.get("/api/daily/{day}", dependencies=[Depends(require_auth)])
def get_day(day: str):
    day = valid_day(day)
    with db() as con:
        row = con.execute("SELECT * FROM daily WHERE day=?", (day,)).fetchone()
        tasks = [dict(x) for x in con.execute("SELECT * FROM tasks WHERE due_date=? ORDER BY done,created_at DESC", (day,))]
        count = con.execute("SELECT COUNT(*) FROM reviews WHERE review_day=?", (day,)).fetchone()[0]
        # created_at is UTC: use the configured local timezone for day boundaries.
        from zoneinfo import ZoneInfo
        start = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), ZoneInfo(os.getenv('TIMEZONE', 'Asia/Shanghai')))
        end = start + dt.timedelta(days=1)
        new_count = con.execute("SELECT COUNT(*) FROM entries WHERE created_at>=? AND created_at<?", (start.astimezone(dt.timezone.utc).isoformat(timespec='seconds'), end.astimezone(dt.timezone.utc).isoformat(timespec='seconds'))).fetchone()[0]
        return {"record": dict(row) if row else None, "tasks": tasks, "reviews": count, "entries_created": new_count,
                "summary": daily_summary(row, len(tasks), sum(x['done'] for x in tasks))}

@app.get("/api/calendar", dependencies=[Depends(require_auth)])
def calendar(month: str):
    try:
        year, mm = [int(x) for x in month.split("-")]
        assert 2000 <= year <= 2100 and 1 <= mm <= 12
        first = dt.date(year, mm, 1)
    except (ValueError, AssertionError):
        raise HTTPException(422, "月份必须为 YYYY-MM")
    last = (dt.date(year+1,1,1) if mm == 12 else dt.date(year,mm+1,1)) - dt.timedelta(days=1)
    a, b = first.isoformat(), last.isoformat()
    with db() as con:
        daily = {x["day"]: dict(x) for x in con.execute("SELECT * FROM daily WHERE day BETWEEN ? AND ?", (a,b))}
        tasks = {x["due_date"]: dict(x) for x in con.execute("SELECT due_date, COUNT(*) n, SUM(done) done FROM tasks WHERE due_date BETWEEN ? AND ? GROUP BY due_date", (a,b))}
        reviews = {x["review_day"]: x["n"] for x in con.execute("SELECT review_day,COUNT(*) n FROM reviews WHERE review_day BETWEEN ? AND ? GROUP BY review_day", (a,b))}
        output = []
        for i in range((last-first).days+1):
            day = (first+dt.timedelta(days=i)).isoformat()
            t = tasks.get(day, {"n": 0, "done": 0})
            output.append({"day":day, "record":daily.get(day), "tasks":t, "reviews":reviews.get(day,0), "summary":daily_summary(daily.get(day), t["n"], t["done"])})
        return output


class ExamIn(BaseModel):
    subject: str
    title: str = Field(min_length=1)
    exam_date: str
    score: Optional[float] = None
    max_score: float = Field(default=150, gt=0)
    minutes: Optional[int] = None
    independent: bool = True
    mistakes: str = ""
    notes: str = ""


@app.get("/api/exams", dependencies=[Depends(require_auth)])
def get_exams(subject: str = ""):
    with db() as con:
        if subject:
            return [dict(x) for x in con.execute("SELECT * FROM exams WHERE subject=? ORDER BY exam_date DESC", (subject,))]
        return [dict(x) for x in con.execute("SELECT * FROM exams ORDER BY exam_date DESC")]


@app.post("/api/exams", dependencies=[Depends(require_auth)])
def create_exam(data: ExamIn):
    if data.subject not in ALLOWED_SUBJECTS:
        raise HTTPException(422, "无效学科")
    valid_day(data.exam_date)
    ident = uuid.uuid4().hex
    with db() as con:
        con.execute("""INSERT INTO exams(id,subject,title,exam_date,score,max_score,minutes,independent,mistakes,notes,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (ident,data.subject,data.title,data.exam_date,data.score,data.max_score,data.minutes,int(data.independent),data.mistakes,data.notes,utcnow()))
        return dict(con.execute("SELECT * FROM exams WHERE id=?", (ident,)).fetchone())


@app.delete("/api/exams/{ident}", dependencies=[Depends(require_auth)])
def delete_exam(ident: str):
    with db() as con:
        con.execute("DELETE FROM exams WHERE id=?", (ident,))
    return {"ok": True}


@app.get("/api/dashboard", dependencies=[Depends(require_auth)])
def dashboard():
    today = localday()
    week = (dt.date.fromisoformat(today)-dt.timedelta(days=6)).isoformat()
    with db() as con:
        due = con.execute("SELECT COUNT(*) FROM cards WHERE due_date<=? AND suspended=0", (today,)).fetchone()[0]
        total = con.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        mastered = con.execute("SELECT COUNT(*) FROM cards WHERE (mastery_status='mastered' OR (mastery_status='' AND reps>=3 AND lapses<=1)) AND suspended=0").fetchone()[0]
        cards = con.execute("SELECT COUNT(*) FROM cards WHERE suspended=0").fetchone()[0]
        reviews_today = con.execute("SELECT COUNT(*) FROM reviews WHERE review_day=?", (today,)).fetchone()[0]
        weak = [dict(x) for x in con.execute("""SELECT c.id,c.front,c.subject,c.lapses,c.last_rating,c.due_date,e.title
            FROM cards c LEFT JOIN entries e ON e.id=c.entry_id
            WHERE c.suspended=0 AND c.mastery_status!='mastered' AND (c.lapses>0 OR c.last_rating IN ('again','hard'))
            ORDER BY c.lapses DESC,c.due_date ASC LIMIT 8""")]
        tasks = [dict(x) for x in con.execute("SELECT * FROM tasks WHERE due_date<=? AND done=0 ORDER BY due_date ASC LIMIT 30",(today,))]
        day_data = con.execute("SELECT * FROM daily WHERE day=?", (today,)).fetchone()
        recent = [dict(x) for x in con.execute("""SELECT review_day day, COUNT(*) total,
            SUM(CASE WHEN rating IN ('good','easy') THEN 1 ELSE 0 END) successful
            FROM reviews WHERE review_day>=? GROUP BY review_day ORDER BY review_day""", (week,))]
        by_subject = [dict(x) for x in con.execute("SELECT subject,COUNT(*) total FROM entries GROUP BY subject")]
        due_by_subject = [dict(x) for x in con.execute("SELECT subject,COUNT(*) total FROM cards WHERE due_date<=? AND suspended=0 GROUP BY subject", (today,))]
        overdue = con.execute("SELECT COUNT(*) FROM cards WHERE due_date<? AND suspended=0", (today,)).fetchone()[0]
        today_tasks = con.execute("SELECT COUNT(*) total, COALESCE(SUM(done),0) completed FROM tasks WHERE due_date=?", (today,)).fetchone()
        redo_due = con.execute("SELECT COUNT(*) FROM cards WHERE card_type='redo' AND suspended=0 AND due_date<=?", (today,)).fetchone()[0]
        return {"today_summary": daily_summary(day_data, today_tasks["total"], today_tasks["completed"]), "today_tasks": dict(today_tasks), "redo_due": redo_due, "today":today, "exam_day": EXAM_DAY, "due":due, "overdue":overdue, "knowledge_count":total,
                "mastered":mastered, "card_total":cards, "reviews_today":reviews_today, "tasks":tasks,
                "today_record":dict(day_data) if day_data else None, "weak":weak,
                "recent_reviews":recent,"by_subject":by_subject,"due_by_subject":due_by_subject}


@app.get("/api/analytics", dependencies=[Depends(require_auth)])
def analytics():
    cutoff = (dt.date.fromisoformat(localday())-dt.timedelta(days=29)).isoformat()
    with db() as con:
        reviews = [dict(x) for x in con.execute("""SELECT review_day day,COUNT(*) n,
            SUM(CASE WHEN rating IN ('good','easy') THEN 1 ELSE 0 END) correct FROM reviews
            WHERE review_day>=? GROUP BY review_day ORDER BY review_day""", (cutoff,))]
        exams = [dict(x) for x in con.execute("SELECT * FROM exams ORDER BY exam_date ASC")]
        task_progress = [dict(x) for x in con.execute("""SELECT due_date day, COUNT(*) total, SUM(done) completed
            FROM tasks WHERE due_date>=? GROUP BY due_date ORDER BY due_date""", (cutoff,))]
        weak = [dict(x) for x in con.execute("""SELECT c.id,c.subject,c.front,c.lapses,c.reps,c.last_rating,c.due_date,e.title
          FROM cards c LEFT JOIN entries e ON c.entry_id=e.id WHERE c.suspended=0 AND c.mastery_status!='mastered'
          ORDER BY c.lapses DESC, CASE WHEN c.last_rating='again' THEN 0 ELSE 1 END, c.due_date ASC LIMIT 20""")]
        by_subject = [dict(x) for x in con.execute("SELECT subject, COUNT(*) total, SUM(CASE WHEN mastery_status='mastered' OR (mastery_status='' AND reps>=3 AND lapses<=1) THEN 1 ELSE 0 END) mastered FROM cards WHERE suspended=0 GROUP BY subject")]
        return {"by_subject":by_subject, "reviews":reviews, "exams":exams, "weak":weak, "task_progress":task_progress}


MAX_UPLOAD = 12 * 1024 * 1024
MIMES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif", "application/pdf": ".pdf"}


@app.post("/api/upload", dependencies=[Depends(require_auth)])
async def upload(file: UploadFile = File(...)):
    mime = file.content_type or ""
    if mime not in MIMES:
        raise HTTPException(415, "仅支持 JPG、PNG、WEBP、GIF、PDF 文件")
    content = await file.read(MAX_UPLOAD+1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(413, "文件大小不得超过12MB")
    # Validate file signatures instead of trusting browser-supplied MIME.
    signatures = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8", "image/webp": b"RIFF", "image/gif": b"GIF8", "application/pdf": b"%PDF"}
    if not content.startswith(signatures[mime]) or (mime == "image/webp" and content[8:12] != b"WEBP"):
        raise HTTPException(415, "文件内容与所选类型不符")
    ident = uuid.uuid4().hex
    saved = ident + MIMES[mime]
    (UPLOAD_DIR / saved).write_bytes(content)
    with db() as con:
        con.execute("INSERT INTO uploads(id,filename,mime,saved_name,created_at) VALUES (?,?,?,?,?)",
                    (ident, (file.filename or "file")[:250], mime, saved, utcnow()))
    return {"id":ident,"url":f"/api/uploads/{ident}","name":file.filename,"mime":mime}


@app.get("/api/uploads/{ident}", dependencies=[Depends(require_auth)])
def view_upload(ident: str):
    with db() as con:
        row = con.execute("SELECT * FROM uploads WHERE id=?", (ident,)).fetchone()
    if not row:
        raise HTTPException(404, "附件不存在")
    path = UPLOAD_DIR / row["saved_name"]
    if not path.is_file():
        raise HTTPException(404, "附件文件不存在")
    return FileResponse(path, media_type=row["mime"], headers={"X-Content-Type-Options":"nosniff", "Content-Security-Policy":"default-src 'none'; sandbox"}, content_disposition_type="inline")


@app.post("/api/import", dependencies=[Depends(require_auth)])
async def import_file(subject: str = Form(...), kind: str = Form("note"), file: UploadFile = File(...)):
    if subject not in ALLOWED_SUBJECTS or kind not in ALLOWED_KINDS:
        raise HTTPException(422, "学科或知识类型无效")
    raw = await file.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4*1024*1024:
        raise HTTPException(413, "单次导入文件不能超过4MB")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "请上传 UTF-8 格式的 Markdown 或 CSV")
    name = file.filename or ""
    count = 0
    with db() as con:
        if name.lower().endswith((".md", ".markdown", ".txt")):
            title = Path(name).stem or "导入笔记"
            insert_entry(con, EntryIn(subject=subject, kind=kind, title=title, content=content, source="Markdown 导入"))
            count = 1
        elif name.lower().endswith(".csv"):
            try:
                rows = list(csv.DictReader(io.StringIO(content)))
            except csv.Error:
                raise HTTPException(422, "CSV 格式错误")
            if len(rows)>2000:
                raise HTTPException(422, "每次最多导入2000条")
            for row in rows:
                title = (row.get("title") or row.get("标题") or row.get("word") or row.get("单词") or row.get("front") or row.get("正面") or "").strip()
                if not title:
                    continue
                question = row.get("front") or row.get("正面") or row.get("question") or ""
                answer = row.get("back") or row.get("背面") or row.get("answer") or row.get("释义") or ""
                entry = EntryIn(subject=subject,kind=kind,title=title,chapter=row.get("chapter", ""),
                                content=row.get("content") or row.get("正文") or "",question=question,
                                answer=answer,source=row.get("source", "CSV 导入"),
                                tags=[x.strip() for x in (row.get("tags") or "").split(",") if x.strip()],
                                make_card=bool(question and answer))
                insert_entry(con, entry)
                count += 1
        else:
            raise HTTPException(415, "请选择 .md、.txt 或 .csv 文件")
    return {"ok":True,"imported":count}


@app.get("/api/export", dependencies=[Depends(require_auth)])
def export_backup():
    # SQLite online backup is consistent even in WAL mode.
    stream = io.BytesIO()
    with tempfile.TemporaryDirectory() as folder:
        snapshot = Path(folder) / "study.sqlite3"
        src = sqlite3.connect(DB_PATH)
        target = sqlite3.connect(snapshot)
        src.backup(target)
        target.close()
        src.close()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot, "study.sqlite3")
            for path in UPLOAD_DIR.iterdir():
                if path.is_file():
                    z.write(path, "uploads/" + path.name)
            z.writestr("README.txt", "2027考研工作台备份：包含 SQLite 数据库及上传的附件。保管好此备份，里面有个人学习资料。\n")
    stream.seek(0)
    return StreamingResponse(stream, media_type="application/zip", headers={"Content-Disposition":f'attachment; filename="kaoyan-backup-{localday()}.zip"'})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/app.css")
def css():
    return FileResponse(ROOT / "static" / "app.css", media_type="text/css")


@app.get("/app.js")
def js():
    return FileResponse(ROOT / "static" / "app.js", media_type="application/javascript")

app.mount("/vendor", StaticFiles(directory=ROOT / "static" / "vendor"), name="vendor")

@app.get("/api/cards/{ident}/history", dependencies=[Depends(require_auth)])
def review_history(ident: str):
    with db() as con:
        return [dict(x) for x in con.execute("SELECT * FROM reviews WHERE card_id=? ORDER BY reviewed_at DESC,rowid DESC", (ident,))]

class ReviewPreferencesIn(BaseModel):
    last_subject: str = 'english'
    english_kinds: list[str] = Field(default_factory=lambda:['vocab'])
    english_mode: str = 'review'
    english_sections: list[str] = Field(default_factory=lambda:['source','phrases','extra_meanings','rare_meanings','content','notes'])
    english_shortcut: str = 'Enter'
    math_group: str = 'knowledge'


def validate_review_preferences(data):
    if data.last_subject not in ALLOWED_SUBJECTS or data.english_mode not in {'review','screen'} or data.math_group not in {'knowledge','problems'}:
        raise HTTPException(422,'复习设置无效')
    if set(data.english_kinds)-ALLOWED_KINDS or set(data.english_sections)-{'source','phrases','extra_meanings','rare_meanings','content','notes'}:
        raise HTTPException(422,'复习分类或显示部分无效')
    if data.english_shortcut not in {'Enter','Space','ArrowRight','ArrowDown'} and not (len(data.english_shortcut)==1 and data.english_shortcut.isascii() and data.english_shortcut.isalnum()):
        raise HTTPException(422,'快捷键可用Enter、Space、ArrowRight、ArrowDown或单个字母/数字')


@app.get('/api/review/preferences',dependencies=[Depends(require_auth)])
def get_review_preferences():
    with db() as con:row=con.execute('SELECT value FROM review_preferences WHERE username=?',(ADMIN_USERNAME,)).fetchone()
    return ReviewPreferencesIn(**decode(row['value'],{})).model_dump() if row else ReviewPreferencesIn().model_dump()


@app.put('/api/review/preferences',dependencies=[Depends(require_auth)])
def save_review_preferences(data: ReviewPreferencesIn):
    validate_review_preferences(data)
    with db() as con:con.execute('INSERT INTO review_preferences VALUES(?,?,?) ON CONFLICT(username) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',(ADMIN_USERNAME,encode(data.model_dump()),utcnow()))
    return data.model_dump()


@app.get('/api/review/session',dependencies=[Depends(require_auth)])
def review_session(subject: str = '',due_only: bool = True):
    preferences=get_review_preferences()
    selected=subject or preferences['last_subject']
    if selected not in ALLOWED_SUBJECTS:raise HTTPException(422,'请选择四科之一')
    kinds=','.join(preferences['english_kinds']) if selected=='english' else ''
    queue=[] if selected=='english' and not kinds else get_cards(subject=selected,due_only=due_only,limit=2000,kinds=kinds,review_group=preferences['math_group'] if selected=='math' else '')
    return {'subject':selected,'preferences':preferences,'cards':queue}


class ReviewNotesIn(BaseModel):
    notes: str = Field(default='',max_length=20000)


@app.patch('/api/cards/{ident}/notes',dependencies=[Depends(require_auth)])
def save_review_notes(ident: str,data: ReviewNotesIn):
    with db() as con:
        row=con.execute('SELECT entry_id FROM cards WHERE id=?',(ident,)).fetchone()
        if not row:raise HTTPException(404,'卡片不存在')
        if row['entry_id']:con.execute('UPDATE entries SET review_notes=?,updated_at=? WHERE id=?',(data.notes,utcnow(),row['entry_id']))
        else:con.execute('UPDATE cards SET review_notes=? WHERE id=?',(data.notes,ident))
    return {'ok':True,'notes':data.notes,'entry_id':row['entry_id']}


# Integration is enabled only with an explicit HTTPS public origin.
import sys as _sys
from integration import install as _install_integration
integration_bridge = _install_integration(app, _sys.modules[__name__])
