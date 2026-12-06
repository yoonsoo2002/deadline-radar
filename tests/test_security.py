"""보안 리뷰 반영 (docs/review.md S2~S6, S9). 실제 LLM은 부르지 않는다."""
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.dates import KST
from app.llm import LLMClient
from app.main import create_app
from tests.test_llm import GOOD, SOURCE, FakePost, chat


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 6, 22, 0, tzinfo=KST)

    def __call__(self):
        return self.now


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    post = FakePost(*[chat(json.dumps(GOOD)) for _ in range(50)])
    llm = LLMClient(api_key="test-key-not-real", base_url="https://llm.example/v1", model="fake", post=post)
    app = create_app(db_path=str(tmp_path / "radar.db"), llm=llm, clock=clock, version="abc", secret="s")
    return TestClient(app), clock, post


def signup(c, name="yoonsu", pw="password123"):
    return c.post("/signup", data={"username": name, "password": pw}, follow_redirects=False)


# S2: 요청 크기 제한은 로그인·폼 해석보다 먼저
def test_oversized_body_is_rejected_before_parsing(env):
    c, _, post = env
    r = c.post("/extract", content=b"text=" + b"a" * 200_000,
               headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413
    r = c.post("/login", content=b"username=a&password=" + b"a" * 200_000,
               headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413


# S3: 사용자별 추출 횟수 제한 (LLM 비용 보호)
def test_extract_is_rate_limited_per_user(env):
    c, clock, post = env
    signup(c)
    codes = [c.post("/extract", data={"text": SOURCE}).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
    clock.now += timedelta(minutes=10, seconds=1)
    assert c.post("/extract", data={"text": SOURCE}).status_code == 200


# S4: 로그인 무차별 대입 제한
def test_login_is_locked_after_repeated_failures(env):
    c, clock, _ = env
    signup(c)
    c.post("/logout")
    for _ in range(5):
        assert c.post("/login", data={"username": "yoonsu", "password": "wrong-pass"}).status_code == 401
    # 잠긴 동안에는 맞는 비밀번호도 막는다
    r = c.post("/login", data={"username": "yoonsu", "password": "password123"}, follow_redirects=False)
    assert r.status_code == 429
    clock.now += timedelta(minutes=15, seconds=1)
    r = c.post("/login", data={"username": "yoonsu", "password": "password123"}, follow_redirects=False)
    assert r.status_code == 303


# S5: 다른 사이트에서 보낸 POST(CSRF) 차단
def test_cross_site_post_is_rejected(env):
    c, _, _ = env
    r = c.post("/signup", data={"username": "evil", "password": "password123"},
               headers={"origin": "https://evil.example"}, follow_redirects=False)
    assert r.status_code == 403
    r = c.post("/signup", data={"username": "good", "password": "password123"},
               headers={"origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 303


def test_cross_site_referer_without_origin_is_rejected(env):
    c, _, _ = env
    signup(c)
    r = c.post("/logout", headers={"referer": "https://evil.example/page"}, follow_redirects=False)
    assert r.status_code == 403


# S6: 로그아웃하면 예전 쿠키도 무효
def test_old_cookie_is_invalid_after_logout(env):
    c, _, _ = env
    signup(c)
    old_cookie = c.cookies.get("session")
    c.post("/logout")
    c.cookies.set("session", old_cookie)
    assert "로그아웃" not in c.get("/").text


# S9: 운영 통계는 로그인한 사람만
def test_stats_require_login(env):
    c, _, _ = env
    assert c.get("/stats", follow_redirects=False).status_code in (302, 303, 401)
    assert c.get("/stats.json").status_code == 401
    signup(c)
    assert c.get("/stats.json").status_code == 200
