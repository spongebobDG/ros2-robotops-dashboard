"""
[파일 역할]
Prometheus 모니터링 메트릭 정의 모듈.

여기서 정의한 메트릭은 GET /metrics 로 노출되고,
Prometheus가 주기적으로 수집(scrape)해서 Grafana 대시보드에 표시된다.

메트릭 종류 설명:
    Counter   : 누적 카운트 (요청 수, 예측 수) — 계속 증가만 한다
    Histogram : 분포 측정 (응답 시간) — 평균/백분위 계산 가능
    Gauge     : 현재 값 (WebSocket 연결 수) — 오르내릴 수 있다
    Info      : 라벨로 정보 노출 (모델 버전)
"""

import time

from fastapi import Request
from prometheus_client import Counter, Gauge, Histogram, Info

# --- API 요청 수 (엔드포인트/메서드/상태코드별) ---
API_REQUEST_COUNT = Counter(
    "api_request_count",
    "API 요청 누적 횟수",
    ["method", "endpoint", "status_code"],
)

# --- API 응답 시간 분포 (초) ---
API_REQUEST_LATENCY = Histogram(
    "api_request_latency_seconds",
    "API 요청 처리 시간 (초)",
    ["method", "endpoint"],
)

# --- 장애 유형별 예측 횟수 ---
FAULT_PREDICTION_COUNT = Counter(
    "fault_prediction_count",
    "장애 유형별 예측 누적 횟수",
    ["error_type"],
)

# --- 위험도별 예측 횟수 (센서/야외/로그 진단 통합) ---
RISK_PREDICTION_COUNT = Counter(
    "risk_prediction_count",
    "위험도별 예측 누적 횟수",
    ["risk_level"],
)

# --- 현재 WebSocket 연결 수 ---
WEBSOCKET_CONNECTION_COUNT = Gauge(
    "websocket_connection_count",
    "현재 연결된 WebSocket 클라이언트 수",
)

# --- 서빙 중인 모델 정보 ---
MODEL_INFO = Info(
    "model",
    "현재 서빙 중인 장애 분류 모델 정보",
)


def set_model_info(info: dict) -> None:
    """모델 로드 후 모델 메타정보를 Prometheus Info 메트릭에 반영한다."""
    MODEL_INFO.info({
        "model_name": str(info.get("model_name", "unknown")),
        "version": str(info.get("version", "unknown")),
        "trained_at": str(info.get("trained_at", "unknown")),
        "is_fallback": str(info.get("is_fallback", True)),
    })


async def metrics_middleware(request: Request, call_next):
    """모든 HTTP 요청의 횟수와 처리 시간을 자동으로 기록하는 미들웨어.

    serving/main.py 에서 app.middleware("http")로 등록된다.
    """
    # /metrics 자기 자신에 대한 수집 요청은 통계를 오염시키므로 제외
    if request.url.path == "/metrics":
        return await call_next(request)

    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start

    endpoint = request.url.path
    API_REQUEST_COUNT.labels(
        method=request.method,
        endpoint=endpoint,
        status_code=str(response.status_code),
    ).inc()
    API_REQUEST_LATENCY.labels(
        method=request.method,
        endpoint=endpoint,
    ).observe(elapsed)

    return response
