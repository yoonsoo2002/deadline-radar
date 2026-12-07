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

_NOT_A_COUNT = r"(?!\s*(?:점|개|명|%|분량|쪽|페이지|문제|장|배))"  # "3/10점", "1/2 분량"은 날짜가 아니다
_DATE = re.compile(
    # 2026-12-09, 2026.12.15, 2026. 12. 9. (공문식)
    r"(?P<iso>(?<![A-Za-z0-9])(?P<iy>20\d{2})\s*[-./]\s*(?P<im>\d{1,2})\s*[-./]\s*(?P<id>\d{1,2})(?!\d)\.?)"
    r"|(?P<ko>(?:(?P<ky>20\d{2})년\s*)?(?P<km>\d{1,2})월\s*(?P<kd>\d{1,2})일)"
    r"|(?P<sl>(?<![A-Za-z0-9/.\-])(?P<sm>\d{1,2})/(?P<sd>\d{1,2})(?![\d/])" + _NOT_A_COUNT + r")"
    # 12. 9. / 12.9(수): 끝에 점이 있거나 요일이 붙어야 한다 ("평점 4.5"는 제외)
    r"|(?P<dot>(?<![A-Za-z0-9.])(?P<dm>\d{1,2})\.\s*(?P<dd>\d{1,2})(?:\.(?!\d)|(?=\s*\([월화수목금토일])))"
    # 영어 공지: Dec 12 / December 15 / January 5th, 2027 (실제 모델 실행에서 추가)
    r"|(?P<en>(?<![A-Za-z])(?P<emon>(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?))(?![A-Za-z])\.?\s+(?P<eday>\d{1,2})(?:st|nd|rd|th)?(?!\d)"
    r"(?:,?\s+(?P<eyear>20\d{2})(?!\d))?)"
    r"|(?P<rel>(?:오늘|내일|모레)(?!날|로)"
    r"|(?P<wk>이번\s*주|다다음\s*주|다음\s*주|담주)\s*(?P<rwd>[월화수목금토일])요일)"
)
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
EXPLICIT_YEAR_RANGE = (-1, 2)  # 연도가 적힌 날짜는 작년~2년 뒤만 마감으로 본다 ("Python 2024.1.5" 제외)
_WEEKDAY_TAG = re.compile(r"\s*\((?P<wd>[월화수목금토일])(?:요일)?\)")
_TIME = re.compile(
    r"\s*,?\s*(?:"
    r"(?P<named>자정|정오)"
    # 영어 시각은 숫자만 있는 한국어 규칙보다 먼저 본다 ("11:59 PM"의 PM을 놓치지 않게)
    r"|(?:at\s+)?(?P<eh>\d{1,2})(?::(?P<emi>\d{2}))?\s*(?P<eap>[AaPp]\.?\s?[Mm]\.?)"
    r"|(?:(?P<ampm>오전|오후|아침|새벽|저녁|밤)\s*)?(?P<h>\d{1,2})"
    r"(?::(?P<mi>\d{2})(?::\d{2})?|시(?!간)(?:\s*(?P<half>반)|\s*(?P<mi2>\d{1,2})분)?)"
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
    ambiguous_hour: bool = False  # "3시"처럼 오전·오후 없이 시만 적혀 있으면 True (03시일 수도 15시일 수도)


def _is_ambiguous_hour(m: re.Match | None) -> bool:
    """오전·오후 없이 'N시'(1~12)만 적힌 경우. '15:00'이나 '오후 3시', '3 PM'은 애매하지 않다."""
    if m is None or m.group("h") is None or m.group("ampm") or m.group("mi"):
        return False
    return 1 <= int(m.group("h")) <= 12


def _resolve_time(m: re.Match | None) -> time | None:
    if m is None:
        return None
    if m.group("named") == "자정":
        return END_OF_DAY
    if m.group("named") == "정오":
        return time(12, 0)
    if m.group("eh"):
        h, minute = int(m.group("eh")) % 12, int(m.group("emi") or 0)
        if m.group("eap")[0] in "Pp":
            h += 12
        return time(h, minute) if 0 <= minute <= 59 else None
    h = int(m.group("h"))
    minute = int(m.group("mi") or m.group("mi2") or (30 if m.group("half") else 0))
    ampm = m.group("ampm")
    if ampm in ("저녁", "밤") and h == 12:
        return END_OF_DAY
    if _is_ambiguous_hour(m) and 1 <= h <= 6:
        h += 12  # 오전·오후 없는 1~6시는 보통 오후다 ("3시까지 제출" = 15시)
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


def _infer_year(month: int, day: int, today: date) -> date | None:
    """연도가 없는 월/일: 30일 전부터 1년 안에 드는 해를 고른다 (D3).

    12월에 "1/5"는 내년, 1월 초에 "12/28"은 작년이다. 2/29처럼 그 범위에 없으면 가장 가까운 다음 해.
    """
    lo = today - timedelta(days=ROLLOVER_DAYS)
    for y in (today.year - 1, today.year, today.year + 1):
        c = _make_date(y, month, day)
        if c is not None and lo <= c < lo + timedelta(days=366):
            return c
    for y in range(today.year, today.year + 5):
        c = _make_date(y, month, day)
        if c is not None and c >= lo:
            return c
    return None


def _explicit(y: int, month: int, day: int, today: date) -> date | None:
    lo, hi = EXPLICIT_YEAR_RANGE
    if not (today.year + lo <= y <= today.year + hi):
        return None
    return _make_date(y, month, day)


def _base_date(m: re.Match, now: datetime) -> date | None:
    today = now.astimezone(KST).date()
    if m.group("iso"):
        return _explicit(int(m.group("iy")), int(m.group("im")), int(m.group("id")), today)
    if m.group("ko"):
        mo, d = int(m.group("km")), int(m.group("kd"))
        return _explicit(int(m.group("ky")), mo, d, today) if m.group("ky") else _infer_year(mo, d, today)
    if m.group("sl"):
        return _infer_year(int(m.group("sm")), int(m.group("sd")), today)
    if m.group("dot"):
        return _infer_year(int(m.group("dm")), int(m.group("dd")), today)
    if m.group("en"):
        month = _MONTHS.index(m.group("emon")[:3].lower()) + 1
        day = int(m.group("eday"))
        return _explicit(int(m.group("eyear")), month, day, today) if m.group("eyear") else _infer_year(month, day, today)
    rel = m.group("rel")
    if rel == "오늘":
        return today
    if rel == "내일":
        return today + timedelta(days=1)
    if rel == "모레":
        return today + timedelta(days=2)
    monday = today - timedelta(days=today.weekday())
    week = re.sub(r"\s", "", m.group("wk"))
    monday += timedelta(days={"이번주": 0, "다음주": 7, "담주": 7, "다다음주": 14}[week])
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
        ambiguous = at is not None and _is_ambiguous_hour(tm)
        explicit = bool(m.group("iso") or m.group("ky") or m.group("eyear") or m.group("rel"))
        found.append(
            DateMatch(
                due=due,
                text=text[m.start():end].strip(),
                weekday_mismatch=mismatch,
                start=m.start(),
                end=end,
                explicit_year=explicit,
                ambiguous_hour=ambiguous,
            )
        )
    return found


def parse_due(text: str, now: datetime) -> datetime | None:
    """text에서 처음 나오는 날짜를 마감 시각으로 돌려준다. 없으면 None."""
    found = find_dates(text, now)
    return found[0].due if found else None
