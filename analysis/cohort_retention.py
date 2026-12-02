"""마케팅팀장 질문: 9월 첫구매 고객이 8월보다 30일 재구매를 덜 하나? 왜? FALL_FIRST를 계속할까?

정의는 input/context.md의 공식 정의를 따른다.
- 고객 = member_id (orders.customer_id -> customers.csv -> member_id)
- 유효 주문 = canceled 아님 & C 전표 아님 & C 전표가 ref_order_id로 상쇄한 원 주문 아님
- 코호트 = 첫 유효 주문의 달
- 30일 재구매 = 첫 주문 시각 < t <= 첫 주문 시각 + 30일 에 유효 주문 1건 이상
- 비교 = 데이터 마지막 날까지 30일 관찰이 끝난 코호트만

실행: python analysis/cohort_retention.py  (새 데이터로 바꿔도 그대로 다시 돌린다)
"""
from math import erf, sqrt
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "input" / "data"
WINDOW = pd.Timedelta(days=30)


def read(name):
    return pd.read_csv(DATA / f"{name}.csv", dtype=str, keep_default_na=False, na_values=[""])


def load():
    members = read("members")
    members["signup_ts"] = pd.to_datetime(members["signup_ts"], format="mixed")
    customers = read("customers")
    orders = read("orders")
    orders["order_ts"] = pd.to_datetime(orders["order_ts"], format="mixed")
    items = read("order_items")
    items["qty"] = pd.to_numeric(items["qty"])
    items["unit_price"] = pd.to_numeric(items["unit_price"])
    events = read("events")
    events["event_ts"] = pd.to_datetime(events["event_ts"], format="mixed")
    return members, customers, orders, items, events


def valid_orders(orders, customers, items):
    slip = orders["order_id"].str.startswith("C")
    offset = orders["order_id"].isin(orders.loc[slip, "ref_order_id"].dropna())
    excluded = (orders["status"] == "canceled") | slip | offset
    v = orders[~excluded].merge(customers, on="customer_id", how="left")
    assert v["member_id"].notna().all(), "customers.csv에 없는 customer_id가 있음"
    amount = (items.assign(amt=items["qty"] * items["unit_price"])
              .groupby("order_id")["amt"].sum())
    v["amount"] = v["order_id"].map(amount).fillna(0)
    excl = {"canceled": int((orders["status"] == "canceled").sum()),
            "C 전표(canceled 아님)": int((slip & (orders["status"] != "canceled")).sum()),
            "상쇄된 원 주문": int(offset.sum())}
    return v, excl


def first_orders(v, members):
    v = v.sort_values("order_ts")
    first = v.groupby("member_id").first().reset_index()
    first = first.rename(columns={"order_ts": "first_ts", "order_id": "first_order_id",
                                  "campaign_code": "first_campaign", "amount": "first_amount"})
    nxt = v[["member_id", "order_ts"]].merge(first[["member_id", "first_ts"]], on="member_id")
    hit = nxt[(nxt["order_ts"] > nxt["first_ts"]) & (nxt["order_ts"] <= nxt["first_ts"] + WINDOW)]
    first["repurchase_30d"] = first["member_id"].isin(hit["member_id"])
    first["cohort"] = first["first_ts"].dt.to_period("M")
    first["coupon"] = first["first_campaign"].eq("FALL_FIRST").map({True: "FALL_FIRST", False: "쿠폰 없음"})
    return first.merge(members, on="member_id", how="left")


def rate_table(df, by):
    g = df.groupby(by, observed=True)["repurchase_30d"].agg(고객수="size", 재구매="sum")
    g["재구매율%"] = (g["재구매"] / g["고객수"] * 100).round(1)
    return g


def z_test(k1, n1, k2, n2):
    p = (k1 + k2) / (n1 + n2)
    z = (k1 / n1 - k2 / n2) / sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return z, 2 * (1 - 0.5 * (1 + erf(abs(z) / sqrt(2))))


