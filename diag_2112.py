#!/usr/bin/env python3
"""Diagnostyka 22.12 (v6) - rodzic wariantu GE20406SATIN, ceny (TYLKO ODCZYT). W logu tylko ID, SKU, EAN, ceny."""
import os
import w2s_stock as w
T = os.environ["BLT"]
def bl(m, p):
    if not m.startswith("get"): raise RuntimeError("zablokowano zapis: " + m)
    return w.bl(T, m, p)
r = bl("getInventoryProductsData", {"inventory_id": 6095, "products": [202093770, 202093768, 202093766, 202093767, 202093775, 202093771]})["products"]
for pid, d in r.items():
    print(pid, "| SKU", d.get("sku"), "| EAN", d.get("ean"), "| parent", d.get("parent_id"), "| ceny", d.get("prices"), "| VAT", d.get("tax_rate"), "| stan", d.get("stock"), "| warianty", {k: (v.get("sku"), v.get("prices"), v.get("stock")) for k, v in (d.get("variants") or {}).items()})
