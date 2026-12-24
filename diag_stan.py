#!/usr/bin/env python3
"""Diagnostyka 24.12 - stany kart z katalogu Base dla porownania z eMAG. TYLKO ODCZYT (get*)."""
import json, os, time, urllib.parse, urllib.request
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
out, p = [], 1
gr = {g["name"]: str(g["price_group_id"]) for g in bl("getInventoryPriceGroups", {})["price_groups"]}
ron = gr.get("eMAG RON")
while True:
    pr = bl("getInventoryProductsList", {"inventory_id": 6095, "page": p, "include_variants": True}).get("products", {})
    for pid, v in pr.items():
        if v.get("sku"): out.append(f"{v['sku']},{int(sum((v.get('stock') or {}).values()))},{(v.get('prices') or {}).get(ron)}")
    if len(pr) < 1000: break
    p += 1
print("STANY", " ".join(sorted(set(out))))
