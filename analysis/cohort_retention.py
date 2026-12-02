"""마케팅팀장 질문: 9월 첫구매 고객이 8월보다 30일 재구매를 덜 하나? 왜? FALL_FIRST를 계속할까?

정의는 input/context.md의 공식 정의를 따른다.
- 고객 = member_id (orders.customer_id -> customers.csv -> member_id)
- 유효 주문 = canceled 아님 & C 전표 아님 & C 전표가 ref_order_id로 상쇄한 원 주문 아님
- 코호트 = 첫 유효 주문의 달
- 30일 재구매 = 첫 주문 시각 < t <= 첫 주문 시각 + 30일 에 유효 주문 1건 이상
- 비교 = 데이터 마지막 날까지 30일 관찰이 끝난 코호트만

보고서(outputs/answer.md)와 대시보드(outputs/dashboard.html)에 나오는 숫자는
모두 이 파일의 compute()가 만든다. 대시보드는 이 결과를 받아 보여 주기만 한다.

실행: python analysis/cohort_retention.py  (새 데이터로 바꿔도 그대로 다시 돌린다)
"""
from math import erf, sqrt
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "input" / "data"
WINDOW = pd.Timedelta(days=30)
CAMPAIGN = "FALL_FIRST"
BASE, TARGET = "2026-08", "2026-09"  # 비교하는 두 코호트
CHANNELS = ["organic", "search_ad", "social_ad", "referral"]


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
    return members, customers, orders, items


def order_amounts(items):
    return items.assign(amt=items["qty"] * items["unit_price"]).groupby("order_id")["amt"].sum()


def valid_orders(orders, customers, items):
    slip = orders["order_id"].str.startswith("C")
    offset = orders["order_id"].isin(orders.loc[slip, "ref_order_id"].dropna())
    excluded = (orders["status"] == "canceled") | slip | offset
    v = orders[~excluded].merge(customers, on="customer_id", how="left")
    assert v["member_id"].notna().all(), "customers.csv에 없는 customer_id가 있음"
    v["amount"] = v["order_id"].map(order_amounts(items)).fillna(0)
    excl = {"canceled": int((orders["status"] == "canceled").sum()),
            "C 전표(canceled 아님)": int((slip & (orders["status"] != "canceled")).sum()),
            "상쇄된 원 주문": int(offset.sum())}
    return v, excl, orders.loc[offset, "order_id"].tolist()


def first_orders(v, members):
    v = v.sort_values("order_ts")
    first = v.groupby("member_id").first().reset_index()
    first = first.rename(columns={"order_ts": "first_ts", "order_id": "first_order_id",
                                  "campaign_code": "first_campaign", "amount": "first_amount"})
    nxt = v[["member_id", "order_ts", "amount"]].merge(first[["member_id", "first_ts"]], on="member_id")
    hit = nxt[(nxt["order_ts"] > nxt["first_ts"]) & (nxt["order_ts"] <= nxt["first_ts"] + WINDOW)]
    first["repurchase_30d"] = first["member_id"].isin(hit["member_id"])
    first["rep_rev"] = first["member_id"].map(hit.groupby("member_id")["amount"].sum()).fillna(0)
    first["cohort"] = first["first_ts"].dt.to_period("M").astype(str)
    first["coupon"] = first["first_campaign"].eq(CAMPAIGN).map({True: CAMPAIGN, False: "쿠폰 없음"})
    return first.merge(members, on="member_id", how="left")


def z_test(k1, n1, k2, n2):
    """두 비율 차이 검정. 양측 p값."""
    p = (k1 + k2) / (n1 + n2)
    z = (k1 / n1 - k2 / n2) / sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return z, 2 * (1 - 0.5 * (1 + erf(abs(z) / sqrt(2))))


def group_stats(df):
    """고객 묶음 하나의 숫자. 비어 있으면 rate 등은 None."""
    n = len(df)
    rep = int(df["repurchase_30d"].sum())
    return {
        "n": n, "rep": rep,
        "rate": round(rep / n * 100, 1) if n else None,
        "rep_rev_per": round(df["rep_rev"].sum() / n) if n else None,
        "first_median": round(df["first_amount"].median()) if n else None,
    }


def p_between(a, b):
    if not a["n"] or not b["n"]:
        return None
    return z_test(a["rep"], a["n"], b["rep"], b["n"])[1]


