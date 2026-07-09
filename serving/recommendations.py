"""
[파일 역할]
장애 유형(error_type)별 위험도와 권장 조치 방법을 제공한다.

기본 동작: 규칙 기반 매핑 테이블 (외부 API 없이 항상 동작)
확장 동작: .env에 GEMINI_API_KEY가 설정되어 있으면 Gemini API로
           로그 문맥에 맞는 조치 문구를 생성한다. 실패 시 규칙 기반으로 자동 폴백.
"""

import os
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-2.0-flash:generateContent"
)

# -------------------------------------------------------------
# 장애 유형별 기본 위험도 + 권장 조치 (규칙 기반)
# 실무에서 흔히 쓰는 1차 대응(runbook) 형식으로 작성
# -------------------------------------------------------------
FAULT_KNOWLEDGE = {
    "NAVIGATION_ERROR": {
        "risk_level": "DANGER",
        "recommendation": (
            "① 로봇을 원격 정지 후 현재 위치 확인 "
            "② 목표 지점 주변 장애물/통행 불가 구역 확인 "
            "③ costmap 파라미터(inflation_radius) 점검 "
            "④ 지도와 실제 환경이 달라졌다면 SLAM으로 지도 재작성"
        ),
    },
    "LIDAR_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① /scan 토픽 발행 주기 확인 (ros2 topic hz /scan) "
            "② 라이다 전원/USB 케이블 연결 상태 점검 "
            "③ 드라이버 노드 재시작 "
            "④ 렌즈 오염 시 클리닝 후 재확인"
        ),
    },
    "TF_ERROR": {
        "risk_level": "DANGER",
        "recommendation": (
            "① tf 트리 확인 (ros2 run tf2_tools view_frames) "
            "② map→odom→base_link 변환 발행 노드(amcl, odometry) 동작 확인 "
            "③ 시간 동기화(chrony/NTP) 상태 점검 "
            "④ 로봇 재시작 전 localization 노드부터 순서대로 재기동"
        ),
    },
    "BATTERY_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① 즉시 충전 스테이션으로 복귀 명령 "
            "② 배터리 잔량/전압/온도 텔레메트리 확인 "
            "③ 반복 발생 시 배터리 셀 밸런스 점검 "
            "④ 저전압 차단 임계값 설정 확인"
        ),
    },
    "MOTOR_ERROR": {
        "risk_level": "DANGER",
        "recommendation": (
            "① 비상 정지 후 로봇 접근 금지 구역 설정 "
            "② 모터 전류/온도 로그 확인 (과부하 여부) "
            "③ 바퀴 걸림/이물질 확인 "
            "④ 모터 드라이버 오류 코드 조회 후 제조사 매뉴얼 대조"
        ),
    },
    "BUILD_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① 누락 의존성 설치 (rosdep install --from-paths src -y) "
            "② 패키지 버전 호환성 확인 (ROS2 배포판 일치 여부) "
            "③ build/ install/ 폴더 삭제 후 클린 빌드 "
            "④ colcon build --packages-select <패키지>로 문제 패키지만 재빌드"
        ),
    },
    "DOCKER_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① 컨테이너 로그 확인 (docker logs <컨테이너>) "
            "② 메모리/디스크 여유 공간 확인 "
            "③ 이미지 재빌드 또는 재풀 (docker compose pull) "
            "④ 볼륨 마운트 경로/권한 점검"
        ),
    },
    "NETWORK_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① 로봇-관제서버 간 ping/신호 세기 확인 "
            "② ROS_DOMAIN_ID 일치 여부 확인 "
            "③ DDS 미들웨어 설정(FastDDS/CycloneDDS) 점검 "
            "④ AP 로밍 구간이면 네트워크 커버리지 보강 검토"
        ),
    },
    "SENSOR_ERROR": {
        "risk_level": "WARNING",
        "recommendation": (
            "① 해당 센서 토픽 발행 상태 확인 "
            "② 센서 전원/커넥터 재연결 "
            "③ 드라이버 노드 재시작 "
            "④ 캘리브레이션 값 초기화 후 재보정"
        ),
    },
    "NORMAL": {
        "risk_level": "NORMAL",
        "recommendation": "정상 로그입니다. 별도 조치가 필요하지 않습니다.",
    },
}

# 알 수 없는 유형이 들어왔을 때의 안전한 기본값
DEFAULT_KNOWLEDGE = {
    "risk_level": "WARNING",
    "recommendation": "알 수 없는 장애 유형입니다. 로그 원문을 확인하고 담당자에게 전달하세요.",
}


def get_risk_level(error_type: str) -> str:
    """장애 유형의 기본 위험도를 반환한다."""
    return FAULT_KNOWLEDGE.get(error_type, DEFAULT_KNOWLEDGE)["risk_level"]


def _generate_with_gemini(log_text: str, error_type: str) -> str | None:
    """(선택 기능) Gemini API로 로그 문맥에 맞는 조치 문구를 생성한다.

    실패하면 None을 반환하고 호출부에서 규칙 기반으로 폴백한다.
    API 키는 .env에서만 읽는다 — 코드에 하드코딩 금지.
    """
    prompt = (
        "당신은 ROS2 로봇 운영 엔지니어입니다. 아래 장애 로그에 대한 "
        "1차 대응 조치를 한국어로 3~4단계, 200자 이내로 제시하세요.\n"
        f"장애 유형: {error_type}\n로그: {log_text}"
    )
    try:
        resp = requests.post(
            GEMINI_URL,
            params={"key": GEMINI_API_KEY},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        # 네트워크 오류/쿼터 초과 등 어떤 이유로든 실패하면 조용히 폴백
        return None


def get_recommendation(error_type: str, log_text: str = "") -> str:
    """장애 유형에 대한 권장 조치 문구를 반환한다.

    GEMINI_API_KEY가 설정되어 있으면 LLM 생성 문구를 우선 사용하고,
    실패하거나 키가 없으면 규칙 기반 매핑을 사용한다.
    """
    if GEMINI_API_KEY and log_text:
        llm_text = _generate_with_gemini(log_text, error_type)
        if llm_text:
            return llm_text

    return FAULT_KNOWLEDGE.get(error_type, DEFAULT_KNOWLEDGE)["recommendation"]
