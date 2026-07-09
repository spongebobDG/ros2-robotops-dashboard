"""
[파일 역할]
(확장 기능) 실제 ROS2 관련 오픈소스 저장소의 GitHub 이슈를 수집해서
장애 로그 학습 데이터를 보강하는 스크립트.

- 이 스크립트가 없어도 프로젝트는 샘플 데이터만으로 완전히 동작한다.
- GitHub 공식 REST API만 사용한다 (HTML 크롤링 아님 → robots.txt/약관 문제 없음).
- API 요청 제한(rate limit)을 준수한다:
    * 비인증: 시간당 60회 → 저장소당 1~2회 요청만 수행
    * .env의 GITHUB_TOKEN 설정 시 시간당 5,000회
- 네트워크 오류가 나도 예외로 죽지 않고 경고만 출력한다.

실행 방법:
    python etl/collect_github_issues.py

출력: data/raw/github_issues.csv (repo, title, body 일부, labels, url)
"""

import csv
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "data" / "raw" / "github_issues.csv"

# .env 로딩 (GITHUB_TOKEN은 선택 사항 — 코드에 토큰을 하드코딩하지 않는다)
load_dotenv(ROOT / ".env")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

# 수집 대상: ROS2 생태계의 대표 저장소들
TARGET_REPOS = [
    "ros-navigation/navigation2",   # Nav2 (내비게이션)
    "ros2/ros2",                    # ROS2 메타 저장소
    "SteveMacenski/slam_toolbox",   # SLAM
]

# 저장소당 수집할 이슈 페이지 수 (rate limit 배려를 위해 최소화)
PER_PAGE = 30
API_BASE = "https://api.github.com"


def build_headers() -> dict:
    """GitHub API 요청 헤더를 만든다. 토큰이 있으면 인증 헤더를 추가한다."""
    headers = {
        # API 이용약관: User-Agent를 명시해야 한다
        "User-Agent": "robotops-mlops-dashboard (portfolio project)",
        "Accept": "application/vnd.github+json",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


def fetch_issues(repo: str) -> list[dict]:
    """저장소 하나의 최근 이슈 목록을 가져온다. 실패 시 빈 리스트 반환."""
    url = f"{API_BASE}/repos/{repo}/issues"
    params = {"state": "all", "per_page": PER_PAGE, "sort": "updated"}
    try:
        resp = requests.get(url, headers=build_headers(), params=params, timeout=15)

        # rate limit에 걸린 경우: 에러 대신 안내 메시지 출력
        if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
            print(f"  [경고] {repo}: API rate limit 초과. "
                  ".env에 GITHUB_TOKEN을 설정하면 제한이 늘어납니다.")
            return []

        resp.raise_for_status()
        issues = resp.json()
    except requests.RequestException as e:
        print(f"  [경고] {repo} 이슈 수집 실패 (네트워크/API 오류): {e}")
        return []

    rows = []
    for issue in issues:
        # PR도 이슈 API에 섞여 나오므로 제외
        if "pull_request" in issue:
            continue
        rows.append({
            "repo": repo,
            "title": issue.get("title", ""),
            # 본문은 너무 길 수 있으므로 앞 500자만 저장
            "body": (issue.get("body") or "")[:500].replace("\r\n", " ").replace("\n", " "),
            "labels": ";".join(lb["name"] for lb in issue.get("labels", [])),
            "url": issue.get("html_url", ""),
        })
    return rows


def main() -> None:
    print("[collect_github_issues] GitHub 이슈 수집 시작 (선택 기능)...")
    if not GITHUB_TOKEN:
        print("  GITHUB_TOKEN 미설정 → 비인증 모드 (시간당 60회 제한)")

    all_rows: list[dict] = []
    for repo in TARGET_REPOS:
        print(f"  수집 중: {repo}")
        all_rows.extend(fetch_issues(repo))
        time.sleep(1.0)  # 요청 간 간격을 두어 서버에 부담을 주지 않는다

    if not all_rows:
        print("  수집된 이슈가 없습니다. (오프라인이거나 rate limit) "
              "샘플 데이터만으로도 프로젝트는 정상 동작합니다.")
        return

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["repo", "title", "body", "labels", "url"])
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"  -> {len(all_rows)}건 저장 완료: {OUT_PATH}")
    print("[collect_github_issues] 완료!")


if __name__ == "__main__":
    main()
