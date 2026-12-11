"""Jednorazowy audyt (tylko odczyt, przez watchdog.bl - zapis zablokowany): ile zamowien z 90 dni ma
w uwagach sprzedawcy "bez nowej FV" / "bez FV/faktury" / "ponowna wysylka" (fix_vat.no_new_invoice).
W logu tylko numery, statusy i kategorie - bez tresci uwag (repo publiczne)."""
import re, time
import watchdog as wd
import fix_vat as fv

now = int(time.time())
orders = wd.fetch_orders({"date_from": now - 90 * 86400, "get_unconfirmed_orders": True}, "date_add")
print("zamowien z 90 dni:", len(orders))
cats = (("bez_nowej", re.compile(r"bez\s+nowej", re.I)), ("ponowna", re.compile(r"ponown\w*\s+wysy", re.I)),
        ("bez_fv", wd.NO_FV_ADMIN_RE))
hits = sorted((o for o in orders if fv.no_new_invoice(o)), key=lambda o: o["order_id"])
for o in hits:
    a = o.get("admin_comments") or ""
    total = sum(float(p["price_brutto"]) * float(p["quantity"]) for p in (o.get("products") or []))
    fs = "FS" if wd.FS_RE.match((o.get("extra_field_2") or "").strip()) else "-"
    d = time.strftime("%d.%m", time.gmtime(int(o.get("date_add") or 0)))
    print(f"HIT {o['order_id']} dodane={d} status={o.get('order_status_id')} zrodlo={o.get('order_source')} "
          f"pole2={fs} kwota>0={total > 0} partner/0zl={fv.is_monthly(o)} "
          f"kategoria={'+'.join(k for k, r in cats if r.search(a))}")
buyer = [o["order_id"] for o in orders if not fv.no_new_invoice(o)
         and (wd.NO_FV_NOTE_RE.search(o.get("user_comments") or "") or wd.NO_FV_ADMIN_RE.search(o.get("user_comments") or ""))]
print(f"w uwagach sprzedawcy (robot zatrzyma w bramce): {len(hits)}")
print(f"tylko w uwagach kupujacego (robot NIE zatrzyma): {len(buyer)} {sorted(buyer)[:30]}")
