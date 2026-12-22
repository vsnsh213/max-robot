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


# v10: jakie metody platnosci trafiaja na FS (dla szablonu PDF z kontem) - bez danych osobowych
def firma(o):
    return bool(re.sub(r"\D", "", str(o.get("invoice_nip") or "")))
def cod(o): return str(o.get("payment_method_cod") or "0") == "1"
def suma(o):
    return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products") or []) + float(o.get("delivery_price") or 0), 2)
rows = defaultdict(lambda: [0, 0, 0, 0])
D17 = calendar.timegm((2026, 12, 17, 17, 17, 0))
lista = []
for o in orders:
    if not FS.match(f2(o)): continue
    k = (o.get("payment_method") or "(puste)", src.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source")), o.get("currency"), "COD" if cod(o) else "")
    r = rows[k]
    r[0] += 1
    f = firma(o)
    if f: r[1] += 1
    zap = float(o.get("payment_done") or 0) >= suma(o) - 0.01
    if zap: r[2] += 1
    if f and zap: r[3] += 1
    if f and (o.get("currency") == "PLN"):
        lista.append((o["order_id"], f2(o), k[0], k[1], k[3], suma(o), float(o.get("payment_done") or 0), statuses.get(o["order_status_id"])))
print("\n== FS od 01.11: metoda platnosci | zrodlo | waluta | COD : wszystkie / firmy / oplacone / firmy oplacone")
for k, v in sorted(rows.items(), key=lambda x: (-x[1][1], -x[1][0])):
    print("  ", " | ".join(str(x) for x in k), ":", *v)
print("\n== firmy PLN z FS (kazda)")
for x in sorted(lista, key=lambda y: int(y[1].split("/")[2]) * 10000 + int(y[1].split("/")[1])):
    print("  ", *x, sep=" | ")
