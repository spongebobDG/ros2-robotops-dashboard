"""
[파일 역할]
mock 로봇 5대의 상태를 시뮬레이션하는 모듈.

실제 환경에서는 ROS2 토픽(/robot_status, /battery_state 등)을 구독해서
로봇 상태를 받아오지만, 이 프로젝트에서는 로봇 없이도 대시보드가 동작하도록
현실적인 상태 변화를 시뮬레이션한다.

시뮬레이션 규칙:
    - 배터리는 주행 중이면 서서히 감소, 충전 중이면 증가
    - 배터리가 15% 아래로 내려가면 자동으로 복귀(RETURN_TO_DOCK) 모드
    - 낮은 확률로 라이다 timeout, 연결 끊김, 에러 로그 발생
    - 상태에 따라 risk_level(NORMAL/WARNING/DANGER) 자동 계산

교체 포인트:
    실제 ROS2 연동 시 이 모듈만 rosbridge/rclpy 구독 코드로 바꾸면
    나머지(API, WebSocket, 대시보드)는 수정 없이 그대로 동작한다.
"""

import random
from datetime import datetime, timezone

# 로봇이 순찰 중 발생시킬 수 있는 에러 로그 후보 (유형, 로그 문장)
ERROR_POOL = [
    ("WARNING", "[WARN] lidar scan timeout, no data received for 3 seconds"),
    ("DANGER", "[ERROR] nav2_controller failed to compute path to goal"),
    ("DANGER", "[ERROR] TF transform unavailable from map to base_link"),
    ("WARNING", "[WARN] wifi signal strength low: -78 dBm"),
    ("WARNING", "[WARN] motor temperature exceeds 60 degrees"),
]

MODES = ["AUTO_NAV", "PATROL", "IDLE", "MANUAL"]


class MockRobot:
    """로봇 1대의 상태를 시뮬레이션한다."""

    def __init__(self, robot_id: str) -> None:
        self.robot_id = robot_id
        self.connection_status = "connected"
        self.battery_level = random.uniform(55, 100)
        self.current_mode = random.choice(MODES)
        self.velocity = 0.0
        self.lidar_status = "ok"
        self.last_error: str | None = None
        self.risk_level = "NORMAL"

    def step(self) -> None:
        """상태를 1스텝(약 2초) 진행시킨다."""
        # 낮은 확률(2%)로 연결 끊김/복구 발생
        if random.random() < 0.02:
            self.connection_status = (
                "disconnected" if self.connection_status == "connected" else "connected"
            )
        if self.connection_status == "disconnected":
            # 끊긴 로봇은 최신 텔레메트리가 없으므로 속도만 0으로 표시
            self.velocity = 0.0
            self.risk_level = "DANGER"
            self.last_error = "[ERROR] connection to fleet server lost"
            return

        # --- 배터리 시뮬레이션 ---
        if self.current_mode == "CHARGING":
            self.battery_level = min(100.0, self.battery_level + random.uniform(0.8, 1.5))
            if self.battery_level >= 95:
                self.current_mode = random.choice(["AUTO_NAV", "PATROL"])
        else:
            drain = random.uniform(0.05, 0.3) if self.current_mode != "IDLE" else 0.02
            self.battery_level = max(0.0, self.battery_level - drain)

        # 배터리 부족 시 자동 복귀 → 도착하면 충전 모드
        if self.battery_level < 15 and self.current_mode not in ("RETURN_TO_DOCK", "CHARGING"):
            self.current_mode = "RETURN_TO_DOCK"
        elif self.current_mode == "RETURN_TO_DOCK" and random.random() < 0.1:
            self.current_mode = "CHARGING"

        # --- 속도 시뮬레이션 (모드별) ---
        if self.current_mode in ("AUTO_NAV", "PATROL", "RETURN_TO_DOCK"):
            self.velocity = round(random.uniform(0.2, 0.8), 2)
        else:
            self.velocity = 0.0

        # --- 라이다/에러 이벤트 시뮬레이션 ---
        roll = random.random()
        if roll < 0.03:
            self.lidar_status = "timeout"
        elif roll < 0.06:
            self.lidar_status = "degraded"
        else:
            self.lidar_status = "ok"

        if random.random() < 0.05:
            _, log = random.choice(ERROR_POOL)
            self.last_error = log
        elif random.random() < 0.10:
            self.last_error = None  # 에러가 해소된 상황

        # --- 위험도 계산 (센서 규칙과 동일한 사고방식) ---
        if self.battery_level < 10 or self.lidar_status == "timeout":
            self.risk_level = "DANGER"
        elif self.battery_level < 20 or self.lidar_status == "degraded" or self.last_error:
            self.risk_level = "WARNING"
        else:
            self.risk_level = "NORMAL"

    def to_dict(self) -> dict:
        """API/WebSocket 응답용 딕셔너리로 변환한다."""
        return {
            "robot_id": self.robot_id,
            "connection_status": self.connection_status,
            "battery_level": round(self.battery_level, 1),
            "current_mode": self.current_mode,
            "velocity": self.velocity,
            "lidar_status": self.lidar_status,
            "last_error": self.last_error,
            "risk_level": self.risk_level,
        }


class RobotFleet:
    """관제 대상 로봇 전체(5대)를 관리한다."""

    def __init__(self, num_robots: int = 5) -> None:
        self.robots = [MockRobot(f"robot_{i:02d}") for i in range(1, num_robots + 1)]

    def step(self) -> None:
        """모든 로봇의 상태를 1스텝 진행시킨다."""
        for robot in self.robots:
            robot.step()

    def snapshot(self) -> dict:
        """현재 전체 로봇 상태를 반환한다 (WebSocket 브로드캐스트 포맷)."""
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "robots": [robot.to_dict() for robot in self.robots],
        }


# 앱 전체에서 공유하는 fleet 인스턴스
fleet = RobotFleet(num_robots=5)
