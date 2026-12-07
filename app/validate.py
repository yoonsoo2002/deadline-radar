"""LLM이 낸 할 일 항목 검증 (순수 로직).

LLM 응답은 그대로 믿지 않는다. 근거 문장이 원문에 실제로 있고,
그 문장 속 날짜가 LLM이 말한 마감일과 같을 때만 받아들인다.
마감 시각은 LLM 값이 아니라 근거 문장에서 다시 계산한 값을 쓴다.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from app.dates import KST, find_dates

MAX_TITLE = 120
_LINK_OR_MARKUP = re.compile(r"https?://|www\.|<\s*[a-zA-Z/!]", re.I)


@dataclass(frozen=True)
class Task:
    title: str
    due: datetime
    evidence: str
    source: str = "llm"
    warning: str | None = None


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def task_key(title: str, due: datetime) -> tuple[str, datetime]:
    """중복 판정 키: 공백·대소문자를 무시한 제목 + 마감 시각."""
    return re.sub(r"\s+", "", title).lower(), due


def _parse_llm_due(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def _pick_time(match, llm_due: datetime) -> datetime:
    """근거의 시각이 애매하면("3시") 모델의 해석이 가능한 값(03시 또는 15시)일 때 모델을 따른다."""
    due = match.due
    if not match.ambiguous_hour:
        return due
    readings = {due.hour % 12, due.hour % 12 + 12}
    if llm_due.hour in readings and llm_due.minute == due.minute:
        return due.replace(hour=llm_due.hour)
    return due


def validate_item(raw: object, source_text: str, now: datetime) -> tuple[Task | None, str | None]:
    """항목 하나를 검증한다. (Task, None) 또는 (None, 버린 이유)."""
    if not isinstance(raw, dict):
        return None, "bad_item"

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE:
        return None, "bad_title"
    if _LINK_OR_MARKUP.search(title):  # 공지에 심은 지시로 피싱 링크를 제목·캘린더에 넣는 것을 막는다
        return None, "bad_title"

    evidence = raw.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        return None, "no_evidence"
    src, ev = _squash(source_text), _squash(evidence)
    positions = [i for i in range(len(src)) if src.startswith(ev, i)]
    if not positions:
        return None, "no_evidence"

    llm_due = _parse_llm_due(raw.get("due"))
    if llm_due is None:
        return None, "bad_due"

    # 근거 문장 위치에서 '시작하는' 원문 날짜만 인정한다. 시각은 근거 밖으로 이어져도 원문에서 읽는다.
    src_dates = find_dates(src, now)
    for pos in positions:
        for match in src_dates:
            if not (pos <= match.start < pos + len(ev)):
                continue
            same_day = match.due.date() == llm_due.date()
            same_month_day = (match.due.month, match.due.day) == (llm_due.month, llm_due.day)
            if same_day or (not match.explicit_year and same_month_day):
                warning = "weekday_mismatch" if match.weekday_mismatch else None
                return Task(title=_squash(title), due=_pick_time(match, llm_due), evidence=ev, warning=warning), None
    if find_dates(ev, now) and not any(pos <= m.start < pos + len(ev) for pos in positions for m in src_dates):
        return None, "no_evidence"  # 근거가 다른 날짜의 일부 글자일 뿐이다 (예: "12/12" 속 "2/1")
    return None, "date_mismatch"


def validate_items(raw_items: object, source_text: str, now: datetime) -> tuple[list[Task], dict[str, int]]:
    """LLM 응답의 항목 목록을 검증한다. 통과한 Task 목록과 버린 이유별 개수를 돌려준다."""
    if not isinstance(raw_items, list):
        return [], {"bad_payload": 1}
    tasks: list[Task] = []
    discarded: Counter[str] = Counter()
    seen: set[tuple[str, datetime]] = set()
    for raw in raw_items:
        task, reason = validate_item(raw, source_text, now)
        if task is None:
            discarded[reason] += 1
            continue
        key = task_key(task.title, task.due)
        if key in seen:
            discarded["duplicate"] += 1
            continue
        seen.add(key)
        tasks.append(task)
    return tasks, dict(discarded)
