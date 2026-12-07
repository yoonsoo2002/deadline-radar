"""로컬 실제 모델 검증용 어댑터: Claude Code 명령줄(claude -p)을 OpenAI 호환 post 자리에 끼운다.

배포 서비스에는 쓰지 않는다(구독은 개인 사용). 테스트는 claude를 실제로 실행하지 않고 가짜 runner를 주입한다.
"""
import json
import subprocess
from datetime import datetime

import pytest

from app.claude_code_post import claude_code_post
from app.dates import KST
from app.llm import LLMClient, LLMError, extract_tasks
from tests.test_llm import GOOD, SOURCE

NOW = datetime(2026, 12, 6, 22, 0, tzinfo=KST)


class FakeRunner:
    def __init__(self, stdout="", returncode=0, exc=None):
        self.stdout, self.returncode, self.exc, self.calls = stdout, returncode, exc, []

    def __call__(self, args, **kw):
        self.calls.append({"args": args, **kw})
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(args, self.returncode, stdout=self.stdout, stderr="")


def cli_json(result, is_error=False):
    return json.dumps({"type": "result", "is_error": is_error, "result": result})


MESSAGES = [{"role": "system", "content": "시스템 규칙"}, {"role": "user", "content": "공지 본문"}]


def test_returns_openai_shaped_reply_from_cli_result():
    runner = FakeRunner(cli_json('{"tasks": []}'))
    post = claude_code_post(runner=runner)
    reply = post("ignored", headers={}, json={"model": "m", "messages": MESSAGES}, timeout=30)
    assert reply == {"choices": [{"message": {"content": '{"tasks": []}'}}]}


def test_runs_print_mode_without_tools_and_passes_prompts():
    runner = FakeRunner(cli_json("{}"))
    claude_code_post(runner=runner, model="sonnet")("x", json={"messages": MESSAGES}, timeout=45)
    call = runner.calls[0]
    args = call["args"]
    assert args[:2] == ["claude", "-p"]
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--tools") + 1] == ""  # 도구를 모두 끈다
    assert args[args.index("--system-prompt") + 1] == "시스템 규칙"
    assert args[args.index("--model") + 1] == "sonnet"
    assert call["input"] == "공지 본문"  # 공지는 표준 입력으로
    assert call["timeout"] == 45


def test_runs_isolated_from_personal_claude_settings():
    # 실제 실행에서 배운 것: 개인 CLAUDE.md·스킬·훅이 섞이면 모델이 JSON 대신 비서처럼 표로 답했다.
    runner = FakeRunner(cli_json("{}"))
    claude_code_post(runner=runner, workdir="C:\\")("x", json={"messages": MESSAGES})
    call = runner.calls[0]
    args = call["args"]
    assert args[args.index("--setting-sources") + 1] == "project"  # 개인(user) 설정과 훅을 읽지 않음
    assert "--disable-slash-commands" in args  # 스킬 끔
    assert "--strict-mcp-config" in args  # 연결된 MCP 도구 끔
    assert call["cwd"] == "C:\\"  # 사용자 폴더 밖에서 실행해 상위 CLAUDE.md를 읽지 않음


def test_cli_error_result_raises_llm_error():
    post = claude_code_post(runner=FakeRunner(cli_json("Failed to authenticate", is_error=True)))
    with pytest.raises(LLMError, match="authenticate"):
        post("x", json={"messages": MESSAGES})


def test_nonzero_exit_or_bad_output_raises_llm_error():
    with pytest.raises(LLMError):
        claude_code_post(runner=FakeRunner("not json", returncode=1))("x", json={"messages": MESSAGES})
    with pytest.raises(LLMError):
        claude_code_post(runner=FakeRunner("not json"))("x", json={"messages": MESSAGES})


def test_cli_timeout_becomes_timeout_error():
    runner = FakeRunner(exc=subprocess.TimeoutExpired(cmd="claude", timeout=5))
    with pytest.raises(TimeoutError):
        claude_code_post(runner=runner)("x", json={"messages": MESSAGES}, timeout=5)


def test_plugs_into_the_same_llm_client_and_validation():
    runner = FakeRunner(cli_json(json.dumps(GOOD)))
    llm = LLMClient(api_key="local-claude-code", base_url="local", model="claude-code", post=claude_code_post(runner=runner))
    result = extract_tasks(SOURCE, NOW, llm)
    assert result.used_fallback is False
    assert [t.title for t in result.tasks] == ["HW6 제출", "KHUDA 발표자료 업로드"]
