# 시스템 아키텍처

ROS2 기반 로봇 관제 대시보드 및 장애 진단 시스템의 계층별 설계 문서.

```
[데이터 수집] → [전처리] → [모델 학습] → [모델 서빙] ← [웹 관제]
                                  ↕              ↓
                              [MLflow]      [모니터링 (Prometheus/Grafana)]
                                  ↑
                              [CI/CD (GitHub Actions)]
```

---

## 1. 데이터 수집 계층

**역할**: 로봇 운용 데이터(장애 로그, 상태, 센서)를 확보한다.

| 구성 요소 | 파일 | 설명 |
|---|---|---|
| mock 로그 생성기 | `etl/generate_sample_logs.py` | 10개 장애 유형 × 템플릿 60여 종으로 현실적인 ROS2 로그 1,000건 생성 (seed 고정 → 재현 가능) |
| GitHub 이슈 수집기 (선택) | `etl/collect_github_issues.py` | Nav2/ROS2/slam_toolbox 저장소의 이슈를 공식 REST API로 수집. rate limit·User-Agent·약관 준수. 실패해도 파이프라인은 샘플 데이터로 동작 |
| mock 상태 publisher | `ros2_mock/robot_status_publisher.py` | rclpy 노드 구조(타이머 콜백/publish)를 그대로 흉내 낸 상태 발행기 |

**설계 결정**: 실제 로봇이 없어도 전 파이프라인이 동작해야 하므로, 모든 외부 데이터 소스는
"있으면 사용, 없으면 mock으로 대체"의 폴백 구조를 가진다.

## 2. 전처리 계층

**역할**: 원시 로그를 학습 가능한 형태로 정규화한다. (`etl/preprocess_logs.py`)

처리 단계:
1. 결측/빈 텍스트 제거
2. `[ERROR]`/`[WARN]`/`[INFO]` 태그 → `error_tag`/`warn_tag`/`info_tag` 토큰으로 **보존**
   (로그 레벨은 장애 판단의 핵심 특징)
3. 단독 숫자 → `<num>` 토큰 통일 (`battery below 20%` = `battery below 15%` 패턴화).
   단, `nav2`/`tf2` 같은 패키지명에 붙은 숫자는 보존
4. 토픽/프레임 이름의 `/`, `_` 보존 (`/scan`, `base_link`는 그 자체가 중요한 특징)
5. 중복 제거는 **원본 log_text 기준** — 정규화된 텍스트 기준으로 지우면
   반복 발생한 동일 패턴 장애(빈도 정보)가 소실된다

**학습-서빙 일관성**: 서빙(`serving/model_loader.py`)이 같은 `clean_text()` 함수를
import해서 사용한다. 전처리 로직이 두 벌 존재하지 않는다.

## 3. 모델 학습 계층

**역할**: 장애 로그 → 장애 유형(10클래스) 분류 모델을 학습하고 실험을 기록한다.

| 파일 | 역할 |
|---|---|
| `training/train_fault_classifier.py` | 하이퍼파라미터 4조합 실험, MLflow 기록, best 모델 저장 |
| `training/evaluate.py` | classification report + confusion matrix 상세 평가 |
| `training/register_best_model.py` | macro_f1 최고 run을 Model Registry에 버전 등록 |

**설계 결정**:
- **sklearn Pipeline(TF-IDF + LogisticRegression) 통째 저장** — vectorizer와 분류기가
  분리되면 서빙에서 둘의 버전 불일치 사고가 나기 쉽다. 파이프라인 하나만 저장/로드한다.
- MLflow 백엔드 기본값은 `sqlite:///mlflow.db` — 서버 없이도 Tracking과 **Model Registry**가
  모두 동작한다 (`file:` 저장소는 registry 미지원).
- 산출물 이원화: MLflow(실험 이력/비교용) + `models/*.joblib`(서빙 로드용).
  서빙이 MLflow 서버 가용성에 의존하지 않게 한다.

## 4. 모델 서빙 계층

**역할**: FastAPI로 진단/판정 API를 제공한다. (`serving/`)

```
serving/
├── main.py               # 라우팅 + lifespan(백그라운드 브로드캐스터)
├── schemas.py            # Pydantic 요청/응답 검증
├── model_loader.py       # 모델 로드 + 키워드 폴백 분류기
├── recommendations.py    # 장애 유형별 조치 runbook (+선택적 Gemini 생성)
├── rules.py              # 센서/야외운행 규칙 엔진
├── mock_robots.py        # 로봇 5대 상태 시뮬레이션
├── websocket_manager.py  # WebSocket 연결 관리/브로드캐스트
└── metrics.py            # Prometheus 메트릭 + 계측 미들웨어
```

**2단계 폴백 구조**: `models/fault_classifier.joblib`가 있으면 ML 파이프라인,
없으면 키워드 규칙 분류기로 동작한다. 응답의 `model_source` 필드로 어느 경로를 탔는지
명시한다. → 모델 미배포 상태에서도 API 가용성 유지 (CI에서도 그대로 테스트 가능).

