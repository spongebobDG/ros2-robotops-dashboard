"""
[파일 역할]
ROS2 장애 로그를 장애 유형(10개 클래스)으로 분류하는 모델을 학습하는 스크립트.

핵심 포인트:
    - 모델: TF-IDF(문자 벡터화) + LogisticRegression 을 sklearn Pipeline으로 묶는다.
      -> 서빙 시 vectorizer를 따로 로드할 필요 없이 파이프라인 하나만 로드하면 된다.
    - 하이퍼파라미터 4개 조합을 실험하고, 각 실험(run)의 파라미터/메트릭/모델을
      MLflow에 기록한다.
    - 가장 성능(macro_f1)이 좋은 모델을 models/fault_classifier.joblib 로 저장하고,
      모델 메타정보를 models/model_info.json 으로 저장한다 (서빙 API가 읽음).

실행 방법:
    python training/train_fault_classifier.py

입력:  data/processed/logs_clean.csv (없으면 data/raw/ros2_logs.csv 를 즉석 전처리)
출력:  models/fault_classifier.joblib, models/model_info.json + MLflow 실험 기록
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import mlflow
import pandas as pd
from dotenv import load_dotenv
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # etl 모듈 import를 위해 프로젝트 루트를 경로에 추가

from etl.preprocess_logs import preprocess_dataframe  # noqa: E402

PROCESSED_PATH = ROOT / "data" / "processed" / "logs_clean.csv"
RAW_PATH = ROOT / "data" / "raw" / "ros2_logs.csv"
MODEL_PATH = ROOT / "models" / "fault_classifier.joblib"
MODEL_INFO_PATH = ROOT / "models" / "model_info.json"

EXPERIMENT_NAME = "robotops-fault-classifier"
MODEL_NAME = "robotops-fault-classifier"

# .env에서 MLflow 주소를 읽는다. 없으면 로컬 sqlite 파일 사용
# (sqlite를 기본값으로 쓰면 MLflow 서버 없이도 Model Registry까지 동작한다)
load_dotenv(ROOT / ".env")
TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db")

# -------------------------------------------------------------
# 실험할 하이퍼파라미터 조합 (최소 3개 이상 요구 → 4개 정의)
# - ngram_range: 단어 1개만 볼지, 2개 묶음(bigram)까지 볼지
# - max_features: TF-IDF 어휘 수 상한
# - C: LogisticRegression 규제 강도의 역수 (클수록 규제 약함)
# -------------------------------------------------------------
EXPERIMENTS = [
    {"ngram_range": (1, 1), "max_features": 3000, "C": 1.0},
    {"ngram_range": (1, 2), "max_features": 5000, "C": 1.0},
    {"ngram_range": (1, 2), "max_features": 5000, "C": 5.0},
    {"ngram_range": (1, 2), "max_features": 10000, "C": 0.5},
]


def load_dataset() -> pd.DataFrame:
    """전처리된 데이터를 로드한다. 없으면 raw 데이터를 즉석에서 전처리한다."""
    if PROCESSED_PATH.exists():
        print(f"  전처리 데이터 로드: {PROCESSED_PATH}")
        return pd.read_csv(PROCESSED_PATH)

    if RAW_PATH.exists():
        print("  전처리 파일이 없어 raw 데이터를 즉석 전처리합니다.")
        return preprocess_dataframe(pd.read_csv(RAW_PATH))

    raise FileNotFoundError(
        "학습 데이터가 없습니다. 먼저 실행하세요:\n"
        "  python etl/generate_sample_logs.py\n"
        "  python etl/preprocess_logs.py"
    )


def build_pipeline(params: dict) -> Pipeline:
    """TF-IDF + LogisticRegression 파이프라인을 만든다.

    Pipeline으로 묶는 이유:
        서빙할 때 pipeline.predict("로그 문장") 한 줄이면 벡터화+예측이 한 번에 되므로
        vectorizer를 빠뜨리는 실수를 원천 차단한다.
    """
    return Pipeline([
        ("tfidf", TfidfVectorizer(
            ngram_range=params["ngram_range"],
            max_features=params["max_features"],
            # 전처리에서 만든 토큰(<num>, error_tag, /scan 등)이 깨지지 않게
            # 공백 기준으로만 분리한다
            token_pattern=r"[^ ]+",
        )),
        ("clf", LogisticRegression(
            C=params["C"],
            max_iter=1000,              # 수렴 경고 방지
            class_weight="balanced",    # NORMAL 등 다수 클래스 편중 보정
                                        # (희소한 장애 유형이 다수 클래스에 밀리는 것을 방지)
            random_state=42,
        )),
    ])


def evaluate(pipeline: Pipeline, x_val, y_val) -> dict:
    """검증 데이터로 3가지 지표를 계산한다."""
    pred = pipeline.predict(x_val)
    return {
        "accuracy": accuracy_score(y_val, pred),
        "macro_f1": f1_score(y_val, pred, average="macro"),
        "weighted_f1": f1_score(y_val, pred, average="weighted"),
    }


def save_best_model(pipeline: Pipeline, metrics: dict, params: dict,
                    run_id: str, num_samples: int) -> None:
    """최고 성능 파이프라인과 메타정보를 파일로 저장한다 (서빙 API가 읽음)."""
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, MODEL_PATH)

    info = {
        "model_name": MODEL_NAME,
        "model_type": "TF-IDF + LogisticRegression (sklearn Pipeline)",
        "version": datetime.now(timezone.utc).strftime("%Y%m%d.%H%M%S"),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "mlflow_run_id": run_id,
        "num_train_samples": num_samples,
        "params": {
            "ngram_range": str(params["ngram_range"]),
            "max_features": params["max_features"],
            "C": params["C"],
        },
        "metrics": {k: round(v, 4) for k, v in metrics.items()},
        "labels": sorted(pipeline.named_steps["clf"].classes_.tolist()),
    }
    with open(MODEL_INFO_PATH, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)

    print(f"  -> 최고 모델 저장: {MODEL_PATH}")
    print(f"  -> 모델 정보 저장: {MODEL_INFO_PATH}")


def main() -> None:
    print("[train_fault_classifier] 장애 유형 분류 모델 학습 시작")
    print(f"  MLflow tracking URI: {TRACKING_URI}")
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT_NAME)

    # 1) 데이터 로드 및 train/validation 분리 (라벨 비율 유지: stratify)
    df = load_dataset()
    x_train, x_val, y_train, y_val = train_test_split(
        df["clean_text"], df["error_type"],
        test_size=0.2, random_state=42, stratify=df["error_type"],
    )
    print(f"  학습 {len(x_train)}건 / 검증 {len(x_val)}건, 클래스 {df['error_type'].nunique()}개")

    # 2) 하이퍼파라미터 조합별로 실험 실행 + MLflow 기록
    best = {"macro_f1": -1.0, "pipeline": None, "metrics": None,
            "params": None, "run_id": None}

    for i, params in enumerate(EXPERIMENTS, start=1):
        with mlflow.start_run(run_name=f"exp_{i:02d}") as run:
            print(f"\n  [실험 {i}/{len(EXPERIMENTS)}] params={params}")

            pipeline = build_pipeline(params)
            pipeline.fit(x_train, y_train)
            metrics = evaluate(pipeline, x_val, y_val)

            # MLflow에 파라미터/메트릭/모델 아티팩트 기록
            mlflow.log_params({
                "ngram_range": str(params["ngram_range"]),
                "max_features": params["max_features"],
                "C": params["C"],
                "num_train_samples": len(x_train),
            })
            mlflow.log_metrics(metrics)
            mlflow.sklearn.log_model(pipeline, artifact_path="model")

            print(f"    accuracy={metrics['accuracy']:.4f}  "
                  f"macro_f1={metrics['macro_f1']:.4f}  "
                  f"weighted_f1={metrics['weighted_f1']:.4f}")

            # 최고 성능 모델 갱신
            if metrics["macro_f1"] > best["macro_f1"]:
                best.update(macro_f1=metrics["macro_f1"], pipeline=pipeline,
                            metrics=metrics, params=params, run_id=run.info.run_id)

    # 3) 최고 성능 모델을 파일로 저장 (서빙에서 사용)
    print(f"\n  최고 성능: macro_f1={best['macro_f1']:.4f} (params={best['params']})")
    save_best_model(best["pipeline"], best["metrics"], best["params"],
                    best["run_id"], len(x_train))

    print("\n[train_fault_classifier] 완료!")
    print("  MLflow UI 확인: mlflow ui --backend-store-uri sqlite:///mlflow.db")
    print("  모델 레지스트리 등록: python training/register_best_model.py")


if __name__ == "__main__":
    main()