def view(comp):
    """가입 경로 필터 하나에 해당하는 대시보드 숫자 묶음."""
    cohorts = sorted(comp["cohort"].unique())
    sel = lambda c, cp=None: comp[(comp["cohort"] == c) & ((comp["coupon"] == cp) if cp else True)]
    by_cohort = [{"cohort": c, "total": group_stats(sel(c)),
                  CAMPAIGN: group_stats(sel(c, CAMPAIGN)), "쿠폰 없음": group_stats(sel(c, "쿠폰 없음"))}
                 for c in cohorts]
    table = [{"cohort": c, "coupon": cp, **group_stats(sel(c, cp))}
             for c in cohorts for cp in ("쿠폰 없음", CAMPAIGN) if len(sel(c, cp))]
    base, tgt = group_stats(sel(BASE)), group_stats(sel(TARGET))
    nc, cp = group_stats(sel(TARGET, "쿠폰 없음")), group_stats(sel(TARGET, CAMPAIGN))
    diff = lambda a: round(a["rate"] - base["rate"], 1) if a["rate"] is not None and base["rate"] is not None else None
    kpi = {"base": base, "target": {**tgt, "diff_pp": diff(tgt)},
           "nocoupon": {**nc, "diff_pp": diff(nc)}, "coupon": {**cp, "diff_pp": diff(cp)}}
    return {"kpi": kpi, "by_cohort": by_cohort, "table": table}


def compute():
    members, customers, orders, items = load()
    v, excl, offset_ids = valid_orders(orders, customers, items)
    data_end = orders["order_ts"].max().normalize() + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    f = first_orders(v, members)
    f["complete"] = pd.PeriodIndex(f["cohort"], freq="M").end_time + WINDOW <= data_end
    comp = f[f["complete"]]

    g = lambda **kw: group_stats(comp[pd.concat([comp[k] == val for k, val in kw.items()], axis=1).all(axis=1)])
    base, tgt = g(cohort=BASE), g(cohort=TARGET)
    nc, cp = g(cohort=TARGET, coupon="쿠폰 없음"), g(cohort=TARGET, coupon=CAMPAIGN)
    base_social = g(cohort=BASE, signup_channel="social_ad")
    tgt_social_nc = g(cohort=TARGET, signup_channel="social_ad", coupon="쿠폰 없음")
    cp_channels = sorted(comp.loc[(comp["cohort"] == TARGET) & (comp["coupon"] == CAMPAIGN), "signup_channel"].unique())

    v["month"] = v["order_ts"].dt.to_period("M").astype(str)
    rev = v.groupby("month").agg(revenue=("amount", "sum"), orders=("order_id", "size")).reset_index()
    revenue = [{"month": r.month, "revenue": int(r.revenue), "orders": int(r.orders)} for r in rev.itertuples()]
    rev_m = {r["month"]: r["revenue"] for r in revenue}

    amounts = order_amounts(items)
    camp_orders = v[v["campaign_code"] == CAMPAIGN]
    later = f[(f["coupon"] == CAMPAIGN) & ~f["complete"]]

    answer = {
        "base_rate": base["rate"], "target_rate": tgt["rate"],
        "drop_pp": round(base["rate"] - tgt["rate"], 1),
        "p_target_vs_base": p_between(tgt, base),
        "base_n": base["n"], "target_n": tgt["n"], "base_rep": base["rep"], "target_rep": tgt["rep"],
        "nocoupon_rate": nc["rate"], "nocoupon_n": nc["n"], "p_nocoupon_vs_base": p_between(nc, base),
        "coupon_rate": cp["rate"], "coupon_n": cp["n"], "coupon_rep": cp["rep"],
        "coupon_share_pct": round(cp["n"] / tgt["n"] * 100),
        "coupon_channels": cp_channels,
        "coupon_not_rep_of_10": round((100 - cp["rate"]) / 10),
        "rep_rev_per_coupon": cp["rep_rev_per"], "rep_rev_per_nocoupon": nc["rep_rev_per"],
        "rep_rev_per_base": base["rep_rev_per"],
        "rep_rev_ratio_pct": round(cp["rep_rev_per"] / nc["rep_rev_per"] * 100),
        "first_median_coupon": cp["first_median"], "first_median_nocoupon": nc["first_median"],
        "base_social_rate": base_social["rate"], "base_social_n": base_social["n"],
        "p_coupon_vs_base_social": p_between(cp, base_social),
        "target_social_nocoupon_rate": tgt_social_nc["rate"], "target_social_nocoupon_n": tgt_social_nc["n"],
        "p_coupon_vs_target_social_nocoupon": p_between(cp, tgt_social_nc),
        "rev_base": rev_m.get(BASE), "rev_target": rev_m.get(TARGET),
        "rev_growth_pct": round((rev_m[TARGET] / rev_m[BASE] - 1) * 100),
        "campaign_last_date": f"{camp_orders['order_ts'].max():%Y-%m-%d}",
        "campaign_first_buyers_incomplete": len(later),
        "offset_orders": [{"order_id": o, "amount": int(amounts.get(o, 0)),
                           "max_qty": int(items.loc[items["order_id"] == o, "qty"].max())} for o in offset_ids],
    }
    # 매출 쪽 근거: 9월 매출 증가 중 쿠폰 주문 몫, 고객 1명이 30일 동안 낸 매출(첫 주문 + 재구매)
    tgt_orders = v[v["month"] == TARGET]
    camp_rev = int(tgt_orders.loc[tgt_orders["campaign_code"] == CAMPAIGN, "amount"].sum())
    t_cp = comp[(comp["cohort"] == TARGET) & (comp["coupon"] == CAMPAIGN)]
    t_nc = comp[(comp["cohort"] == TARGET) & (comp["coupon"] == "쿠폰 없음")]
    value30 = lambda d: round((d["first_amount"] + d["rep_rev"]).mean())
    answer.update({
        "rev_increase": rev_m[TARGET] - rev_m[BASE],
        "target_campaign_rev": camp_rev,
        "target_campaign_rev_share_pct": round(camp_rev / rev_m[TARGET] * 100),
        "target_campaign_rev_share_of_increase_pct": round(camp_rev / (rev_m[TARGET] - rev_m[BASE]) * 100),
        "target_noncampaign_rev": rev_m[TARGET] - camp_rev,
        "coupon_first_rev_total": int(t_cp["first_amount"].sum()),
        "coupon_rep_rev_total": int(t_cp["rep_rev"].sum()),
        "coupon_rep_share_of_value_pct": round(t_cp["rep_rev"].sum() / (t_cp["first_amount"] + t_cp["rep_rev"]).sum() * 100),
        "nocoupon_rep_share_of_value_pct": round(t_nc["rep_rev"].sum() / (t_nc["first_amount"] + t_nc["rep_rev"]).sum() * 100),
        "value30_per_coupon": value30(t_cp), "value30_per_nocoupon": value30(t_nc),
        "value30_gap": value30(t_nc) - value30(t_cp),
    })
    answer["dropped"] =answer["drop_pp"] >= 2 and answer["p_target_vs_base"] < 0.05
    answer["coupon_driven"] = (answer["dropped"] and answer["p_nocoupon_vs_base"] >= 0.05
                               and cp["rate"] is not None and cp["rate"] < nc["rate"] - 10)

    channel_rates = [{"channel": ch,
                      "base": g(cohort=BASE, signup_channel=ch)["rate"],
                      "target": g(cohort=TARGET, signup_channel=ch)["rate"]} for ch in CHANNELS]
    views = {"all": view(comp), **{ch: view(comp[comp["signup_channel"] == ch]) for ch in CHANNELS}}

    meta = {
        "period": f"{orders['order_ts'].min():%Y-%m-%d} ~ {orders['order_ts'].max():%Y-%m-%d}",
        "raw_orders": len(orders), "valid_orders": len(v), "excluded": excl,
        "complete_cohorts": sorted(comp["cohort"].unique()),
        "incomplete_cohorts": sorted(f.loc[~f["complete"], "cohort"].unique()),
        "base": BASE, "target": TARGET, "campaign": CAMPAIGN,
    }
    return {"meta": meta, "answer": answer, "views": views,
            "channel_rates": channel_rates, "revenue": revenue}


