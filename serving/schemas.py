"""
[파일 역할]
FastAPI의 요청(Request)/응답(Response) 데이터 형식을 Pydantic 모델로 정의한다.

Pydantic을 쓰는 이유:
    - 잘못된 타입/누락된 필드를 API 진입 시점에 자동으로 검증해 준다.
    - Swagger 문서(/docs)에 입력/출력 예시가 자동으로 표시된다.
"""

from pydantic import BaseModel, Field


# =============================================================
# 1) 장애 로그 진단 (POST /diagnose/log)
# =============================================================
class LogDiagnoseRequest(BaseModel):
    """진단할 로그 한 줄."""
    log_text: str = Field(
        ...,
        min_length=1,
        description="ROS2 로그 문장",
        examples=["[ERROR] nav2_controller failed to compute path"],
    )


class LogDiagnoseResponse(BaseModel):
    """장애 진단 결과."""
    error_type: str = Field(description="장애 유형 (예: NAVIGATION_ERROR)")
    risk_level: str = Field(description="위험도 (NORMAL / WARNING / DANGER)")
    confidence: float = Field(description="모델 예측 확신도 (0~1)")
    recommendation: str = Field(description="권장 조치 방법")
    model_source: str = Field(description="예측에 사용된 모델 (ml_pipeline / keyword_fallback)")


# =============================================================
# 2) 센서 이상탐지 (POST /detect/sensor)
# =============================================================
class SensorDetectRequest(BaseModel):
    """로봇 센서 측정값 묶음."""
    battery_level: float = Field(..., ge=0, le=100, description="배터리 잔량 (%)")
    temperature: float = Field(..., description="본체 온도 (°C)")
    humidity: float = Field(..., ge=0, le=100, description="습도 (%)")
    co_ppm: float = Field(..., ge=0, description="일산화탄소 농도 (ppm)")
    motor_current: float = Field(..., ge=0, description="모터 전류 (A)")
    lidar_status: str = Field("ok", description="라이다 상태 (ok / timeout / degraded)")


class SensorDetectResponse(BaseModel):
    """센서 이상탐지 결과."""
    sensor_status: str = Field(description="종합 상태 (NORMAL / WARNING / DANGER)")
    risk_level: str = Field(description="위험도 (NORMAL / WARNING / DANGER)")
    reason: str = Field(description="판정 근거 (규칙 기반)")


# =============================================================
# 3) 야외 운행 위험도 (POST /predict/outdoor-risk)
# =============================================================
class OutdoorRiskRequest(BaseModel):
    """야외 환경 정보."""
    weather: str = Field("clear", description="날씨 (clear / rain / snow / storm 등)")
    rainfall: float = Field(..., ge=0, description="시간당 강수량 (mm)")
    wind_speed: float = Field(..., ge=0, description="풍속 (m/s)")
    pm25: float = Field(..., ge=0, description="초미세먼지 농도 (µg/m³)")


class OutdoorRiskResponse(BaseModel):
    """야외 운행 위험도 판정 결과."""
    operation_risk: str = Field(description="운행 판정 (GO / CAUTION / STOP)")
    operation_risk_label: str = Field(description="한글 판정 (운행 가능 / 주의 운행 / 운행 중지)")
    reason: str = Field(description="판정 근거 (규칙 기반)")


# =============================================================
# 4) 로봇 상태 (GET /robots/status, WebSocket /ws/robot-status)
# =============================================================
class RobotStatus(BaseModel):
    """로봇 1대의 현재 상태."""
    robot_id: str
    connection_status: str = Field(description="connected / disconnected")
    battery_level: float = Field(description="배터리 잔량 (%)")
    current_mode: str = Field(description="AUTO_NAV / MANUAL / CHARGING / IDLE 등")
    velocity: float = Field(description="현재 속도 (m/s)")
    lidar_status: str = Field(description="ok / timeout / degraded")
    last_error: str | None = Field(default=None, description="마지막 발생 에러 로그")
    risk_level: str = Field(description="NORMAL / WARNING / DANGER")


# =============================================================
# 5) 모델 정보 (GET /model-info)
# =============================================================
class ModelInfoResponse(BaseModel):
    """현재 서빙 중인 모델의 메타 정보."""
    model_name: str
    model_type: str
    version: str
    trained_at: str
    metrics: dict = Field(description="검증 성능 (accuracy, macro_f1, weighted_f1)")
    labels: list[str] = Field(description="분류 가능한 장애 유형 목록")
    is_fallback: bool = Field(description="ML 모델이 없어 키워드 규칙으로 동작 중인지 여부")
