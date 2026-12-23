#!/usr/bin/env python3
"""Diagnostyka 23.12 - moc (W) w kartach katalogu Base dla kilku SKU. TYLKO ODCZYT (get*)."""
import json, os, re, time, urllib.parse, urllib.request
BLT = os.environ["BLT"]
SK = ["CE21010","GE21010","BE21010","GE21014","WE21406","BE21406","GE21406","CE21406"]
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
for inv in bl("getInventories", {})["inventories"]:
    iid = inv["inventory_id"]
    for sku in SK:
        pr = bl("getInventoryProductsList", {"inventory_id": iid, "filter_sku": sku}).get("products", {})
        ids = list(pr)[:6]
        if not ids: continue
        d = bl("getInventoryProductsData", {"inventory_id": iid, "products": ids})["products"]
        for pid, p in d.items():
            txt = json.dumps(p.get("text_fields", {}), ensure_ascii=False)
            w = re.findall(r"(?<![\d,.])(\d{2,3})\s?(?:W|Wt|watt|Вт)\b", txt)
            cnt = {x: w.count(x) for x in dict.fromkeys(w)}
            print(iid, sku, pid, "| nazwa:", (p.get("text_fields", {}).get("name") or "")[:70], "| W:", cnt)
