"""
[파일 역할]
ROS2 로봇 장애 로그 '샘플 데이터'를 생성하는 스크립트.

실제 ROS2 로봇이 없어도 전체 파이프라인(전처리 → 학습 → 서빙)이 동작하도록
현실적인 형태의 mock 로그를 만들어 data/raw/ros2_logs.csv 로 저장한다.
추가로 대시보드/센서 기능 테스트용 샘플 파일(data/samples/*)도 함께 생성한다.

실행 방법:
    python etl/generate_sample_logs.py

생성 파일:
    data/raw/ros2_logs.csv               (장애 로그 학습 데이터, 약 1,000행)
    data/samples/robot_status_sample.json (로봇 상태 샘플)
    data/samples/sensor_sample.csv        (센서 데이터 샘플)
"""

import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

# 프로젝트 루트 경로 (이 파일 기준 상위 폴더) — 어디서 실행해도 경로가 꼬이지 않게 함
ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
SAMPLES_DIR = ROOT / "data" / "samples"

# 재현 가능한 데이터 생성을 위해 시드 고정
random.seed(42)

# 생성할 로그 개수
NUM_LOGS = 1000

# 로봇 ID 목록 (관제 대상 로봇 5대)
ROBOT_IDS = ["robot_01", "robot_02", "robot_03", "robot_04", "robot_05"]

# -------------------------------------------------------------
# 장애 유형별 로그 템플릿 정의
# - {} 자리에는 랜덤 값이 채워져서 같은 유형이라도 문장이 조금씩 달라진다.
# - risk: 해당 유형의 기본 위험도 (DANGER / WARNING / NORMAL)
# -------------------------------------------------------------
LOG_TEMPLATES = {
    "NAVIGATION_ERROR": {
        "risk": "DANGER",
        "templates": [
            "[ERROR] nav2_controller failed to compute path to goal ({x:.1f}, {y:.1f})",
            "[ERROR] planner_server: no valid path found, aborting navigation",
            "[ERROR] recovery behavior spin failed, robot is stuck near waypoint {n}",
            "[WARN] costmap obstacle layer detected unexpected obstacle, replanning",
            "[ERROR] bt_navigator: navigation task timed out after {n} seconds",
            "[ERROR] controller_server: failed to make progress, goal aborted",
            "[WARN] amcl pose estimate diverged, localization uncertainty too high",
        ],
    },
    "LIDAR_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[WARN] lidar scan timeout, no data received for {n} seconds",
            "[ERROR] rplidar driver: failed to get scan data, device disconnected",
            "[WARN] laser scan message rate dropped below {n} hz",
            "[ERROR] lidar packet loss detected on /scan topic",
            "[WARN] velodyne driver reports degraded point cloud density",
            "[ERROR] lidar motor stopped spinning, hardware failure suspected",
        ],
    },
    "TF_ERROR": {
        "risk": "DANGER",
        "templates": [
            "[ERROR] TF transform unavailable from map to base_link",
            "[ERROR] tf2 lookup failed: frame odom does not exist",
            "[WARN] TF extrapolation into the past, requested time {n} ms ago",
            "[ERROR] transform timeout between base_link and laser_frame",
            "[WARN] tf tree broken: missing transform odom to base_footprint",
        ],
    },
    "BATTERY_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[WARN] battery level below {n} percent, please return to dock",
            "[ERROR] battery voltage dropped to {v:.1f}V, emergency stop triggered",
            "[WARN] battery temperature high: {t} degrees celsius",
            "[ERROR] battery management system communication lost",
            "[WARN] charging dock connection unstable, retrying",
            "[ERROR] battery cell imbalance detected, maintenance required",
        ],
    },
    "MOTOR_ERROR": {
        "risk": "DANGER",
        "templates": [
            "[ERROR] left wheel motor overcurrent detected: {c:.1f}A",
            "[ERROR] motor driver fault: hall sensor signal lost",
            "[WARN] motor temperature exceeds {t} degrees, throttling speed",
            "[ERROR] wheel encoder mismatch, possible slippage or motor stall",
            "[WARN] motor controller CAN bus timeout",
            "[ERROR] emergency stop: motor torque limit exceeded",
        ],
    },
    "BUILD_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[ERROR] colcon build failed due to missing dependency {pkg}",
            "[ERROR] CMake Error: could not find package configuration file for {pkg}",
            "[ERROR] compilation failed: undefined reference in {pkg}_node.cpp",
            "[WARN] package {pkg} deprecated API usage, build with warnings",
            "[ERROR] rosdep install failed: cannot resolve dependency {pkg}",
            "[ERROR] ament_cmake error while building package {pkg}",
        ],
    },
    "DOCKER_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[ERROR] docker container ros2_bringup exited with code {n}",
            "[ERROR] failed to pull image ros:humble, network timeout",
            "[WARN] docker volume mount permission denied for /ros2_ws",
            "[ERROR] docker compose service navigation unhealthy, restarting",
            "[ERROR] container OOM killed: memory limit {n}MB exceeded",
            "[WARN] docker daemon not responding, retrying connection",
        ],
    },
    "NETWORK_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[ERROR] DDS discovery failed, no participants found on domain {n}",
            "[WARN] wifi signal strength low: {n} dBm, packet loss increasing",
            "[ERROR] connection to fleet server lost, retrying in {n} seconds",
            "[WARN] ROS2 topic /cmd_vel latency exceeded {n} ms",
            "[ERROR] rosbridge websocket disconnected unexpectedly",
            "[WARN] network interface eth0 down, switching to wlan0",
        ],
    },
    "SENSOR_ERROR": {
        "risk": "WARNING",
        "templates": [
            "[ERROR] IMU data invalid: acceleration reading out of range",
            "[WARN] ultrasonic sensor front_left returning constant value",
            "[ERROR] camera driver failed to capture frame, device busy",
            "[WARN] depth camera frame drop rate {n} percent",
            "[ERROR] gps fix lost, satellites visible: {n}",
            "[WARN] temperature sensor reading anomaly: {t} degrees",
        ],
    },
    "NORMAL": {
        "risk": "NORMAL",
        "templates": [
            "[INFO] robot is operating normally",
            "[INFO] navigation goal reached successfully at waypoint {n}",
            "[INFO] battery charging complete, level at {n} percent",
            "[INFO] all sensors healthy, system check passed",
            "[INFO] patrol route {n} completed without incident",
            "[INFO] docking successful, entering standby mode",
            "[INFO] map update completed, {n} new features added",
        ],
    },
}