def fmt_p(p):
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def report(r):
    m, a, k = r["meta"], r["answer"], r["views"]["all"]
    print(f"기간 {m['period']} | 원본 주문 {m['raw_orders']:,}건 -> 유효 주문 {m['valid_orders']:,}건 (제외: {m['excluded']})")
    for o in a["offset_orders"]:
        print(f"  상쇄된 원 주문 {o['order_id']}: 수량 {o['max_qty']:,}개, {o['amount']:,}원")
    print(f"비교 코호트 {m['complete_cohorts']} / 관찰 미완료로 제외 {m['incomplete_cohorts']}")

    print("\n[1] 코호트별 30일 재구매율")
    for row in k["by_cohort"]:
        t = row["total"]
        print(f"  {row['cohort']}: {t['n']:,}명 중 {t['rep']:,}명 = {t['rate']}%")
    print(f"  {m['base']} vs {m['target']}: {a['drop_pp']}%p 하락, {fmt_p(a['p_target_vs_base'])}")

    print(f"\n[2] {m['target']} 코호트, 첫 주문 쿠폰별")
    print(f"  쿠폰 없음 {a['nocoupon_n']:,}명 {a['nocoupon_rate']}% (vs {m['base']} {a['base_rate']}%, {fmt_p(a['p_nocoupon_vs_base'])})")
    print(f"  {m['campaign']} {a['coupon_n']:,}명 {a['coupon_rate']}% ({a['coupon_rep']}명 재구매) "
          f"= {m['target']} 고객의 {a['coupon_share_pct']}%, 가입 경로 {a['coupon_channels']}")
    print(f"  쿠폰 고객 10명 중 {a['coupon_not_rep_of_10']}명은 30일 안에 재구매 안 함")

    print("\n[3] 가입 경로별 30일 재구매율")
    for c in r["channel_rates"]:
        print(f"  {c['channel']}: {m['base']} {c['base']}% / {m['target']} {c['target']}%")
    print(f"  {m['campaign']} {a['coupon_rate']}% vs {m['base']} social_ad {a['base_social_rate']}% "
          f"({a['base_social_n']}명): {fmt_p(a['p_coupon_vs_base_social'])}")
    print(f"  {m['campaign']} {a['coupon_rate']}% vs {m['target']} social_ad 쿠폰 없음 {a['target_social_nocoupon_rate']}% "
          f"({a['target_social_nocoupon_n']}명): {fmt_p(a['p_coupon_vs_target_social_nocoupon'])}")

    print("\n[4] 고객 1명당 30일 재구매 매출 / 첫 주문 금액 중앙값")
    print(f"  {m['base']} 전체 {a['rep_rev_per_base']:,}원")
    print(f"  {m['target']} 쿠폰 없음 {a['rep_rev_per_nocoupon']:,}원 / 첫 주문 중앙값 {a['first_median_nocoupon']:,}원")
    print(f"  {m['target']} {m['campaign']} {a['rep_rev_per_coupon']:,}원 / 첫 주문 중앙값 {a['first_median_coupon']:,}원")
    print(f"  쿠폰 고객 재구매 매출 = 쿠폰 없는 고객의 {a['rep_rev_ratio_pct']}%")

    print("\n[5] 월별 순매출 (유효 주문, 주문 시각 달 기준)")
    for x in r["revenue"]:
        print(f"  {x['month']}: {x['revenue']:,}원 ({x['orders']:,}건)")
    print(f"  {m['target']} 순매출은 {m['base']} 대비 +{a['rev_growth_pct']}%")

    print(f"\n[5b] {m['target']} 매출 증가와 {m['campaign']}")
    print(f"  {m['base']} -> {m['target']} 순매출 증가 {a['rev_increase']:,}원")
    print(f"  그중 {m['campaign']} 주문 매출 {a['target_campaign_rev']:,}원 = {m['target']} 순매출의 {a['target_campaign_rev_share_pct']}%, "
          f"증가분의 {a['target_campaign_rev_share_of_increase_pct']}%")
    print(f"  {m['campaign']} 외 주문 매출 {a['target_noncampaign_rev']:,}원 (vs {m['base']} {a['rev_base']:,}원)")
    print(f"  {m['target']} 쿠폰 고객 {a['coupon_n']:,}명: 첫 주문 매출 합 {a['coupon_first_rev_total']:,}원, "
          f"30일 재구매 매출 합 {a['coupon_rep_rev_total']:,}원 (30일 매출 중 재구매 비중 {a['coupon_rep_share_of_value_pct']}%)")
    print(f"  쿠폰 없는 고객의 30일 매출 중 재구매 비중 {a['nocoupon_rep_share_of_value_pct']}%")
    print(f"  고객 1명당 30일 매출(첫 주문+재구매): 쿠폰 {a['value30_per_coupon']:,}원 / 쿠폰 없음 {a['value30_per_nocoupon']:,}원 "
          f"(차이 {a['value30_gap']:,}원)")

    print(f"\n[6] {m['campaign']} 마지막 사용일 {a['campaign_last_date']}, "
          f"관찰 미완료 코호트의 {m['campaign']} 첫구매 고객 {a['campaign_first_buyers_incomplete']}명")
    print("\n[7] 대시보드 표와 카드 (가입 경로 필터별)")
    for name, vw in r["views"].items():
        kp = vw["kpi"]
        print(f"  [{name}] 카드: " + " / ".join(
            f"{lab} {s['rate']}% ({s['rep']}/{s['n']}명, {m['base']} 대비 {s.get('diff_pp')}%p)"
            for lab, s in [("기준", kp["base"]), ("비교", kp["target"]), ("쿠폰 없음", kp["nocoupon"]), ("쿠폰", kp["coupon"])]))
        for t in vw["table"]:
            print(f"    {t['cohort']} {t['coupon']}: {t['n']:,}명, 재구매 {t['rep']:,}명 {t['rate']}%, "
                  f"첫 주문 중앙값 {t['first_median']:,}원, 30일 재구매 매출/고객 {t['rep_rev_per']:,}원")

    print(f"\n판정: 하락={a['dropped']}, 쿠폰 고객 때문={a['coupon_driven']}")


if __name__ == "__main__":
    report(compute())
