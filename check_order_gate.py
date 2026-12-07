#!/usr/bin/env python3
"""Proba bramki VAT dla wskazanych zamowien. TYLKO ODCZYT - nic nie zapisuje w Base.

ORDER_IDS="85824059" - pierwsze zamowienie Pigu po poprawce stawki (PR #25), jeszcze przed wysylka.
Pokazuje, co zrobi robot w bramce "Sprawdzenie VAT": stawke docelowa, zmiany pozycji i decyzje bramki.
W logu (repo publiczne) tylko numer zamowienia, kraje, SKU i stawki - bez danych osobowych.
"""
import os, io, contextlib

os.environ["APPLY"] = "0"  # na sztywno: proba nigdy nie zapisuje
import fix_vat as fv

assert not fv.APPLY, "proba musi dzialac w trybie DRY-RUN"


def main():
    ids = [int(x) for x in os.environ.get("ORDER_IDS", "").replace(" ", ",").split(",") if x.strip()]
    for oid in ids:
        o = fv.fresh_order(oid)
        if not o:
            print(f"{oid}: brak zamowienia")
            continue
        rates = sorted({float(p["tax_rate"]) for p in (o.get("products") or [])})
        print(f"{oid}: zrodlo {o.get('order_source')}, status {o.get('order_status_id')},"
              f" kraj stawki {fv.vat_country(o) or '?'} (dostawa {o.get('delivery_country_code') or '?'},"
              f" faktura {o.get('invoice_country_code') or '-'}), firma {'tak' if fv.is_firm(o) else 'nie'},"
              f" stawki teraz {rates}, znacznik OpSync {'tak' if fv.taken_by_opsync(o) else 'nie'}")
        if fv.is_monthly(o):
            print("  bramka -> Fakturowanie zbiorcze")
            continue
        print(f"  stawka docelowa robota: {fv.target_rate(o)}")
        changes = fv.vat_changes(o)
        if not changes:
            print("  zmian stawek: brak")
        for p, t in changes:
            print(f"  zmiana: {p.get('sku') or '-'}: {p['tax_rate']} -> {t}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fv.process_gate_order(dict(o), -1)
        for line in buf.getvalue().splitlines():  # tylko decyzje bramki, bez danych osobowych
            if line.startswith(f"order {oid}:") and "bramka" in line:
                print("  " + line)


if __name__ == "__main__":
    main()
