"""LLM 응답 검증 규칙 V1~V5 (docs/plan.md). LLM이 낸 항목은 그대로 믿지 않는다."""
from datetime import datetime

from app.dates import KST
from app.validate import validate_item, validate_items

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)
SOURCE = """[오픈소스SW] HW6 안내
- 제출 기한: 12/9(수) 23:59:59
- 제출 방법: e-campus 업로드
[KHUDA] 다음 주 금요일 오후 7시 정기 세션, 발표자료는 12/10까지 올려주세요."""


def item(**kw):
    base = {"title": "HW6 제출", "due": "2026-12-09 23:59", "evidence": "제출 기한: 12/9(수) 23:59:59"}
    base.update(kw)
    return base


def test_valid_item_is_accepted():
    task, reason = validate_item(item(), SOURCE, NOW)
    assert reason is None
    assert task.title == "HW6 제출"
    assert task.due == datetime(2026, 12, 9, 23, 59, tzinfo=KST)


# V1
def test_evidence_not_in_source_is_discarded():
    task, reason = validate_item(item(evidence="제출 기한: 12/19 23:59"), SOURCE, NOW)
    assert task is None and reason == "no_evidence"


def test_missing_or_empty_evidence_is_discarded():
    raw = item()
    del raw["evidence"]
    assert validate_item(raw, SOURCE, NOW) == (None, "no_evidence")
    assert validate_item(item(evidence="  "), SOURCE, NOW) == (None, "no_evidence")


def test_evidence_matches_even_if_whitespace_differs():
    task, reason = validate_item(item(evidence="제출 기한:   12/9(수)\n23:59:59"), SOURCE, NOW)
    assert reason is None


# V2
def test_due_that_disagrees_with_evidence_is_discarded():
    task, reason = validate_item(item(due="2026-12-19 23:59"), SOURCE, NOW)
    assert task is None and reason == "date_mismatch"


def test_evidence_without_any_date_is_discarded():
    raw = item(evidence="제출 방법: e-campus 업로드")
    assert validate_item(raw, SOURCE, NOW) == (None, "date_mismatch")


def test_due_time_is_recomputed_from_evidence():
    # LLM이 날짜는 맞게, 시각은 틀리게 줬다 -> 근거 문장에서 다시 계산한 값을 쓴다.
    task, reason = validate_item(item(due="2026-12-09 09:00"), SOURCE, NOW)
    assert reason is None
    assert task.due == datetime(2026, 12, 9, 23, 59, tzinfo=KST)


def test_relative_date_in_evidence_is_supported():
    raw = item(title="KHUDA 정기 세션", due="2026-12-11 19:00", evidence="다음 주 금요일 오후 7시 정기 세션")
    task, reason = validate_item(raw, SOURCE, NOW)
    assert reason is None
    assert task.due == datetime(2026, 12, 11, 19, 0, tzinfo=KST)


# V3
def test_null_or_blank_or_non_string_title_is_discarded():
    for bad in (None, "", "   ", 123, ["HW6"]):
        assert validate_item(item(title=bad), SOURCE, NOW) == (None, "bad_title")


def test_overlong_title_is_discarded():
    assert validate_item(item(title="가" * 121), SOURCE, NOW) == (None, "bad_title")


def test_non_dict_item_is_discarded():
    assert validate_item("HW6 12/9", SOURCE, NOW) == (None, "bad_item")


# V4
def test_malformed_due_is_discarded():
    for bad in ("다음주쯤", None, 20261209, "2026-13-45 25:00"):
        assert validate_item(item(due=bad), SOURCE, NOW) == (None, "bad_due")


def test_iso_due_with_t_and_timezone_is_accepted():
    task, reason = validate_item(item(due="2026-12-09T23:59:00+09:00"), SOURCE, NOW)
    assert reason is None


# 경고: 요일이 맞지 않는 근거는 저장하되 표시한다
def test_weekday_mismatch_in_evidence_is_kept_with_warning():
    source = "보고서 12/9(목) 마감"
    task, reason = validate_item(item(evidence="보고서 12/9(목) 마감", due="2026-12-09 23:59"), source, NOW)
    assert reason is None
    assert task.warning == "weekday_mismatch"


