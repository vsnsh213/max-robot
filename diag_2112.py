#!/usr/bin/env python3
"""Diagnostyka 22.12 - calosciowy audyt zamowien i faktur (TYLKO ODCZYT, tylko metody get*).
W logu tylko ID zamowien, zrodla, statusy, numery FS, kwoty, SKU, kody krajow - bez imion, adresow, e-maili, NIP (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request, calendar
from collections import Counter, defaultdict
os.environ.setdefault("BLT", "")
import fix_vat as fv
import nabywca as nb
TOKEN = os.environ["BLT"]
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('error_message')}")
            return j
        except Exception as e:
            if i == 4: raise
            print("  ponawiam", method, type(e).__name__); time.sleep(6 * (i + 1))
fv.call = call
now = int(time.time())
SINCE = calendar.timegm((2026, 11, 1, 0, 0, 0)) - 3600
T = lambda ts: time.strftime("%d.%m %H:%M", time.localtime(int(ts or 0) + 3600))
statuses = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
src = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in (d.items() if isinstance(d, dict) else []):
        src[(typ, str(sid))] = f"{typ}:{name}"
xf = {str(f.get("extra_field_id") or f.get("id")): f.get("name") for f in call("getOrderExtraFields", {}).get("extra_fields", [])}
print("pola dodatkowe:", xf)
FID = {n: k for k, n in xf.items()}
def fetch(params, key):
    out, p = {}, dict(params)
    field = "date_confirmed_from" if "date_confirmed_from" in p else "date_from"
    while True:
        b = call("getOrders", p).get("orders", [])
        new = [x for x in b if x["order_id"] not in out]
        for x in b: out[x["order_id"]] = x
        if len(b) < 100: return list(out.values())
        nd = max(int(x[key]) for x in b)
        p[field] = nd if new and nd > p[field] else nd + 1
orders = fetch({"date_confirmed_from": SINCE, "get_unconfirmed_orders": False, "include_custom_extra_fields": True}, "date_confirmed")
FS = re.compile(r"^FS/\d+/\d+/\d{4}$")
def f2(o): return (o.get("extra_field_2") or "").strip()

DEC = calendar.timegm((2026, 12, 1, 0, 0, 0)) - 3600
print("\n== v9: zamowienia w grudniu wedlug zrodla (potwierdzone i niepotwierdzone)")
un = fetch({"date_from": DEC, "get_unconfirmed_orders": True, "include_custom_extra_fields": True}, "date_add")
c = Counter(src.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source")) for o in un if int(o["date_add"]) >= DEC)
for k, v in sorted(c.items()): print("  ", v, k)
print("\n== Allegro grudzien")
for o in sorted(un, key=lambda x: x["date_add"]):
    if o.get("order_source") == "allegro" and int(o["date_add"]) >= DEC:
        print("  ", o["order_id"], T(o["date_add"]), statuses.get(o["order_status_id"]), round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products") or []), 2), o.get("currency"), [p.get("sku") for p in o.get("products") or []])
print("\n== statusy teraz (wszystkie zamowienia od 01.11)")
allo = {o["order_id"]: o for o in orders}
for o in un: allo[o["order_id"]] = o
cs = Counter(statuses.get(o["order_status_id"]) for o in allo.values())
for k, v in cs.most_common(): print("  ", v, k)
print("\n== bledy faktury / pole Blad faktury")
for o in allo.values():
    xv = (o.get("custom_extra_fields") or {})
    b = xv.get("53397") or xv.get(53397) if isinstance(xv, dict) else ""
    if b: print("  ", o["order_id"], statuses.get(o["order_status_id"]), str(b)[:120], f2(o))
print("\n== czekaja na FS (Do zafakturowania)")
for o in allo.values():
    if o["order_status_id"] in (166441, 177003, 177134): print("  ", o["order_id"], statuses.get(o["order_status_id"]), T(o.get("date_in_status")), f2(o) or "-")