**규칙 기반 판정을 선택한 이유** (센서/야외운행): 안전 임계값은 도메인 지식이 명확한 영역이라
규칙이 ML보다 신뢰할 수 있고 판정 근거를 그대로 설명할 수 있다. 함수 인터페이스를
단순하게 유지해 추후 ML 모델로 교체 가능하다.

## 5. 웹 관제 계층

**역할**: 관제사가 사용하는 화면. (`dashboard/` — 바닐라 HTML/CSS/JS, 빌드 불필요)

- **로봇 상태 카드**: WebSocket `/ws/robot-status` 수신 → 2초 주기 실시간 갱신,
  위험도별 색상 + 아이콘/텍스트 병기 (색상만으로 의미 전달 금지 — 접근성)
- **장애 로그 진단 / 센서 / 야외운행 폼**: 각 API 호출 후 판정 근거까지 표시
- **MLOps 상태**: `/model-info` + `/metrics` 텍스트를 파싱해 모델 버전·요청 수·예측 분포 표시
- 연결 끊김 시 3초 후 자동 재연결

정적 파일은 FastAPI `StaticFiles`로 같은 origin에서 서빙 → CORS 설정 불필요.

## 6. 모니터링 계층

**역할**: API 운영 지표와 모델 예측 분포를 수집/시각화한다.

```
FastAPI (/metrics) ← Prometheus (5초 scrape) ← Grafana (프로비저닝 자동 등록)
```

| 메트릭 | 타입 | 용도 |
|---|---|---|
| `api_request_count{method,endpoint,status_code}` | Counter | 요청량/오류율 |
| `api_request_latency_seconds{method,endpoint}` | Histogram | 응답 시간 분포 |
| `fault_prediction_count{error_type}` | Counter | **모델 예측 분포 — 데이터 드리프트 감시의 출발점** |
| `risk_prediction_count{risk_level}` | Counter | 위험도 분포 |
| `websocket_connection_count` | Gauge | 동시 관제 세션 수 |
| `model_info` | Info | 서빙 중 모델 버전 추적 |

Grafana는 datasource/dashboard 프로비저닝 파일로 자동 구성된다 — 수동 설정 0회.

## 7. CI/CD 계층

**GitHub Actions 2개 워크플로**:

- `ci.yml` (push/PR): ruff 문법 검사 → 샘플 데이터 생성 + pytest 46건 → Docker 이미지 빌드 확인
- `retrain.yml`: `workflow_dispatch`(수동) 또는 `data/raw/**` 변경 push 시
  전처리 → 학습 → 평가 → 모델 아티팩트 업로드

**Airflow 확장 구조** (`dags/robotops_pipeline_dag.py`):
운영 규모가 커져 일 단위 스케줄 재학습·재시도·백필이 필요해지면 Airflow로 이관한다.

```
collect_logs → preprocess_logs → train_model → register_model → notify_result
```

DAG 파일은 이미 작성되어 있으며 `$AIRFLOW_HOME/dags/`에 배치만 하면 된다.
GitHub Actions(이벤트 기반)와 Airflow(스케줄 기반)는 상호 보완 관계다.

## 8. 실제 ROS2 연동 시 확장 구조

현재 mock 계층을 실제 로봇으로 교체하는 경로. **교체 지점이 두 곳으로 격리되어 있어**
API/대시보드/모니터링은 수정 없이 그대로 동작한다.

### 방법 A — rosbridge_suite (권장: 관제 서버가 로봇 외부에 있을 때)

```
[로봇: ROS2 노드들] → rosbridge_websocket(:9090)
        → 관제 서버가 WebSocket으로 /robot_status, /rosout 구독
        → serving/mock_robots.py 의 RobotFleet.snapshot() 을 실데이터로 대체
```

### 방법 B — rclpy 구독 노드 (관제 서버가 ROS2 네트워크 내부일 때)

```python
# ros2_mock/robot_status_publisher.py 의 MockNode 를 다음 구조로 교체
class RobotStatusBridge(Node):
    def __init__(self):
        super().__init__('robot_status_bridge')
        self.create_subscription(String, '/robot_status', self.on_status, 10)
    def on_status(self, msg):
        requests.post("http://robotops-api:8000/robots/ingest", json=json.loads(msg.data))
```

### 장애 로그 수집 확장

- `/rosout` 토픽 구독 → 로그 스트림을 진단 API에 실시간 전달 (현재는 수동 입력)
- DANGER 판정 시 자동으로 로봇 정지 명령(`/cmd_vel` 0 발행) + 관제사 알림까지 확장 가능

### 다중 로봇 스케일링

- 로봇 대수 증가 시: WebSocket 브로드캐스트는 유지, 상태 저장을 in-memory → Redis로 이관
- 로그 유입량 증가 시: 진단 API 앞에 메시지 큐(Kafka/RabbitMQ) 배치, 전처리를 PySpark로 전환
