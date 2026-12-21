#!/usr/bin/env python3
"""Diagnostyka 21.12 v3 - W2S: czy <quantity> w XML zawiera juz uszkodzone (TYLKO ODCZYT, jak robot w2s_stock:
logowanie, Generuj XML, lista z filtrem USZKODZ; do Base nic nie pisze). Log: tylko SKU i liczby (repo publiczne)."""
import os
import w2s_stock as ws

cli = ws.W2SClient(os.environ["W2S_LOGIN"], os.environ["W2S_PASSWORD"])
cli.do_login()
print("W2S: zalogowano")
xml, prob = ws.parse_xml(cli.stock_xml())
dmg = cli.damaged()
print(f"XML: {len(xml)} SKU; uszkodzone: {len(dmg)} SKU, {sum(dmg.values())} szt")
print("SKU | XML quantity | XML reserved | uszkodzone | robot pisze do Base (qty-uszk)")
for s in sorted(set(dmg) | {"BE21908T", "BE21902", "BE21904", "BE20404", "BE20406", "BE20603", "BE20604"}):
    x = xml.get(s) or {}
    q, r, d = x.get("qty"), x.get("reserved"), dmg.get(s, 0)
    print(f"{s} | {q} | {r} | {d} | {max(0, (q or 0) - d)}")
