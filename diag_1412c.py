#!/usr/bin/env python3
"""Diagnostyka 14.12 (3) - TYLKO ODCZYT: czy nowe zatrzymania w bramce (EMAIL, BEZ_SKU) dotknelyby zamowien,
ktore DOTAD dostaly FS (wtedy zalozenie "OpSync i tak by nie wystawil" byloby bledne). W logu tylko ID/zrodla/liczby."""
import os, re, json, time, urllib.request, urllib.parse
from collections import Counter

BASE_URL = "https://api.baselinker.com/connector.php"
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def bl(method, params):
    if not method.startswith("get"):
        raise RuntimeError("tylko odczyt")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
            r = json.load(urllib.request.urlopen(req, timeout=60))
            if r.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {r.get('error_code')} {r.get('error_message')}")
            return r
        except Exception:
            if attempt == 3:
                raise
            time.sleep(15)


def fetch(params, key):
    out, p = {}, dict(params)
    field = "date_confirmed_from" if "date_confirmed_from" in p else "date_from"
    while True:
        batch = bl("getOrders", p).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            return list(out.values())
        nd = max(int(x[key]) for x in batch)
        p[field] = nd if new and nd > p[field] else nd + 1


now = int(time.time())
src = bl("getOrderSources", {}).get("sources", {})
names = {(t, str(i)): n for t, d in src.items() for i, n in (d or {}).items()}
sname = lambda o: names.get((o.get("order_source") or "", str(o.get("order_source_id") or 0)), o.get("order_source"))
orders = fetch({"date_confirmed_from": now - 90 * 86400, "get_unconfirmed_orders": False}, "date_confirmed")
fs = [o for o in orders if "FS/" in (o.get("extra_field_2") or "")]
print(f"zamowien 90 dni: {len(orders)}, z FS z OpSync (Pole 2): {len(fs)}")
bad_mail = [o for o in fs if not EMAIL_RE.fullmatch(re.sub(r"\s+", "", o.get("email") or ""))]
no_sku = [o for o in fs if any(not str(p.get("sku") or "").strip() for p in (o.get("products") or []))]
print(f"FS wyszla, choc e-mail pusty/niepoprawny: {len(bad_mail)} -> {[(o['order_id'], sname(o)) for o in bad_mail][:20]}")
print(f"FS wyszla, choc pozycja bez SKU: {len(no_sku)} -> {[(o['order_id'], sname(o)) for o in no_sku][:20]}")
allns = [o for o in orders if any(not str(p.get("sku") or "").strip() for p in (o.get("products") or []))]
print(f"wszystkie zamowienia z pozycja bez SKU (90 dni): {len(allns)} -> "
      f"{Counter(sname(o) for o in allns).most_common()}")
print("   ID:", [o['order_id'] for o in allns][:40])
pig = [o for o in fs if o.get("order_source") == "pigu"]
print(f"Pigu z FS: {len(pig)}")
print("koniec")
