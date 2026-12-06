"""OpenAI 호환 LLM 클라이언트. (테스트를 먼저 쓰고 구현 예정)"""


class LLMError(Exception):
    pass


class LLMClient:
    def __init__(self, api_key, base_url, model, post=None, timeout=20):
        raise NotImplementedError


def extract_tasks(text, now, llm):
    raise NotImplementedError
