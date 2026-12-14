#!/usr/bin/env python3
"""Dry-run 14.12 (4): co nowa bramka zrobilaby z 85824059 / 86395041 / 84402821 / 87563835. TYLKO ODCZYT
(fv.call podmienione na straznika get*). W logu bez danych osobowych: tylko nazwy pol, kody krajow, SKU, stawki."""
import os, sys
import fix_vat as fv, nabywca

orig = fv.call
def ro(method, params):
    if not method.startswith("get"):
        raise RuntimeError(f"zablokowano zapis: {method}")
    return orig(method, params)
fv.call = ro

for oid in (85824059, 86395041, 84402821, 87563835):
    res = fv.call("getOrders", {"order_id": oid, "get_unconfirmed_orders": True}).get("orders", [])
    if not res:
        print(oid, "nie znaleziono"); continue
    o = res[0]
    upd, mail = fv.fill_invoice_data(o), fv.email_fix(o)
    why = nabywca.doubt(dict(o, **upd, **mail))
    nofv = fv.no_new_invoice(o)
    swap = fv.hub_swap_fields(o)
    parcel = fv.has_parcel(oid) if swap else None
    vat = [(p.get("sku"), p.get("tax_rate"), t) for p, t in fv.vat_changes(o)]
    if nofv:
        verdict = "ZATRZYMANE (powtorna wysylka - bez nowej FV)"
    elif why:
        verdict = f"ZATRZYMANE ({why})"
    elif swap is None:
        verdict = "ZATRZYMANE (Pigu: brak adresu kupujacego)"
    elif swap and not parcel:
        verdict = "ZATRZYMANE (Pigu: paczka bez numeru)"
    else:
        verdict = "-> Do zafakturowania"
    print(f"{oid}: OpSync-znacznik={fv.taken_by_opsync(o)} status={o.get('order_status_id')} | ", end="")
    print(f"{oid}: zrodlo={o.get('order_source')} kraj fakt.={o.get('invoice_country_code')} kraj dost.="
          f"{o.get('delivery_country_code')} | zamiana odbiorcy: "
          f"{'nie' if not swap else sorted(swap) + ['-> kraj ' + swap['delivery_country_code']]} | paczka z numerem: {parcel} | "
          f"VAT: {vat or 'bez zmian'} | {verdict}")
print("koniec")
