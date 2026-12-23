#!/usr/bin/env python3
"""Diagnostyka 23.12 - wymiary i stan WE21904 / WE21904400 w katalogu Base. TYLKO ODCZYT (get*)."""
import json, os, re, time, urllib.parse, urllib.request
BLT = os.environ["BLT"]
SK = ["WE21904","WE21904400"]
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
        ids = [k for k, v in pr.items() if v.get("sku") == sku][:4]
        if not ids: continue
        d = bl("getInventoryProductsData", {"inventory_id": iid, "products": ids})["products"]
        for pid, p in d.items():
            txt = json.dumps(p.get("text_fields", {}), ensure_ascii=False)
            dims = re.findall(r"(?<!\d)(400|430|500|510|530|40|50|51|53)\s?(?:mm|cm|мм|см|x|×|х)", txt)
            print(iid, sku, pid, "| nazwa:", (p.get("text_fields", {}).get("name") or "")[:60], "| stan:", p.get("stock"), "| wymiary WxSxG:", p.get("height"), p.get("width"), p.get("length"), "| w tekscie:", {x: dims.count(x) for x in dict.fromkeys(dims)}, "| EAN:", p.get("ean"))
