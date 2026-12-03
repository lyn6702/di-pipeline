"""새 데이터(input/data)와 이전 데이터(input/data_before)를 비교한다.

- 이전 행이 그대로 남았는지(고쳐지거나 지워진 행), 새로 붙은 행의 기간
- 새 값(상태, 캠페인, 경로, 카테고리 등)이 생겼는지
- 이번에 새로 생긴 품질 문제(가입 전 이벤트 등)
- 월별 취소율

실행: python analysis/compare_data.py
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
NEW, OLD = ROOT / "input" / "data", ROOT / "input" / "data_before"
FILES = {"members": "member_id", "customers": "customer_id", "orders": "order_id",
         "order_items": None, "events": None}
TS = {"members": "signup_ts", "orders": "order_ts", "events": "event_ts"}
CATS = {"members": ["signup_channel", "region"], "orders": ["status", "campaign_code"],
        "order_items": ["category"], "events": ["event_type", "channel"]}


def read(d, name):
    return pd.read_csv(d / f"{name}.csv", dtype=str, keep_default_na=False, na_values=[""])


new = {n: read(NEW, n) for n in FILES}
old = {n: read(OLD, n) for n in FILES}

print("===== 1. 행 수와 이전 행 보존")
for n in FILES:
    o, w = old[n], new[n]
    key = list(o.columns)
    merged = o.merge(w, on=key, how="left", indicator=True)
    lost = int((merged["_merge"] == "left_only").sum())
    added = len(w) - (len(o) - lost)
    line = f"{n}: {len(o):,} -> {len(w):,}행 (추가 {added:,}, 이전 행 중 바뀌거나 사라진 것 {lost:,})"
    if n in TS:
        ts = pd.to_datetime(w[TS[n]], format="mixed")
        ots = pd.to_datetime(o[TS[n]], format="mixed")
        newrows = w.merge(o, on=key, how="left", indicator=True)
        nts = pd.to_datetime(newrows.loc[newrows["_merge"] == "left_only", TS[n]], format="mixed")
        line += f" | 새 행 기간 {nts.min()} ~ {nts.max()} | 이전 끝 {ots.max()}"
    print(line)

print("\n===== 2. 새로 생긴 값")
for n, cols in CATS.items():
    for c in cols:
        added = set(new[n][c].dropna()) - set(old[n][c].dropna())
        print(f"{n}.{c}: {sorted(added) if added else '없음'}")
for n, k in FILES.items():
    if k:
        dup = new[n][k].duplicated().sum()
        print(f"{n}.{k} 중복: {dup}")

print("\n===== 3. 회원과 이벤트")
m_new, m_old = new["members"], old["members"]
added_m = m_new[~m_new["member_id"].isin(m_old["member_id"])].copy()
added_m["signup_ts"] = pd.to_datetime(added_m["signup_ts"], format="mixed")
print(f"새 회원 {len(added_m):,}명, ID {added_m['member_id'].min()} ~ {added_m['member_id'].max()}, "
      f"가입 {added_m['signup_ts'].min()} ~ {added_m['signup_ts'].max()}")
ev_old = old["events"]
was_orphan = set(ev_old.loc[ev_old["member_id"].notna() & ~ev_old["member_id"].isin(m_old["member_id"]), "member_id"])
print(f"이전 데이터에서 members에 없던 이벤트 회원 {len(was_orphan):,}명 중 이번에 members에 들어온 회원: "
      f"{len(was_orphan & set(added_m['member_id'])):,}명")

ev = new["events"].dropna(subset=["member_id"]).copy()
ev["event_ts"] = pd.to_datetime(ev["event_ts"], format="mixed")
mm = m_new.assign(signup_ts=pd.to_datetime(m_new["signup_ts"], format="mixed"))
first_ev = ev.groupby("member_id")["event_ts"].min().rename("first_event").reset_index()
chk = first_ev.merge(mm[["member_id", "signup_ts"]], on="member_id")
before = chk[chk["first_event"] < chk["signup_ts"]]
print(f"가입 전에 이벤트가 있는 회원: {len(before):,}명 "
      f"(그중 새 회원 {before['member_id'].isin(added_m['member_id']).sum():,}명)")
if len(before):
    gap = (before["signup_ts"] - before["first_event"]).dt.days
    print(f"  가입까지 걸린 일수: 중앙값 {gap.median():.0f}일, 최대 {gap.max()}일")
    ev_b = ev.merge(mm[["member_id", "signup_ts"]], on="member_id")
    ev_b = ev_b[ev_b["event_ts"] < ev_b["signup_ts"]]
    print(f"  가입 전 이벤트 {len(ev_b):,}행, 종류: {ev_b['event_type'].value_counts().to_dict()}")

print("\n===== 4. 월별 주문과 취소율 (원본 행 기준)")
o = new["orders"].copy()
o["month"] = pd.to_datetime(o["order_ts"], format="mixed").dt.to_period("M")
t = o.groupby("month").agg(주문=("order_id", "size"), 취소=("status", lambda s: (s == "canceled").sum()))
t["취소율%"] = (t["취소"] / t["주문"] * 100).round(1)
print(t)
