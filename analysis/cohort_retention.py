"""마케팅팀장 질문: 최근 첫구매 고객이 그 전 달 고객보다 30일 재구매를 덜(더) 하나? 왜? FALL_FIRST를 계속할까?

정의는 input/context.md의 공식 정의를 따른다.
- 고객 = member_id (orders.customer_id -> customers.csv -> member_id)
- 유효 주문 = canceled 아님 & C 전표 아님 & C 전표가 ref_order_id로 상쇄한 원 주문 아님
- 코호트 = 첫 유효 주문의 달
- 30일 재구매 = 첫 주문 시각 < t <= 첫 주문 시각 + 30일 에 유효 주문 1건 이상
- 비교 = 데이터 마지막 날까지 30일 관찰이 끝난 코호트만 (그 달 마지막 날 + 30일 <= 데이터 마지막 날)

비교하는 두 달은 관찰이 끝난 마지막 두 코호트를 자동으로 고른다. 직접 정하려면 인자로 준다.
  python analysis/cohort_retention.py                   # 자동 (10월까지 데이터 -> 8월 vs 9월, 11월까지 -> 9월 vs 10월)
  python analysis/cohort_retention.py 2026-09 2026-10   # 직접 지정

보고서(outputs/answer.md), 메모(outputs/memo.md), 대시보드(outputs/dashboard.html)의 숫자는
모두 이 파일의 compute()가 만든다. 대시보드는 이 결과를 받아 보여 주기만 한다.
"""
import sys
from math import erf, sqrt
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "input" / "data"
WINDOW = pd.Timedelta(days=30)
CAMPAIGN = "FALL_FIRST"
CHANNELS = ["organic", "search_ad", "social_ad", "referral"]
SIG = 0.05      # 우연이 아니라고 볼 p값 기준
MIN_PP = 2.0    # 의미 있는 변화로 볼 최소 차이(%p)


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


def view(comp, base, target):
    """가입 경로 필터 하나에 해당하는 대시보드 숫자 묶음."""
    cohorts = sorted(comp["cohort"].unique())
    sel = lambda c, cp=None: comp[(comp["cohort"] == c) & ((comp["coupon"] == cp) if cp else True)]
    by_cohort = [{"cohort": c, "total": group_stats(sel(c)),
                  CAMPAIGN: group_stats(sel(c, CAMPAIGN)), "쿠폰 없음": group_stats(sel(c, "쿠폰 없음"))}
                 for c in cohorts]
    table = [{"cohort": c, "coupon": cp, **group_stats(sel(c, cp))}
             for c in cohorts for cp in ("쿠폰 없음", CAMPAIGN) if len(sel(c, cp))]
    b, t = group_stats(sel(base)), group_stats(sel(target))
    nc, cp = group_stats(sel(target, "쿠폰 없음")), group_stats(sel(target, CAMPAIGN))
    # 쿠폰별 카드는 기준 달의 같은 그룹과 비교한다 (기준 달에 그 그룹이 없으면 기준 달 전체와)
    b_nc, b_cp = group_stats(sel(base, "쿠폰 없음")), group_stats(sel(base, CAMPAIGN))
    def vs(a, ref, ref_name):
        ok = a["rate"] is not None and ref["rate"] is not None
        return {**a, "diff_pp": round(a["rate"] - ref["rate"], 1) if ok else None, "ref": ref_name}
    kpi = {"base": b, "target": vs(t, b, "전체"),
           "nocoupon": vs(nc, b_nc, "쿠폰 없음") if b_nc["n"] else vs(nc, b, "전체"),
           "coupon": vs(cp, b_cp, CAMPAIGN) if b_cp["n"] else vs(cp, b, "전체")}
    return {"kpi": kpi, "by_cohort": by_cohort, "table": table}


def direction(change_pp, p):
    if p is not None and p < SIG and change_pp <= -MIN_PP:
        return "down"
    if p is not None and p < SIG and change_pp >= MIN_PP:
        return "up"
    return "flat"


