#!/usr/bin/env python3
"""Diagnostyka 23.12 - karty i ceny sprzedazy dla ofert Amazon bez powiazania. TYLKO ODCZYT (get*), bez cen zakupu."""
import json, os, re, time, urllib.parse, urllib.request
BLT = os.environ["BLT"]
SK = ["BE21409","CE21406","GE22107","GE21007","GE21010","PESLIM9","CE20508","CE20506","WE21908T","WE20602","CE20603",
      "CE20602","BE20602","BE20603","GE20604","GE20404","CE20406","PEMIX9"]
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
gr = {str(g["price_group_id"]): g for g in bl("getInventoryPriceGroups", {})["price_groups"]}
ok = {k: g["name"][:18] for k, g in gr.items() if not re.search(r"zakup|koszt|hurt|b2b|partner", g["name"], re.I)}
for inv in bl("getInventories", {})["inventories"]:
    iid = inv["inventory_id"]
    print("katalog", iid, inv.get("name"))
    for sku in SK:
        pr = bl("getInventoryProductsList", {"inventory_id": iid, "filter_sku": sku}).get("products", {})
        ids = [k for k, v in pr.items() if v.get("sku") == sku]
        if not ids: print("  ", sku, "brak karty"); continue
        d = bl("getInventoryProductsData", {"inventory_id": iid, "products": ids[:6]})["products"]
        for pid, p in d.items():
            st = sum(v for v in (p.get("stock") or {}).values())
            ce = {ok[k]: v for k, v in (p.get("prices") or {}).items() if k in ok}
            war = [(vid, v.get("sku"), sum((v.get("stock") or {}).values())) for vid, v in (p.get("variants") or {}).items()] if isinstance(p.get("variants"), dict) else []
            print("  ", sku, "| ID", pid, "| parent", p.get("parent_id"), "| stan", st, "| EAN", p.get("ean"), "|", ce, "| warianty", war[:4])
