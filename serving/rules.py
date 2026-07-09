"""
[파일 역할]
규칙 기반 판정 로직 모음 (확장 기능 2가지).

    1. 센서 이상탐지: 배터리/온도/습도/CO/모터전류/라이다 값을 임계값과 비교
    2. 야외 운행 위험도: 날씨/강수량/풍속/미세먼지로 운행 가능 여부 판정

왜 규칙 기반인가?
    - 센서 임계값은 도메인 지식(안전 기준)이 명확해서 규칙이 더 신뢰할 수 있고
      설명 가능(explainable)하다.
    - 추후 데이터가 쌓이면 IsolationForest 같은 ML 이상탐지로 교체할 수 있도록
      함수 인터페이스를 단순하게 유지한다 (입력 → 상태/사유 반환).
"""

# -------------------------------------------------------------
# 위험도 레벨 상수 (숫자가 클수록 위험)
# -------------------------------------------------------------
NORMAL = "NORMAL"
WARNING = "WARNING"
DANGER = "DANGER"
_LEVEL_ORDER = {NORMAL: 0, WARNING: 1, DANGER: 2}

# -------------------------------------------------------------
# 센서 임계값 (프로젝트 스펙 기준)
# -------------------------------------------------------------
BATTERY_WARNING = 20      # % 미만이면 WARNING
BATTERY_DANGER = 10       # % 미만이면 DANGER
CO_WARNING = 200          # ppm 초과 시 WARNING
CO_DANGER = 400           # ppm 초과 시 DANGER
MOTOR_CURRENT_LIMIT = 15  # A 초과 시 WARNING (정격 전류 기준)
MOTOR_CURRENT_DANGER = 25 # A 초과 시 DANGER (과전류 — 모터 손상 위험)
TEMP_WARNING = 55         # °C 초과 시 WARNING
TEMP_DANGER = 70          # °C 초과 시 DANGER
HUMIDITY_WARNING = 90     # % 초과 시 WARNING (결로/침수 위험)

# -------------------------------------------------------------
# 야외 운행 임계값 (프로젝트 스펙 기준)
# -------------------------------------------------------------
RAIN_WARNING = 10         # mm/h 초과 시 WARNING
RAIN_DANGER = 30          # mm/h 초과 시 DANGER
WIND_WARNING = 8          # m/s 초과 시 WARNING
WIND_DANGER = 14          # m/s 초과 시 DANGER
PM25_WARNING = 35         # µg/m³ 초과 시 WARNING
PM25_DANGER = 75          # µg/m³ 초과 시 DANGER

# 날씨 문자열 자체로 판정되는 경우
WEATHER_DANGER = {"storm", "typhoon", "heavy_snow", "thunderstorm"}
WEATHER_WARNING = {"rain", "snow", "fog", "drizzle"}


def _worse(level_a: str, level_b: str) -> str:
    """두 위험도 중 더 나쁜 쪽을 반환한다."""
    return level_a if _LEVEL_ORDER[level_a] >= _LEVEL_ORDER[level_b] else level_b


