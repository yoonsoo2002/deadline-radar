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


# --- 리뷰 반영 (docs/review.md C5~C8, C12, C13) ---
def test_night_twelve_means_end_of_day():
    assert parse_due("12/9 밤 12시", NOW) == kst(2026, 12, 9, 23, 59)
    assert parse_due("12/9 저녁 12시", NOW) == kst(2026, 12, 9, 23, 59)


def test_korean_dotted_dates_from_official_notices():
    assert parse_due("2026. 12. 9.(수) 마감", NOW) == kst(2026, 12, 9)
    assert parse_due("12. 9.(수) 마감", NOW) == kst(2026, 12, 9)
    assert parse_due("12.9(수) 마감", NOW) == kst(2026, 12, 9)
    assert parse_due("제출 2026.12.15 18:00", NOW) == kst(2026, 12, 15, 18, 0)


def test_week_after_next():
    assert parse_due("다다음 주 월요일까지", NOW) == kst(2026, 12, 14)


def test_non_date_text_is_not_a_date():
    for text in ("v1/2 버전", "점수 3/10점", "1/2 분량만", "Python 2024.1.5 설치", "평점 4.5", "오늘날 대학 교육은", "내일로 미루지 말자"):
        assert parse_due(text, NOW) is None, text


def test_hours_word_is_not_a_time():
    assert parse_due("12/9 1시간 전까지", NOW) == kst(2026, 12, 9)


def test_early_january_reads_late_december_as_last_year():
    jan3 = datetime(2027, 1, 3, 9, 0, tzinfo=KST)
    assert parse_due("12/28 과제", jan3) == kst(2026, 12, 28)


def test_feb_29_moves_to_next_leap_year():
    jan10 = datetime(2027, 1, 10, 9, 0, tzinfo=KST)
    assert parse_due("2/29 제출", jan10) == kst(2028, 2, 29)


# --- 실제 모델 실행에서 배운 것 (docs/real_llm_run_3.md): 영어 공지의 날짜를 못 읽어 맞는 답을 버렸다 ---
def test_english_month_day_with_pm_time():
    assert parse_due("The final report is due Dec 12, 11:59 PM.", NOW) == kst(2026, 12, 12, 23, 59)


def test_english_full_month_with_at_and_am():
    assert parse_due("uploaded by December 15 at 9 AM.", NOW) == kst(2026, 12, 15, 9, 0)


def test_english_date_with_year_and_ordinal():
    assert parse_due("Deadline: January 5th, 2027 5:00 p.m.", NOW) == kst(2027, 1, 5, 17, 0)


def test_english_date_without_time_is_end_of_day_and_rolls_over():
    assert parse_due("Quiz on Jan 5", NOW) == kst(2027, 1, 5)


def test_english_words_that_are_not_dates():
    for text in ("You may be late", "march forward", "Decision 12 made"):
        assert parse_due(text, NOW) is None, text


# --- 실제 모델 실행에서 배운 것: "내일 3시까지"를 03:00으로 저장했다 (모델은 15:00으로 맞게 답함) ---
def test_bare_afternoon_hour_defaults_to_pm_and_is_marked_ambiguous():
    [m] = find_dates("내일 3시까지 회의록 올려주세요", NOW)
    assert m.due == kst(2026, 12, 7, 15, 0)
    assert m.ambiguous_hour is True


def test_bare_morning_hour_stays_am_but_is_ambiguous():
    [m] = find_dates("12/9 9시 출발", NOW)
    assert m.due == kst(2026, 12, 9, 9, 0)
    assert m.ambiguous_hour is True


def test_explicit_ampm_or_24h_clock_is_not_ambiguous():
    for text in ("12/9 오후 3시", "12/9 15:00", "12/9 23:59", "Dec 9 3 PM"):
        [m] = find_dates(text, NOW)
        assert m.ambiguous_hour is False, text
