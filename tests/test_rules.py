"""
[파일 역할]
규칙 기반 판정(serving/rules.py) 단위 테스트 — 임계값 경계 조건을 중점 검증.

실행 방법:
    pytest tests/test_rules.py -v
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serving.rules import detect_sensor_anomaly, predict_outdoor_risk

# 정상 범위의 기본 센서 값 (테스트마다 하나씩만 바꿔서 검증한다)
NORMAL_SENSOR = dict(
    battery_level=80, temperature=35, humidity=50,
    co_ppm=10, motor_current=8, lidar_status="ok",
)


class TestSensorRules:
    """센서 이상탐지 임계값 검증."""

    def test_all_normal(self):
        result = detect_sensor_anomaly(**NORMAL_SENSOR)
        assert result["sensor_status"] == "NORMAL"

    def test_battery_warning_below_20(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "battery_level": 19})
        assert result["sensor_status"] == "WARNING"

    def test_battery_danger_below_10(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "battery_level": 9})
        assert result["sensor_status"] == "DANGER"

    def test_battery_exactly_20_is_normal(self):
        """경계값: 정확히 20%는 '미만'이 아니므로 정상이어야 한다."""
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "battery_level": 20})
        assert result["sensor_status"] == "NORMAL"

    def test_co_warning_above_200(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "co_ppm": 201})
        assert result["sensor_status"] == "WARNING"

    def test_co_danger_above_400(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "co_ppm": 401})
        assert result["sensor_status"] == "DANGER"

    def test_lidar_timeout_is_danger(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "lidar_status": "timeout"})
        assert result["sensor_status"] == "DANGER"
        assert "라이다" in result["reason"]

    def test_motor_overcurrent_warning(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "motor_current": 16})
        assert result["sensor_status"] == "WARNING"

    def test_worst_level_wins(self):
        """여러 이상이 동시 발생하면 가장 나쁜 위험도로 판정되어야 한다."""
        result = detect_sensor_anomaly(
            **{**NORMAL_SENSOR, "battery_level": 19, "lidar_status": "timeout"}
        )
        assert result["sensor_status"] == "DANGER"

    def test_reason_included(self):
        result = detect_sensor_anomaly(**{**NORMAL_SENSOR, "battery_level": 5})
        assert "배터리" in result["reason"]


class TestOutdoorRules:
    """야외 운행 위험도 임계값 검증."""

    def test_clear_weather_is_go(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=3, pm25=20)
        assert result["operation_risk"] == "GO"

    def test_rainfall_warning_above_10(self):
        result = predict_outdoor_risk(weather="clear", rainfall=11, wind_speed=3, pm25=20)
        assert result["operation_risk"] == "CAUTION"

    def test_rainfall_danger_above_30(self):
        result = predict_outdoor_risk(weather="clear", rainfall=31, wind_speed=3, pm25=20)
        assert result["operation_risk"] == "STOP"

    def test_wind_warning_above_8(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=9, pm25=20)
        assert result["operation_risk"] == "CAUTION"

    def test_wind_danger_above_14(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=15, pm25=20)
        assert result["operation_risk"] == "STOP"

    def test_pm25_warning_above_35(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=3, pm25=36)
        assert result["operation_risk"] == "CAUTION"

    def test_pm25_danger_above_75(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=3, pm25=76)
        assert result["operation_risk"] == "STOP"

    def test_storm_weather_is_stop(self):
        result = predict_outdoor_risk(weather="storm", rainfall=0, wind_speed=3, pm25=20)
        assert result["operation_risk"] == "STOP"

    def test_korean_label_matches(self):
        result = predict_outdoor_risk(weather="clear", rainfall=0, wind_speed=3, pm25=20)
        assert result["operation_risk_label"] == "운행 가능"
