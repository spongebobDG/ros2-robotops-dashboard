"""
[파일 역할]
FastAPI 메인 애플리케이션 — 로봇 관제/장애 진단 API 서버의 진입점.

제공 기능:
    GET  /health                  서버 상태 확인
    POST /diagnose/log            장애 로그 자동 진단 (핵심 기능, ML 모델)
    POST /detect/sensor           센서 이상탐지 (규칙 기반)
    POST /predict/outdoor-risk    야외 운행 위험도 (규칙 기반)
    GET  /robots/status           mock 로봇 상태 목록
    WS   /ws/robot-status         로봇 상태 실시간 스트리밍 (2초 주기)
    GET  /model-info              서빙 중인 모델 정보
    GET  /metrics                 Prometheus 메트릭
    GET  /                        웹 관제 대시보드 (정적 파일)

실행 방법:
    uvicorn serving.main:app --reload
    (프로젝트 루트에서 실행. Swagger 문서: http://localhost:8000/docs)
"""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from serving import metrics, schemas
from serving.mock_robots import fleet
from serving.model_loader import classifier
from serving.recommendations import get_recommendation, get_risk_level
from serving.rules import detect_sensor_anomaly, predict_outdoor_risk
from serving.websocket_manager import manager

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DIR = ROOT / "dashboard"

# 로봇 상태 브로드캐스트 주기 (초)
BROADCAST_INTERVAL = 2.0


