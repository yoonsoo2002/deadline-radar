"""보안 장치: 요청 크기 제한, 다른 사이트 POST 차단, 횟수 제한 (보안 리뷰 S2~S5 반영)."""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Callable
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY = 128 * 1024  # 공지 1만 자(한글을 URL 인코딩하면 약 90KB)를 넉넉히 담는 크기


class BodySizeLimit:
    """Content-Length가 크거나, 실제로 받은 본문이 한도를 넘으면 413. 폼 해석과 로그인 확인보다 먼저 막는다."""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY):
        self.app, self.limit = app, limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        length = headers.get(b"content-length")
        if length is not None and length.isdigit() and int(length) > self.limit:
            return await PlainTextResponse("request body too large", status_code=413)(scope, receive, send)

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.limit:
                    raise _TooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _TooLarge:
            await PlainTextResponse("request body too large", status_code=413)(scope, receive, send)


class _TooLarge(Exception):
    pass


class SameOriginPost:
    """POST 요청의 Origin(없으면 Referer)이 이 서버가 아니면 403. 로그인 CSRF와 같은 PC의 다른 포트 앱을 막는다."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST":
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers") or []}
            claimed = headers.get("origin") or headers.get("referer")
            host = headers.get("host", "")
            if claimed and claimed != "null" and urlsplit(claimed).netloc != host:
                return await PlainTextResponse("cross-site request blocked", status_code=403)(scope, receive, send)
            if claimed == "null":
                return await PlainTextResponse("cross-site request blocked", status_code=403)(scope, receive, send)
        await self.app(scope, receive, send)


class RateLimiter:
    """window 동안 limit번까지 허용한다. 시각은 주입받은 clock으로 잰다."""

    def __init__(self, limit: int, window: timedelta, clock: Callable[[], datetime]):
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict[object, deque[datetime]] = defaultdict(deque)

    def _trim(self, key: object) -> deque[datetime]:
        hits = self._hits[key]
        cutoff = self.clock() - self.window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        return hits

    def blocked(self, key: object) -> bool:
        return len(self._trim(key)) >= self.limit

    def hit(self, key: object) -> None:
        self._trim(key).append(self.clock())

    def reset(self, key: object) -> None:
        self._hits.pop(key, None)
