# 마감 레이더 이미지. 기반 이미지는 정확한 버전으로 고정한다.
FROM python:3.12.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

COPY app ./app
COPY tests ./tests
COPY pytest.ini ./

# 빌드 중에도 테스트를 돌린다. 실패하면 이미지가 만들어지지 않는다. (실제 LLM·네트워크는 부르지 않음)
RUN python -m pytest -q -p no:cacheprovider && rm -rf tests pytest.ini \
    && pip uninstall -y pytest iniconfig pluggy packaging >/dev/null

# 배포된 커밋을 /health에서 확인할 수 있게 이미지에 새긴다.
ARG GIT_SHA=dev
ENV APP_VERSION=${GIT_SHA} DB_PATH=/data/radar.db

RUN useradd --create-home --uid 10001 radar && mkdir -p /data && chown radar:radar /data
USER radar
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "--factory", "app.main:app_from_env", "--host", "0.0.0.0", "--port", "8000"]
