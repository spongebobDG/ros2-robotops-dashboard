"""
[파일 역할]
저장된 모델(models/fault_classifier.joblib)의 성능을 자세히 평가하는 스크립트.

train_fault_classifier.py가 요약 지표(accuracy/f1)만 본다면,
이 스크립트는 클래스별 정밀도/재현율과 confusion matrix까지 출력해서
"어떤 장애 유형을 어떤 유형으로 잘못 분류하는지"를 확인할 수 있게 한다.

실행 방법:
    python training/evaluate.py

출력: 콘솔 리포트 + models/evaluation_report.txt
"""

import sys
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from etl.preprocess_logs import preprocess_dataframe  # noqa: E402

MODEL_PATH = ROOT / "models" / "fault_classifier.joblib"
PROCESSED_PATH = ROOT / "data" / "processed" / "logs_clean.csv"
RAW_PATH = ROOT / "data" / "raw" / "ros2_logs.csv"
REPORT_PATH = ROOT / "models" / "evaluation_report.txt"


def main() -> None:
    print("[evaluate] 모델 상세 평가 시작")

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"모델 파일이 없습니다: {MODEL_PATH}\n"
            "먼저 학습을 실행하세요: python training/train_fault_classifier.py"
        )

    # 학습 때와 동일한 split(random_state=42)을 재현해서 같은 검증셋으로 평가한다
    if PROCESSED_PATH.exists():
        df = pd.read_csv(PROCESSED_PATH)
    else:
        df = preprocess_dataframe(pd.read_csv(RAW_PATH))

    _, x_val, _, y_val = train_test_split(
        df["clean_text"], df["error_type"],
        test_size=0.2, random_state=42, stratify=df["error_type"],
    )

    pipeline = joblib.load(MODEL_PATH)
    pred = pipeline.predict(x_val)
    labels = sorted(y_val.unique())

    # 클래스별 precision / recall / f1
    report = classification_report(y_val, pred, labels=labels)

    # confusion matrix (행: 실제, 열: 예측)
    cm = confusion_matrix(y_val, pred, labels=labels)
    cm_df = pd.DataFrame(cm, index=labels, columns=labels)

    full_report = (
        "=== Classification Report (검증셋) ===\n"
        f"{report}\n"
        "=== Confusion Matrix (행=실제, 열=예측) ===\n"
        f"{cm_df.to_string()}\n"
    )
    print(full_report)

    REPORT_PATH.write_text(full_report, encoding="utf-8")
    print(f"  -> 리포트 저장: {REPORT_PATH}")
    print("[evaluate] 완료!")


if __name__ == "__main__":
    main()
