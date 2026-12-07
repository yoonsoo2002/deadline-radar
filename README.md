# 마감 레이더 (Deadline Radar)

수업 공지, 단톡방, 동아리 공지를 붙여 넣으면 **마감과 할 일을 뽑아 D-day 순으로 정리**하고 **캘린더(.ics)로 내보내는** 웹 서비스입니다.

공지마다 흩어진 마감을 손으로 캘린더에 옮기다가 빠뜨리는 불편을 해결하려고 만들었습니다. LLM이 뽑은 마감은 그대로 믿지 않고, **근거 문장이 원문에 실제로 있는지, 그 문장의 날짜가 LLM이 말한 날짜와 같은지** 검증한 뒤에만 저장합니다. LLM이 실패해도 규칙 기반 추출로 서비스가 계속 동작합니다.

![마감 레이더 화면](docs/screenshots/board.png)

## 주요 기능

| 기능 | 설명 |
|---|---|
| 마감 추출 | 공지를 붙여 넣으면 LLM(Gemini, OpenAI 호환 API)이 할 일, 마감, 근거 문장을 JSON으로 뽑음 |
| 검증 | 원문에 없는 근거 문장, 근거와 다른 날짜, 빈 제목 등을 버리고 이유별 개수를 기록 |
| 대체 동작 | 키 없음, 시간 초과, HTTP 오류, JSON 아님 2회이면 날짜 패턴 규칙으로 추출 |
| 보드 | D-day, 상태(지남, 24시간 이내, 이번 주, 여유), 근거 문장, LLM과 규칙 중 무엇으로 찾았는지 표시 |
| 캘린더 | `.ics` 내보내기 (Google 캘린더, 애플 캘린더에서 가져오기) |
| 계정 | 회원가입, 로그인. 다른 사용자의 마감은 보거나 지울 수 없음 |
| 운영 현황 | `/stats`(로그인 필요): LLM 호출, 실패, 버린 항목, 대체 동작 횟수. `/health`: DB, LLM, 배포 버전 |
| 보안 | 요청 128KB 제한, 추출 10분 10회, 로그인 15분 5회 실패 시 잠금, 다른 사이트에서 온 POST 차단, 로그아웃 시 세션 무효화 |

## 빠르게 실행하기 (Docker)

```bash
git clone https://github.com/yoonsoo2002/deadline-radar.git
cd deadline-radar
cp .env.example .env        # LLM_API_KEY를 채우면 LLM 사용, 비워 두면 규칙 기반으로 동작
docker compose up -d --build
```

브라우저에서 <http://localhost:9090> 을 열고 가입한 뒤 공지를 붙여 넣습니다. 상태 확인은 <http://localhost:9090/health> 에서 합니다.

> 데이터(계정, 마감)는 Docker 볼륨에 저장되어 컨테이너를 다시 만들어도 남습니다. 직접 실행하면 `deadline-radar-dev-data`, CI/CD 배포는 `deadline-radar-data` 볼륨을 씁니다.

## 직접 실행하기 (Python 3.12)

```bash
python -m venv .venv
.venv/Scripts/activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q               # 실제 LLM이나 네트워크를 부르지 않음
DB_PATH=./data/radar.db uvicorn --factory app.main:app_from_env --port 9090
```

## 환경 변수

| 이름 | 기본값 | 설명 |
|---|---|---|
| `LLM_API_KEY` | (없음) | LLM API 키. **코드나 이미지에 넣지 않는다.** 없으면 규칙 기반 추출로 동작 |
| `LLM_BASE_URL` | Gemini OpenAI 호환 주소 | OpenAI 호환 API라면 ChatKHU, OpenAI 등 무엇이든 가능 |
| `LLM_MODEL` | `gemini-2.5-flash` | 모델 이름 |
| `DB_PATH` | `/data/radar.db` | SQLite 파일 위치 |
| `PORT` | `9090` | compose에서 여는 포트 (`127.0.0.1`에만 열림) |
| `SESSION_SECRET` | (없으면 DB에 만든 값) | 로그인 쿠키 서명 키 |

## 구조

```
Browser ──> FastAPI (app/main.py) ──> LLM (OpenAI 호환, app/llm.py)
                   │                       └─ 실패하면 규칙 기반 (app/fallback.py)
                   └──> SQLite on Docker volume (app/storage.py)
```

