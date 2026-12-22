#!/usr/bin/env python3
"""Diagnostyka 22.12 (v5) - karty CE20406 / CE20406SATIN w Base (TYLKO ODCZYT). W logu tylko SKU, EAN, liczby."""
import os, json
import w2s_stock as w
T = os.environ["BLT"]
def bl(m, p):
    if not m.startswith("get"): raise RuntimeError("zablokowano zapis: " + m)
    return w.bl(T, m, p)
inv = bl("getInventories", {})["inventories"]
print("katalogi:", [(i["inventory_id"], i["name"], i.get("warehouses")) for i in inv])
r = bl("getInventoryProductsData", {"inventory_id": inv[0]["inventory_id"], "products": [34655297, 34655298, 201184512, 201184513, 202093790, 34655274, 202093761, 37794608, 34655248]})["products"]
for pid, d in r.items():
    print(pid, "| SKU", d.get("sku"), "| EAN", d.get("ean"), "| parent", d.get("parent_id"), "| bundle", d.get("is_bundle"), "| stan", d.get("stock"), "| warianty", {k: (v.get("sku"), v.get("stock")) for k, v in (d.get("variants") or {}).items()}, "| linki", {k: v for k, v in (d.get("links") or {}).items()})
