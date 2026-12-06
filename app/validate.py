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


def validate_item(raw: object, source_text: str, now: datetime) -> tuple[Task | None, str | None]:
    """항목 하나를 검증한다. (Task, None) 또는 (None, 버린 이유)."""
    if not isinstance(raw, dict):
        return None, "bad_item"

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > MAX_TITLE:
        return None, "bad_title"

    evidence = raw.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        return None, "no_evidence"
    if _squash(evidence) not in _squash(source_text):
        return None, "no_evidence"

    llm_due = _parse_llm_due(raw.get("due"))
    if llm_due is None:
        return None, "bad_due"

    for match in find_dates(_squash(evidence), now):
        if match.due.date() == llm_due.date():
            warning = "weekday_mismatch" if match.weekday_mismatch else None
            return Task(title=_squash(title), due=match.due, evidence=_squash(evidence), warning=warning), None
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
