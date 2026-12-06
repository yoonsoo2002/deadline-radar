"""실제 모델로 한 번 돌려 보는 로컬 검증 스크립트 (테스트가 아니다. 네트워크와 실제 LLM을 쓴다).

배포 서비스와 같은 extract_tasks / 검증 / 대체 동작을 그대로 쓰고, LLM만 이 PC의 Claude Code(claude -p)로 바꾼다.
결과는 docs/real_llm_run.md 에 기록한다.

사용: python scripts/real_llm_check.py [--model sonnet]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.claude_code_post import claude_code_post  # noqa: E402
from app.dates import KST  # noqa: E402
from app.fallback import fallback_extract  # noqa: E402
from app.llm import LLMClient, extract_tasks  # noqa: E402

NOTICES = {
    "수업 공지": """[오픈소스SW개발방법및도구] HW6 안내
- 제출 기한: 12/9(수) 23:59:59
- 제출 방법: e-campus 업로드 (학번_이름_HW6.zip)
- 기말고사는 12월 16일 오전 10시 전정대 101호입니다.""",
    "동아리 공지": """[KHUDA 10기] 데이터분석트랙 공지
다음 주 금요일 오후 7시 정기 세션이 있습니다. 발표자료는 12/10까지 노션에 올려주세요.
웹진 원고 마감: 2026. 12. 14.(월) 18:00
- 신청기간: 12/1~12/12""",
    "영어 e-campus 공지": """[Data Mining] Final project
The final report is due Dec 12, 11:59 PM. Late submissions will not be accepted.
Presentation slides must be uploaded by December 15 at 9 AM.""",
    "단톡방": """다들 고생 많았어요!! 내일 3시까지 회의록 드라이브에 올려주세요~
그리고 금요일에 종강 회식 있어요 ㅎㅎ 참석 여부는 모레까지 투표 부탁해요""",
}


def clean_env() -> dict:
    """이 스크립트를 Claude Code 세션 안에서 돌려도, 바깥 세션의 설정이 섞이지 않게 한다."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "docs" / "real_llm_run.md"))
    a = ap.parse_args()

    exe = shutil.which("claude")
    if not exe:
        print("claude CLI not found", file=sys.stderr)
        return 1
    raw_replies: list[str] = []
    env = clean_env()

    def runner(args, **kw):
        proc = subprocess.run(args, env=env, **kw)
        try:
            raw_replies.append(json.loads(proc.stdout).get("result", ""))
        except ValueError:
            raw_replies.append(proc.stdout[:500])
        return proc

    llm = LLMClient(api_key="local-claude-code", base_url="local", model=a.model or "claude-code",
                    post=claude_code_post(runner=runner, model=a.model, executable=exe), timeout=180)
    now = datetime.now(KST)
    lines = [
        "# 실제 모델 검증 결과",
        "",
        f"- 실행 시각: {now:%Y-%m-%d %H:%M} (KST)",
        f"- 모델: Claude Code `claude -p`{' --model ' + a.model if a.model else ' (기본 모델)'} — 이 PC의 개인 구독으로 로컬에서만 실행",
        "- 배포 서비스와 같은 `extract_tasks` → `validate_items` → 대체 동작 코드를 그대로 쓰고, 네트워크 함수만 바꿨다.",
        "",
        "| 공지 | LLM 호출 | 저장 | 버림(이유) | 대체 동작 | 규칙 기반만 썼을 때 |",
        "|---|---|---|---|---|---|",
    ]
    details = []
    totals = {"calls": 0, "kept": 0, "discarded": 0}
    for name, text in NOTICES.items():
        start = len(raw_replies)
        r = extract_tasks(text, now, llm)
        rule = fallback_extract(text, now)
        totals["calls"] += r.llm_calls
        totals["kept"] += len(r.tasks) if not r.used_fallback else 0
        totals["discarded"] += sum(r.discarded.values())
        reasons = ", ".join(f"{k} {v}" for k, v in r.discarded.items()) or "-"
        lines.append(f"| {name} | {r.llm_calls} | {len(r.tasks)} | {sum(r.discarded.values())} ({reasons}) | "
                     f"{r.fallback_reason or '-'} | {len(rule)} |")
        details += [f"## {name}", "", "```", text, "```", "", "**저장된 마감**", ""]
        details += [f"- {t.due:%m/%d %H:%M} {t.title} ({t.source}) — 근거: “{t.evidence}”" for t in r.tasks] or ["- (없음)"]
        details += ["", "**LLM 원래 응답**", ""]
        for reply in raw_replies[start:]:
            details += ["```json", reply.strip()[:2000], "```"]
        if r.error:
            details += ["", f"오류: `{r.error}`"]
        details.append("")
        print(f"{name}: calls={r.llm_calls} kept={len(r.tasks)} discarded={r.discarded} fallback={r.fallback_reason}")
    lines += ["", f"합계: LLM 호출 {totals['calls']}회, LLM 항목 저장 {totals['kept']}개, 검증에서 버림 {totals['discarded']}개", ""]
    Path(a.out).write_text("\n".join(lines + details), encoding="utf-8")
    print("saved", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