# V5 + 집계
def test_validate_items_dedupes_and_counts_reasons():
    raws = [
        item(),
        item(title=" hw6  제출 "),  # 제목 공백·대소문자만 다른 중복
        item(evidence="지어낸 문장 12/9"),
        item(title=None),
        "not a dict",
    ]
    tasks, discarded = validate_items(raws, SOURCE, NOW)
    assert [t.title for t in tasks] == ["HW6 제출"]
    assert discarded == {"duplicate": 1, "no_evidence": 1, "bad_title": 1, "bad_item": 1}


def test_validate_items_rejects_non_list_payload():
    tasks, discarded = validate_items({"title": "x"}, SOURCE, NOW)
    assert tasks == [] and discarded == {"bad_payload": 1}


# --- 리뷰 반영 (docs/review.md C2, C3, C4, S8) ---
def test_evidence_that_is_only_a_fragment_of_another_date_is_rejected():
    source = "레포트 제출: 12/12 23:59"
    raw = {"title": "가짜", "due": "2027-02-01 23:59", "evidence": "2/1"}
    assert validate_item(raw, source, NOW) == (None, "no_evidence")
    source2 = "11/5 오후 3시 발표"
    raw2 = {"title": "가짜", "due": "2027-01-05 23:59", "evidence": "1/5"}
    assert validate_item(raw2, source2, NOW) == (None, "no_evidence")


def test_time_outside_short_evidence_is_read_from_source():
    source = "12/9 오후 3시 발표"
    raw = {"title": "발표", "due": "2026-12-09 15:00", "evidence": "12/9"}
    task, reason = validate_item(raw, source, NOW)
    assert reason is None
    assert task.due == datetime(2026, 12, 9, 15, 0, tzinfo=KST)


def test_llm_year_guess_differs_but_month_day_match_is_accepted_with_code_year():
    source = "11/20 과제 제출"  # 16일 전: 코드 규칙상 올해(지난 마감)
    raw = {"title": "과제 제출", "due": "2027-11-20 23:59", "evidence": "11/20 과제 제출"}
    task, reason = validate_item(raw, source, NOW)
    assert reason is None
    assert task.due == datetime(2026, 11, 20, 23, 59, tzinfo=KST)


def test_explicit_year_in_evidence_must_match_exactly():
    source = "2027-11-20 과제 제출"
    raw = {"title": "과제 제출", "due": "2026-11-20 23:59", "evidence": "2027-11-20 과제 제출"}
    assert validate_item(raw, source, NOW) == (None, "date_mismatch")


def test_title_with_url_or_markup_is_rejected():
    for bad in ("방문: http://evil.example/login", "<img src=x onerror=alert(1)>", "www.evil.example 접속"):
        assert validate_item(item(title=bad), SOURCE, NOW) == (None, "bad_title")


def test_english_evidence_is_accepted():
    # 실제 모델 실행(docs/real_llm_run_3.md)에서 date_mismatch로 버려졌던 그대로의 응답
    source = "[Data Mining] Final project\nThe final report is due Dec 12, 11:59 PM. Late submissions will not be accepted."
    raw = {"title": "Data Mining 최종 보고서 제출", "due": "2026-12-12 23:59",
           "evidence": "The final report is due Dec 12, 11:59 PM."}
    task, reason = validate_item(raw, source, NOW)
    assert reason is None
    assert task.due == datetime(2026, 12, 12, 23, 59, tzinfo=KST)


# --- 실제 모델 실행: 애매한 시각은 모델의 해석이 가능한 범위면 모델을 따른다 ---
CHAT = "다들 고생 많았어요!! 내일 3시까지 회의록 드라이브에 올려주세요~"


def chat_item(due):
    return {"title": "회의록 업로드", "due": due, "evidence": "내일 3시까지 회의록 드라이브에 올려주세요~"}


def test_ambiguous_hour_follows_llm_when_it_is_one_of_the_readings():
    task, _ = validate_item(chat_item("2026-12-07 15:00"), CHAT, NOW)
    assert task.due == datetime(2026, 12, 7, 15, 0, tzinfo=KST)
    task, _ = validate_item(chat_item("2026-12-07 03:00"), CHAT, NOW)
    assert task.due == datetime(2026, 12, 7, 3, 0, tzinfo=KST)


def test_ambiguous_hour_ignores_llm_time_that_is_not_a_reading():
    task, _ = validate_item(chat_item("2026-12-07 16:30"), CHAT, NOW)
    assert task.due == datetime(2026, 12, 7, 15, 0, tzinfo=KST)  # 규칙 기본값(1~6시는 오후)
