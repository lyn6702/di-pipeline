"""팀장용 대시보드 outputs/dashboard.html을 만든다.

숫자는 모두 cohort_retention.compute()가 계산한 것을 그대로 넣는다.
대시보드(analysis/dashboard_template.html)는 숫자를 표시만 하고 새로 계산하지 않는다.

실행: python analysis/build_dashboard.py
"""
import json
from datetime import datetime
from pathlib import Path

from cohort_retention import compute

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "outputs" / "dashboard.html"


def main():
    result = compute()
    result["meta"]["generated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    payload = json.dumps(result, ensure_ascii=False)
    html = (HERE / "dashboard_template.html").read_text(encoding="utf-8")
    assert "/*__DATA__*/null" in html, "템플릿에 데이터 자리표시가 없음"
    OUT.write_text(html.replace("/*__DATA__*/null", payload), encoding="utf-8")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
