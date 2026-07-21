# 🤖 ROS2 기반 로봇 관제 대시보드 및 장애 진단 시스템

> **부제**: FastAPI·WebSocket·Docker·MLflow를 활용한 로봇 운용 데이터 MLOps 파이프라인

로봇 여러 대의 상태를 웹 대시보드에서 실시간으로 관제하고, ROS2 장애 로그를 머신러닝 모델로
자동 진단(장애 유형 분류 + 위험도 + 조치 방법 제시)하는 시스템입니다.
학습된 모델은 MLflow로 버전 관리되고, Prometheus/Grafana로 운영 지표를 모니터링하며,
전체 스택이 `docker compose up` 한 번으로 실행됩니다.

**핵심 메시지: 로봇 관제 시스템을 만들고, 그 안에 장애 진단 ML 모델과 MLOps 운영 구조를 붙였다.**

> **검증 범위:** 로봇 상태와 학습 데이터는 합성·mock 데이터입니다. 이 저장소는 로봇 제어 실기기 프로젝트가 아니라 관제·진단·운영 자동화 구조를 로컬에서 재현하는 보조 프로젝트입니다.

전체 지원 포트폴리오: [ROS 2 Robot Systems Software Portfolio](https://github.com/spongebobDG/robotics-software-portfolio)

---

## 1. 프로젝트 소개

| 구분 | 내용 |
|---|---|
| 핵심 기능 | **ROS2 장애 로그 자동 진단** — 로그 입력 → 장애 유형(10종) 분류 → 위험도/조치 방법 제시 |
| 관제 기능 | 로봇 5대의 상태(배터리/모드/속도/라이다/에러)를 WebSocket으로 실시간 표시 |
| 확장 기능 | 센서 이상탐지(규칙 기반), 야외 운행 위험도 판정(규칙 기반) |
| MLOps | MLflow 실험 추적·모델 레지스트리, Prometheus/Grafana 모니터링, GitHub Actions CI/재학습 |
| 특징 | 실제 로봇 없이 동작하는 mock ROS2 데이터 생성기 포함 — 로컬에서 전체 재현 가능 |

## 2. 로봇 시스템 소프트웨어와의 연결성

| 역량 | 이 프로젝트에서의 구현 |
|---|---|
| ROS2 기반 로봇 SW 이해 | ROS2 로그/토픽/TF/Nav2 도메인 데이터 모델링, rclpy 노드 구조의 mock publisher ([ros2_mock/](ros2_mock/robot_status_publisher.py)) |
| 로봇 관제 시스템 개발 | FastAPI + WebSocket 실시간 관제 대시보드 (다중 로봇 상태 카드) |
| 로봇 운용 데이터 처리 | 장애 로그 수집 → 전처리 → 분류 모델 → 조치 가이드 파이프라인 |
| 운영/배포 역량 | Docker Compose 배포, Prometheus/Grafana 모니터링, CI/CD 자동화 |
| 장애 대응 | 장애 유형별 1차 대응 runbook을 API 응답으로 제공 |

이 프로젝트의 ROS2 상태는 mock이므로 실기기 연동 경험의 근거로 사용하지 않습니다. 실기기 ROS 2 통합과 안전 제어는 [TurtleBot Fleet Ops](https://github.com/spongebobDG/turtlebot-fleet-ops)에서 확인할 수 있습니다.

## 3. 전체 아키텍처

```mermaid
flowchart LR
    subgraph 데이터
        GEN[mock 로그 생성기<br/>etl/generate_sample_logs.py]
        GH[GitHub 이슈 수집 · 선택<br/>etl/collect_github_issues.py]
        PRE[전처리<br/>etl/preprocess_logs.py]
    end
    subgraph 학습
        TRAIN[TF-IDF + LogisticRegression<br/>training/train_fault_classifier.py]
        MLF[(MLflow<br/>실험 추적 + 레지스트리)]
    end
    subgraph 서빙
        API[FastAPI<br/>serving/main.py]
        WS[WebSocket<br/>/ws/robot-status]
        DASH[웹 관제 대시보드<br/>dashboard/]
    end
    subgraph 모니터링
        PROM[Prometheus]
        GRAF[Grafana]
    end
    GEN --> PRE --> TRAIN --> MLF
    TRAIN -->|best model .joblib| API
    API --> WS --> DASH
    API -->|/metrics| PROM --> GRAF
```

자세한 계층 설명은 [architecture.md](architecture.md) 참고.

## 4. 사용 기술 스택

- **언어/런타임**: Python 3.11+
- **API 서버**: FastAPI, Uvicorn, Pydantic v2, WebSocket
- **데이터/ML**: Pandas, scikit-learn (TF-IDF + LogisticRegression Pipeline)
- **MLOps**: MLflow (Tracking + Model Registry), Prometheus, Grafana
- **배포/CI**: Docker, Docker Compose, GitHub Actions
- **프론트엔드**: HTML/CSS/JavaScript (바닐라, 빌드 불필요)
- **확장 구조**: Airflow DAG ([dags/](dags/robotops_pipeline_dag.py)), Gemini API 조치 문구 생성(선택)

## 5. 폴더 구조

```
robotops-mlops-dashboard/
├── data/
│   ├── raw/ros2_logs.csv          # mock ROS2 장애 로그 (1,000건)
│   ├── processed/                 # 전처리 결과
│   └── samples/                   # 로봇 상태/센서 샘플
├── etl/                           # 데이터 생성·수집·전처리
├── training/                      # 모델 학습·평가·레지스트리 등록
├── models/                        # 학습된 파이프라인(.joblib) + 메타정보
├── serving/                       # FastAPI 서버 (API + WebSocket + 메트릭)
├── dashboard/                     # 웹 관제 대시보드 (정적 파일)
├── ros2_mock/                     # ROS2 노드 구조 mock publisher
├── dags/                          # Airflow 확장용 DAG (선택)
├── monitoring/                    # Prometheus/Grafana 설정
├── tests/                         # pytest (단위 + API 통합)
├── .github/workflows/             # CI + 재학습 자동화
├── Dockerfile / docker-compose.yml
└── README.md / architecture.md / portfolio.md
```

## 6. 실행 방법 (로컬)

```bash
# 0) 가상환경 생성 및 의존성 설치
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell:  .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# (선택) 환경변수 파일 생성 — 기본값만으로도 동작한다
copy .env.example .env          # Linux/macOS: cp .env.example .env

# 1) 샘플 데이터 생성
python etl/generate_sample_logs.py

# 2) 전처리
python etl/preprocess_logs.py

# 3) 모델 학습 (MLflow 실험 기록 포함)
python training/train_fault_classifier.py

# 4) API 서버 + 대시보드 실행
uvicorn serving.main:app --reload
```

실행 후 접속:

| 화면 | 주소 |
|---|---|
| 관제 대시보드 | http://localhost:8000 |
| Swagger API 문서 | http://localhost:8000/docs |
| Prometheus 메트릭 (raw) | http://localhost:8000/metrics |

## 7. API 명세

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/health` | 서버 상태 확인 |
| POST | `/diagnose/log` | **장애 로그 자동 진단** — 입력 `log_text` → `error_type`, `risk_level`, `confidence`, `recommendation` |
| POST | `/detect/sensor` | 센서 이상탐지 (규칙 기반) — 배터리/온도/습도/CO/모터전류/라이다 |
| POST | `/predict/outdoor-risk` | 야외 운행 위험도 (규칙 기반) — 날씨/강수량/풍속/PM2.5 |
| GET | `/robots/status` | mock 로봇 5대 상태 목록 |
| WS | `/ws/robot-status` | 로봇 상태 실시간 스트림 (2초 주기) |
| GET | `/model-info` | 서빙 중인 모델 이름/버전/학습일/성능 |
| GET | `/metrics` | Prometheus 메트릭 노출 |

요청/응답 예시 (`POST /diagnose/log`):

```json
// 요청
{ "log_text": "[ERROR] nav2_controller failed to compute path" }

// 응답
{
  "error_type": "NAVIGATION_ERROR",
  "risk_level": "DANGER",
  "confidence": 0.97,
  "recommendation": "① 로봇을 원격 정지 후 현재 위치 확인 ② 목표 지점 주변 장애물 확인 ...",
  "model_source": "ml_pipeline"
}
```

분류 라벨(10종): `NAVIGATION_ERROR`, `LIDAR_ERROR`, `TF_ERROR`, `BATTERY_ERROR`,
`MOTOR_ERROR`, `BUILD_ERROR`, `DOCKER_ERROR`, `NETWORK_ERROR`, `SENSOR_ERROR`, `NORMAL`

## 8. 모델 학습 방법

```bash
python training/train_fault_classifier.py   # 하이퍼파라미터 4개 조합 실험 + MLflow 기록
python training/evaluate.py                 # confusion matrix 등 상세 평가
python training/register_best_model.py      # 최고 성능 run을 Model Registry에 등록
```

- 모델: **TF-IDF + LogisticRegression을 sklearn Pipeline으로 묶어 저장** —
  서빙 시 vectorizer 누락 사고를 원천 차단
- 데이터 분할: stratified 80/20 train/validation
- 지표: accuracy, macro_f1, weighted_f1
  (mock 데이터 기준 검증 macro_f1 1.00 — 합성 데이터라 패턴이 깨끗해서 높게 나오며,
   실데이터 적용 시를 대비해 `training/evaluate.py`로 confusion matrix를 상시 점검)
- **모델 파일이 없어도 API는 키워드 규칙 폴백으로 동작** (CI/신규 환경 안전장치)

## 9. MLflow 확인 방법

```bash
# 로컬 실행 시 (sqlite 백엔드)
mlflow ui --backend-store-uri sqlite:///mlflow.db
# → http://localhost:5000 접속, Experiments > robotops-fault-classifier
```

docker compose 실행 시에는 http://localhost:5000 에서 MLflow 서버 UI가 바로 열립니다.

## 10. Docker Compose 실행 방법

```bash
docker compose up --build
```

| 서비스 | 주소 | 설명 |
|---|---|---|
| robotops-api | http://localhost:8000 | 관제 대시보드 + API |
| mlflow | http://localhost:5000 | 실험 추적 UI |
| prometheus | http://localhost:9090 | 메트릭 수집기 |
| grafana | http://localhost:3000 | 모니터링 대시보드 (초기 계정: .env의 `GRAFANA_ADMIN_*`) |

> 로컬에서 학습한 `models/` 폴더가 컨테이너에 volume으로 마운트됩니다.
> 재학습 후 `docker compose restart robotops-api` 만 하면 새 모델이 반영됩니다.

## 11. Prometheus / Grafana 확인 방법

1. `docker compose up --build` 실행
2. Grafana(http://localhost:3000) 로그인 → **RobotOps API Monitoring** 대시보드가 자동 등록되어 있음
3. 패널 구성: API 요청 수, 평균 응답 시간, 장애 유형별 예측 분포, 위험도별 예측 분포, WebSocket 연결 수, 모델 버전
4. 대시보드에서 로그 진단을 몇 번 실행하면 예측 분포 그래프가 채워지는 것을 확인

주요 메트릭: `api_request_count`, `api_request_latency_seconds`,
`fault_prediction_count{error_type=...}`, `risk_prediction_count{risk_level=...}`,
`websocket_connection_count`, `model_info`

## 12. 시연 시나리오 (5분)

1. **관제 화면**: http://localhost:8000 접속 → 로봇 5대 카드가 2초마다 실시간 갱신되는 것 확인
   (배터리 감소, 모드 전환, 간헐적 에러/위험도 변화)
2. **장애 진단**: "샘플 로그 넣기" 버튼 → 진단 실행 → 장애 유형/위험도/확신도/조치 방법 확인
3. **센서 이상탐지**: "위험 샘플 넣기" → 판정 → DANGER + 근거(배터리/CO/라이다) 확인
4. **야외 운행**: "악천후 샘플 넣기" → 운행 중지(STOP) 판정 확인
5. **MLOps**: 대시보드 하단에서 모델 버전/성능/예측 분포 확인 → MLflow UI에서 실험 4건 비교
   → Grafana에서 방금 보낸 요청들이 그래프에 반영되는 것 확인
6. **Swagger**: /docs 에서 API를 직접 호출해 보이기

## 13. 트러블슈팅

| 증상 | 원인/해결 |
|---|---|
| `/diagnose/log` 응답의 `model_source`가 `keyword_fallback` | 모델 미학습 상태. `python training/train_fault_classifier.py` 실행 후 서버 재시작 |
| `register_best_model.py`가 registry 오류로 실패 | `MLFLOW_TRACKING_URI`가 `file:` 저장소면 레지스트리 미지원. 기본값(`sqlite:///mlflow.db`) 또는 MLflow 서버 사용 |
| 전처리 후 데이터가 크게 줄어듦 | 동일 문장 중복 제거는 정상 동작. 단, 중복 제거는 **원본 log_text 기준**이어야 함 — 숫자 정규화된 clean_text 기준으로 제거하면 반복 장애 로그가 전부 사라짐 (개발 중 실제로 겪은 버그) |
| Grafana 대시보드가 비어 있음 | 예측 요청을 아직 안 보낸 상태. 대시보드에서 로그 진단 몇 번 실행 후 새로고침 |
| Windows에서 한글 출력이 깨짐 | PowerShell에서 `$env:PYTHONUTF8=1` 설정 후 실행 |
| 포트 충돌 (8000/5000/9090/3000) | 해당 포트 사용 프로세스 종료 또는 docker-compose.yml에서 포트 변경 |

## 14. 향후 개선사항

- **실제 ROS2 연동**: rosbridge_suite WebSocket 또는 rclpy 구독 노드로 mock publisher 교체
  (교체 지점: `serving/mock_robots.py` — 인터페이스 동일 유지)
- **센서 이상탐지 ML화**: 축적된 센서 데이터로 IsolationForest 등 비지도 이상탐지 도입
- **장애 로그 실데이터화**: GitHub 이슈 수집기(`etl/collect_github_issues.py`) 데이터에 라벨링하여 학습셋 보강
- **Airflow 재학습 자동화**: `dags/robotops_pipeline_dag.py` 를 Airflow 환경에 배포 (일 단위 재학습)
- **알림 연동**: DANGER 판정 시 Slack Webhook 알림
- **모델 고도화**: 로그 시퀀스 기반 분류(작은 Transformer) 또는 LLM 기반 조치 문구 상시 적용
