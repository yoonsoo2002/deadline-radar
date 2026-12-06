"""SQLite 저장소: 사용자, 할 일, 운영 통계.

Docker 볼륨(/data)에 DB 파일을 두면 재배포해도 데이터가 남는다.
모든 할 일 조회·삭제는 user_id 조건을 건다(다른 사용자의 데이터 접근 차단).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.validate import Task, task_key

SCHEMA_VERSION = 2  # 2: users.session_version (로그아웃하면 예전 쿠키 무효)
PBKDF2_ROUNDS = 120_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_가-힣]{3,20}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    pw_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    norm_title TEXT NOT NULL,
    due TEXT NOT NULL,
    evidence TEXT NOT NULL,
    source TEXT NOT NULL,
    warning TEXT,
    UNIQUE(user_id, norm_title, due)
);
CREATE TABLE IF NOT EXISTS stats (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""
STAT_NAMES = ("llm_calls", "llm_failures", "discarded", "fallbacks", "extractions", "tasks_saved")


class UserError(ValueError):
    """사용자에게 보여 줄 수 있는 입력 오류."""


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)


class Storage:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as db:
            db.executescript(_SCHEMA)
            self._migrate(db)
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
            for name in STAT_NAMES:
                db.execute("INSERT OR IGNORE INTO stats(name, value) VALUES (?, 0)", (name,))

    @staticmethod
    def _migrate(db: sqlite3.Connection) -> None:
        """기존 DB(볼륨에 남아 있는 데이터)를 지우지 않고 새 구조로 올린다."""
        cols = {row[1] for row in db.execute("PRAGMA table_info(users)")}
        if "session_version" not in cols:
            db.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def _conn(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            yield db
            db.commit()
        finally:
            db.close()

    # 상태
    def ping(self) -> bool:
        try:
            with self._conn() as db:
                db.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def schema(self) -> int:
        with self._conn() as db:
            return int(db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0])

    def secret(self) -> str:
        """세션 서명용 비밀값. 처음 한 번 만들어 DB에 두므로 재배포해도 로그인이 유지된다."""
        with self._conn() as db:
            db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('session_secret', ?)", (os.urandom(32).hex(),))
            return db.execute("SELECT value FROM meta WHERE key='session_secret'").fetchone()[0]

    # 사용자
    def create_user(self, username: str, password: str) -> int:
        username = (username or "").strip()
        if not USERNAME_RE.match(username):
            raise UserError("아이디는 3~20자의 한글, 영문, 숫자, 밑줄만 쓸 수 있습니다.")
        if len(password or "") < 8:
            raise UserError("비밀번호는 8자 이상이어야 합니다.")
        salt = os.urandom(16)
        try:
            with self._conn() as db:
                cur = db.execute(
                    "INSERT INTO users(username, salt, pw_hash) VALUES (?, ?, ?)", (username, salt, _hash(password, salt))
                )
                return cur.lastrowid
        except sqlite3.IntegrityError:
            raise UserError("이미 있는 아이디입니다.") from None

    def authenticate(self, username: str, password: str) -> int | None:
        with self._conn() as db:
            row = db.execute("SELECT id, salt, pw_hash FROM users WHERE username=?", ((username or "").strip(),)).fetchone()
        if row is None:
            _hash(password or "", b"timing-equalizer")  # 없는 아이디도 같은 시간이 걸리게 해서 아이디 존재 여부를 숨긴다
            return None
        user_id, salt, pw_hash = row
        return user_id if hmac.compare_digest(_hash(password or "", salt), pw_hash) else None

    def username(self, user_id: int) -> str | None:
        with self._conn() as db:
            row = db.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
        return row[0] if row else None

    def session_version(self, user_id: int) -> int | None:
        with self._conn() as db:
            row = db.execute("SELECT session_version FROM users WHERE id=?", (user_id,)).fetchone()
        return row[0] if row else None

    def revoke_sessions(self, user_id: int) -> None:
        with self._conn() as db:
            db.execute("UPDATE users SET session_version = session_version + 1 WHERE id=?", (user_id,))

    # 할 일
    def add_tasks(self, user_id: int, tasks: list[Task]) -> int:
        saved = 0
        with self._conn() as db:
            for t in tasks:
                norm, due = task_key(t.title, t.due)
                cur = db.execute(
                    "INSERT OR IGNORE INTO tasks(user_id, title, norm_title, due, evidence, source, warning)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (user_id, t.title, norm, due.isoformat(), t.evidence, t.source, t.warning),
                )
                saved += cur.rowcount
        return saved

    def list_tasks(self, user_id: int) -> list[tuple[int, Task]]:
        with self._conn() as db:
            rows = db.execute(
                "SELECT id, title, due, evidence, source, warning FROM tasks WHERE user_id=? ORDER BY due, title",
                (user_id,),
            ).fetchall()
        return [
            (r[0], Task(title=r[1], due=datetime.fromisoformat(r[2]), evidence=r[3], source=r[4], warning=r[5]))
            for r in rows
        ]

    def delete_task(self, user_id: int, task_id: int) -> bool:
        with self._conn() as db:
            cur = db.execute("DELETE FROM tasks WHERE id=? AND user_id=?", (task_id, user_id))
            return cur.rowcount == 1

    # 운영 통계
    def record_extraction(self, llm_calls: int, llm_failures: int, discarded: int, fallback: bool, saved: int) -> None:
        delta = {
            "llm_calls": llm_calls,
            "llm_failures": llm_failures,
            "discarded": discarded,
            "fallbacks": int(fallback),
            "extractions": 1,
            "tasks_saved": saved,
        }
        with self._conn() as db:
            for name, value in delta.items():
                db.execute("UPDATE stats SET value = value + ? WHERE name=?", (value, name))

    def stats(self) -> dict[str, int]:
        with self._conn() as db:
            rows = dict(db.execute("SELECT name, value FROM stats").fetchall())
        return {name: rows.get(name, 0) for name in STAT_NAMES}
