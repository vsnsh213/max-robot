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
print("\n== FIRMY UE BEZ NUMERU VAT-UE (FS wystawione od 01.11)")
n = 0
for o in orders:
    if not FS.match(f2(o)) or not fv.eu_firm_without_vat_id(o): continue
    rates = sorted({float(p.get("tax_rate") or 0) for p in o.get("products", []) if float(p.get("price_brutto") or 0) > 0})
    s = sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products") or [])
    n += 1
    print("  ", o["order_id"], T(o["date_confirmed"]), "|", src.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source")), "|", statuses.get(o["order_status_id"]), "|", round(s, 2), o.get("currency"), "|", f2(o), "| kraj f/d", o.get("invoice_country_code"), o.get("delivery_country_code"), "| stawki", rates, "| NIP wpisany:", "T" if (o.get("invoice_nip") or "").strip() else "N")
print("razem:", n)
print("\n== FS/126/12")
for o in orders:
    if f2(o) == "FS/126/12/2026":
        print(o["order_id"], T(o["date_confirmed"]), o.get("order_source"), o.get("currency"), o.get("invoice_country_code"), o.get("delivery_country_code"), "firma=", bool((o.get("invoice_company") or "").strip()), "nip=", bool((o.get("invoice_nip") or "").strip()), [p.get("tax_rate") for p in o.get("products", [])])
print("\n== PRYWATNI UE, stawka 0% i FS (od 01.11)")
for o in orders:
    if not FS.match(f2(o)) or fv.is_firm(o): continue
    c = (o.get("delivery_country_code") or "").upper()
    rates = sorted({float(p.get("tax_rate") or 0) for p in o.get("products", []) if float(p.get("price_brutto") or 0) > 0})
    if 0.0 in rates:
        print("  ", o["order_id"], T(o["date_confirmed"]), "|", o.get("order_source"), "|", f2(o), "|", o.get("invoice_country_code"), c, rates)
print("\n== PLATNOSCI: pobranie (COD) a forma w zamowieniu, FS w grudniu")
c = Counter()
for o in orders:
    if FS.match(f2(o)) and f2(o).split("/")[2] == "12": c[(str(o.get("payment_method_cod")), o.get("payment_method"))] += 1
for k, v in c.most_common(): print("  ", v, k)
