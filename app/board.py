"""보드: 상태 분류, D-day, 정렬, 중복 병합 (순수 로직)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.dates import KST
from app.validate import Task, task_key


@dataclass(frozen=True)
class BoardRow:
    task: Task
    status: str
    dday: str


def status(due: datetime, now: datetime) -> str:
    """지남(overdue) · 24시간 이내(urgent) · 7일 이내(this_week) · 그 밖(later)."""
    left = due - now
    if left < timedelta(0):
        return "overdue"
    if left <= timedelta(hours=24):
        return "urgent"
    if left <= timedelta(days=7):
        return "this_week"
    return "later"


def dday(due: datetime, now: datetime) -> str:
    """한국 날짜 기준 D-day 표기."""
    days = (due.astimezone(KST).date() - now.astimezone(KST).date()).days
    if days == 0:
        return "D-DAY"
    return f"D-{days}" if days > 0 else f"D+{-days}"


def merge(tasks: list[Task]) -> list[Task]:
    """공백·대소문자를 무시한 제목과 마감이 같은 할 일은 처음 것만 남긴다."""
    seen: set = set()
    out: list[Task] = []
    for task in tasks:
        key = task_key(task.title, task.due)
        if key not in seen:
            seen.add(key)
            out.append(task)
    return out


def build_board(tasks: list[Task], now: datetime) -> list[BoardRow]:
    ordered = sorted(merge(tasks), key=lambda t: (t.due, t.title))
    return [BoardRow(task=t, status=status(t.due, now), dday=dday(t.due, now)) for t in ordered]
