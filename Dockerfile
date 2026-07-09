# =============================================================
# RobotOps API 서버 이미지
# - python:3.11-slim 기반의 경량 이미지
# - 모델 파일(models/)은 이미지에 굽지 않고 volume으로 마운트한다.
#   (모델이 없어도 키워드 폴백으로 API가 동작하므로 빌드는 항상 성공)
# =============================================================

FROM python:3.11-slim

# 파이썬 로그가 버퍼링 없이 바로 출력되도록 설정 (docker logs 확인 편의)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# 1) 의존성 먼저 설치 — 코드가 바뀌어도 이 레이어는 캐시가 유지된다
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2) 애플리케이션 코드 복사
COPY serving/ serving/
COPY etl/ etl/
COPY dashboard/ dashboard/
COPY data/samples/ data/samples/

EXPOSE 8000

# 컨테이너 헬스체크: /health 가 200을 반환하는지 확인
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

CMD ["uvicorn", "serving.main:app", "--host", "0.0.0.0", "--port", "8000"]
