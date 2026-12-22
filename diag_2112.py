#!/usr/bin/env python3
"""Diagnostyka 22.12 (v7) - opisy produktow BE21904/BE21904400/GH20504/WE20603 (TYLKO ODCZYT). W logu tylko dane katalogowe."""
import os, re, json
import w2s_stock as w
T = os.environ["BLT"]
def bl(m, p):
    if not m.startswith("get"): raise RuntimeError("zablokowano zapis: " + m)
    return w.bl(T, m, p)
ids = [352078778, 147529402, 202093748, 147537130, 354747365, 34655239, 34655242]
r = bl("getInventoryProductsData", {"inventory_id": 6095, "products": ids})["products"]
for pid, d in r.items():
    tf = d.get("text_fields") or {}
    print("==", pid, "| SKU", d.get("sku"), "| EAN", d.get("ean"), "| parent", d.get("parent_id"), "| stan", d.get("stock"), "| wys/szer/dl/waga", d.get("height"), d.get("width"), d.get("length"), d.get("weight"))
    for k, v in tf.items():
        if k.startswith("name") or k.startswith("features"):
            s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
            print("  ", k, ":", re.sub(r"\s+", " ", s)[:700])
    print("   linki:", json.dumps(d.get("links"), ensure_ascii=False)[:300])
    print("   zdjecia:", len(d.get("images") or {}), "| wariantow:", len(d.get("variants") or {}))
