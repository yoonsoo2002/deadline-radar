"""한국어 날짜 표현 파싱. (테스트를 먼저 쓰고 구현 예정)"""
from datetime import timedelta, timezone

KST = timezone(timedelta(hours=9), "Asia/Seoul")


def find_dates(text, now):
    raise NotImplementedError


def parse_due(text, now):
    raise NotImplementedError