# 장애 유형별로 로그를 발행하는 대표 노드 이름
# (실제 ROS2 로그는 "[레벨] [시각] [노드명]: 메시지" 형식이며,
#  노드명 자체가 장애 원인을 추정하는 중요한 단서가 된다)
NODE_NAMES = {
    "NAVIGATION_ERROR": ["controller_server", "planner_server", "bt_navigator", "amcl"],
    "LIDAR_ERROR": ["rplidar_node", "velodyne_driver", "laser_filter"],
    "TF_ERROR": ["tf2_buffer", "robot_state_publisher", "static_transform_publisher"],
    "BATTERY_ERROR": ["battery_monitor", "bms_node", "dock_manager"],
    "MOTOR_ERROR": ["motor_driver", "diff_drive_controller", "joint_state_broadcaster"],
    "BUILD_ERROR": ["colcon", "ament_cmake", "rosdep"],
    "DOCKER_ERROR": ["docker_daemon", "compose_agent", "container_runtime"],
    "NETWORK_ERROR": ["dds_discovery", "rosbridge_websocket", "network_monitor"],
    "SENSOR_ERROR": ["imu_node", "camera_driver", "gps_node", "sonar_node"],
    "NORMAL": ["system_monitor", "bt_navigator", "dock_manager", "patrol_manager"],
}


def to_ros2_style(log_text: str, error_type: str) -> str:
    """'[ERROR] 메시지' 를 실제 ROS2 로그 형식으로 변환한다.

    예: "[ERROR] nav2 failed"
        -> "[ERROR] [1720483200.123456] [controller_server]: nav2 failed"

    타임스탬프 덕분에 모든 로그 문장이 고유해져서(중복 제거에서 살아남음)
    같은 장애 패턴의 '반복 빈도' 정보가 학습 데이터에 그대로 보존된다.
    (전처리 단계에서 타임스탬프는 <num> 토큰으로 정규화된다)
    """
    tag_end = log_text.find("]") + 1          # "[ERROR]" 까지의 위치
    tag, message = log_text[:tag_end], log_text[tag_end:].strip()
    sim_time = random.uniform(1.72e9, 1.73e9)  # unix epoch 스타일 시각
    node = random.choice(NODE_NAMES[error_type])
    return f"{tag} [{sim_time:.6f}] [{node}]: {message}"