def detect_sensor_anomaly(
    battery_level: float,
    temperature: float,
    humidity: float,
    co_ppm: float,
    motor_current: float,
    lidar_status: str = "ok",
) -> dict:
    """센서 값들을 임계값과 비교해 종합 상태를 판정한다.

    반환: {"sensor_status": ..., "risk_level": ..., "reason": ...}
    """
    level = NORMAL
    reasons: list[str] = []

    # --- 배터리 ---
    if battery_level < BATTERY_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"배터리 {battery_level:.0f}% (긴급: {BATTERY_DANGER}% 미만)")
    elif battery_level < BATTERY_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"배터리 {battery_level:.0f}% (경고: {BATTERY_WARNING}% 미만)")

    # --- 일산화탄소 ---
    if co_ppm > CO_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"CO {co_ppm:.0f}ppm (위험: {CO_DANGER}ppm 초과)")
    elif co_ppm > CO_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"CO {co_ppm:.0f}ppm (경고: {CO_WARNING}ppm 초과)")

    # --- 라이다 ---
    if lidar_status == "timeout":
        level = _worse(level, DANGER)
        reasons.append("라이다 응답 없음 (timeout) — 자율주행 불가")
    elif lidar_status == "degraded":
        level = _worse(level, WARNING)
        reasons.append("라이다 성능 저하 (degraded)")

    # --- 모터 전류 ---
    if motor_current > MOTOR_CURRENT_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"모터 과전류 {motor_current:.1f}A (위험: {MOTOR_CURRENT_DANGER}A 초과)")
    elif motor_current > MOTOR_CURRENT_LIMIT:
        level = _worse(level, WARNING)
        reasons.append(f"모터 전류 {motor_current:.1f}A (경고: 정격 {MOTOR_CURRENT_LIMIT}A 초과)")

    # --- 온도 ---
    if temperature > TEMP_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"본체 온도 {temperature:.0f}°C (위험: {TEMP_DANGER}°C 초과)")
    elif temperature > TEMP_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"본체 온도 {temperature:.0f}°C (경고: {TEMP_WARNING}°C 초과)")

    # --- 습도 ---
    if humidity > HUMIDITY_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"습도 {humidity:.0f}% (경고: 결로/침수 위험)")

    if not reasons:
        reasons.append("모든 센서 값이 정상 범위입니다.")

    return {
        "sensor_status": level,
        "risk_level": level,
        "reason": " / ".join(reasons),
    }


def predict_outdoor_risk(
    weather: str,
    rainfall: float,
    wind_speed: float,
    pm25: float,
) -> dict:
    """야외 환경 조건으로 로봇 운행 가능 여부를 판정한다.

    반환: {"operation_risk": GO/CAUTION/STOP,
           "operation_risk_label": 한글 판정, "reason": ...}
    """
    level = NORMAL
    reasons: list[str] = []
    weather_normalized = (weather or "").strip().lower()

    # --- 날씨 문자열 ---
    if weather_normalized in WEATHER_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"악천후 ({weather_normalized}) — 운행 중지 대상")
    elif weather_normalized in WEATHER_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"기상 주의 ({weather_normalized})")

    # --- 강수량 ---
    if rainfall > RAIN_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"강수량 {rainfall:.0f}mm/h (위험: {RAIN_DANGER}mm 초과)")
    elif rainfall > RAIN_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"강수량 {rainfall:.0f}mm/h (경고: {RAIN_WARNING}mm 초과)")

    # --- 풍속 ---
    if wind_speed > WIND_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"풍속 {wind_speed:.0f}m/s (위험: {WIND_DANGER}m/s 초과)")
    elif wind_speed > WIND_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"풍속 {wind_speed:.0f}m/s (경고: {WIND_WARNING}m/s 초과)")

    # --- 초미세먼지 (센서 오염/장비 보호 목적) ---
    if pm25 > PM25_DANGER:
        level = _worse(level, DANGER)
        reasons.append(f"PM2.5 {pm25:.0f}µg/m³ (위험: {PM25_DANGER} 초과)")
    elif pm25 > PM25_WARNING:
        level = _worse(level, WARNING)
        reasons.append(f"PM2.5 {pm25:.0f}µg/m³ (경고: {PM25_WARNING} 초과)")

    if not reasons:
        reasons.append("기상 조건 양호 — 정상 운행 가능합니다.")

    # 위험도 → 운행 판정으로 변환
    risk_to_operation = {
        NORMAL: ("GO", "운행 가능"),
        WARNING: ("CAUTION", "주의 운행"),
        DANGER: ("STOP", "운행 중지"),
    }
    operation_risk, label = risk_to_operation[level]

    return {
        "operation_risk": operation_risk,
        "operation_risk_label": label,
        "reason": " / ".join(reasons),
    }
