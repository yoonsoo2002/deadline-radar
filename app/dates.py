"""한국어 날짜 표현 파싱 (순수 로직).

기준 시각 `now`는 항상 인자로 받는다. 이 모듈은 현재 시각을 직접 읽지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9), "Asia/Seoul")
WEEKDAYS = "월화수목금토일"
END_OF_DAY = time(23, 59)
ROLLOVER_DAYS = 30  # 연도 없는 날짜가 이보다 더 지났으면 다음 해로 본다 (D3)

_DATE = re.compile(
    r"(?P<iso>(?P<iy>20\d{2})[-./](?P<im>\d{1,2})[-./](?P<id>\d{1,2}))"
    r"|(?P<ko>(?:(?P<ky>20\d{2})년\s*)?(?P<km>\d{1,2})월\s*(?P<kd>\d{1,2})일)"
    r"|(?P<sl>(?<![\d/.\-])(?P<sm>\d{1,2})/(?P<sd>\d{1,2})(?![\d/]))"
    r"|(?P<rel>오늘|내일|모레|(?P<wk>이번\s*주|다음\s*주|담주)\s*(?P<rwd>[월화수목금토일])요일)"
)
_WEEKDAY_TAG = re.compile(r"\s*\((?P<wd>[월화수목금토일])(?:요일)?\)")
_TIME = re.compile(
    r"\s*,?\s*(?:"
    r"(?P<named>자정|정오)"
    r"|(?:(?P<ampm>오전|오후|아침|새벽|저녁|밤)\s*)?(?P<h>\d{1,2})"
    r"(?::(?P<mi>\d{2})(?::\d{2})?|시(?:\s*(?P<half>반)|\s*(?P<mi2>\d{1,2})분)?)"
    r")"
)


@dataclass(frozen=True)
class DateMatch:
    due: datetime
    text: str
    weekday_mismatch: bool = False
    start: int = 0
    end: int = 0
    explicit_year: bool = True  # 연도가 적혀 있거나 상대 표현이면 True, "12/9"처럼 월/일만이면 False


def _resolve_time(m: re.Match | None) -> time | None:
    if m is None:
        return None
    if m.group("named") == "자정":
        return END_OF_DAY
    if m.group("named") == "정오":
        return time(12, 0)
    h = int(m.group("h"))
    minute = int(m.group("mi") or m.group("mi2") or (30 if m.group("half") else 0))
    ampm = m.group("ampm")
    if ampm in ("오후", "저녁", "밤") and h < 12:
        h += 12
    elif ampm in ("오전", "아침", "새벽") and h == 12:
        h = 0
    if h == 24 and minute == 0:
        return END_OF_DAY
    if not (0 <= h <= 23 and 0 <= minute <= 59):
        return None
    return time(h, minute)


def _make_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _base_date(m: re.Match, now: datetime) -> date | None:
    today = now.astimezone(KST).date()
    if m.group("iso"):
        return _make_date(int(m.group("iy")), int(m.group("im")), int(m.group("id")))
    if m.group("ko") or m.group("sl"):
        if m.group("ko"):
            y, mo, d = m.group("ky"), int(m.group("km")), int(m.group("kd"))
        else:
            y, mo, d = None, int(m.group("sm")), int(m.group("sd"))
        if y:
            return _make_date(int(y), mo, d)
        candidate = _make_date(today.year, mo, d)
        if candidate is None:
            return None
        if candidate < today - timedelta(days=ROLLOVER_DAYS):
            candidate = _make_date(today.year + 1, mo, d)
        return candidate
    rel = m.group("rel")
    if rel == "오늘":
        return today
    if rel == "내일":
        return today + timedelta(days=1)
    if rel == "모레":
        return today + timedelta(days=2)
    monday = today - timedelta(days=today.weekday())
    if not m.group("wk").startswith("이번"):
        monday += timedelta(days=7)
    return monday + timedelta(days=WEEKDAYS.index(m.group("rwd")))


def find_dates(text: str, now: datetime) -> list[DateMatch]:
    """text 안의 날짜 표현을 모두 찾아 순서대로 돌려준다."""
    found: list[DateMatch] = []
    for m in _DATE.finditer(text):
        day = _base_date(m, now)
        if day is None:
            continue
        end = m.end()
        mismatch = False
        tag = _WEEKDAY_TAG.match(text, end)
        if tag and not m.group("rel"):
            mismatch = WEEKDAYS[day.weekday()] != tag.group("wd")
            end = tag.end()
        tm = _TIME.match(text, end)
        at = _resolve_time(tm)
        if tm is not None and at is not None:
            end = tm.end()
        due = datetime.combine(day, at or END_OF_DAY, tzinfo=KST)
        explicit = bool(m.group("iso") or m.group("ky") or m.group("rel"))
        found.append(
            DateMatch(
                due=due,
                text=text[m.start():end].strip(),
                weekday_mismatch=mismatch,
                start=m.start(),
                end=end,
                explicit_year=explicit,
            )
        )
    return found


def parse_due(text: str, now: datetime) -> datetime | None:
    """text에서 처음 나오는 날짜를 마감 시각으로 돌려준다. 없으면 None."""
    found = find_dates(text, now)
    return found[0].due if found else None
