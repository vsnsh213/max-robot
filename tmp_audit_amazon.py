"""Jednorazowy audyt (tylko odczyt, przez watchdog.bl - zapis zablokowany): zamowienia Amazon od 01.10
- czy maja nasza FS (Pole 2 / PDF z Optimy). W logu tylko numery, daty, statusy i flagi (repo publiczne)."""
import time
import watchdog as wd

since = int(time.mktime((2026, 10, 1, 0, 0, 0, 0, 0, -1)))
cut = int(time.mktime((2026, 12, 6, 0, 0, 0, 0, 0, -1)))
orders = wd.fetch_orders({"date_from": since, "get_unconfirmed_orders": True,
                          "filter_order_source": "amazon"}, "date_add")
ext = wd.fetch_external_invoices(since)
print("zamowien Amazon od 01.10:", len(orders))
new = fs_new = pdf_new = 0
for o in sorted(orders, key=lambda x: int(x.get("date_add") or 0)):
    oid = int(o["order_id"])
    p2 = (o.get("extra_field_2") or "").strip()
    kind = "FS" if wd.FS_RE.match(p2) else ("MFN" if "MFN" in p2.upper() else ("-" if not p2 else "inne"))
    pdf = oid in ext
    d = int(o.get("date_add") or 0)
    print(f"{oid} dodane={time.strftime('%d.%m', time.localtime(d))} status={o.get('order_status_id')} "
          f"pole2={kind} pdf_optima={'tak' if pdf else 'nie'} zrodlo_id={o.get('order_source_id')}")
    if d >= cut:
        new += 1
        fs_new += kind == "FS"
        pdf_new += pdf
print(f"od 06.12: zamowien {new}, z nasza FS w Pole 2: {fs_new}, z PDF z Optimy: {pdf_new}")
