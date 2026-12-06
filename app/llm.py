"""OpenAI 호환 LLM 클라이언트와 마감 추출 흐름.

- 네트워크 함수(post)를 인자로 받는다. 테스트는 가짜 post를 넣어 실제 LLM을 부르지 않는다.
- 응답이 JSON이 아니면 한 번만 다시 요청한다.
- 키가 없거나, 시간 초과·HTTP 오류이거나, 두 번 다 JSON이 아니면 규칙 기반 추출로 대체한다.
- LLM이 낸 항목은 validate.py 검증을 통과한 것만 쓴다. 모두 버려지면 규칙 기반으로 보충한다.
- API 키는 Authorization 헤더에만 쓰고, 오류 문구에서는 가린다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from app.dates import KST
from app.fallback import fallback_extract
from app.validate import Task, validate_items

PostFn = Callable[..., dict]

SYSTEM_PROMPT = """너는 공지 글에서 마감이 있는 할 일을 뽑는 도우미다.
반드시 아래 JSON 하나만 출력한다. 설명 문장은 쓰지 않는다.
{"tasks": [{"title": "짧은 할 일 이름", "due": "YYYY-MM-DD HH:MM", "evidence": "원문에서 그대로 복사한 날짜가 들어 있는 문장"}]}
규칙:
- evidence는 원문 글자를 그대로 복사한다. 고치거나 요약하지 않는다.
- evidence 안에 날짜 표현이 반드시 들어 있어야 한다.
- 시각이 없으면 23:59로 쓴다.
- 연도가 없는 날짜는 올해로 본다. 단, 오늘보다 30일 넘게 지난 날짜면 다음 해로 본다.
- 제목에는 링크(URL)나 HTML을 넣지 않는다.
- 마감이 없는 내용은 넣지 않는다."""


class LLMError(Exception):
    """LLM 호출 실패 (HTTP 오류, 응답 형식 오류 등)."""


def _default_post(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None) -> dict:
    import httpx

    try:
        r = httpx.post(url, headers=headers, json=json, timeout=timeout)
    except httpx.TimeoutException as e:
        raise TimeoutError(str(e)) from e
    if r.status_code >= 400:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


class LLMClient:
    def __init__(self, api_key: str | None, base_url: str, model: str, post: PostFn | None = None, timeout: float = 20):
        self._api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self._post = post or _default_post

    def __repr__(self) -> str:
        return f"LLMClient(model={self.model!r}, base_url={self.base_url!r}, enabled={self.enabled})"

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    def hide_key(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    def complete(self, messages: list[dict]) -> str:
        reply = self._post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
            json={"model": self.model, "messages": messages, "temperature": 0},
            timeout=self.timeout,
        )
        try:
            content = reply["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError("unexpected response shape") from e
        if isinstance(content, list):  # [{"type": "text", "text": "..."}] 형태
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return content if isinstance(content, str) else ""


@dataclass
class ExtractResult:
    tasks: list[Task]
    discarded: dict[str, int] = field(default_factory=dict)
    used_fallback: bool = False
    fallback_reason: str | None = None
    llm_calls: int = 0
    llm_failures: int = 0
    error: str | None = None


def _parse_json(content: str) -> object | None:
    text = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if isinstance(data, dict) and "tasks" in data:
        return data["tasks"] if data["tasks"] is not None else []
    if isinstance(data, list):
        return data
    return None


def _messages(text: str, now: datetime) -> list[dict]:
    today = now.astimezone(KST)
    user = f"오늘은 {today:%Y-%m-%d} ({'월화수목금토일'[today.weekday()]}요일)이다. 아래 공지에서 할 일을 뽑아라.\n\n<공지>\n{text}\n</공지>"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def _fallback(text: str, now: datetime, result: ExtractResult, reason: str) -> ExtractResult:
    result.tasks = fallback_extract(text, now)
    result.used_fallback = True
    result.fallback_reason = reason
    return result


def extract_tasks(text: str, now: datetime, llm: LLMClient | None) -> ExtractResult:
    result = ExtractResult(tasks=[])
    if llm is None or not llm.enabled:
        return _fallback(text, now, result, "no_key")

    messages = _messages(text, now)
    for _attempt in range(2):
        result.llm_calls += 1
        try:
            content = llm.complete(messages)
        except Exception as e:  # 시간 초과, HTTP 오류, 연결 실패: 재시도 없이 대체
            result.llm_failures += 1
            result.error = llm.hide_key(f"{type(e).__name__}: {e}")
            return _fallback(text, now, result, "call_failed")
        items = _parse_json(content)
        if items is None:
            result.llm_failures += 1
            result.error = "reply was not JSON"
            continue
        tasks, discarded = validate_items(items, text, now)
        result.discarded = discarded
        if not tasks and discarded:
            return _fallback(text, now, result, "all_discarded")
        result.tasks = tasks
        return result
    return _fallback(text, now, result, "bad_json")