def compute(base=None, target=None):
    members, customers, orders, items = load()
    v, excl, offset_ids = valid_orders(orders, customers, items)
    last_day = orders["order_ts"].max().normalize()
    f = first_orders(v, members)
    month_last_day = pd.PeriodIndex(f["cohort"], freq="M").end_time.normalize()
    f["complete"] = month_last_day + WINDOW <= last_day
    comp = f[f["complete"]]
    done = sorted(comp["cohort"].unique())
    if base is None or target is None:
        base, target = done[-2], done[-1]
    assert base in done and target in done, f"관찰이 끝난 코호트만 비교할 수 있음: {done}"

    def g(df=comp, **kw):
        mask = pd.Series(True, index=df.index)
        for k, val in kw.items():
            mask &= df[k] == val
        return group_stats(df[mask])

    b, t = g(cohort=base), g(cohort=target)
    nc, cp = g(cohort=target, coupon="쿠폰 없음"), g(cohort=target, coupon=CAMPAIGN)
    b_cp = g(cohort=base, coupon=CAMPAIGN)
    b_nc = g(cohort=base, coupon="쿠폰 없음")
    base_social = g(cohort=base, signup_channel="social_ad")
    tgt_social_nc = g(cohort=target, signup_channel="social_ad", coupon="쿠폰 없음")
    cp_channels = sorted(comp.loc[(comp["cohort"] == target) & (comp["coupon"] == CAMPAIGN), "signup_channel"].unique())

    # 캠페인 전체(관찰이 끝난 코호트의 쿠폰 고객 모두)와 같은 달 쿠폰 없는 고객
    camp_cohorts = sorted(comp.loc[comp["coupon"] == CAMPAIGN, "cohort"].unique())
    in_camp = comp[comp["cohort"].isin(camp_cohorts)]
    camp, camp_nc = g(in_camp, coupon=CAMPAIGN), g(in_camp, coupon="쿠폰 없음")
    camp_start = camp_cohorts[0] if camp_cohorts else None
    pre = comp[(comp["cohort"] < camp_start) & (comp["coupon"] == "쿠폰 없음")] if camp_start else comp.iloc[0:0]
    pre_nc = group_stats(pre)

    v["month"] = v["order_ts"].dt.to_period("M").astype(str)
    rev = v.groupby("month").agg(revenue=("amount", "sum"), orders=("order_id", "size")).reset_index()
    revenue = [{"month": r.month, "revenue": int(r.revenue), "orders": int(r.orders)} for r in rev.itertuples()]
    rev_m = {r["month"]: r["revenue"] for r in revenue}

    amounts = order_amounts(items)
    camp_orders = v[v["campaign_code"] == CAMPAIGN]
    later = f[(f["coupon"] == CAMPAIGN) & ~f["complete"]]
    change_pp = round(t["rate"] - b["rate"], 1)
    p_tb, p_ncb = p_between(t, b), p_between(nc, b)

    answer = {
        "base_rate": b["rate"], "target_rate": t["rate"], "change_pp": change_pp,
        "drop_pp": round(-change_pp, 1),
        "p_target_vs_base": p_tb,
        "base_n": b["n"], "target_n": t["n"], "base_rep": b["rep"], "target_rep": t["rep"],
        "nocoupon_rate": nc["rate"], "nocoupon_n": nc["n"], "p_nocoupon_vs_base": p_ncb,
        "base_nocoupon_rate": b_nc["rate"], "base_nocoupon_n": b_nc["n"],
        "p_nocoupon_vs_base_nocoupon": p_between(nc, b_nc),
        "coupon_rate": cp["rate"], "coupon_n": cp["n"], "coupon_rep": cp["rep"],
        "coupon_share_pct": round(cp["n"] / t["n"] * 100),
        "base_coupon_share_pct": round(b_cp["n"] / b["n"] * 100),
        "coupon_channels": cp_channels,
        "coupon_not_rep_of_10": round((100 - cp["rate"]) / 10) if cp["n"] else None,
        "rep_rev_per_coupon": cp["rep_rev_per"], "rep_rev_per_nocoupon": nc["rep_rev_per"],
        "rep_rev_per_base": b["rep_rev_per"], "rep_rev_per_target": t["rep_rev_per"],
        "rep_rev_ratio_pct": round(cp["rep_rev_per"] / nc["rep_rev_per"] * 100) if cp["n"] else None,
        "first_median_coupon": cp["first_median"], "first_median_nocoupon": nc["first_median"],
        "base_social_rate": base_social["rate"], "base_social_n": base_social["n"],
        "p_coupon_vs_base_social": p_between(cp, base_social),
        "target_social_nocoupon_rate": tgt_social_nc["rate"], "target_social_nocoupon_n": tgt_social_nc["n"],
        "p_coupon_vs_target_social_nocoupon": p_between(cp, tgt_social_nc),
        "rev_base": rev_m.get(base), "rev_target": rev_m.get(target),
        "rev_growth_pct": round((rev_m[target] / rev_m[base] - 1) * 100),
        "campaign_last_date": f"{camp_orders['order_ts'].max():%Y-%m-%d}",
        "campaign_first_buyers_incomplete": len(later),
        "offset_orders": [{"order_id": o, "amount": int(amounts.get(o, 0)),
                           "max_qty": int(items.loc[items["order_id"] == o, "qty"].max())} for o in offset_ids],
        # 캠페인 전체 평가 (관찰이 끝난 모든 쿠폰 고객)
        "campaign_cohorts": camp_cohorts,
        "campaign_n": camp["n"], "campaign_rate": camp["rate"],
        "campaign_not_rep_of_10": round((100 - camp["rate"]) / 10) if camp["n"] else None,
        "campaign_rep_rev_per": camp["rep_rev_per"], "campaign_first_median": camp["first_median"],
        "campaign_nocoupon_n": camp_nc["n"], "campaign_nocoupon_rate": camp_nc["rate"],
        "campaign_nocoupon_rep_rev_per": camp_nc["rep_rev_per"],
        "campaign_rep_rev_ratio_pct": round(camp["rep_rev_per"] / camp_nc["rep_rev_per"] * 100) if camp["n"] else None,
        "campaign_channels": sorted(comp.loc[comp["coupon"] == CAMPAIGN, "signup_channel"].unique()),
        # 쿠폰 없는 고객: 캠페인 전 기준선과 비교
        "pre_campaign_cohorts": sorted(pre["cohort"].unique()),
        "pre_nocoupon_rate": pre_nc["rate"], "pre_nocoupon_n": pre_nc["n"],
        "p_target_nocoupon_vs_pre": p_between(nc, pre_nc),
    }

    # 매출 쪽 근거: 비교 달 매출 변화 중 쿠폰 주문 몫, 고객 1명이 30일 동안 낸 매출(첫 주문 + 재구매)
    tgt_orders = v[v["month"] == target]
    camp_rev = int(tgt_orders.loc[tgt_orders["campaign_code"] == CAMPAIGN, "amount"].sum())
    t_cp = comp[(comp["cohort"] == target) & (comp["coupon"] == CAMPAIGN)]
    t_nc = comp[(comp["cohort"] == target) & (comp["coupon"] == "쿠폰 없음")]
    value30 = lambda d: round((d["first_amount"] + d["rep_rev"]).mean()) if len(d) else None
    rep_share = lambda d: round(d["rep_rev"].sum() / (d["first_amount"] + d["rep_rev"]).sum() * 100) if len(d) else None
    rev_change = rev_m[target] - rev_m[base]
    answer.update({
        "rev_increase": rev_change,
        "target_campaign_rev": camp_rev,
        "target_campaign_rev_share_pct": round(camp_rev / rev_m[target] * 100),
        "target_campaign_rev_share_of_increase_pct": round(camp_rev / rev_change * 100) if rev_change > 0 else None,
        "target_noncampaign_rev": rev_m[target] - camp_rev,
        "coupon_first_rev_total": int(t_cp["first_amount"].sum()),
        "coupon_rep_rev_total": int(t_cp["rep_rev"].sum()),
        "coupon_rep_share_of_value_pct": rep_share(t_cp),
        "nocoupon_rep_share_of_value_pct": rep_share(t_nc),
        "value30_per_coupon": value30(t_cp), "value30_per_nocoupon": value30(t_nc),
        "value30_gap": (value30(t_nc) - value30(t_cp)) if len(t_cp) else None,
    })

    # 판정: 숫자에서 결론 방향을 정한다 (대시보드 문구가 이것을 따른다)
    answer["direction"] = direction(change_pp, p_tb)
    answer["dropped"] = answer["direction"] == "down"
    # 쿠폰 없는 고객끼리는 차이가 우연 범위이고, 쿠폰 고객 비중이 20%p 이상 바뀌었으면 '비중 변화 때문'
    p_nn = answer["p_nocoupon_vs_base_nocoupon"]
    answer["mix_driven"] = (answer["direction"] != "flat" and p_nn is not None and p_nn >= SIG
                            and abs(answer["coupon_share_pct"] - answer["base_coupon_share_pct"]) >= 20)
    answer["coupon_driven"] = answer["dropped"] and answer["mix_driven"]
    answer["campaign_weak"] = (camp["n"] > 0 and camp["rate"] < camp_nc["rate"] - 10)

    channel_rates = []
    for ch in CHANNELS:
        cb, ct = g(cohort=base, signup_channel=ch), g(cohort=target, signup_channel=ch)
        pc = group_stats(pre[pre["signup_channel"] == ch])
        tc = g(cohort=target, coupon="쿠폰 없음", signup_channel=ch)
        channel_rates.append({
            "channel": ch, "base": cb["rate"], "target": ct["rate"], "base_n": cb["n"], "target_n": ct["n"],
            "p": p_between(ct, cb),
            "pre_nocoupon": pc["rate"], "pre_nocoupon_n": pc["n"],
            "target_nocoupon": tc["rate"], "target_nocoupon_n": tc["n"], "p_nocoupon_vs_pre": p_between(tc, pc),
        })
    # 지켜볼 신호: 쿠폰 없는 고객이 캠페인 전보다 확실히 낮아진 경로
    answer["watch_channels"] = [c for c in channel_rates
                                if c["p_nocoupon_vs_pre"] is not None and c["p_nocoupon_vs_pre"] < SIG
                                and c["target_nocoupon"] < c["pre_nocoupon"] - MIN_PP]
    views = {"all": view(comp, base, target),
             **{ch: view(comp[comp["signup_channel"] == ch], base, target) for ch in CHANNELS}}

    meta = {
        "period": f"{orders['order_ts'].min():%Y-%m-%d} ~ {orders['order_ts'].max():%Y-%m-%d}",
        "raw_orders": len(orders), "valid_orders": len(v), "excluded": excl,
        "complete_cohorts": done,
        "incomplete_cohorts": sorted(f.loc[~f["complete"], "cohort"].unique()),
        "base": base, "target": target, "campaign": CAMPAIGN,
    }
    return {"meta": meta, "answer": answer, "views": views,
            "channel_rates": channel_rates, "revenue": revenue}