def fill_template(template: str) -> str:
    """템플릿의 {} 자리에 랜덤 값을 채워 다양한 로그 문장을 만든다."""
    return template.format(
        x=random.uniform(-50, 50),
        y=random.uniform(-50, 50),
        n=random.randint(1, 99),
        v=random.uniform(9.0, 11.5),
        t=random.randint(45, 95),
        c=random.uniform(10.0, 30.0),
        pkg=random.choice(
            ["nav2_bringup", "slam_toolbox", "robot_localization",
             "tf2_ros", "rplidar_ros", "moveit2"]
        ),
    )


def generate_logs(num_logs: int) -> list[dict]:
    """num_logs개의 mock 로그 레코드를 생성한다."""
    logs = []
    error_types = list(LOG_TEMPLATES.keys())
    base_time = datetime(2026, 7, 9, 9, 0, 0)  # 시작 시각

    for i in range(num_logs):
        # NORMAL 로그를 20% 정도 섞어서 실제 운용 로그와 비슷한 분포를 만든다
        if random.random() < 0.20:
            error_type = "NORMAL"
        else:
            error_type = random.choice([e for e in error_types if e != "NORMAL"])

        spec = LOG_TEMPLATES[error_type]
        log_text = to_ros2_style(fill_template(random.choice(spec["templates"])), error_type)

        logs.append({
            "timestamp": (base_time + timedelta(seconds=i * 30)).isoformat(),
            "robot_id": random.choice(ROBOT_IDS),
            "log_text": log_text,
            "error_type": error_type,
            "risk_level": spec["risk"],
        })
    return logs


def save_logs_csv(logs: list[dict], path: Path) -> None:
    """로그 리스트를 CSV 파일로 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["timestamp", "robot_id", "log_text", "error_type", "risk_level"]
        )
        writer.writeheader()
        writer.writerows(logs)


def save_robot_status_sample(path: Path) -> None:
    """대시보드 테스트용 로봇 상태 샘플(JSON)을 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sample = [
        {
            "robot_id": "robot_01",
            "connection_status": "connected",
            "battery_level": 78,
            "current_mode": "AUTO_NAV",
            "velocity": 0.45,
            "lidar_status": "ok",
            "last_error": None,
            "risk_level": "NORMAL",
        },
        {
            "robot_id": "robot_02",
            "connection_status": "connected",
            "battery_level": 15,
            "current_mode": "RETURN_TO_DOCK",
            "velocity": 0.30,
            "lidar_status": "ok",
            "last_error": "[WARN] battery level below 20 percent",
            "risk_level": "WARNING",
        },
        {
            "robot_id": "robot_03",
            "connection_status": "disconnected",
            "battery_level": 0,
            "current_mode": "UNKNOWN",
            "velocity": 0.0,
            "lidar_status": "timeout",
            "last_error": "[ERROR] connection to fleet server lost",
            "risk_level": "DANGER",
        },
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sample, f, ensure_ascii=False, indent=2)


def save_sensor_sample(path: Path) -> None:
    """센서 이상탐지 테스트용 샘플(CSV)을 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        # battery, temp(C), humidity(%), co(ppm), motor_current(A), lidar_status
        {"battery_level": 85, "temperature": 32, "humidity": 45, "co_ppm": 12,
         "motor_current": 8.5, "lidar_status": "ok"},          # 정상
        {"battery_level": 18, "temperature": 41, "humidity": 55, "co_ppm": 230,
         "motor_current": 12.0, "lidar_status": "ok"},         # WARNING (배터리+CO)
        {"battery_level": 8, "temperature": 72, "humidity": 60, "co_ppm": 450,
         "motor_current": 27.0, "lidar_status": "timeout"},    # DANGER (복합)
        {"battery_level": 55, "temperature": 28, "humidity": 92, "co_ppm": 30,
         "motor_current": 16.5, "lidar_status": "ok"},         # WARNING (습도+전류)
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    print(f"[generate_sample_logs] {NUM_LOGS}개의 mock ROS2 로그 생성 중...")
    logs = generate_logs(NUM_LOGS)

    csv_path = RAW_DIR / "ros2_logs.csv"
    save_logs_csv(logs, csv_path)
    print(f"  -> 저장 완료: {csv_path}")

    # 라벨 분포 출력 (데이터 확인용)
    counts: dict[str, int] = {}
    for log in logs:
        counts[log["error_type"]] = counts.get(log["error_type"], 0) + 1
    print("  라벨 분포:")
    for label, count in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"    {label:20s} {count:4d}")

    save_robot_status_sample(SAMPLES_DIR / "robot_status_sample.json")
    save_sensor_sample(SAMPLES_DIR / "sensor_sample.csv")
    print(f"  -> 샘플 파일 저장 완료: {SAMPLES_DIR}")
    print("[generate_sample_logs] 완료!")


if __name__ == "__main__":
    main()
