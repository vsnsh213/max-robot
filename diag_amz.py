#!/usr/bin/env python3
"""Diagnostyka 23.12 - zamowienia Amazon: kraj, waluta, pozycje bez powiazania. TYLKO ODCZYT (get*), bez danych osobowych."""
import collections, json, os, re, time, urllib.parse, urllib.request
BLT = os.environ["BLT"]
def bl(method, params):
    if not method.startswith("get"): raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": BLT})
            j = json.load(urllib.request.urlopen(req, timeout=90))
            if j.get("status") != "SUCCESS": raise RuntimeError(f"{method}: {j.get('error_code')}")
            return j
        except Exception:
            if i == 4: raise
            time.sleep(6 * (i + 1))
od = int(time.mktime(time.strptime("2026-09-01", "%Y-%m-%d")))
kraj, wal, mies = collections.Counter(), collections.Counter(), collections.Counter()
bez, lit, n = [], [], 0
df = od
while True:
    o = bl("getOrders", {"date_confirmed_from": df, "filter_order_source": "amazon", "get_unconfirmed_orders": False})["orders"]
    for z in o:
        n += 1; kraj[z.get("delivery_country_code")] += 1; wal[z.get("currency")] += 1
        mies[time.strftime("%m", time.localtime(z["date_confirmed"]))] += 1
        for p in z.get("products", []):
            s = p.get("sku") or ""
            wiersz = (time.strftime("%d.%m", time.localtime(z["date_confirmed"])), z["order_id"], z.get("delivery_country_code"), s, p.get("price_brutto"), z.get("currency"))
            if str(p.get("product_id") or "0") in ("0", ""): bez.append(wiersz)
            if re.fullmatch(r"[A-Z]{2}\d{5}T?[A-F]", s): lit.append(wiersz)
    if len(o) < 100: break
    df = o[-1]["date_confirmed"] + 1
print("zamowienia Amazon od 01.09:", n, "| kraj", dict(kraj), "| waluta", dict(wal), "| miesiac", dict(sorted(mies.items())))
print("pozycje bez powiazania:", len(bez)); [print("  ", *b) for b in bez[-25:]]
print("pozycje z litera A-F w SKU:", len(lit)); [print("  ", *b) for b in lit[-25:]]
