"""
[파일 역할]
(확장 구조) Airflow로 재학습 파이프라인을 자동화할 때 사용하는 DAG 정의.

이 프로젝트의 필수 실행 경로는 아니다 — GitHub Actions(retrain.yml)가
같은 흐름을 담당하며, Airflow는 운영 규모가 커졌을 때의 확장 옵션이다.
(자세한 설명은 architecture.md 'CI/CD 계층' 참고)

파이프라인 흐름:
    collect_logs → preprocess_logs → train_model → register_model → notify_result

사용 방법 (Airflow 설치 환경):
    이 파일을 $AIRFLOW_HOME/dags/ 에 복사하면 매일 새벽 3시에 실행된다.
"""

from datetime import datetime, timedelta

try:
    from airflow import DAG
    from airflow.operators.bash import BashOperator
    from airflow.operators.python import PythonOperator
except ImportError:
    # Airflow 미설치 환경에서 이 파일을 import해도 에러가 나지 않게 방어.
    # (예: CI의 ruff/pytest가 이 폴더를 스캔할 때)
    DAG = None

# 프로젝트 루트 — Airflow 워커 환경에 맞게 수정해서 사용한다
PROJECT_DIR = "/opt/robotops-mlops-dashboard"
PYTHON = f"{PROJECT_DIR}/.venv/bin/python"


def notify_result(**context) -> None:
    """학습 결과 알림 단계.

    실제 운영에서는 Slack Webhook이나 이메일로 새 모델의 성능 지표를 전송한다.
    (Webhook URL은 Airflow Variable/Connection으로 관리 — 코드에 하드코딩 금지)
    """
    print("[notify] 재학습 파이프라인 완료 — models/model_info.json 성능 확인")


if DAG is not None:
    default_args = {
        "owner": "robotops",
        "retries": 1,                       # 일시적 오류 대비 1회 재시도
        "retry_delay": timedelta(minutes=5),
    }

    with DAG(
        dag_id="robotops_retrain_pipeline",
        description="ROS2 장애 로그 수집 → 전처리 → 재학습 → 모델 등록",
        default_args=default_args,
        start_date=datetime(2026, 7, 1),
        schedule="0 3 * * *",               # 매일 새벽 3시 (트래픽 적은 시간)
        catchup=False,                      # 과거 미실행분 소급 실행 안 함
        tags=["robotops", "mlops"],
    ) as dag:

        # 1) 로그 수집: 실제 운영에서는 로봇 로그 저장소에서 수집.
        #    데모에서는 GitHub 이슈 수집(선택) + 샘플 생성으로 대체
        collect_logs = BashOperator(
            task_id="collect_logs",
            bash_command=f"cd {PROJECT_DIR} && {PYTHON} etl/collect_github_issues.py || true",
        )

        # 2) 전처리
        preprocess_logs = BashOperator(
            task_id="preprocess_logs",
            bash_command=f"cd {PROJECT_DIR} && {PYTHON} etl/preprocess_logs.py",
        )

        # 3) 모델 학습 (MLflow 실험 기록 포함)
        train_model = BashOperator(
            task_id="train_model",
            bash_command=f"cd {PROJECT_DIR} && {PYTHON} training/train_fault_classifier.py",
        )

        # 4) 최고 성능 모델을 Model Registry에 등록
        register_model = BashOperator(
            task_id="register_model",
            bash_command=f"cd {PROJECT_DIR} && {PYTHON} training/register_best_model.py",
        )

        # 5) 결과 알림
        notify = PythonOperator(
            task_id="notify_result",
            python_callable=notify_result,
        )

        # 의존 관계 정의: 순차 실행
        collect_logs >> preprocess_logs >> train_model >> register_model >> notify
