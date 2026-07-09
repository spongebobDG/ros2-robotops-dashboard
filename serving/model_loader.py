"""
[파일 역할]
학습된 장애 분류 모델을 로드하고 예측을 수행하는 모듈.

동작 방식 (2단계 폴백 구조):
    1순위: models/fault_classifier.joblib (TF-IDF + LogisticRegression Pipeline)
           -> 학습 시 Pipeline 전체를 저장했으므로 vectorizer 걱정 없이 바로 예측 가능
    2순위: 모델 파일이 없으면 '키워드 규칙 기반' 분류기로 동작
           -> CI 환경이나 모델 학습 전에도 API가 항상 응답할 수 있게 한다.

전처리 일관성:
    학습 때 사용한 clean_text()를 예측 시에도 동일하게 적용한다.
    (학습-서빙 전처리 불일치는 실무에서 가장 흔한 배포 사고 중 하나)
"""

import json
import sys
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from etl.preprocess_logs import clean_text  # noqa: E402 (학습과 동일한 전처리 재사용)

MODEL_PATH = ROOT / "models" / "fault_classifier.joblib"
MODEL_INFO_PATH = ROOT / "models" / "model_info.json"

# -------------------------------------------------------------
# 폴백용 키워드 규칙 (모델 파일이 없을 때만 사용)
# 순서가 중요하다: 위에서부터 먼저 매칭되는 유형으로 분류
# -------------------------------------------------------------
KEYWORD_RULES = [
    # DOCKER/BUILD를 BATTERY보다 먼저 검사한다:
    # "docker"에 배터리 키워드 "dock"이 부분 매칭되는 오분류를 막기 위함
    ("DOCKER_ERROR", ["docker", "container", "image", "compose", "oom"]),
    ("BUILD_ERROR", ["colcon", "cmake", "build", "compilation", "rosdep", "ament"]),
    ("TF_ERROR", ["tf ", "tf2", "transform", "base_link", "frame"]),
    ("NAVIGATION_ERROR", ["nav2", "path", "planner", "costmap", "navigation", "amcl", "goal"]),
    ("LIDAR_ERROR", ["lidar", "scan", "laser", "rplidar", "velodyne", "point cloud"]),
    ("BATTERY_ERROR", ["battery", "voltage", "charging", "dock"]),
    ("MOTOR_ERROR", ["motor", "wheel", "encoder", "torque", "overcurrent"]),
    ("NETWORK_ERROR", ["network", "wifi", "dds", "connection", "websocket", "latency", "eth0"]),
    ("SENSOR_ERROR", ["imu", "camera", "gps", "ultrasonic", "sensor", "depth"]),
]


class FaultClassifier:
    """장애 로그 → 장애 유형 분류기 (ML 모델 + 키워드 폴백)."""

    def __init__(self) -> None:
        self.pipeline = None
        self.info: dict = {}
        self.reload()

    def reload(self) -> None:
        """모델 파일을 (다시) 로드한다. 재학습 후 서버 재시작 없이 호출 가능."""
        if MODEL_PATH.exists():
            try:
                self.pipeline = joblib.load(MODEL_PATH)
                print(f"[model_loader] ML 파이프라인 로드 완료: {MODEL_PATH}")
            except Exception as e:
                # 파일이 손상된 경우 등 — 폴백 모드로 전환하고 서버는 계속 동작
                print(f"[model_loader] 모델 로드 실패, 키워드 폴백 사용: {e}")
                self.pipeline = None
        else:
            print("[model_loader] 모델 파일 없음 → 키워드 규칙 기반으로 동작합니다. "
                  "(python training/train_fault_classifier.py 로 학습 가능)")
            self.pipeline = None

        # 모델 메타정보 로드 (없으면 폴백 정보)
        if MODEL_INFO_PATH.exists():
            try:
                self.info = json.loads(MODEL_INFO_PATH.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self.info = {}
        else:
            self.info = {}

    @property
    def is_fallback(self) -> bool:
        """ML 모델 없이 키워드 규칙으로 동작 중인지 여부."""
        return self.pipeline is None

    def predict(self, log_text: str) -> tuple[str, float]:
        """로그 한 줄을 분류한다. 반환: (장애 유형, 확신도 0~1)."""
        if self.pipeline is not None:
            return self._predict_ml(log_text)
        return self._predict_keyword(log_text)

    def _predict_ml(self, log_text: str) -> tuple[str, float]:
        """학습된 sklearn Pipeline으로 예측한다."""
        cleaned = clean_text(log_text)  # 학습과 동일한 전처리 적용 (중요!)
        proba = self.pipeline.predict_proba([cleaned])[0]
        best_idx = proba.argmax()
        error_type = self.pipeline.classes_[best_idx]
        confidence = float(proba[best_idx])
        return error_type, confidence

    def _predict_keyword(self, log_text: str) -> tuple[str, float]:
        """폴백: 키워드 매칭으로 분류한다. 확신도는 고정값 0.5를 준다."""
        text = log_text.lower()
        for error_type, keywords in KEYWORD_RULES:
            if any(kw in text for kw in keywords):
                return error_type, 0.5
        # 아무 키워드도 없으면 정보성 로그로 간주
        return "NORMAL", 0.5

    def model_info(self) -> dict:
        """현재 서빙 중인 모델의 메타 정보를 반환한다 (GET /model-info 용)."""
        if self.info and not self.is_fallback:
            return {
                "model_name": self.info.get("model_name", "robotops-fault-classifier"),
                "model_type": self.info.get("model_type", "sklearn Pipeline"),
                "version": self.info.get("version", "unknown"),
                "trained_at": self.info.get("trained_at", "unknown"),
                "metrics": self.info.get("metrics", {}),
                "labels": self.info.get("labels", []),
                "is_fallback": False,
            }
        return {
            "model_name": "keyword-fallback-classifier",
            "model_type": "규칙 기반 (키워드 매칭)",
            "version": "0.0.0",
            "trained_at": "N/A",
            "metrics": {},
            "labels": [rule[0] for rule in KEYWORD_RULES] + ["NORMAL"],
            "is_fallback": True,
        }


# 앱 전체에서 하나의 분류기 인스턴스를 공유한다 (모델을 매 요청마다 로드하지 않기 위함)
classifier = FaultClassifier()
