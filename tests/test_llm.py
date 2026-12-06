"""LLM 계약 L1~L5와 규칙 기반 fallback (docs/plan.md).

테스트는 실제 LLM이나 네트워크를 부르지 않는다. LLMClient에 가짜 post 함수를 주입한다.
"""
import json
from datetime import datetime

from app.dates import KST
from app.fallback import fallback_extract
from app.llm import LLMClient, LLMError, extract_tasks

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)
FAKE_KEY = "test-key-not-real-123"
SOURCE = """[오픈소스SW] HW6 안내
- 제출 기한: 12/9(수) 23:59:59
[KHUDA] 발표자료는 12/10까지 올려주세요."""

GOOD = {"tasks": [
    {"title": "HW6 제출", "due": "2026-12-09 23:59", "evidence": "제출 기한: 12/9(수) 23:59:59"},
    {"title": "KHUDA 발표자료 업로드", "due": "2026-12-10 23:59", "evidence": "발표자료는 12/10까지 올려주세요."},
]}


def chat(content):
    """OpenAI 호환 chat/completions 응답 모양."""
    return {"choices": [{"message": {"content": content}}]}


class FakePost:
    """네트워크 대신 준비한 응답을 순서대로 돌려준다. 예외 객체를 넣으면 그 예외를 던진다."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def client(*replies, key=FAKE_KEY):
    post = FakePost(*replies)
    return LLMClient(api_key=key, base_url="https://llm.example/v1", model="fake-model", post=post), post


def test_valid_json_reply_is_validated_and_returned():
    llm, post = client(chat(json.dumps(GOOD)))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 1
    assert result.used_fallback is False
    assert [t.title for t in result.tasks] == ["HW6 제출", "KHUDA 발표자료 업로드"]
    assert all(t.source == "llm" for t in result.tasks)


def test_request_shape_is_openai_compatible_and_includes_today():
    llm, post = client(chat(json.dumps(GOOD)))
    extract_tasks(SOURCE, NOW, llm)
    call = post.calls[0]
    assert call["url"] == "https://llm.example/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    assert call["json"]["model"] == "fake-model"
    body = json.dumps(call["json"], ensure_ascii=False)
    assert "2026-12-06" in body and "12/9(수)" in body


def test_json_inside_markdown_fence_is_accepted():
    llm, _ = client(chat("```json\n" + json.dumps(GOOD) + "\n```"))
    assert len(extract_tasks(SOURCE, NOW, llm).tasks) == 2


# L1
def test_non_json_reply_is_retried_exactly_once():
    llm, post = client(chat("죄송하지만 JSON이 아닙니다"), chat(json.dumps(GOOD)))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 2
    assert result.used_fallback is False and len(result.tasks) == 2
    assert result.llm_calls == 2 and result.llm_failures == 1


# L2
def test_two_bad_replies_fall_back_to_rules():
    llm, post = client(chat("not JSON"), chat("still not JSON"))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 2
    assert result.used_fallback is True and result.fallback_reason == "bad_json"
    assert {t.source for t in result.tasks} == {"rule"}
    assert len(result.tasks) == 2


def test_timeout_falls_back_without_retry():
    llm, post = client(TimeoutError("read timed out"))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 1
    assert result.used_fallback is True and result.fallback_reason == "call_failed"


def test_http_error_falls_back():
    llm, _ = client(LLMError("HTTP 402 credits depleted"))
    result = extract_tasks(SOURCE, NOW, llm)
    assert result.used_fallback is True and result.llm_failures == 1


def test_missing_key_uses_fallback_without_calling():
    llm, post = client(key="")
    result = extract_tasks(SOURCE, NOW, llm)
    assert post.calls == []
    assert result.used_fallback is True and result.fallback_reason == "no_key"
    assert result.llm_calls == 0


def test_no_client_at_all_uses_fallback():
    result = extract_tasks(SOURCE, NOW, None)
    assert result.used_fallback is True and result.fallback_reason == "no_key"


# L3
def test_discarded_items_are_counted_by_reason():
    reply = {"tasks": GOOD["tasks"] + [
        {"title": "지어낸 일", "due": "2026-12-20 23:59", "evidence": "12/20까지 제출"},
        {"title": None, "due": "2026-12-09 23:59", "evidence": "제출 기한: 12/9(수) 23:59:59"},
    ]}
    llm, _ = client(chat(json.dumps(reply)))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(result.tasks) == 2
    assert result.discarded == {"no_evidence": 1, "bad_title": 1}


# L5: LLM 항목이 모두 버려지면 규칙 기반으로 보충한다
def test_all_items_discarded_falls_back_to_rules():
    reply = {"tasks": [{"title": "환각", "due": "2026-12-25 23:59", "evidence": "12/25 크리스마스 파티"}]}
    llm, _ = client(chat(json.dumps(reply)))
    result = extract_tasks(SOURCE, NOW, llm)
    assert result.used_fallback is True and result.fallback_reason == "all_discarded"
    assert result.discarded == {"no_evidence": 1}
    assert len(result.tasks) == 2


# L4
def test_api_key_never_appears_in_error_text():
    llm, _ = client(RuntimeError(f"connection failed with header Bearer {FAKE_KEY}"))
    result = extract_tasks(SOURCE, NOW, llm)
    assert FAKE_KEY not in (result.error or "")
    assert "***" in result.error


def test_client_repr_hides_key():
    llm, _ = client()
    assert FAKE_KEY not in repr(llm)


# 규칙 기반 fallback
def test_fallback_turns_each_dated_line_into_a_task():
    tasks = fallback_extract(SOURCE, NOW)
    # '제출 기한'처럼 일반적인 제목은 바로 위 제목 줄을 붙여 맥락을 살린다 (review C9)
    assert [(t.title, t.due.day) for t in tasks] == [
        ("[오픈소스SW] HW6 안내 - 제출 기한", 9),
        ("[KHUDA] 발표자료는 올려주세요.", 10),
    ]
    assert all(t.source == "rule" for t in tasks)
    assert tasks[0].evidence == "- 제출 기한: 12/9(수) 23:59:59"


def test_fallback_keeps_one_task_per_date_on_a_line():
    tasks = fallback_extract("과제 1차 12/9, 2차 12/16", NOW)
    assert [t.due.day for t in tasks] == [9, 16]


def test_fallback_uses_line_itself_when_title_would_be_empty():
    [task] = fallback_extract("12/9 23:59", NOW)
    assert task.title == "12/9 23:59"


def test_fallback_on_text_without_dates_is_empty():
    assert fallback_extract("다들 수고하셨습니다!", NOW) == []


# --- 리뷰 반영 (docs/review.md C1, C11) ---
def test_null_content_counts_as_bad_reply_instead_of_crashing():
    llm, post = client({"choices": [{"message": {"content": None}}]}, chat(json.dumps(GOOD)))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 2 and len(result.tasks) == 2


def test_list_of_text_parts_content_is_joined():
    parts = [{"type": "text", "text": json.dumps(GOOD)}]
    llm, post = client({"choices": [{"message": {"content": parts}}]})
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 1 and len(result.tasks) == 2


def test_tasks_null_means_zero_tasks_not_bad_json():
    llm, post = client(chat(json.dumps({"tasks": None})))
    result = extract_tasks(SOURCE, NOW, llm)
    assert len(post.calls) == 1
    assert result.used_fallback is False and result.tasks == []


def test_prompt_states_the_same_year_rule_as_the_code():
    llm, post = client(chat(json.dumps(GOOD)))
    extract_tasks(SOURCE, NOW, llm)
    system = post.calls[0]["json"]["messages"][0]["content"]
    assert "30일" in system and "가장 가까운 미래" not in system


# --- 리뷰 반영 (docs/review.md C9) ---
def test_fallback_generic_title_gets_heading_context():
    text = "[과제 3] 데이터베이스 설계\n- 마감: 12/9 23:59"
    [task] = fallback_extract(text, NOW)
    assert task.title == "[과제 3] 데이터베이스 설계 - 마감"


def test_fallback_range_becomes_one_task_due_at_the_end():
    [task] = fallback_extract("- 신청기간: 12/1~12/12", NOW)
    assert task.title == "신청기간" and task.due.day == 12


def test_fallback_ignores_bare_today_without_deadline_words():
    assert fallback_extract("오늘 공지 드립니다", NOW) == []
    [task] = fallback_extract("오늘 자정까지 설문 제출", NOW)
    assert task.due.day == 6
