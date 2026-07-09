"""
[파일 역할]
MLflow 실험 기록에서 성능(macro_f1)이 가장 좋은 run을 찾아
MLflow Model Registry에 정식 모델로 등록하는 스크립트.

Model Registry를 쓰는 이유:
    - "지금 운영 중인 모델이 몇 번째 버전인지"를 체계적으로 관리할 수 있다.
    - 새 모델 학습 후 성능이 더 좋을 때만 버전을 올리는 운영 흐름을 만들 수 있다.

주의:
    Model Registry는 파일 저장소(file:./mlruns)에서는 동작하지 않는다.
    sqlite(sqlite:///mlflow.db, 기본값) 또는 MLflow 서버(http://...)가 필요하다.

실행 방법:
    python training/register_best_model.py
"""

import os
import sys
from pathlib import Path

import mlflow
from dotenv import load_dotenv
from mlflow.tracking import MlflowClient

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db")
EXPERIMENT_NAME = "robotops-fault-classifier"
MODEL_NAME = "robotops-fault-classifier"


def find_best_run(client: MlflowClient) -> "mlflow.entities.Run":
    """실험에서 macro_f1이 가장 높은 run을 찾는다."""
    experiment = client.get_experiment_by_name(EXPERIMENT_NAME)
    if experiment is None:
        raise RuntimeError(
            f"실험 '{EXPERIMENT_NAME}'이 없습니다. 먼저 학습을 실행하세요:\n"
            "  python training/train_fault_classifier.py"
        )

    runs = client.search_runs(
        experiment_ids=[experiment.experiment_id],
        order_by=["metrics.macro_f1 DESC"],
        max_results=1,
    )
    if not runs:
        raise RuntimeError("실험에 기록된 run이 없습니다. 먼저 학습을 실행하세요.")
    return runs[0]


def main() -> None:
    print("[register_best_model] 최고 성능 모델을 Model Registry에 등록")
    print(f"  MLflow tracking URI: {TRACKING_URI}")

    if TRACKING_URI.startswith("file:"):
        print("  [경고] file: 저장소는 Model Registry를 지원하지 않습니다.")
        print("  .env에서 MLFLOW_TRACKING_URI=sqlite:///mlflow.db 로 설정하거나")
        print("  docker compose의 MLflow 서버(http://localhost:5000)를 사용하세요.")
        sys.exit(1)

    mlflow.set_tracking_uri(TRACKING_URI)
    client = MlflowClient()

    best_run = find_best_run(client)
    macro_f1 = best_run.data.metrics.get("macro_f1", 0.0)
    print(f"  최고 run: {best_run.info.run_id} (macro_f1={macro_f1:.4f})")

    try:
        # run의 모델 아티팩트를 레지스트리에 새 버전으로 등록
        model_uri = f"runs:/{best_run.info.run_id}/model"
        result = mlflow.register_model(model_uri=model_uri, name=MODEL_NAME)
        print(f"  -> 등록 완료: {MODEL_NAME} v{result.version}")

        # 버전에 설명(성능 정보)을 붙여서 나중에 이력 확인이 쉽게 한다
        client.update_model_version(
            name=MODEL_NAME,
            version=result.version,
            description=f"macro_f1={macro_f1:.4f}, run_id={best_run.info.run_id}",
        )
    except Exception as e:
        print(f"  [오류] 모델 등록 실패: {e}")
        sys.exit(1)

    print("[register_best_model] 완료!")


if __name__ == "__main__":
    main()