| 순수 로직 모듈 (DB·네트워크 없음) | 테스트로 고정한 규칙 |
|---|---|
| `app/dates.py` | 한국어 날짜 파싱: `12/9(수) 23:59`, `12월 11일 오후 6시`, `다음 주 금요일`, 연도 넘김, 요일 불일치 표시 |
| `app/validate.py` | LLM 항목 검증: 근거 문장이 원문에 있어야 함, 날짜는 근거에서 다시 계산, `null` 제목은 버림, 중복 제거 |
| `app/board.py` | 상태 분류, 한국 날짜 기준 D-day, 정렬, 중복 병합 |
| `app/fallback.py` | 날짜가 있는 줄마다 할 일 하나 |
| `app/ics.py` | 서울 시간대, 특수문자 이스케이프, 같은 할 일은 같은 UID |

전체 규칙과 테스트 대응은 [docs/plan.md](docs/plan.md), 개발 규칙은 [AGENTS.md](AGENTS.md)에 있습니다.

## LLM이 틀렸을 때

| LLM이 이렇게 하면 | 마감 레이더는 이렇게 한다 | 테스트 |
|---|---|---|
| 원문에 없는 근거 문장을 냄 | 버림 (`no_evidence`) | `tests/test_validate.py` |
| 근거 문장과 다른 날짜를 냄 | 버림 (`date_mismatch`) | `tests/test_validate.py` |
| 날짜는 맞고 시각을 지어냄 | 근거 문장에서 다시 계산한 시각을 씀 | `tests/test_validate.py` |
| 제목이 `null`, 빈 문자열, 숫자 | 버림 (`bad_title`) | `tests/test_validate.py` |
| JSON 대신 일반 글로 답함 | 한 번만 다시 요청 | `tests/test_llm.py` |
| 두 번 다 JSON 아님 | 규칙 기반 추출 (`bad_json`) | `tests/test_llm.py` |
| 시간 초과, HTTP 오류(예: 402 크레딧 소진) | 재시도 없이 규칙 기반 추출 (`call_failed`) | `tests/test_llm.py` |
| 키 없음 | 호출하지 않고 규칙 기반 추출 (`no_key`) | `tests/test_llm.py` |
| 낸 항목이 모두 검증에서 버려짐 | 규칙 기반으로 보충 (`all_discarded`) | `tests/test_llm.py` |
| 근거 시각이 애매한데("3시") 15:00으로 답함 | 가능한 해석이면 모델을 따름 | `tests/test_validate.py` |

### 실제 모델로 돌려 보기

가짜 응답 테스트와 별도로, 같은 추출·검증 코드에 LLM만 이 PC의 Claude Code(`claude -p`)로 바꿔 실제 공지 4종을 돌렸습니다 (`python scripts/real_llm_check.py`). 네 번 돌리며 찾은 문제(개인 설정 섞임, 시스템 프롬프트가 첫 줄만 전달됨, 영어 날짜 미지원, "3시"를 03:00으로 저장)를 모두 test → fix로 고쳤고, 마지막 실행은 9개 저장·버림 0·대체 0이었습니다. 자세한 기록: [docs/real_llm.md](docs/real_llm.md)

## CI/CD

`push → test → build → deploy` ([.github/workflows/ci.yml](.github/workflows/ci.yml))

1. **test**: `pytest`. CI에는 LLM 키를 주지 않는다(테스트는 가짜 `post` 함수를 주입).
2. **build**: test가 통과해야 실행. Docker 이미지를 만들어 Docker Hub에 `:커밋`과 `:latest`로 올림. 이미지 빌드 중에도 테스트를 한 번 더 돌림.
3. **deploy**: main push에서만, 내 PC의 self-hosted runner가 새 이미지로 교체. `/health`가 새 커밋을 알려 줄 때까지 기다리고, 60초 안에 안 되면 이전 이미지로 되돌림. `LLM_API_KEY`는 이 단계에서만 GitHub Secrets에서 컨테이너 환경 변수로 넘김.

test가 실패하면 build와 deploy는 건너뛰고, 서버는 이전 버전을 계속 서비스합니다.

## 개발 방식

- [AGENTS.md](AGENTS.md)의 TDD 순서를 따릅니다: 실패하는 테스트를 먼저 커밋(`test:`)하고 구현을 커밋(`feat:`)합니다. `git log --oneline --reverse`로 순서를 볼 수 있습니다.
- 코드를 쓰기 전에 계획([docs/plan.md](docs/plan.md))을 먼저 세웠습니다.
- 다 만든 뒤 서브에이전트 3개(정확성, 보안, 배포)에게 리뷰를 받았고, 받아들인 지적마다 실패 테스트를 먼저 쓰고 고쳤습니다([docs/review.md](docs/review.md)).
