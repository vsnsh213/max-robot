#!/usr/bin/env python3
"""Diagnostyka 21.12 - pobranie (COD) i przelew u firm z NIP (TYLKO ODCZYT, tylko metody get*).
W logu tylko ID zamowien, zrodla, statusy, numery FS, kwoty - bez imion, adresow, e-maili, NIP (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import Counter
TOKEN = os.environ["BLT"]
DAYS = int(os.environ.get("DAYS", "45"))
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(4):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('error_message')}")
            return j
        except Exception as e:
            if i == 3: raise
            print("  ponawiam", method, type(e).__name__); time.sleep(5 * (i + 1))
now = int(time.time()); since = now - DAYS * 86400
statuses = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
src_names = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in d.items():
        src_names[(typ, str(sid))] = name
orders, last = [], since
while True:
    r = call("getOrders", {"date_confirmed_from": last, "get_unconfirmed_orders": False})
    o = r.get("orders", []); orders += o
    if len(o) < 100: break
    last = o[-1]["date_confirmed"] + 1
seen = set(); orders = [x for x in orders if not (x["order_id"] in seen or seen.add(x["order_id"]))]
print(f"zamowien {DAYS} dni: {len(orders)}")
COD_RE = re.compile(r"pobran|cod\b|cash on delivery|za pobraniem|dobierk|ramburs|nachnahme", re.I)
ONLINE_RE = re.compile(r"payu|stripe|paypal|allegro|przelewy24|p24|blik|tpay|shopify|amazon|klarna|card|karta|apple|google|finance|online|emag|kaufland|empik|media|pigu|erli", re.I)
def total(o):
    return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", [])) + float(o.get("delivery_price") or 0), 2)
pm = Counter()
cod_fs = []; cod_fs_nip = []; trans_unpaid_nip = []; trans_unpaid_all = []
for o in orders:
    m = (o.get("payment_method") or "").strip()
    pm[m] += 1
    cod = str(o.get("payment_method_cod")) == "1" or bool(COD_RE.search(m))
    nip = bool((o.get("invoice_nip") or "").strip())
    fs = (o.get("extra_field_2") or "").strip()
    has_fs = fs.startswith("FS/")
    src = src_names.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source"))
    st = statuses.get(o.get("order_status_id"), o.get("order_status_id"))
    tot = total(o); paid = round(float(o.get("payment_done") or 0), 2)
    d = time.strftime("%d.%m", time.localtime(o["date_confirmed"]))
    row = f"{o['order_id']} {d} | {src} | {m} | {tot} {o.get('currency')} oplacono {paid} | {fs or '-'} | {st}"
    if cod and has_fs:
        cod_fs.append(row)
        if nip: cod_fs_nip.append(row)
    if not cod and not ONLINE_RE.search(m) and tot > 0 and paid + 0.01 < tot:
        trans_unpaid_all.append(row + (" | NIP" if nip else ""))
        if nip and has_fs: trans_unpaid_nip.append(row)
print("\n== metody platnosci (ile zamowien):")
for k, v in pm.most_common(): print(f"  {v:4d}  {k!r}")
print(f"\n== POBRANIE z FS: {len(cod_fs)}; z NIP (dostaja FS przez KSeF): {len(cod_fs_nip)}")
for r in cod_fs_nip: print("  ", r)
print(f"\n== nie-online, nieoplacone (moze trzeba numeru konta), razem {len(trans_unpaid_all)}:")
for r in trans_unpaid_all: print("  ", r)
print(f"\n== z nich firma z NIP i FS: {len(trans_unpaid_nip)}")
for r in trans_unpaid_nip: print("  ", r)
