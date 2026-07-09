"""
[파일 역할]
FastAPI 서버(serving/main.py) 통합 테스트.

TestClient로 실제 HTTP 요청을 보내 전 엔드포인트를 검증한다.
모델 파일이 있으면 ML 경로를, 없으면 키워드 폴백 경로를 자동으로 타므로
CI(모델 미학습 상태)에서도 항상 통과해야 한다.

실행 방법:
    pytest tests/test_api.py -v
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serving.main import app
from serving.model_loader import FaultClassifier


@pytest.fixture(scope="module")
def client():
    """TestClient fixture — with 문으로 감싸야 lifespan(시작 훅)이 실행된다."""
    with TestClient(app) as c:
        yield c


class TestHealth:
    def test_health_returns_ok(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


class TestDiagnoseLog:
    """핵심 기능: 장애 로그 진단 API."""

    def test_navigation_error_diagnosis(self, client):
        resp = client.post("/diagnose/log", json={
            "log_text": "[ERROR] nav2_controller failed to compute path"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["error_type"] == "NAVIGATION_ERROR"
        assert data["risk_level"] == "DANGER"
        assert 0.0 <= data["confidence"] <= 1.0
        assert len(data["recommendation"]) > 0

    def test_lidar_error_diagnosis(self, client):
        resp = client.post("/diagnose/log", json={
            "log_text": "[WARN] lidar scan timeout, no data received"
        })
        assert resp.status_code == 200
        assert resp.json()["error_type"] == "LIDAR_ERROR"

    def test_normal_log_diagnosis(self, client):
        resp = client.post("/diagnose/log", json={
            "log_text": "[INFO] robot is operating normally"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["error_type"] == "NORMAL"
        assert data["risk_level"] == "NORMAL"

    def test_empty_log_rejected(self, client):
        """빈 로그는 Pydantic 검증(min_length=1)에서 422로 거부되어야 한다."""
        resp = client.post("/diagnose/log", json={"log_text": ""})
        assert resp.status_code == 422

    def test_missing_field_rejected(self, client):
        resp = client.post("/diagnose/log", json={})
        assert resp.status_code == 422


class TestKeywordFallback:
    """모델 파일이 없을 때의 폴백 분류기 검증 (CI 안전장치)."""

    def test_fallback_classifier_works_without_model(self, monkeypatch):
        clf = FaultClassifier()
        monkeypatch.setattr(clf, "pipeline", None)  # 모델이 없는 상황 강제

        error_type, confidence = clf.predict("[ERROR] docker container exited with code 1")
        assert error_type == "DOCKER_ERROR"
        assert confidence == 0.5
        assert clf.is_fallback

    def test_fallback_unknown_text_is_normal(self, monkeypatch):
        clf = FaultClassifier()
        monkeypatch.setattr(clf, "pipeline", None)
        error_type, _ = clf.predict("hello world")
        assert error_type == "NORMAL"


class TestSensorDetect:
    def test_normal_sensor_values(self, client):
        resp = client.post("/detect/sensor", json={
            "battery_level": 80, "temperature": 35, "humidity": 50,
            "co_ppm": 10, "motor_current": 8, "lidar_status": "ok",
        })
        assert resp.status_code == 200
        assert resp.json()["sensor_status"] == "NORMAL"

    def test_danger_sensor_values(self, client):
        resp = client.post("/detect/sensor", json={
            "battery_level": 5, "temperature": 35, "humidity": 50,
            "co_ppm": 10, "motor_current": 8, "lidar_status": "ok",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["sensor_status"] == "DANGER"
        assert "배터리" in data["reason"]

    def test_invalid_battery_rejected(self, client):
        """배터리 150%는 검증 오류(422)여야 한다."""
        resp = client.post("/detect/sensor", json={
            "battery_level": 150, "temperature": 35, "humidity": 50,
            "co_ppm": 10, "motor_current": 8, "lidar_status": "ok",
        })
        assert resp.status_code == 422


class TestOutdoorRisk:
    def test_clear_weather_go(self, client):
        resp = client.post("/predict/outdoor-risk", json={
            "weather": "clear", "rainfall": 0, "wind_speed": 3, "pm25": 20,
        })
        assert resp.status_code == 200
        assert resp.json()["operation_risk"] == "GO"

    def test_storm_stop(self, client):
        resp = client.post("/predict/outdoor-risk", json={
            "weather": "storm", "rainfall": 40, "wind_speed": 16, "pm25": 20,
        })
        assert resp.status_code == 200
        assert resp.json()["operation_risk"] == "STOP"


class TestRobotStatus:
    def test_robots_status_returns_five_robots(self, client):
        resp = client.get("/robots/status")
        assert resp.status_code == 200
        robots = resp.json()
        assert len(robots) == 5
        # 응답 스키마의 필수 필드 확인
        for field in ("robot_id", "battery_level", "current_mode", "risk_level"):
            assert field in robots[0]

    def test_websocket_streams_robot_status(self, client):
        """WebSocket 연결 시 로봇 상태 스냅샷을 즉시 1회 수신해야 한다."""
        with client.websocket_connect("/ws/robot-status") as ws:
            data = ws.receive_json()
            assert "robots" in data
            assert len(data["robots"]) == 5


class TestMlopsEndpoints:
    def test_model_info(self, client):
        resp = client.get("/model-info")
        assert resp.status_code == 200
        data = resp.json()
        assert "model_name" in data
        assert "version" in data
        assert isinstance(data["is_fallback"], bool)

    def test_metrics_exposed(self, client):
        """Prometheus 텍스트 포맷으로 메트릭이 노출되어야 한다."""
        # 카운터가 최소 1 이상 기록되도록 요청 하나를 먼저 보낸다
        client.get("/health")
        resp = client.get("/metrics")
        assert resp.status_code == 200
        body = resp.text
        assert "api_request_count" in body
        assert "websocket_connection_count" in body
