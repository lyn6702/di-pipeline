"""9월 주문 수: 원본 행 그대로 vs 공식 정의(유효 주문) 기준."""
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "input" / "data"
START, END = "2026-09-01", "2026-10-01"  # 9월: START <= order_ts < END

orders = pd.read_csv(DATA / "orders.csv", dtype=str)
orders["order_ts"] = pd.to_datetime(orders["order_ts"], format="mixed")

is_canceled = orders["status"] == "canceled"
is_cancel_slip = orders["order_id"].str.startswith("C")
offset_ids = set(orders.loc[is_cancel_slip, "ref_order_id"].dropna())
is_offset = orders["order_id"].isin(offset_ids)
orders["valid"] = ~(is_canceled | is_cancel_slip | is_offset)

sep = orders[(orders["order_ts"] >= START) & (orders["order_ts"] < END)]

print(f"기간: {START} ~ 2026-09-30 (order_ts 기준)")
print(f"원본 행 그대로: {len(sep)}")
print(f"공식 정의(유효 주문): {int(sep['valid'].sum())}")
print("--- 제외 내역 (겹치면 앞 항목으로 셈) ---")
c = sep[is_canceled.loc[sep.index]]
s = sep[~is_canceled.loc[sep.index] & is_cancel_slip.loc[sep.index]]
o = sep[~is_canceled.loc[sep.index] & ~is_cancel_slip.loc[sep.index] & is_offset.loc[sep.index]]
print(f"status=canceled: {len(c)}")
print(f"C로 시작하는 취소 전표: {len(s)}")
print(f"취소 전표가 상쇄한 원 주문: {len(o)}")
