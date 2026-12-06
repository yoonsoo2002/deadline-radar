"""캘린더(.ics) 만들기 (순수 로직). RFC 5545의 최소 형식만 쓴다."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from app.dates import KST
from app.validate import Task

_VTIMEZONE = [
    "BEGIN:VTIMEZONE",
    "TZID:Asia/Seoul",
    "BEGIN:STANDARD",
    "DTSTART:19700101T000000",
    "TZOFFSETFROM:+0900",
    "TZOFFSETTO:+0900",
    "TZNAME:KST",
    "END:STANDARD",
    "END:VTIMEZONE",
]


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
    )


def _fold(line: str, limit: int = 75) -> str:
    """RFC 5545 3.1: 한 줄이 75바이트를 넘으면 CRLF+공백으로 접는다. UTF-8 글자 중간은 자르지 않는다."""
    out, current, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > limit:
            out.append(current)
            current, size = " ", 1  # 이어지는 줄은 공백 하나로 시작한다
        current += ch
        size += n
    out.append(current)
    return "\r\n".join(out)


def _local(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%Y%m%dT%H%M%S")


def build_ics(tasks: list[Task], now: datetime) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//deadline-radar//KO", "CALSCALE:GREGORIAN", *_VTIMEZONE]
    stamp = _utc(now)
    for task in tasks:
        uid = hashlib.sha1(f"{task.title}|{task.due.isoformat()}".encode()).hexdigest()[:16]
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@deadline-radar",
            f"DTSTAMP:{stamp}",
            f"DTSTART;TZID=Asia/Seoul:{_local(task.due)}",
            f"DTEND;TZID=Asia/Seoul:{_local(task.due + timedelta(minutes=1))}",
            f"SUMMARY:{_escape(task.title)}",
            f"DESCRIPTION:{_escape('근거: ' + task.evidence)}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
