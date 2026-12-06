"""LLM 없이 규칙으로 마감 추출 (순수 로직).

LLM 키가 없거나 호출이 실패해도 서비스가 계속 동작하게 하는 대체 동작이다.
날짜 표현이 있는 줄마다, 날짜 하나당 할 일 하나를 만든다.
- "12/1~12/12" 같은 기간은 끝 날짜 하나로 본다.
- "마감", "제출 기한"처럼 일반적인 제목은 바로 위의 날짜 없는 줄(제목 줄)을 앞에 붙인다.
- 시각 없는 "오늘"은 마감을 뜻하는 말(까지, 마감, 제출 등)이 있을 때만 마감으로 본다.
"""
from __future__ import annotations

import re
from datetime import datetime

from app.dates import DateMatch, find_dates
from app.validate import MAX_TITLE, Task

_BULLET = re.compile(r"^[\s\-•*·○●▶►>]+")
_RANGE_SEP = re.compile(r"^\s*(~|∼|〜|-|–|부터)\s*$")
_DEADLINE_WORDS = re.compile(r"까지|마감|제출|기한|due|deadline", re.I)
_GENERIC_TITLES = {"마감", "제출", "기한", "마감일", "제출 기한", "제출기한", "제출 마감", "마감 기한", "일정", "due", "deadline"}


def _clean(text: str) -> str:
    text = _BULLET.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" :,~-")


def _title_from_line(line: str, date_texts: list[str]) -> str:
    title = line
    for text in date_texts:
        title = re.sub(re.escape(text) + r"\s*(까지)?", " ", title, count=1)
    title = re.sub(r"\s*(~|∼|〜|부터)\s*", " ", title)
    title = _clean(title)
    return title[:MAX_TITLE] if title else line.strip()[:MAX_TITLE]


def _drop_range_starts(line: str, matches: list[DateMatch]) -> list[DateMatch]:
    """'A~B'면 시작 날짜 A를 버리고 끝 날짜 B만 남긴다."""
    keep: list[DateMatch] = []
    for i, m in enumerate(matches):
        nxt = matches[i + 1] if i + 1 < len(matches) else None
        if nxt is not None and _RANGE_SEP.match(line[m.end:nxt.start]):
            continue
        keep.append(m)
    return keep


def _is_bare_today(m: DateMatch, line: str) -> bool:
    return m.text == "오늘" and not _DEADLINE_WORDS.search(line)


def fallback_extract(text: str, now: datetime) -> list[Task]:
    tasks: list[Task] = []
    heading = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        all_matches = find_dates(line, now)
        matches = [m for m in _drop_range_starts(line, all_matches) if not _is_bare_today(m, line)]
        if not all_matches:
            heading = _clean(line)
            continue
        if not matches:
            continue
        title = _title_from_line(line, [m.text for m in all_matches])
        if heading and title in _GENERIC_TITLES:
            title = f"{heading} - {title}"[:MAX_TITLE]
        for m in matches:
            warning = "weekday_mismatch" if m.weekday_mismatch else None
            tasks.append(Task(title=title, due=m.due, evidence=line, source="rule", warning=warning))
    return tasks
