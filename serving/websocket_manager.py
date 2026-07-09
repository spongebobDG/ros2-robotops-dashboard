"""
[파일 역할]
WebSocket 연결을 관리하는 모듈.

여러 브라우저(관제 화면)가 동시에 접속할 수 있으므로,
연결 목록을 유지하면서 로봇 상태를 모든 클라이언트에 브로드캐스트한다.
연결/해제 시 Prometheus의 websocket_connection_count 게이지도 갱신한다.
"""

from fastapi import WebSocket

from serving.metrics import WEBSOCKET_CONNECTION_COUNT


class ConnectionManager:
    """접속 중인 WebSocket 클라이언트 목록을 관리한다."""

    def __init__(self) -> None:
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        """새 클라이언트 연결을 수락하고 목록에 추가한다."""
        await websocket.accept()
        self.active_connections.append(websocket)
        WEBSOCKET_CONNECTION_COUNT.set(len(self.active_connections))

    def disconnect(self, websocket: WebSocket) -> None:
        """연결이 끊긴 클라이언트를 목록에서 제거한다."""
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        WEBSOCKET_CONNECTION_COUNT.set(len(self.active_connections))

    async def broadcast_json(self, data: dict) -> None:
        """모든 클라이언트에 JSON 데이터를 전송한다.

        전송 중 끊긴 연결은 조용히 정리한다 (한 클라이언트의 오류가
        다른 클라이언트 전송을 막지 않도록 개별 try/except 처리).
        """
        dead: list[WebSocket] = []
        for connection in self.active_connections:
            try:
                await connection.send_json(data)
            except Exception:
                dead.append(connection)

        for connection in dead:
            self.disconnect(connection)


# 앱 전체에서 공유하는 매니저 인스턴스
manager = ConnectionManager()
