#!/usr/bin/env python3
"""Diagnostyka 22.12 (v4) - stany kart w Base (TYLKO ODCZYT). W logu tylko SKU i liczby."""
import os
import w2s_stock as w
_bl = w.bl
def bl(token, method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    return _bl(token, method, params)
w.bl = bl
inv, wh, items, info = w.base_items(os.environ["BLT"])
print("KART:", len(items), "rezerwacje:", info["reservations"], "zestawy:", len(info["bundles"]), "bez SKU:", len(info["no_sku"]))
L = sorted((sku or "BEZ-SKU", pid, q) for pid, sku, q in items)
for i in range(0, len(L), 12):
    print("ST", " ".join(f"{s}={q}@{p}" for s, p, q in L[i:i + 12]))
