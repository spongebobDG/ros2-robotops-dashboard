# 포트폴리오 정리 — 이력서/면접용

## 프로젝트명

**ROS2 기반 로봇 관제 대시보드 및 장애 진단 시스템**
(부제: FastAPI·WebSocket·Docker·MLflow를 활용한 로봇 운용 데이터 MLOps 파이프라인)

- 기간: 2026.06 ~ 2026.07 (AI 부트캠프 고급과정 PBL, 1인 개발)
- 저장소: (GitHub 주소 기입)

## 프로젝트 개요

로봇 여러 대의 상태를 실시간 관제하고, ROS2 장애 로그를 머신러닝으로 자동 진단하는
웹 기반 관제 시스템. 장애 로그를 입력하면 10종 장애 유형으로 분류하고 위험도와
1차 대응 조치를 제시한다. 모델 실험/버전은 MLflow로 관리하고, 운영 지표는
Prometheus/Grafana로 모니터링하며, 전체 스택이 `docker compose up` 한 번에 실행된다.

## 문제 정의

로봇 운영 현장에서는 Nav2 경로 실패, TF 변환 단절, 라이다 타임아웃 등 다양한 장애 로그가
쏟아지지만, 신입 운영자가 로그만 보고 장애 원인과 대응 방법을 판단하기 어렵다.
**"장애 로그 → 유형 분류 → 위험도 → 조치 방법"을 자동화**하면 장애 대응 시간을 줄이고
운영 노하우를 시스템에 축적할 수 있다. 또한 진단 모델은 한 번 만들고 끝이 아니라
재학습·버전 관리·모니터링이 필요하므로 MLOps 운영 구조까지 함께 설계했다.

## 내가 구현한 기능

1. **장애 로그 자동 진단 (핵심)** — TF-IDF + LogisticRegression으로 10종 장애 분류,
   위험도·조치 runbook·확신도 반환 (mock 검증셋 macro F1 1.00)
2. **실시간 로봇 관제 대시보드** — WebSocket으로 로봇 5대 상태(배터리/모드/속도/라이다/에러)를
   2초 주기 push, 위험도별 카드 UI
3. **센서 이상탐지 / 야외 운행 위험도 판정** — 안전 임계값 규칙 엔진 (판정 근거 설명 포함)
4. **MLOps 파이프라인** — MLflow 실험 추적(하이퍼파라미터 4조합)·Model Registry 등록,
   Prometheus 커스텀 메트릭 6종, Grafana 대시보드 자동 프로비저닝
5. **배포/자동화** — Docker Compose 4개 서비스 구성, GitHub Actions CI(린트/테스트 46건/빌드)
   + 데이터 변경 시 자동 재학습 워크플로
6. **mock ROS2 데이터 계층** — 실제 로봇 없이 전체 시스템이 동작하는 시뮬레이터
   (rclpy 노드 구조를 따른 publisher 포함)

## 기술 스택

Python 3.11 · FastAPI · WebSocket · Pydantic · Pandas · scikit-learn ·
MLflow · Prometheus · Grafana · Docker Compose · GitHub Actions · HTML/CSS/JS

## 아키텍처

```
mock ROS2 로그/상태 → 전처리 → TF-IDF+LogReg 학습 → MLflow(실험/레지스트리)
                                      ↓ best model
        웹 관제 대시보드 ← WebSocket ← FastAPI 서빙 → /metrics → Prometheus → Grafana
                                      ↑ GitHub Actions (CI + 재학습)
```

## 핵심 구현 내용

- **학습-서빙 일관성**: sklearn Pipeline(벡터라이저+분류기)을 통째로 저장/로드하고,
  전처리 함수(`clean_text`)를 학습과 서빙이 같은 모듈에서 import — 전처리 불일치 사고 차단
- **2단계 폴백 서빙**: 모델 파일이 없으면 키워드 규칙 분류기로 자동 전환.
  응답에 `model_source`를 명시해 어떤 경로로 예측했는지 투명하게 노출
- **도메인 특화 전처리**: `[ERROR]`/`[WARN]` 태그를 토큰으로 보존, 단독 숫자만 `<num>`으로
  정규화(nav2/tf2 등 패키지명 숫자는 보존), `/scan`·`base_link` 등 ROS 식별자 유지
