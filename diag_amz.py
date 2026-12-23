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
od = int(time.mktime(time.strptime("2026-01-01", "%Y-%m-%d")))
kraj, wal, mies = collections.Counter(), collections.Counter(), collections.Counter()
wsz, n = [], 0
gr = {g["name"]: str(g["price_group_id"]) for g in bl("getInventoryPriceGroups", {})["price_groups"]}
EUR = gr["EUR"]
df = od
while True:
    o = bl("getOrders", {"date_confirmed_from": df, "filter_order_source": "amazon", "get_unconfirmed_orders": False})["orders"]
    for z in o:
        n += 1; kraj[z.get("delivery_country_code")] += 1; wal[z.get("currency")] += 1
        mies[time.strftime("%m", time.localtime(z["date_confirmed"]))] += 1
        for p in z.get("products", []):
            s = p.get("sku") or ""
            wsz.append((time.strftime("%d.%m", time.localtime(z["date_confirmed"])), z["order_id"], z.get("delivery_country_code"), s, p.get("price_brutto"), z.get("currency"), time.strftime("%Y-%m", time.localtime(z["date_confirmed"]))))
    if len(o) < 100: break
    df = o[-1]["date_confirmed"] + 1
print("zamowienia Amazon od 01.01:", n, "| kraj", dict(kraj), "| miesiac", dict(sorted(mies.items())))
sku = sorted({w[3] for w in wsz if w[3]})
cena = {}
for i in range(0, len(sku)):
    pr = bl("getInventoryProductsList", {"inventory_id": 6095, "filter_sku": sku[i]}).get("products", {})
    ids = [k for k, v in pr.items() if v.get("sku") == sku[i]][:1]
    if ids:
        p = bl("getInventoryProductsData", {"inventory_id": 6095, "products": ids})["products"][str(ids[0])]
        cena[sku[i]] = (p.get("prices") or {}).get(EUR)
print("pozycje od 01.09 (data, kraj, SKU, cena sprzedazy, waluta | cena EUR teraz):")
for w in wsz:
    if w[6] >= "2026-09": print("  ", w[0], w[2], w[3], w[4], w[5], "|", cena.get(w[3]))
