"""저장·로그인·웹 흐름. 실제 LLM은 부르지 않고 가짜 post를 주입한다."""
import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.dates import KST
from app.llm import LLMClient, LLMError
from app.main import create_app
from tests.test_llm import GOOD, SOURCE, FakePost, chat

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)


def make_client(db_path, *replies, key="test-key-not-real", version="abc1234"):
    post = FakePost(*replies)
    llm = LLMClient(api_key=key, base_url="https://llm.example/v1", model="fake-model", post=post)
    app = create_app(db_path=str(db_path), llm=llm, clock=lambda: NOW, version=version, secret="test-secret")
    return TestClient(app), post


def signup(c, name="yoonsu", pw="password123"):
    return c.post("/signup", data={"username": name, "password": pw}, follow_redirects=False)


@pytest.fixture
def db(tmp_path):
    return tmp_path / "radar.db"


def test_health_reports_db_llm_and_version(db):
    c, _ = make_client(db)
    body = c.get("/health").json()
    assert body == {"status": "ok", "db": "ok", "llm": "enabled", "model": "fake-model", "schema": 2, "version": "abc1234"}


def test_health_reports_llm_disabled_without_key(db):
    c, _ = make_client(db, key="")
    assert c.get("/health").json()["llm"] == "disabled"


def test_home_requires_login(db):
    c, _ = make_client(db)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 200 and "로그인" in r.text and "공지 붙여 넣기" not in r.text


def test_signup_then_extract_shows_tasks_on_board(db):
    c, post = make_client(db, chat(json.dumps(GOOD)))
    assert signup(c).status_code == 303
    r = c.post("/extract", data={"text": SOURCE})
    assert r.status_code == 200
    assert "HW6 제출" in r.text and "KHUDA 발표자료 업로드" in r.text
    assert "D-3" in r.text
    assert len(post.calls) == 1


def test_duplicate_username_and_short_password_are_rejected(db):
    c, _ = make_client(db)
    signup(c)
    c.post("/logout")
    r = signup(c)
    assert r.status_code == 400 and "이미 있는" in r.text
    r = signup(c, name="other", pw="short")
    assert r.status_code == 400 and "8자" in r.text


def test_wrong_password_is_rejected(db):
    c, _ = make_client(db)
    signup(c)
    c.post("/logout")
    r = c.post("/login", data={"username": "yoonsu", "password": "wrong-password"}, follow_redirects=False)
    assert r.status_code == 401
    r = c.post("/login", data={"username": "yoonsu", "password": "password123"}, follow_redirects=False)
    assert r.status_code == 303


def test_users_only_see_and_delete_their_own_tasks(db):
    c, _ = make_client(db, chat(json.dumps(GOOD)))
    signup(c, "alice")
    c.post("/extract", data={"text": SOURCE})
    c.post("/logout")

    c2, _ = make_client(db)
    signup(c2, "bob")
    assert "HW6 제출" not in c2.get("/").text
    # bob이 alice의 할 일(id 1)을 지우려 해도 지워지지 않는다
    assert c2.post("/tasks/1/delete", follow_redirects=False).status_code == 404

    c3, _ = make_client(db)
    c3.post("/login", data={"username": "alice", "password": "password123"})
    assert "HW6 제출" in c3.get("/").text


def test_owner_can_delete_task(db):
    c, _ = make_client(db, chat(json.dumps(GOOD)))
    signup(c)
    c.post("/extract", data={"text": SOURCE})
    assert c.post("/tasks/1/delete", follow_redirects=False).status_code == 303
    assert "HW6 제출" not in c.get("/").text


def test_data_survives_restart_with_same_db_file(db):
    c, _ = make_client(db, chat(json.dumps(GOOD)))
    signup(c)
    c.post("/extract", data={"text": SOURCE})

    restarted, _ = make_client(db, version="newsha9")  # 재배포: 새 앱, 같은 DB 파일
    restarted.post("/login", data={"username": "yoonsu", "password": "password123"})
    assert "HW6 제출" in restarted.get("/").text
    assert restarted.get("/health").json()["version"] == "newsha9"


def test_llm_failure_still_works_and_is_counted(db):
    c, _ = make_client(db, LLMError("HTTP 402 credits depleted"))
    signup(c)
    r = c.post("/extract", data={"text": SOURCE})
    assert r.status_code == 200
    assert "규칙 기반" in r.text  # 대체 동작을 사용자에게 알린다
    stats = c.get("/stats").text
    assert "LLM 호출" in stats and "대체 동작" in stats
    assert c.get("/stats.json").json() == {
        "llm_calls": 1, "llm_failures": 1, "discarded": 0, "fallbacks": 1, "extractions": 1, "tasks_saved": 2,
    }


def test_discarded_items_are_counted_in_stats(db):
    reply = {"tasks": GOOD["tasks"] + [{"title": "환각", "due": "2026-12-25 23:59", "evidence": "12/25 파티"}]}
    c, _ = make_client(db, chat(json.dumps(reply)))
    signup(c)
    r = c.post("/extract", data={"text": SOURCE})
    assert "검증에서 버린 항목 1개" in r.text
    assert c.get("/stats.json").json()["discarded"] == 1


def test_calendar_download_requires_login_and_returns_ics(db):
    c, _ = make_client(db, chat(json.dumps(GOOD)))
    assert c.get("/calendar.ics", follow_redirects=False).status_code == 401
    signup(c)
    c.post("/extract", data={"text": SOURCE})
    r = c.get("/calendar.ics")
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.text.count("BEGIN:VEVENT") == 2


def test_empty_text_is_rejected(db):
    c, post = make_client(db)
    signup(c)
    r = c.post("/extract", data={"text": "   "})
    assert r.status_code == 400 and post.calls == []


def test_overlong_text_is_rejected_before_calling_llm(db):
    c, post = make_client(db)
    signup(c)
    r = c.post("/extract", data={"text": "가" * 20001})
    assert r.status_code == 413 and post.calls == []
