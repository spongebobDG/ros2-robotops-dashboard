"""
[파일 역할]
수집된 ROS2 장애 로그(data/raw/ros2_logs.csv)를 머신러닝 학습에 적합한 형태로
전처리하는 스크립트.

전처리 내용:
    1. 결측치 제거 (log_text 또는 error_type이 비어있는 행)
    2. 중복 로그 제거
    3. 텍스트 정규화 (소문자화, 숫자 → <num> 토큰 치환, 특수문자 정리)
       - [ERROR]/[WARN]/[INFO] 태그는 중요한 특징이므로 error_tag/warn_tag 토큰으로 보존
    4. 라벨 분포 출력 (클래스 불균형 확인용)

실행 방법:
    python etl/preprocess_logs.py

입력:  data/raw/ros2_logs.csv
출력:  data/processed/logs_clean.csv
"""

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW_PATH = ROOT / "data" / "raw" / "ros2_logs.csv"
OUT_PATH = ROOT / "data" / "processed" / "logs_clean.csv"

# 로그 레벨 태그 → 학습에 쓸 토큰 매핑
# ([ERROR] 로그인지 [WARN] 로그인지는 장애 유형 판단에 중요한 힌트이므로 버리지 않는다)
LEVEL_TAG_MAP = {
    "[error]": "error_tag",
    "[warn]": "warn_tag",
    "[info]": "info_tag",
    "[fatal]": "fatal_tag",
    "[debug]": "debug_tag",
}


def clean_text(text: str) -> str:
    """로그 한 줄을 학습용 텍스트로 정규화한다.

    예: "[ERROR] nav2 failed to compute path (12.3, -4.5)"
        -> "error_tag nav2 failed to compute path <num> <num>"
    """
    if not isinstance(text, str):
        return ""

    text = text.lower().strip()

    # 1) 로그 레벨 태그를 보존용 토큰으로 치환
    for tag, token in LEVEL_TAG_MAP.items():
        text = text.replace(tag, f" {token} ")

    # 2) '단독 숫자'(소수점/음수 포함)를 <num> 토큰으로 통일
    #    -> "battery below 20 percent"와 "battery below 15 percent"가 같은 패턴으로 학습됨
    #    단, nav2/tf2/rplidar 처럼 단어에 붙은 숫자는 패키지 이름의 일부이므로 보존한다
    #    (?<![a-z0-9_]) : 앞이 영문/숫자/언더스코어가 아닐 때만 매칭
    text = re.sub(r"(?<![a-z0-9_])-?\d+(\.\d+)?", " <num> ", text)

    # 3) 토픽/프레임 이름에 쓰이는 문자(/, _)와 숫자는 남기고 나머지 특수문자는 공백으로
    #    (단독 숫자는 2단계에서 이미 <num>으로 바뀌었으므로,
    #     여기 남은 숫자는 nav2/tf2 같은 패키지 이름의 일부다)
    text = re.sub(r"[^a-z0-9<>/_\s]", " ", text)

    # 4) 연속 공백 정리
    text = re.sub(r"\s+", " ", text).strip()
    return text


def preprocess_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """로그 DataFrame 전체를 전처리한다.

    반환되는 DataFrame에는 clean_text 컬럼이 추가되고,
    결측/중복/빈 텍스트 행이 제거된다.
    """
    df = df.copy()

    # 1) 필수 컬럼 결측 제거
    before = len(df)
    df = df.dropna(subset=["log_text", "error_type"])

    # 2) 텍스트 정규화 컬럼 추가
    df["clean_text"] = df["log_text"].apply(clean_text)

    # 3) 정규화 후 빈 문자열이 된 행 제거
    df = df[df["clean_text"].str.len() > 0]

    # 4) 완전 중복 제거 — '원본 로그 문장' 기준으로만 제거한다.
    #    주의: clean_text 기준으로 제거하면 안 된다.
    #    숫자를 <num>으로 통일했기 때문에 "battery below 20%"와 "battery below 15%"는
    #    clean_text가 같아지는데, 이는 실제 운용에서 같은 장애가 반복 발생한 것이므로
    #    학습 데이터에서 빈도 정보로 유지하는 것이 맞다.
    df = df.drop_duplicates(subset=["log_text", "error_type"])

    removed = before - len(df)
    print(f"  결측/중복/빈 텍스트로 제거된 행: {removed}개 (남은 행: {len(df)}개)")
    return df.reset_index(drop=True)


def main() -> None:
    print("[preprocess_logs] 로그 전처리 시작...")

    if not RAW_PATH.exists():
        # 원본 데이터가 없으면 친절하게 안내하고 종료 (에러 처리)
        raise FileNotFoundError(
            f"원본 로그 파일이 없습니다: {RAW_PATH}\n"
            "먼저 다음 명령으로 샘플 데이터를 생성하세요:\n"
            "  python etl/generate_sample_logs.py"
        )

    df = pd.read_csv(RAW_PATH)
    print(f"  원본 로그: {len(df)}행 로드")

    df = preprocess_dataframe(df)

    # 라벨 분포 출력 — 특정 클래스가 너무 적으면 학습 품질이 떨어지므로 확인
    print("  라벨 분포:")
    print(df["error_type"].value_counts().to_string())

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_PATH, index=False, encoding="utf-8")
    print(f"  -> 저장 완료: {OUT_PATH}")
    print("[preprocess_logs] 완료!")


if __name__ == "__main__":
    main()
