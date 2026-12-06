"""보드 규칙 B1~B4 (docs/plan.md)."""
from datetime import datetime, timedelta

from app.board import build_board, dday, merge, status
from app.dates import KST
from app.validate import Task

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)


def t(title, due, **kw):
    return Task(title=title, due=due, evidence=title, **kw)


# B1
def test_status_buckets():
    assert status(NOW - timedelta(minutes=1), NOW) == "overdue"
    assert status(NOW + timedelta(hours=23, minutes=59), NOW) == "urgent"
    assert status(NOW + timedelta(hours=24), NOW) == "urgent"
    assert status(NOW + timedelta(hours=24, minutes=1), NOW) == "this_week"
    assert status(NOW + timedelta(days=7), NOW) == "this_week"
    assert status(NOW + timedelta(days=7, minutes=1), NOW) == "later"


# B3 (날짜 기준: 시각이 아니라 한국 날짜로 센다)
def test_dday_labels_count_calendar_days_in_kst():
    assert dday(datetime(2026, 12, 6, 23, 59, tzinfo=KST), NOW) == "D-DAY"
    assert dday(datetime(2026, 12, 7, 0, 30, tzinfo=KST), NOW) == "D-1"
    assert dday(datetime(2026, 12, 9, 23, 59, tzinfo=KST), NOW) == "D-4"  # demo: broken on purpose
    assert dday(datetime(2026, 12, 4, 10, 0, tzinfo=KST), NOW) == "D+2"


def test_dday_uses_korean_date_even_if_now_is_utc():
    now_utc = datetime(2026, 12, 6, 16, 0, tzinfo=KST).astimezone(tz=None)  # 아무 시간대
    assert dday(datetime(2026, 12, 7, 9, 0, tzinfo=KST), now_utc) == "D-1"


# B4
def test_merge_drops_same_title_and_due_ignoring_space_and_case():
    due = NOW + timedelta(days=2)
    merged = merge([t("HW6 제출", due), t(" hw6제출 ", due), t("HW6 제출", due + timedelta(days=1))])
    assert [(m.title, m.due) for m in merged] == [("HW6 제출", due), ("HW6 제출", due + timedelta(days=1))]


# B2
def test_board_sorted_by_due_then_title_with_labels():
    a = t("나중 일", NOW + timedelta(days=10))
    b = t("B 보고서", NOW + timedelta(days=2))
    c = t("A 발표", NOW + timedelta(days=2))
    d = t("지난 퀴즈", NOW - timedelta(days=1))
    rows = build_board([a, b, c, d], NOW)
    assert [r.task.title for r in rows] == ["지난 퀴즈", "A 발표", "B 보고서", "나중 일"]
    assert [r.status for r in rows] == ["overdue", "this_week", "this_week", "later"]
    assert rows[0].dday == "D+1"


def test_empty_board():
    assert build_board([], NOW) == []