async def robot_status_broadcaster() -> None:
    """백그라운드 태스크: 2초마다 로봇 상태를 갱신하고 전체 클라이언트에 전송."""
    while True:
        try:
            fleet.step()  # mock 로봇 상태 1스텝 진행
            if manager.active_connections:
                await manager.broadcast_json(fleet.snapshot())
        except Exception as e:
            # 브로드캐스트 오류가 서버 전체를 죽이지 않도록 방어
            print(f"[broadcaster] 오류 발생 (계속 진행): {e}")
        await asyncio.sleep(BROADCAST_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버 시작/종료 시 실행되는 훅.

    시작: 모델 정보를 Prometheus에 등록하고, 로봇 상태 브로드캐스터를 기동
    종료: 브로드캐스터 태스크 정리
    """
    metrics.set_model_info(classifier.model_info())
    task = asyncio.create_task(robot_status_broadcaster())
    yield
    task.cancel()


app = FastAPI(
    title="RobotOps — ROS2 로봇 관제 및 장애 진단 API",
    description="ROS2 로봇 상태 관제, 장애 로그 ML 진단, 센서 이상탐지, "
                "야외 운행 위험도 판정을 제공하는 API 서버",
    version="1.0.0",
    lifespan=lifespan,
)

# 모든 요청의 횟수/응답시간을 자동 기록하는 미들웨어 등록
app.middleware("http")(metrics.metrics_middleware)


# =============================================================
# 기본 / 상태 확인
# =============================================================
@app.get("/health", tags=["시스템"])
def health() -> dict:
    """서버 생존 확인용 엔드포인트 (docker healthcheck에서도 사용)."""
    return {"status": "ok", "service": "robotops-api"}


@app.get("/model-info", response_model=schemas.ModelInfoResponse, tags=["MLOps"])
def model_info() -> dict:
    """현재 서빙 중인 장애 분류 모델의 이름/버전/학습일/성능을 반환한다."""
    return classifier.model_info()


@app.get("/metrics", tags=["MLOps"])
def prometheus_metrics() -> Response:
    """Prometheus가 수집해 가는 메트릭 텍스트를 노출한다."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


# =============================================================
# 핵심 기능: 장애 로그 자동 진단
# =============================================================
@app.post("/diagnose/log", response_model=schemas.LogDiagnoseResponse, tags=["장애 진단"])
def diagnose_log(request: schemas.LogDiagnoseRequest) -> dict:
    """ROS2 로그 한 줄을 입력받아 장애 유형/위험도/조치 방법을 반환한다.

    처리 흐름:
        1. TF-IDF + LogisticRegression 파이프라인으로 장애 유형 예측
           (모델이 없으면 키워드 규칙으로 자동 폴백)
        2. 장애 유형 → 위험도 매핑
        3. 장애 유형 → 권장 조치 문구 (규칙 기반, GEMINI_API_KEY 있으면 LLM 생성)
        4. Prometheus 예측 카운터 갱신 (Grafana '예측 분포' 패널에 표시됨)
    """
    error_type, confidence = classifier.predict(request.log_text)
    risk_level = get_risk_level(error_type)
    recommendation = get_recommendation(error_type, request.log_text)

    # 모니터링: 장애 유형/위험도별 예측 횟수 기록
    metrics.FAULT_PREDICTION_COUNT.labels(error_type=error_type).inc()
    metrics.RISK_PREDICTION_COUNT.labels(risk_level=risk_level).inc()

    return {
        "error_type": error_type,
        "risk_level": risk_level,
        "confidence": round(confidence, 4),
        "recommendation": recommendation,
        "model_source": "keyword_fallback" if classifier.is_fallback else "ml_pipeline",
    }


# =============================================================
# 확장 기능 1: 센서 이상탐지 (규칙 기반)
# =============================================================
@app.post("/detect/sensor", response_model=schemas.SensorDetectResponse, tags=["센서"])
def detect_sensor(request: schemas.SensorDetectRequest) -> dict:
    """센서 측정값을 임계값 규칙과 비교해 이상 여부를 판정한다."""
    result = detect_sensor_anomaly(
        battery_level=request.battery_level,
        temperature=request.temperature,
        humidity=request.humidity,
        co_ppm=request.co_ppm,
        motor_current=request.motor_current,
        lidar_status=request.lidar_status,
    )
    metrics.RISK_PREDICTION_COUNT.labels(risk_level=result["risk_level"]).inc()
    return result


# =============================================================
# 확장 기능 2: 야외 운행 위험도 (규칙 기반)
# =============================================================
@app.post("/predict/outdoor-risk", response_model=schemas.OutdoorRiskResponse, tags=["야외 운행"])
def outdoor_risk(request: schemas.OutdoorRiskRequest) -> dict:
    """기상 조건으로 야외 로봇 운행 가능 여부를 판정한다."""
    result = predict_outdoor_risk(
        weather=request.weather,
        rainfall=request.rainfall,
        wind_speed=request.wind_speed,
        pm25=request.pm25,
    )
    # GO/CAUTION/STOP을 NORMAL/WARNING/DANGER로 환산해 위험도 통계에 반영
    operation_to_risk = {"GO": "NORMAL", "CAUTION": "WARNING", "STOP": "DANGER"}
    metrics.RISK_PREDICTION_COUNT.labels(
        risk_level=operation_to_risk[result["operation_risk"]]
    ).inc()
    return result


# =============================================================
# 로봇 상태 (REST + WebSocket)
# =============================================================
@app.get("/robots/status", response_model=list[schemas.RobotStatus], tags=["로봇 관제"])
def robots_status() -> list[dict]:
    """현재 mock 로봇 전체의 상태 목록을 반환한다 (1회성 조회)."""
    return fleet.snapshot()["robots"]


@app.websocket("/ws/robot-status")
async def ws_robot_status(websocket: WebSocket) -> None:
    """로봇 상태를 2초 주기로 push하는 실시간 스트림.

    대시보드(app.js)가 이 소켓에 연결해 로봇 카드 UI를 실시간 갱신한다.
    """
    await manager.connect(websocket)
    try:
        # 연결 직후 현재 상태를 즉시 1회 전송 (첫 화면이 빨리 뜨도록)
        await websocket.send_json(fleet.snapshot())
        # 이후에는 broadcaster가 push하므로, 여기서는 연결 유지만 담당
        while True:
            await websocket.receive_text()  # 클라이언트 ping 등 수신 대기
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


# =============================================================
# 웹 대시보드 (정적 파일) — 반드시 API 라우트 등록 후 마지막에 mount
# =============================================================
if DASHBOARD_DIR.exists():
    app.mount("/", StaticFiles(directory=str(DASHBOARD_DIR), html=True), name="dashboard")
