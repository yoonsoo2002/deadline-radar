"""LLM 없이 규칙으로 마감 추출 (순수 로직).

LLM 키가 없거나 호출이 실패해도 서비스가 계속 동작하게 하는 대체 동작이다.
날짜 표현이 있는 줄마다, 날짜 하나당 할 일 하나를 만든다.
"""
from __future__ import annotations

import re
from datetime import datetime

from app.dates import find_dates
from app.validate import MAX_TITLE, Task

_BULLET = re.compile(r"^[\s\-•*·○●▶►>]+")


def _title_from_line(line: str, date_texts: list[str]) -> str:
    title = line
    for text in date_texts:
        title = re.sub(re.escape(text) + r"\s*(까지)?", " ", title, count=1)
    title = _BULLET.sub("", title)
    title = re.sub(r"\s+", " ", title).strip(" :,~-")
    return title[:MAX_TITLE] if title else line.strip()[:MAX_TITLE]


def fallback_extract(text: str, now: datetime) -> list[Task]:
    tasks: list[Task] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matches = find_dates(line, now)
        if not matches:
            continue
        title = _title_from_line(line, [m.text for m in matches])
        for m in matches:
            warning = "weekday_mismatch" if m.weekday_mismatch else None
            tasks.append(Task(title=title, due=m.due, evidence=line, source="rule", warning=warning))
    return tasks
