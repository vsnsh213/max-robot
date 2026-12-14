#!/usr/bin/env python3
"""Diagnostyka 14.12 (2) - TYLKO ODCZYT. W logu: ID zamowien, nazwy zrodel, statusy, kody, nazwy i SKU produktow.
Bez imion, adresow, e-maili klientow (tylko: pusty / bez @ / z @)."""
import os, re, json, time, urllib.request, urllib.parse
from collections import Counter

BASE_URL = "https://api.baselinker.com/connector.php"
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def bl(method, params):
    if not method.startswith("get"):
        raise RuntimeError(f"zablokowano metode zapisu: {method}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
            r = json.load(urllib.request.urlopen(req, timeout=60))
            if r.get("status") != "SUCCESS":
                raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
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
st = {int(s["id"]): s.get("name", "") for s in bl("getOrderStatusList", {}).get("statuses", [])}
sname = lambda o: names.get((o.get("order_source") or "", str(o.get("order_source_id") or 0)), o.get("order_source"))

# 1) e-mail pusty / bez @ / niepoprawny - czy FS wyszla
orders = fetch({"date_confirmed_from": now - 75 * 86400, "get_unconfirmed_orders": False,
                "include_custom_extra_fields": True}, "date_confirmed")
print(f"=== Zamowienia z 75 dni: {len(orders)}; e-mail pusty albo niepoprawny:")
for o in sorted(orders, key=lambda x: int(x["date_confirmed"])):
    e = (o.get("email") or "").strip()
    kind = "pusty" if not e else ("bez @" if "@" not in e else ("niepoprawny" if not EMAIL_RE.fullmatch(e) else None))
    if not kind:
        continue
    fs = "FS" if "FS/" in (o.get("extra_field_2") or "") else "-"
    err = str((o.get("custom_extra_fields") or {}).get("53397") or "")
    ek = "e-mail" if re.search(r"e-?mail", err, re.I) else ("inny" if err else "-")
    firm = "firma" if (o.get("invoice_nip") or "").strip() else "osoba"
    print(f"  {o['order_id']} | {time.strftime('%Y-%m-%d', time.gmtime(int(o['date_confirmed'])))} | {sname(o)} | "
          f"e-mail {kind} | {firm} | {fs} | status: {st.get(int(o['order_status_id']))} | blad: {ek}")

# 2) produkty: 202093767 i wszystko z SATIN / Satin
invs = bl("getInventories", {})["inventories"]
inv_id = invs[0]["inventory_id"]
wh = (invs[0].get("warehouses") or ["?"])[0]
print(f"\n=== Katalog {inv_id}, magazyn {wh}")
d = bl("getInventoryProductsData", {"inventory_id": inv_id, "products": [202093767]}).get("products") or {}
for pid, p in d.items():
    tf = p.get("text_fields") or {}
    print(f"  {pid}: nazwa='{tf.get('name')}' sku='{p.get('sku')}' ean='{p.get('ean')}' parent={p.get('parent_id')} "
          f"wariantow={len(p.get('variants') or {})} stan={p.get('stock')}")
    for vid, v in (p.get("variants") or {}).items():
        print(f"     wariant {vid}: nazwa='{v.get('name')}' sku='{v.get('sku')}' ean='{v.get('ean')}'")
if not d:
    print("  202093767: brak w katalogu (getInventoryProductsData pusty)")

lst, page = {}, 1
while True:
    r = bl("getInventoryProductsList", {"inventory_id": inv_id, "page": page}).get("products") or {}
    lst.update(r)
    if len(r) < 1000:
        break
    page += 1
stock, page = {}, 1
while True:
    r = bl("getInventoryProductsStock", {"inventory_id": inv_id, "page": page}).get("products") or {}
    stock.update(r)
    if len(r) < 1000:
        break
    page += 1
sat = [(pid, p) for pid, p in lst.items() if re.search(r"satin|szczotk", (p.get("name") or "") + " " + (p.get("sku") or ""), re.I)]
print(f"  produkty SATIN/szczotkowane: {len(sat)}")
for pid, p in sat:
    s = (stock.get(pid) or {}).get("stock") or {}
    print(f"    {pid} | {p.get('name')} | sku={p.get('sku')} | ean={p.get('ean')} | stan={s.get(wh)}")

# 3) do eksportu dla egrzejniki
with_ean = [p for p in lst.values() if (p.get("ean") or "").strip()]
in_stock = [pid for pid, s in stock.items() if int(float(((s or {}).get("stock") or {}).get(wh, 0) or 0)) > 0]
print(f"\n=== Katalog: produktow {len(lst)}, z EAN {len(with_ean)}, ze stanem > 0: {len(in_stock)}")
print("koniec")
