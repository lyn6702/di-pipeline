"""팀장용 대시보드 outputs/dashboard.html을 만든다.

숫자는 cohort_retention.py와 같은 함수(공식 정의)로 계산하고,
analysis/dashboard_template.html에 JSON으로 넣는다. 새 데이터가 오면 그대로 다시 실행한다.

실행: python analysis/build_dashboard.py
"""
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from cohort_retention import WINDOW, first_orders, load, valid_orders

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "outputs" / "dashboard.html"


def main():
    members, customers, orders, items, events = load()
    v, excl = valid_orders(orders, customers, items)
    f = first_orders(v, members)
    data_end = orders["order_ts"].max().normalize() + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    f["complete"] = f["cohort"].dt.end_time + WINDOW <= data_end

    # 30일 내 재구매 주문 매출 (고객별)
    w = v.merge(f[["member_id", "first_ts"]], on="member_id")
    w = w[(w["order_ts"] > w["first_ts"]) & (w["order_ts"] <= w["first_ts"] + WINDOW)]
    f["rep_rev"] = f["member_id"].map(w.groupby("member_id")["amount"].sum()).fillna(0)

    comp = f[f["complete"]].copy()
    comp["cohort"] = comp["cohort"].astype(str)
    cells = (comp.groupby(["cohort", "coupon", "signup_channel"])
             .agg(n=("member_id", "size"), rep=("repurchase_30d", "sum"),
                  rep_rev=("rep_rev", "sum"), first_amt=("first_amount", "sum"))
             .reset_index())
    cells = [{"cohort": r.cohort, "coupon": r.coupon, "channel": r.signup_channel,
              "n": int(r.n), "rep": int(r.rep), "rep_rev": int(r.rep_rev),
              "first_amt": int(r.first_amt)} for r in cells.itertuples()]

    v["month"] = v["order_ts"].dt.to_period("M").astype(str)
    rev = v.groupby("month").agg(revenue=("amount", "sum"), orders=("order_id", "size")).reset_index()
    revenue = [{"month": r.month, "revenue": int(r.revenue), "orders": int(r.orders)} for r in rev.itertuples()]

    incomplete = sorted(f.loc[~f["complete"], "cohort"].astype(str).unique())
    meta = {
        "period": f"{orders['order_ts'].min():%Y-%m-%d} ~ {orders['order_ts'].max():%Y-%m-%d}",
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "raw_orders": len(orders), "valid_orders": len(v), "excluded": excl,
        "incomplete": incomplete,
    }
    payload = json.dumps({"cells": cells, "revenue": revenue, "meta": meta}, ensure_ascii=False)
    html = (HERE / "dashboard_template.html").read_text(encoding="utf-8")
    OUT.write_text(html.replace("/*__DATA__*/null", payload), encoding="utf-8")
    print(f"저장: {OUT}  (코호트 셀 {len(cells)}개, 관찰 미완료 제외: {incomplete})")


if __name__ == "__main__":
    main()
