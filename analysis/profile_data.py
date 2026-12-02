"""input/data/의 CSV 5개를 프로파일링한다: 크기, 열별 빈 값·고유값, 기간, 품질 문제, 테이블 간 연결."""
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "input" / "data"
TS_COLS = {"signup_ts", "order_ts", "event_ts"}
KEYS = {"members": "member_id", "customers": "customer_id", "orders": "order_id"}

pd.set_option("display.width", 200, "display.max_columns", 20)


def load(name):
    df = pd.read_csv(DATA / f"{name}.csv", dtype=str, keep_default_na=False, na_values=[""])
    for c in TS_COLS & set(df.columns):
        df[c] = pd.to_datetime(df[c], format="mixed")
    for c in ("qty", "unit_price"):
        if c in df:
            df[c] = pd.to_numeric(df[c])
    return df


dfs = {n: load(n) for n in ["members", "customers", "orders", "order_items", "events"]}

for name, df in dfs.items():
    print(f"\n===== {name}: {len(df):,}행 × {df.shape[1]}열")
    rows = []
    for c in df.columns:
        s = df[c]
        top = s.value_counts().head(3)
        rows.append({
            "열": c,
            "빈값": int(s.isna().sum()),
            "빈값%": round(s.isna().mean() * 100, 1),
            "고유값": s.nunique(),
            "상위값": ", ".join(f"{k}({v})" for k, v in top.items()) if s.nunique() <= 50 else "-",
        })
    print(pd.DataFrame(rows).to_string(index=False))
    if name in KEYS:
        k = KEYS[name]
        print(f"키 {k} 중복: {df[k].duplicated().sum()}")
    for c in TS_COLS & set(df.columns):
        print(f"{c}: {df[c].min()} ~ {df[c].max()}")
        print("  월별 행 수:", df[c].dt.to_period("M").value_counts().sort_index().to_dict())
    for c in ("qty", "unit_price"):
        if c in df:
            print(f"{c}: {df[c].describe(percentiles=[.01, .5, .99]).round(1).to_dict()}  음수/0: {(df[c] <= 0).sum()}")
    for c in df.select_dtypes("object"):
        ws = (df[c].dropna() != df[c].dropna().str.strip()).sum()
        if ws:
            print(f"앞뒤 공백 있는 값: {c} {ws}개")

m, cu, o, oi, e = (dfs[n] for n in ["members", "customers", "orders", "order_items", "events"])
print("\n===== 테이블 간 연결")
print("customers.member_id 중 members에 없는 것:", (~cu["member_id"].isin(m["member_id"])).sum())
print("member 하나당 customer_id 수:", cu.groupby("member_id").size().value_counts().sort_index().to_dict())
print("orders.customer_id 중 customers에 없는 것:", (~o["customer_id"].isin(cu["customer_id"])).sum())
print("customer_id 하나당 주문 수:", o.groupby("customer_id").size().value_counts().sort_index().to_dict())
print("order_items.order_id 중 orders에 없는 것:", (~oi["order_id"].isin(o["order_id"])).sum())
print("상품 줄이 없는 주문:", (~o["order_id"].isin(oi["order_id"])).sum())
print("events.member_id 중 members에 없는 것:", (~e["member_id"].dropna().isin(m["member_id"])).sum())
print("ref_order_id가 있는 행:", o["ref_order_id"].notna().sum(), "/ C 전표:", o["order_id"].str.startswith("C").sum())
print("상품 하나당 카테고리 수(1이 정상):", oi.groupby("product_id")["category"].nunique().value_counts().to_dict())
print("상품 하나당 가격 수:", oi.groupby("product_id")["unit_price"].nunique().value_counts().sort_index().to_dict())

om = o.merge(cu, on="customer_id", how="left").merge(m[["member_id", "signup_ts"]], on="member_id", how="left")
print("가입 전에 한 주문:", (om["order_ts"] < om["signup_ts"]).sum())
print("campaign_code별 주문 월:")
print(pd.crosstab(o["campaign_code"].fillna("(없음)"), o["order_ts"].dt.to_period("M")))
print("status별 campaign:")
print(pd.crosstab(o["campaign_code"].fillna("(없음)"), o["status"]))