- **예측 분포 모니터링**: `fault_prediction_count{error_type}` 커스텀 메트릭으로
  운영 중 모델 입력 분포 변화(드리프트 신호)를 Grafana에서 감시
- **실ROS2 교체 지점 격리**: mock 데이터 생성이 `mock_robots.py` 한 모듈에 격리되어
  rosbridge/rclpy 연동 시 관제·API·모니터링 코드는 무수정

## 트러블슈팅

1. **중복 제거 기준 버그로 학습 데이터 91% 소실 → 희소 클래스 오분류**
   숫자를 `<num>`으로 정규화한 텍스트 기준으로 중복 제거하니 1,000건이 87건으로 급감
   ("battery below 20%"와 "15%"가 같은 문장으로 합쳐짐). 기준을 원본 문장으로 바꿔도
   타임스탬프가 없는 템플릿 로그는 여전히 합쳐져 TF_ERROR 같은 희소 패턴이
   다수 클래스(NORMAL)로 오분류되는 문제가 남았다.
   → 로그 생성기를 실제 ROS2 형식(`[레벨] [타임스탬프] [노드명]: 메시지`)으로 개선해
   1,000건 전부 보존 + 노드명을 추가 특징으로 확보하고, `class_weight='balanced'`로
   클래스 편중을 보정. 테스트(`test_keeps_same_pattern_with_different_numbers`)로 회귀 방지.
2. **키워드 폴백 분류기의 부분 문자열 오분류**
   배터리 키워드 "dock"이 "docker"에 부분 매칭되어 Docker 장애가 배터리 장애로 분류됨.
   pytest가 잡아냈고, 규칙 평가 순서를 조정(DOCKER/BUILD 우선)해 해결.
3. **MLflow Model Registry가 로컬에서 동작하지 않는 문제**
   기본 `file:./mlruns` 저장소는 registry를 지원하지 않음.
   → 기본 백엔드를 `sqlite:///mlflow.db`로 변경해 서버 없이도 Tracking+Registry 모두 동작,
   docker compose에서는 MLflow 서버로 자동 전환되도록 환경변수 분리.
4. **패키지명 토큰 손실**
   숫자 정규화가 `nav2`→`nav`로 만들어 중요한 특징을 파괴 → 정규식에 lookbehind를 넣어
   단독 숫자만 치환하도록 수정.

## 결과

- 장애 로그 분류 검증 성능: **accuracy 1.00 / macro F1 1.00** (10클래스, mock 검증셋 200건 —
  합성 데이터 기준이며, 원문 로그 8종 수동 검증에서도 전부 정답·확신도 0.46~0.86)
- pytest **46건 전부 통과** (전처리/규칙 경계값/API 통합/WebSocket/폴백 경로)
- `docker compose up` 한 번으로 관제 대시보드 + MLflow + Prometheus + Grafana 기동
- MLflow에 실험 8건(4조합×2회) 기록, Model Registry v2 등록

## 로봇 시스템 소프트웨어와의 연결점

- **로봇 관제 시스템 개발 경험**: 다중 로봇 상태를 WebSocket으로 실시간 관제하는
  웹 시스템을 직접 설계·구현
- **ROS2 도메인 이해**: Nav2/TF/라이다/DDS 등 실제 ROS2 장애 패턴을 데이터로 모델링하고,
  rclpy 노드 구조와 rosbridge 연동 확장 설계까지 문서화
- **로봇 운용 데이터 처리**: 수집→전처리→학습→서빙→모니터링의 전체 데이터 파이프라인 구축
- **운영 자동화 역량**: Docker/CI/CD/모니터링 등 로봇 SW를 "운영 가능한 서비스"로 만드는 역량

단, 이 프로젝트의 로봇 상태와 학습 데이터는 합성·mock 데이터다. 따라서 실기기 ROS 2 제어 경험으로 제시하지 않고 관제·진단·MLOps 보조 역량으로만 사용한다.

## 향후 개선 방향

- rosbridge_suite 연동으로 실기체 상태 수집 (mock 교체 지점 격리 완료)
- 센서 이상탐지를 규칙 → IsolationForest 기반 비지도 학습으로 고도화
- `/rosout` 스트림 실시간 진단 + DANGER 시 자동 정지 명령/Slack 알림
- Airflow DAG 배포로 일 단위 자동 재학습 (DAG 작성 완료)
