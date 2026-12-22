#!/usr/bin/env python3
"""Diagnostyka 23.12 - Empik / Media Expert (Mirakl) i stany w Base. TYLKO ODCZYT (same GET / get*).
W logu: numery zamowien, daty, statusy, SKU, ilosci - bez imion, adresow, e-maili i telefonow (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request, urllib.error
from collections import Counter
BLT = os.environ["BLT"]
MARKETS = {
    "empik": ("https://marketplace.empik.com", os.environ.get("EMPIK_API_KEY", "")),
    "mediaexpert": ("https://tergpl-prod.mirakl.net", os.environ.get("MEDIAEXPERT_API_KEY", "")),
}
def bl(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": BLT})
            j = json.load(urllib.request.urlopen(req, timeout=90))
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')}")
            return j
        except Exception as e:
            if i == 4: raise
            time.sleep(6 * (i + 1))
def get(market, path):
    base, key = MARKETS[market]
    req = urllib.request.Request(base + path, headers={"Authorization": key, "Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, {}
def norm(s): return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
print("teraz", time.strftime("%d.%m %H:%M", time.localtime(time.time() + 3600)))
# --- stany Base po SKU
inv = bl("getInventories", {})["inventories"][0]
inv_id, wh = inv["inventory_id"], inv["warehouses"][0]
def paged(method):
    out, page = {}, 1
    while True:
        p = bl(method, {"inventory_id": inv_id, "page": page}).get("products") or {}
        out.update(p)
        if len(p) < 1000: return out
        page += 1
lst, stock = paged("getInventoryProductsList"), paged("getInventoryProductsStock")
vsku, ids = {}, list(stock)
for i in range(0, len(ids), 100):
    for pid, d in (bl("getInventoryProductsData", {"inventory_id": inv_id, "products": [int(x) for x in ids[i:i+100]]}).get("products") or {}).items():
        for vid, v in (d.get("variants") or {}).items():
            vsku[str(vid)] = v.get("sku") or ""
base = {}
for pid, s in stock.items():
    if s.get("variants"):
        for vid, vs in s["variants"].items():
            if vsku.get(str(vid)): base[norm(vsku[str(vid)])] = max(base.get(norm(vsku[str(vid)]), 0), int(float((vs or {}).get(wh, 0))))
    k = norm((lst.get(pid) or {}).get("sku"))
    if k and not s.get("variants"): base[k] = max(base.get(k, 0), int(float((s.get("stock") or {}).get(wh, 0))))
print("SKU w Base:", len(base))
print("kontrola eMAG:", {k: base.get(k) for k in ("BE20508", "GE20404", "BE21904400", "BE20406", "CE20406", "WE20406", "BE21908T", "WE50002T")})
# --- zamowienia Base z tych platform (90 dni)
frm, bo = int(time.time()) - 90 * 86400, {}
while True:
    r = bl("getOrders", {"date_confirmed_from": frm, "get_unconfirmed_orders": True}).get("orders", [])
    for o in r: bo[o["order_id"]] = o
    if len(r) < 100: break
    nf = max(int(o["date_confirmed"]) for o in r); frm = nf if nf > frm else nf + 1
ext = {str(o.get("external_order_id") or ""): o["order_id"] for o in bo.values()}
print("zrodla z marketplace (90 dni):", dict(Counter(o.get("order_source") for o in bo.values()).most_common(20)))
for m in MARKETS:
    print("\n==", m)
    st, acc = get(m, "/api/account")
    print("  konto:", st, acc.get("shop_state"), "| suspend:", acc.get("suspension_type"), "| premium:", acc.get("premium"))
    st, js = get(m, "/api/orders?max=100&sort=dateCreated&order=desc&start_date=2026-09-01T00:00:00Z")
    orders = js.get("orders", [])
    print("  zamowienia od 01.09:", st, js.get("total_count"), dict(Counter(o.get("order_state") for o in orders)))
    for o in orders[:12]:
        oid = o.get("order_id")
        print("   ", (o.get("created_date") or "")[:16], oid, o.get("order_state"), "| Base:", ext.get(str(oid), "BRAK"))
    offs, off = [], 0
    while True:
        st, js = get(m, f"/api/offers?max=100&offset={off}")
        part = js.get("offers", [])
        offs += part; off += 100
        if len(part) < 100: break
    act = [o for o in offs if o.get("active")]
    print("  oferty:", st, len(offs), "aktywne:", len(act), "powody nieaktywnych:", dict(Counter(r for o in offs if not o.get("active") for r in (o.get("inactivity_reasons") or ["?"]))))
    falszywe, inne, brak = [], [], []
    for o in offs:
        k = norm(o.get("shop_sku")); q = int(o.get("quantity") or 0); b = base.get(k)
        if b is None: brak.append(f"{o.get('shop_sku')}:{q}{'' if o.get('active') else '(nieakt)'}"); continue
        if b > 0 and (q == 0 or not o.get("active")): falszywe.append(f"{o.get('shop_sku')} oferta {q} akt={bool(o.get('active'))} Base {b} {o.get('inactivity_reasons') or ''}")
        elif b != q: inne.append(f"{o.get('shop_sku')} oferta {q} Base {b}")
    print("  NA STANIE W BASE, A NIE W SPRZEDAZY:", len(falszywe)); [print("     ", x) for x in falszywe]
    print("  inna ilosc:", len(inne), inne[:25])
    print("  SKU oferty nie ma w Base:", brak[:25])