def main():
    members, customers, orders, items, events = load()
    v, excl = valid_orders(orders, customers, items)
    data_end = orders["order_ts"].max().normalize() + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    f = first_orders(v, members)

    # 관찰 완료 코호트: 그 달 마지막 날 + 30일 <= 데이터 마지막 시각
    month_end = f["cohort"].dt.end_time
    f["complete"] = month_end + WINDOW <= data_end
    comp = f[f["complete"]]

    print(f"원본 주문 {len(orders):,}건 -> 유효 주문 {len(v):,}건 (제외: {excl})")
    print(f"데이터 마지막 시각: {data_end}")
    print(f"첫 유효 주문 고객 {len(f):,}명, 관찰 완료 코호트 고객 {len(comp):,}명")
    print("\n[1] 코호트별 30일 재구매율 (관찰 완료 코호트만)")
    print(rate_table(comp, "cohort"))
    print("(관찰 미완료로 뺀 코호트:", sorted(f.loc[~f["complete"], "cohort"].astype(str).unique()), ")")

    aug, sep = comp[comp["cohort"].astype(str) == "2026-08"], comp[comp["cohort"].astype(str) == "2026-09"]
    z, p = z_test(sep["repurchase_30d"].sum(), len(sep), aug["repurchase_30d"].sum(), len(aug))
    print(f"\n8월 vs 9월 차이 검정: z={z:.2f}, p={p:.4f}")

    print("\n[2] 8·9월 코호트, 첫 주문 쿠폰별")
    print(rate_table(comp[comp["cohort"].astype(str).isin(["2026-08", "2026-09"])], ["cohort", "coupon"]))
    sep_nc = sep[sep["coupon"] == "쿠폰 없음"]
    z, p = z_test(sep_nc["repurchase_30d"].sum(), len(sep_nc), aug["repurchase_30d"].sum(), len(aug))
    print(f"9월 쿠폰 없음 vs 8월 전체: z={z:.2f}, p={p:.4f}")

    print("\n[3] 8·9월 코호트, 가입 경로별")
    print(rate_table(comp[comp["cohort"].astype(str).isin(["2026-08", "2026-09"])], ["cohort", "signup_channel"]))
    print("\n[3b] 9월 코호트, 쿠폰 x 가입 경로")
    print(rate_table(sep, ["coupon", "signup_channel"]))

    print("\n[4] 8·9월 코호트 첫 주문 금액(원)과 가입~첫구매 일수 중앙값")
    sub = comp[comp["cohort"].astype(str).isin(["2026-08", "2026-09"])].copy()
    sub["days_to_first"] = (sub["first_ts"] - sub["signup_ts"]).dt.days
    print(sub.groupby(["cohort", "coupon"]).agg(첫주문금액_중앙값=("first_amount", "median"),
                                                 가입후첫구매일수_중앙값=("days_to_first", "median"),
                                                 고객수=("member_id", "size")))

    print("\n[5] 9월 코호트 증가분 분해: 쿠폰 없음 고객 수 8월 대비")
    print(f"8월 {len(aug)}명 / 9월 쿠폰 없음 {len(sep_nc)}명 / 9월 FALL_FIRST {len(sep) - len(sep_nc)}명")

    print("\n[6] 월별 순매출 (유효 주문, 주문 시각 달 기준, 원)")
    v["month"] = v["order_ts"].dt.to_period("M")
    print(v.groupby("month").agg(순매출=("amount", "sum"), 주문수=("order_id", "size")))

    print("\n[7] 9월 FALL_FIRST 고객의 30일 내 재구매 주문 순매출 vs 쿠폰 없음 (고객 1인당, 원)")
    w = v.merge(f[["member_id", "first_ts", "cohort", "coupon"]], on="member_id")
    w = w[(w["order_ts"] > w["first_ts"]) & (w["order_ts"] <= w["first_ts"] + WINDOW)]
    rev = w.groupby(["cohort", "coupon"])["amount"].sum()
    n = sub.groupby(["cohort", "coupon"]).size()
    print((rev / n).reindex(n.index).fillna(0).round(0).rename("30일내 재구매 매출/고객"))


if __name__ == "__main__":
    main()
