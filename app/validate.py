"""LLM이 낸 할 일 항목 검증. (테스트를 먼저 쓰고 구현 예정)"""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Task:
    title: str
    due: datetime
    evidence: str
    source: str = "llm"
    warning: str | None = None


def validate_item(raw, source_text, now):
    raise NotImplementedError


def validate_items(raw_items, source_text, now):
    raise NotImplementedError
