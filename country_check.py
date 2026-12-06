"""Tylko odczyt: zamowienia, w ktorych kraj z danych do faktury (platnik) rozni sie od kraju dostawy.
OpSync wybiera rodzaj transakcji (OSS / WDT) po kraju PLATNIKA, a robot VAT liczy stawke po kraju DOSTAWY,
wiec przy roznych krajach FS moze miec stawke innego kraju niz procedura OSS. Pigu: dostawa = magazyn Pigu w PL.
Log publiczny: tylko numery zamowien, zrodla, kraje i stawki - bez danych osobowych."""
import os, sys, time
from collections import Counter
os.environ["APPLY"] = "0"
import fix_vat as fv
assert not fv.APPLY

DAYS = int(os.environ.get("DAYS", "60"))
CANCELLED = 37716

def fetch_all(since):
    out, d = {}, since
    while True:
        batch = fv.call("getOrders", {"date_from": d, "get_unconfirmed_orders": True}).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            return list(out.values())
        nd = max(int(x["date_add"]) for x in batch)
        d = nd if new and nd > d else nd + 1

def rates(o):
    return sorted({float(p.get("tax_rate") or 0) for p in (o.get("products") or []) if float(p.get("price_brutto") or 0) > 0})

def has_fs(o):
    return "FS/" in (o.get("extra_field_2") or "")

def main():
    since = int(time.time()) - DAYS * 86400
    orders = [o for o in fetch_all(since) if int(o.get("order_status_id") or 0) != CANCELLED]
    print(f"zamowien (bez anulowanych) z {DAYS} dni: {len(orders)}")
    mism = Counter()
    rows = []
    pigu = []
    for o in sorted(orders, key=lambda x: int(x["order_id"])):
        src = f"{o.get('order_source')}:{o.get('order_source_id')}"
        inv = (o.get("invoice_country_code") or "").upper()
        dlv = (o.get("delivery_country_code") or "").upper()
        kind = "firma" if fv.is_firm(o) else "prywatny"
        line = (f"{o['order_id']} {src} status {o.get('order_status_id')} faktura:{inv or '-'} dostawa:{dlv or '-'} "
                f"{kind} stawki {rates(o)} {'FS' if has_fs(o) else 'bez FS'}")
        if o.get("order_source") == "pigu":
            pigu.append(line)
        if inv and dlv and inv != dlv:
            mism[(o.get("order_source"), kind, f"{inv}->{dlv}")] += 1
            if o.get("order_source") != "pigu":
                rows.append(line)
    print("\nRozne kraje (faktura -> dostawa), wg zrodla:")
    for (s, k, c), n in sorted(mism.items(), key=lambda x: (-x[1], str(x[0]))):
        print(f"  {s} {k} {c}: {n}")
    print(f"\nPigu - wszystkie zamowienia ({len(pigu)}):")
    for r in pigu:
        print("  " + r)
    print(f"\nInne niz Pigu z roznymi krajami ({len(rows)}):")
    for r in rows:
        print("  " + r)

if __name__ == "__main__":
    main()
