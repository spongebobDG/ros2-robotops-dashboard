"""
[파일 역할]
로그 전처리(etl/preprocess_logs.py) 단위 테스트.

실행 방법:
    pytest tests/test_preprocess.py -v
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.preprocess_logs import clean_text, preprocess_dataframe


class TestCleanText:
    """clean_text() — 로그 한 줄 정규화 검증."""

    def test_error_tag_is_preserved_as_token(self):
        """[ERROR] 태그는 error_tag 토큰으로 보존되어야 한다."""
        result = clean_text("[ERROR] nav2 failed")
        assert "error_tag" in result
        assert "nav2 failed" in result

    def test_warn_tag_is_preserved_as_token(self):
        result = clean_text("[WARN] lidar scan timeout")
        assert "warn_tag" in result

    def test_numbers_replaced_with_num_token(self):
        """숫자는 <num> 토큰으로 통일되어야 한다 (소수/음수 포함)."""
        result = clean_text("battery level below 20 percent at -3.5 degrees")
        assert "20" not in result
        assert "3.5" not in result
        assert "<num>" in result

    def test_lowercase_conversion(self):
        assert clean_text("LIDAR Driver FAILED") == "lidar driver failed"

    def test_topic_and_frame_names_kept(self):
        """토픽(/scan)과 프레임(base_link) 이름의 /, _ 는 보존되어야 한다."""
        result = clean_text("[ERROR] transform from map to base_link on /scan")
        assert "base_link" in result
        assert "/scan" in result

    def test_non_string_input_returns_empty(self):
        """결측값(NaN 등)이 들어와도 예외 없이 빈 문자열을 반환해야 한다."""
        assert clean_text(None) == ""
        assert clean_text(float("nan")) == ""


class TestPreprocessDataframe:
    """preprocess_dataframe() — DataFrame 전체 전처리 검증."""

    def make_df(self, rows):
        return pd.DataFrame(rows, columns=["timestamp", "robot_id", "log_text", "error_type", "risk_level"])

    def test_drops_missing_log_text(self):
        """log_text가 없는 행은 제거되어야 한다."""
        df = self.make_df([
            ("2026-07-09T10:00:00", "robot_01", "[ERROR] nav2 failed", "NAVIGATION_ERROR", "DANGER"),
            ("2026-07-09T10:01:00", "robot_01", None, "LIDAR_ERROR", "WARNING"),
        ])
        result = preprocess_dataframe(df)
        assert len(result) == 1

    def test_drops_exact_duplicates(self):
        """완전히 동일한 로그는 1건만 남아야 한다."""
        row = ("2026-07-09T10:00:00", "robot_01", "[ERROR] nav2 failed", "NAVIGATION_ERROR", "DANGER")
        df = self.make_df([row, row, row])
        result = preprocess_dataframe(df)
        assert len(result) == 1

    def test_keeps_same_pattern_with_different_numbers(self):
        """숫자만 다른 로그(반복 발생 장애)는 중복 제거되지 않아야 한다."""
        df = self.make_df([
            ("2026-07-09T10:00:00", "robot_01", "[WARN] battery below 20 percent", "BATTERY_ERROR", "WARNING"),
            ("2026-07-09T10:01:00", "robot_01", "[WARN] battery below 15 percent", "BATTERY_ERROR", "WARNING"),
        ])
        result = preprocess_dataframe(df)
        assert len(result) == 2

    def test_adds_clean_text_column(self):
        df = self.make_df([
            ("2026-07-09T10:00:00", "robot_01", "[ERROR] nav2 failed", "NAVIGATION_ERROR", "DANGER"),
        ])
        result = preprocess_dataframe(df)
        assert "clean_text" in result.columns
        assert result.iloc[0]["clean_text"] == "error_tag nav2 failed"
