"""
[파일 역할]
ROS2 노드 구조를 흉내 낸 mock 로봇 상태 발행기(publisher).

이 프로젝트의 API 서버(serving/mock_robots.py)는 자체적으로 mock 상태를
생성하므로, 이 스크립트가 없어도 대시보드는 동작한다.
이 파일의 목적은 "실제 ROS2 노드로 어떻게 확장하는지"를 코드로 보여주는 것이다.

실제 ROS2 전환 방법 (rclpy 설치 환경):
    1. 아래 MockNode를 rclpy.node.Node 상속으로 교체
    2. create_publisher(String, '/robot_status', 10) 생성
    3. create_timer(2.0, self.publish_status) 로 타이머 콜백 등록
    4. 관제 서버는 rosbridge_suite의 WebSocket으로 토픽을 구독하거나,
       rclpy 구독 노드가 REST로 관제 API에 상태를 전달

실행 방법 (ROS2 없이 동작):
    python ros2_mock/robot_status_publisher.py            # 콘솔에 발행
    python ros2_mock/robot_status_publisher.py --once     # 1회 발행 후 종료
"""

import argparse
import json
import random
import sys
import time
from datetime import datetime, timezone

PUBLISH_PERIOD_SEC = 2.0  # ROS2의 create_timer(2.0, ...) 에 해당
TOPIC_NAME = "/robot_status"


class MockRobotStatusNode:
    """rclpy.node.Node 를 흉내 낸 mock 노드.

    실제 ROS2 코드와의 대응 관계:
        __init__      -> Node.__init__('robot_status_publisher') + create_publisher
        publish_once  -> 타이머 콜백에서 publisher.publish(msg)
        spin          -> rclpy.spin(node)
    """

    def __init__(self, robot_id: str = "robot_01") -> None:
        self.robot_id = robot_id
        self.battery = random.uniform(60, 100)
        print(f"[mock node] '{TOPIC_NAME}' 토픽 발행 시작 (주기 {PUBLISH_PERIOD_SEC}초)")

    def make_status_message(self) -> dict:
        """ROS2 메시지(std_msgs/String에 JSON 직렬화) 형태의 상태를 만든다."""
        self.battery = max(0.0, self.battery - random.uniform(0.05, 0.3))
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "robot_id": self.robot_id,
            "battery_level": round(self.battery, 1),
            "current_mode": random.choice(["AUTO_NAV", "PATROL", "IDLE"]),
            "velocity": round(random.uniform(0.0, 0.8), 2),
            "lidar_status": "ok" if random.random() > 0.05 else "timeout",
        }

    def publish_once(self) -> None:
        """상태 메시지 1건을 발행한다 (여기서는 콘솔 출력으로 대체)."""
        msg = self.make_status_message()
        # 실제 ROS2: self.publisher.publish(String(data=json.dumps(msg)))
        print(f"[{TOPIC_NAME}] {json.dumps(msg, ensure_ascii=False)}")

    def spin(self) -> None:
        """rclpy.spin() 에 해당 — Ctrl+C 로 중단할 때까지 주기 발행."""
        try:
            while True:
                self.publish_once()
                time.sleep(PUBLISH_PERIOD_SEC)
        except KeyboardInterrupt:
            print("\n[mock node] 종료합니다.")


def main() -> None:
    parser = argparse.ArgumentParser(description="mock ROS2 robot status publisher")
    parser.add_argument("--robot-id", default="robot_01", help="로봇 ID")
    parser.add_argument("--once", action="store_true", help="1회만 발행하고 종료")
    args = parser.parse_args()

    node = MockRobotStatusNode(robot_id=args.robot_id)
    if args.once:
        node.publish_once()
        sys.exit(0)
    node.spin()


if __name__ == "__main__":
    main()
