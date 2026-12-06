"""캘린더 규칙 C1~C2 (docs/plan.md)."""
from datetime import datetime

from app.dates import KST
from app.ics import build_ics
from app.validate import Task

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)


def test_one_vevent_per_task_in_seoul_time():
    tasks = [
        Task(title="HW6 제출", due=datetime(2026, 12, 9, 23, 59, tzinfo=KST), evidence="12/9 23:59"),
        Task(title="세션", due=datetime(2026, 12, 11, 19, 0, tzinfo=KST), evidence="12/11 19시"),
    ]
    ics = build_ics(tasks, NOW)
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 2
    assert "DTSTART;TZID=Asia/Seoul:20261209T235900" in ics
    assert "DTSTART;TZID=Asia/Seoul:20261211T190000" in ics
    assert "SUMMARY:HW6 제출" in ics


def test_special_characters_are_escaped():
    task = Task(title="보고서, 발표; 준비\n2차", due=datetime(2026, 12, 9, 23, 59, tzinfo=KST), evidence="x")
    ics = build_ics([task], NOW)
    assert "SUMMARY:보고서\\, 발표\\; 준비\\n2차" in ics


def test_uid_is_stable_for_same_task():
    task = Task(title="HW6 제출", due=datetime(2026, 12, 9, 23, 59, tzinfo=KST), evidence="x")
    uid = [line for line in build_ics([task], NOW).split("\r\n") if line.startswith("UID:")]
    again = [line for line in build_ics([task], NOW).split("\r\n") if line.startswith("UID:")]
    assert uid == again and len(uid) == 1


def test_lines_use_crlf_only():
    ics = build_ics([], NOW)
    assert "\n" not in ics.replace("\r\n", "")
