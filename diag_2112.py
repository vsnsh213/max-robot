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
items = w.base_items(os.environ["BLT"])
print("typ:", type(items), len(items))
it = items if isinstance(items, list) else list(items.items())
print("przyklad:", str(it[0])[:300])
