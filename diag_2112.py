#!/usr/bin/env python3
"""Diagnostyka 21.12 v2 - wybrane zamowienia i "Wysłane" bez wysylki (TYLKO ODCZYT, tylko metody get*).
W logu tylko ID zamowien, zrodla, statusy, numery FS, kwoty i etap magazynu - bez imion, adresow, e-maili, NIP
(repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import Counter

TOKEN = os.environ["BLT"]
DAYS = int(os.environ.get("DAYS", "45"))
ETAP_FID, ALARM_FID = "53378", "53396"
WYSLANE = 37715
OWN_EMAILS = ("grzejniki.max@gmail.com",)
WATCH = [87688020, 88213002, 88684463, 83353887, 85520288, 86527547, 86943313, 88106042,
         88760817, 84757391, 86395041, 85026974, 83215761, 89099581, 88179237]


def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(4):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data,
                                         headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('error_message')}")
            return j
        except Exception as e:
            if i == 3:
                raise
            print("  ponawiam", method, type(e).__name__)
            time.sleep(5 * (i + 1))


statuses = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
src_names = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in d.items():
        src_names[(typ, str(sid))] = name


def total(o):
    return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", []))
                 + float(o.get("delivery_price") or 0), 2)


def cf(o, fid):
    v = (o.get("custom_extra_fields") or {}).get(fid)
    if isinstance(v, dict):
        v = v.get("value")
    return str(v or "").strip()


def partner_hint(o):
    txt = " ".join(str(o.get(k, "")) for k in ("invoice_company", "delivery_company", "email")).lower()
    if any(e in txt for e in OWN_EMAILS):
        return "partner(grzejniki.max)"
    for k in ("nalokalu", "egrzejniki", "gardhill"):
        if k in txt:
            return "partner(" + k + ")"
    if str(o.get("order_source")) == "blconnect":
        return "BL Connect"
    return ""


def row(o):
    src = src_names.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source"))
    st = statuses.get(o.get("order_status_id"), o.get("order_status_id"))
    p1 = (o.get("extra_field_1") or "").strip()
    p1 = "[ZAIMPORTOWANE]" if "ZAIMPORT" in p1.upper() else ("-" if not p1 else "inne")
    fs = (o.get("extra_field_2") or "").strip() or "-"
    if not fs.startswith(("FS/", "-")):
        fs = "inne"
    return (f"{o['order_id']} | {src} | {st} | {total(o)} {o.get('currency')} oplacono "
            f"{round(float(o.get('payment_done') or 0), 2)} | P1 {p1} | P2 {fs} | etap: {cf(o, ETAP_FID) or '-'}"
            f" | alarm: {cf(o, ALARM_FID) or '-'} {partner_hint(o)}")


print("== wybrane zamowienia (stan na teraz):")
for oid in WATCH:
    r = call("getOrders", {"order_id": oid, "include_custom_extra_fields": True})
    o = (r.get("orders") or [None])[0]
    print("  " + (row(o) if o else f"{oid} | brak"))

now = int(time.time())
orders, last = [], now - DAYS * 86400
while True:
    r = call("getOrders", {"date_confirmed_from": last, "get_unconfirmed_orders": False,
                           "include_custom_extra_fields": True})
    o = r.get("orders", [])
    orders += o
    if len(o) < 100:
        break
    last = o[-1]["date_confirmed"] + 1
seen = set()
orders = [x for x in orders if not (x["order_id"] in seen or seen.add(x["order_id"]))]
print(f"\nzamowien {DAYS} dni: {len(orders)}; statusy: "
      + ", ".join(f"{statuses.get(k, k)} {v}" for k, v in Counter(o['order_status_id'] for o in orders).most_common()))

SHIPPED = re.compile(r"u kuriera|zrealizowan|doręczon|doreczon|zwrot", re.I)
wys = [o for o in orders if o["order_status_id"] == WYSLANE]
not_shipped = [o for o in wys if not SHIPPED.search(cf(o, ETAP_FID))]
print(f"\n== w Base 'Wysłane': {len(wys)}; z nich magazyn jeszcze NIE wyslal (etap nie 'u kuriera/zrealizowane'): "
      f"{len(not_shipped)}")
for o in sorted(not_shipped, key=lambda x: x["date_confirmed"]):
    print("  " + time.strftime("%d.%m", time.localtime(o["date_confirmed"])) + " " + row(o))
