"""날짜 규칙 D1~D6 (docs/plan.md). 기준 시각은 항상 인자로 넘긴다."""
from datetime import datetime

from app.dates import KST, find_dates, parse_due

# 기준 시각: 2026-12-06(일) 22:00 한국 시간
NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)


def kst(y, m, d, hh=23, mm=59):
    return datetime(y, m, d, hh, mm, tzinfo=KST)


# D1
def test_month_day_with_weekday_and_time():
    assert parse_due("HW6 제출: 12/9(수) 23:59:59까지", NOW) == kst(2026, 12, 9, 23, 59)


def test_korean_month_day():
    assert parse_due("12월 11일 오후 6시 발표", NOW) == kst(2026, 12, 11, 18, 0)


def test_iso_date_with_year():
    assert parse_due("마감 2027-01-15 09:30", NOW) == kst(2027, 1, 15, 9, 30)


# D2
def test_missing_time_means_end_of_day():
    assert parse_due("12/20 보고서 제출", NOW) == kst(2026, 12, 20, 23, 59)


# D3
def test_date_far_in_the_past_rolls_to_next_year():
    assert parse_due("1/5 기말 프로젝트", NOW) == kst(2027, 1, 5)


def test_recent_past_date_stays_this_year():
    # 2주 전 마감은 다음 해가 아니라 이미 지난 마감이다.
    assert parse_due("11/22 퀴즈", NOW) == kst(2026, 11, 22)


# D4
def test_relative_tomorrow_and_day_after():
    assert parse_due("내일 오전 10시 회의", NOW) == kst(2026, 12, 7, 10, 0)
    assert parse_due("모레까지 설문", NOW) == kst(2026, 12, 8)


def test_relative_next_week_weekday():
    # 한 주는 월~일. 12/6(일) 기준 '다음 주'는 12/7~12/13이므로 다음 주 월요일 = 12/7.
    assert parse_due("다음 주 월요일까지", NOW) == kst(2026, 12, 7)
    assert parse_due("다음주 금요일 자정", NOW) == kst(2026, 12, 11, 23, 59)


def test_relative_this_week_weekday():
    # 일요일 기준 '이번 주'는 이미 지나간 주(11/30~12/6)다.
    assert parse_due("이번 주 일요일", NOW) == kst(2026, 12, 6)


# D5
def test_weekday_mismatch_is_flagged():
    [m] = find_dates("12/9(목) 제출", NOW)  # 12/9는 수요일
    assert m.weekday_mismatch is True


def test_weekday_match_is_not_flagged():
    [m] = find_dates("12/9(수) 제출", NOW)
    assert m.weekday_mismatch is False


# D6
def test_pm_and_midnight_and_noon():
    assert parse_due("12/10 오후 3시", NOW) == kst(2026, 12, 10, 15, 0)
    assert parse_due("12/10 자정까지", NOW) == kst(2026, 12, 10, 23, 59)
    assert parse_due("12/10 정오", NOW) == kst(2026, 12, 10, 12, 0)
    assert parse_due("12/10 오전 10시 30분", NOW) == kst(2026, 12, 10, 10, 30)


def test_find_dates_returns_matched_text_and_all_dates():
    found = find_dates("1차 12/9 23:59, 2차 12/16 23:59", NOW)
    assert [m.due for m in found] == [kst(2026, 12, 9), kst(2026, 12, 16)]
    assert found[0].text.startswith("12/9")


def test_no_date_returns_none():
    assert parse_due("다들 수고하셨습니다", NOW) is None


def test_invalid_calendar_date_is_ignored():
    assert parse_due("2/30 제출", NOW) is None


def test_fraction_like_numbers_are_not_dates_when_out_of_range():
    assert parse_due("점수 13/20 받았어요", NOW) is None