def fmt_p(p):
    return "-" if p is None else ("p < 0.001" if p < 0.001 else f"p = {p:.3f}")


def won(x):
    return "-" if x is None else f"{x:,}원"


def report(r):
    m, a, k = r["meta"], r["answer"], r["views"]["all"]
    B, T, C = m["base"], m["target"], m["campaign"]
    print(f"기간 {m['period']} | 원본 주문 {m['raw_orders']:,}건 -> 유효 주문 {m['valid_orders']:,}건 (제외: {m['excluded']})")
    for o in a["offset_orders"]:
        print(f"  상쇄된 원 주문 {o['order_id']}: 수량 {o['max_qty']:,}개, {o['amount']:,}원")
    print(f"관찰 완료 코호트 {m['complete_cohorts']} / 관찰 미완료로 제외 {m['incomplete_cohorts']}")
    print(f"비교: {B} vs {T}")

    print("\n[1] 코호트별 30일 재구매율")
    for row in k["by_cohort"]:
        t = row["total"]
        print(f"  {row['cohort']}: {t['n']:,}명 중 {t['rep']:,}명 = {t['rate']}%")
    word = "하락" if a["change_pp"] < 0 else "상승"
    print(f"  {B} vs {T}: {abs(a['change_pp'])}%p {word}, {fmt_p(a['p_target_vs_base'])}")

    print(f"\n[2] {T} 코호트, 첫 주문 쿠폰별")
    print(f"  쿠폰 없음 {a['nocoupon_n']:,}명 {a['nocoupon_rate']}% (vs {B} {a['base_rate']}%, {fmt_p(a['p_nocoupon_vs_base'])})")
    print(f"  쿠폰 없음끼리: {B} {a['base_nocoupon_rate']}% ({a['base_nocoupon_n']:,}명) vs {T} {a['nocoupon_rate']}%, "
          f"{fmt_p(a['p_nocoupon_vs_base_nocoupon'])}")
    print(f"  {C} {a['coupon_n']:,}명 {a['coupon_rate']}% ({a['coupon_rep']}명 재구매) "
          f"= {T} 고객의 {a['coupon_share_pct']}% ({B}는 {a['base_coupon_share_pct']}%), 가입 경로 {a['coupon_channels']}")
    if a["coupon_not_rep_of_10"] is not None:
        print(f"  {T} 쿠폰 고객 10명 중 {a['coupon_not_rep_of_10']}명은 30일 안에 재구매 안 함")

    print("\n[2b] 캠페인 전체 (관찰이 끝난 쿠폰 고객 모두)")
    print(f"  쿠폰 고객이 있는 코호트 {a['campaign_cohorts']}, 가입 경로 {a['campaign_channels']}")
    print(f"  {C} {a['campaign_n']:,}명 {a['campaign_rate']}%, 10명 중 {a['campaign_not_rep_of_10']}명은 재구매 안 함, "
          f"30일 재구매 매출/고객 {won(a['campaign_rep_rev_per'])}, 첫 주문 중앙값 {won(a['campaign_first_median'])}")
    print(f"  같은 달 쿠폰 없음 {a['campaign_nocoupon_n']:,}명 {a['campaign_nocoupon_rate']}%, "
          f"30일 재구매 매출/고객 {won(a['campaign_nocoupon_rep_rev_per'])}")
    print(f"  쿠폰 고객 재구매 매출 = 쿠폰 없는 고객의 {a['campaign_rep_rev_ratio_pct']}%")

    print("\n[3] 가입 경로별 30일 재구매율")
    for c in r["channel_rates"]:
        print(f"  {c['channel']}: {B} {c['base']}% ({c['base_n']}명) / {T} {c['target']}% ({c['target_n']}명), {fmt_p(c['p'])}")
    print(f"  {T} {C} {a['coupon_rate']}% vs {B} social_ad {a['base_social_rate']}% "
          f"({a['base_social_n']}명): {fmt_p(a['p_coupon_vs_base_social'])}")
    print(f"  {T} {C} {a['coupon_rate']}% vs {T} social_ad 쿠폰 없음 {a['target_social_nocoupon_rate']}% "
          f"({a['target_social_nocoupon_n']}명): {fmt_p(a['p_coupon_vs_target_social_nocoupon'])}")

    print(f"\n[3b] 쿠폰 없는 고객: 캠페인 전({a['pre_campaign_cohorts']}) vs {T}")
    print(f"  전체: 캠페인 전 {a['pre_nocoupon_rate']}% ({a['pre_nocoupon_n']:,}명) / {T} {a['nocoupon_rate']}% "
          f"({a['nocoupon_n']}명), {fmt_p(a['p_target_nocoupon_vs_pre'])}")
    for c in r["channel_rates"]:
        print(f"  {c['channel']}: 캠페인 전 {c['pre_nocoupon']}% ({c['pre_nocoupon_n']}명) / {T} {c['target_nocoupon']}% "
              f"({c['target_nocoupon_n']}명), {fmt_p(c['p_nocoupon_vs_pre'])}")
    print(f"  지켜볼 경로: {[c['channel'] for c in a['watch_channels']] or '없음'}")

    print("\n[4] 고객 1명당 30일 재구매 매출 / 첫 주문 금액 중앙값")
    print(f"  {B} 전체 {won(a['rep_rev_per_base'])} / {T} 전체 {won(a['rep_rev_per_target'])}")
    print(f"  {T} 쿠폰 없음 {won(a['rep_rev_per_nocoupon'])} / 첫 주문 중앙값 {won(a['first_median_nocoupon'])}")
    print(f"  {T} {C} {won(a['rep_rev_per_coupon'])} / 첫 주문 중앙값 {won(a['first_median_coupon'])}")
    print(f"  {T} 쿠폰 고객 재구매 매출 = 쿠폰 없는 고객의 {a['rep_rev_ratio_pct']}%")

    print("\n[5] 월별 순매출 (유효 주문, 주문 시각 달 기준)")
    for x in r["revenue"]:
        print(f"  {x['month']}: {x['revenue']:,}원 ({x['orders']:,}건)")
    print(f"  {T} 순매출은 {B} 대비 {a['rev_growth_pct']:+d}%")

    print(f"\n[5b] {T} 매출 변화와 {C}")
    print(f"  {B} -> {T} 순매출 변화 {a['rev_increase']:+,}원")
    share_inc = (f", 증가분의 {a['target_campaign_rev_share_of_increase_pct']}%"
                 if a["target_campaign_rev_share_of_increase_pct"] is not None else "")
    print(f"  그중 {C} 주문 매출 {a['target_campaign_rev']:,}원 = {T} 순매출의 {a['target_campaign_rev_share_pct']}%{share_inc}")
    print(f"  {C} 외 주문 매출 {a['target_noncampaign_rev']:,}원 (vs {B} {a['rev_base']:,}원)")
    print(f"  {T} 쿠폰 고객 {a['coupon_n']:,}명: 첫 주문 매출 합 {a['coupon_first_rev_total']:,}원, "
          f"30일 재구매 매출 합 {a['coupon_rep_rev_total']:,}원 (30일 매출 중 재구매 비중 {a['coupon_rep_share_of_value_pct']}%)")
    print(f"  쿠폰 없는 고객의 30일 매출 중 재구매 비중 {a['nocoupon_rep_share_of_value_pct']}%")
    print(f"  고객 1명당 30일 매출(첫 주문+재구매): 쿠폰 {won(a['value30_per_coupon'])} / 쿠폰 없음 {won(a['value30_per_nocoupon'])} "
          f"(차이 {won(a['value30_gap'])})")

    print(f"\n[6] {C} 마지막 사용일 {a['campaign_last_date']}, "
          f"관찰 미완료 코호트의 {C} 첫구매 고객 {a['campaign_first_buyers_incomplete']}명")

    print("\n[7] 대시보드 표와 카드 (가입 경로 필터별)")
    for name, vw in r["views"].items():
        kp = vw["kpi"]
        print(f"  [{name}] 카드: " + " / ".join(
            f"{lab} {s['rate']}% ({s['rep']}/{s['n']}명, {B} {s.get('ref', '')} 대비 {s.get('diff_pp')}%p)"
            for lab, s in [("기준", kp["base"]), ("비교", kp["target"]), ("쿠폰 없음", kp["nocoupon"]), ("쿠폰", kp["coupon"])]))
        for t in vw["table"]:
            print(f"    {t['cohort']} {t['coupon']}: {t['n']:,}명, 재구매 {t['rep']:,}명 {t['rate']}%, "
                  f"첫 주문 중앙값 {won(t['first_median'])}, 30일 재구매 매출/고객 {won(t['rep_rev_per'])}")

    print(f"\n판정: 방향={a['direction']}, 쿠폰 비중 변화 때문={a['mix_driven']}, 캠페인 약함={a['campaign_weak']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    report(compute(*args) if len(args) == 2 else compute())
