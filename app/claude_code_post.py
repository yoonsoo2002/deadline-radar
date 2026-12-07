"""Claude Code 명령줄(claude -p)을 LLMClient의 post 자리에 끼우는 어댑터.

로컬에서 실제 모델로 검증 규칙을 시험할 때만 쓴다(scripts/real_llm_check.py).
배포 서비스에는 쓰지 않는다: 개인 구독을 누구나 가입하는 웹 서비스에 연결하지 않는다.
LLMClient·검증·대체 동작은 배포 서비스와 똑같은 코드를 그대로 쓰고, 네트워크 함수만 바꾼다.
"""
from __future__ import annotations

import json as _json
import os
import subprocess
import tempfile
from typing import Callable

from app.llm import LLMError


def _default_workdir() -> str:
    """사용자 폴더 밖. 상위 폴더의 CLAUDE.md(개인 지침)가 읽히지 않게 한다."""
    return (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"


def claude_code_post(
    runner: Callable | None = None,
    model: str | None = None,
    executable: str = "claude",
    workdir: str | None = None,
):
    run = runner or subprocess.run
    cwd = workdir or _default_workdir()

    def post(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None) -> dict:
        messages = (json or {}).get("messages", [])
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        user = "\n\n".join(m["content"] for m in messages if m.get("role") != "system")
        args = [
            executable, "-p", "--output-format", "json",
            "--tools", "",                       # 도구를 모두 끈다: 순수하게 답만
            "--setting-sources", "project",      # 개인(user) 설정과 훅을 읽지 않는다
            "--disable-slash-commands",          # 개인 스킬을 끈다
            "--strict-mcp-config",               # 연결된 MCP 도구 서버를 끈다
        ]
        # 시스템 프롬프트는 파일로 넘긴다. Windows의 claude.cmd는 인자 속 줄바꿈 뒤를 잘라 버린다.
        fd, prompt_path = tempfile.mkstemp(prefix="radar-system-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(system)
        args += ["--system-prompt-file", prompt_path]
        if model:
            args += ["--model", model]
        try:
            proc = run(args, input=user, capture_output=True, text=True, encoding="utf-8", timeout=timeout, cwd=cwd)
        except subprocess.TimeoutExpired as e:
            raise TimeoutError(f"claude -p timed out after {e.timeout}s") from e
        finally:
            os.remove(prompt_path)
        try:
            out = _json.loads(proc.stdout)
        except (ValueError, TypeError):
            raise LLMError(f"claude -p exit {proc.returncode}: output was not JSON") from None
        if proc.returncode != 0 or out.get("is_error"):
            raise LLMError(f"claude -p error: {str(out.get('result'))[:200]}")
        return {"choices": [{"message": {"content": out.get("result", "")}}]}

    return post

