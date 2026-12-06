"""FastAPI 웹 앱: 화면, 로그인, 추출, 캘린더, 운영 현황, /health.

실행: uvicorn --factory app.main:app_from_env
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.board import build_board
from app.dates import KST
from app.ics import build_ics
from app.llm import LLMClient, extract_tasks
from app.storage import Storage, UserError

MAX_TEXT = 20_000
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
STATUS_LABEL = {"overdue": "지남", "urgent": "24시간 이내", "this_week": "이번 주", "later": "여유"}
FALLBACK_LABEL = {
    "no_key": "LLM 키가 없어",
    "call_failed": "LLM 호출이 실패해",
    "bad_json": "LLM 응답 형식이 두 번 틀려",
    "all_discarded": "LLM이 낸 항목이 모두 검증에서 버려져",
}


def create_app(
    db_path: str,
    llm: LLMClient | None,
    clock: Callable[[], datetime],
    version: str = "dev",
    secret: str | None = None,
) -> FastAPI:
    store = Storage(db_path)
    app = FastAPI(title="마감 레이더", docs_url=None, redoc_url=None)
    app.add_middleware(
        SessionMiddleware, secret_key=secret or store.secret(), same_site="lax", https_only=False, max_age=14 * 24 * 3600
    )

    def current_user(request: Request) -> int | None:
        uid = request.session.get("uid")
        if uid is None or store.username(uid) is None:
            return None
        return uid

    def render_home(request: Request, uid: int | None, status_code: int = 200, **ctx) -> HTMLResponse:
        now = clock()
        rows = []
        if uid is not None:
            ids = {}
            tasks = []
            for task_id, task in store.list_tasks(uid):
                ids[(task.title, task.due)] = task_id
                tasks.append(task)
            rows = [(ids[(r.task.title, r.task.due)], r) for r in build_board(tasks, now)]
        return TEMPLATES.TemplateResponse(
            request,
            "home.html",
            {
                "user": store.username(uid) if uid else None,
                "rows": rows,
                "labels": STATUS_LABEL,
                "now": now.astimezone(KST),
                "version": version,
                **ctx,
            },
            status_code=status_code,
        )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        return render_home(request, current_user(request))

    @app.post("/signup")
    def signup(request: Request, username: str = Form(""), password: str = Form("")):
        try:
            uid = store.create_user(username, password)
        except UserError as e:
            return render_home(request, None, status_code=400, error=str(e))
        request.session["uid"] = uid
        return RedirectResponse("/", status_code=303)

    @app.post("/login")
    def login(request: Request, username: str = Form(""), password: str = Form("")):
        uid = store.authenticate(username, password)
        if uid is None:
            return render_home(request, None, status_code=401, error="아이디 또는 비밀번호가 맞지 않습니다.")
        request.session["uid"] = uid
        return RedirectResponse("/", status_code=303)

    @app.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/", status_code=303)

    @app.post("/extract", response_class=HTMLResponse)
    def extract(request: Request, text: str = Form("")):
        uid = current_user(request)
        if uid is None:
            return RedirectResponse("/", status_code=303)
        if not text.strip():
            return render_home(request, uid, status_code=400, error="공지 글을 붙여 넣어 주세요.")
        if len(text) > MAX_TEXT:
            return render_home(request, uid, status_code=413, error=f"글이 너무 깁니다. {MAX_TEXT:,}자 이하로 나눠 넣어 주세요.")
        result = extract_tasks(text, clock(), llm)
        saved = store.add_tasks(uid, result.tasks)
        discarded = sum(result.discarded.values())
        store.record_extraction(result.llm_calls, result.llm_failures, discarded, result.used_fallback, saved)
        notice = {
            "found": len(result.tasks),
            "saved": saved,
            "discarded": discarded,
            "fallback": FALLBACK_LABEL.get(result.fallback_reason) if result.used_fallback else None,
        }
        return render_home(request, uid, notice=notice)

    @app.post("/tasks/{task_id}/delete")
    def delete(request: Request, task_id: int):
        uid = current_user(request)
        if uid is None or not store.delete_task(uid, task_id):
            return Response("not found", status_code=404)
        return RedirectResponse("/", status_code=303)

    @app.get("/calendar.ics")
    def calendar(request: Request):
        uid = current_user(request)
        if uid is None:
            return Response("login required", status_code=401)
        tasks = [t for _, t in store.list_tasks(uid)]
        return Response(
            build_ics(tasks, clock()),
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="deadlines.ics"'},
        )

    @app.get("/stats", response_class=HTMLResponse)
    def stats_page(request: Request):
        return TEMPLATES.TemplateResponse(
            request,
            "stats.html",
            {
                "stats": store.stats(),
                "health": health_body(),
                "user": store.username(current_user(request) or -1),
                "version": version,
            },
        )

    @app.get("/stats.json")
    def stats_json():
        return store.stats()

    def health_body() -> dict:
        db_ok = store.ping()
        return {
            "status": "ok" if db_ok else "error",
            "db": "ok" if db_ok else "error",
            "llm": "enabled" if (llm is not None and llm.enabled) else "disabled",
            "model": llm.model if llm is not None else None,
            "schema": store.schema() if db_ok else None,
            "version": version,
        }

    @app.get("/health")
    def health():
        body = health_body()
        return JSONResponse(body, status_code=200 if body["status"] == "ok" else 503)

    return app


def app_from_env() -> FastAPI:
    llm = LLMClient(
        api_key=os.environ.get("LLM_API_KEY"),
        base_url=os.environ.get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"),
        model=os.environ.get("LLM_MODEL", "gemini-2.5-flash"),
        timeout=float(os.environ.get("LLM_TIMEOUT", "30")),
    )
    return create_app(
        db_path=os.environ.get("DB_PATH", "/data/radar.db"),
        llm=llm,
        clock=lambda: datetime.now(KST),
        version=os.environ.get("APP_VERSION", "dev"),
    )
