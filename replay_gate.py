#!/usr/bin/env python3
"""Robot MAX: proba bramki VAT na przeszlych zamowieniach. TYLKO ODCZYT - nic nie zapisuje w Base.

Bierze zamowienia z ostatnich DAYS dni, ktore juz poszly do faktury:
  - maja znacznik OpSync (FS w Pole 2 albo [ZAIMPORTOWANE] w Pole 1) - FS indywidualna,
  - albo stoja w "Fakturowanie zbiorcze" (170391) lub "Niezafakturowane" (177003).
Kazde zamowienie kopiuje w pamieci, zdejmuje z kopii znaczniki OpSync i puszcza przez TE SAMA funkcje
bramki, ktorej uzywa robot (fix_vat.process_gate_order), w trybie DRY-RUN (APPLY=0).
Raport: dokad bramka by je wyslala, jakie stawki VAT by poprawila, czy e-mail by wyczyscila,
i porownanie z tym, co naprawde sie stalo.
W logu (repo publiczne) tylko numery zamowien, kraje, SKU i stawki - bez danych osobowych.
"""
import os, sys, time, io, contextlib
from collections import Counter

os.environ["APPLY"] = "0"  # na sztywno: proba nigdy nie zapisuje
import fix_vat as fv

assert not fv.APPLY, "proba musi dzialac w trybie DRY-RUN"

DAYS = int(os.environ.get("DAYS", "21"))
MONTHLY = fv.MONTHLY_STATUS_ID
NIEZAF = 177003
DEFAULT_STATUSES = "37715,177004,177045,177046,177047,177048,177049,177050,177051,177052,177053,170391,177003"
STATUSES = [int(x) for x in os.environ.get("STATUSES", DEFAULT_STATUSES).split(",") if x.strip()]


def stripped(o):
    """Kopia zamowienia bez znacznikow OpSync (tylko w pamieci)."""
    sim = dict(o)
    if fv.taken_by_opsync(o):
        sim["extra_field_1"] = ""
        sim["extra_field_2"] = ""
    return sim


def reality(o):
    if fv.taken_by_opsync(o):
        return "FS"
    sid = int(o.get("order_status_id") or 0)
    if sid == MONTHLY:
        return "zbiorcze"
    if sid == NIEZAF:
        return "niezafakturowane"
    return None  # nie poszlo jeszcze do faktury - pomijamy


def monthly_reason(o):
    """Dlaczego is_monthly = True: klucz partnera i pole (bez wartosci pola), BL Connect albo 0 zl."""
    for f in ("invoice_company", "delivery_company", "invoice_fullname", "email"):
        v = str(o.get(f, "")).lower()
        for e in fv.OWN_EMAILS:
            v = v.replace(e, " ")
        for k in fv.MONTHLY_KEYS:
            if k in v:
                return f"klucz '{k}' w {f}"
    if o.get("order_source") == "blconnect":
        return "zrodlo blconnect"
    return "suma 0 zl / brak pozycji"


def day(ts):
    try:
        return time.strftime("%Y-%m-%d", time.localtime(int(ts)))
    except Exception:
        return "?"


def src(o):
    return f"{o.get('order_source') or '?'}:{o.get('order_source_id') or '?'}"


def decide(sim):
    """Te same decyzje, co w process_gate_order (do podsumowania)."""
    if fv.is_monthly(sim):
        return {"dest": "zbiorcze", "vat": [], "mail": {}, "upd": {}, "warn": False}
    return {"dest": "do_zafakturowania", "vat": fv.vat_changes(sim), "mail": fv.email_fix(sim),
            "upd": fv.fill_invoice_data(sim), "warn": fv.eu_firm_without_vat_id(sim)}


def run(orders):
    stats = Counter()
    by_country = Counter()
    vat_rows, mail_rows, fill_rows, warn_rows, mismatch, errors = [], [], [], [], [], []
    for o in sorted(orders, key=lambda x: x["order_id"]):
        real = reality(o)
        if real is None:
            continue
        sim = stripped(o)
        oid = o["order_id"]
        stats["zamowien"] += 1
        stats[f"naprawde: {real}"] += 1
        # 1) prawdziwa funkcja bramki robota, DRY-RUN - musi przejsc bez wyjatku
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                fv.process_gate_order(sim, -1)
        except Exception as e:
            errors.append(f"{oid}: {type(e).__name__}: {str(e)[:120]}")
            continue
        # 2) podsumowanie decyzji
        d = decide(sim)
        stats[f"bramka: {d['dest']}"] += 1
        if d["dest"] == "zbiorcze" and real == "FS":
            mismatch.append(f"{oid}: bramka -> zbiorcze ({monthly_reason(sim)}), a naprawde wyszla FS indywidualna;"
                            f" zrodlo {src(o)}, dodane {day(o.get('date_add'))}")
        if d["dest"] == "do_zafakturowania" and real == "zbiorcze":
            mismatch.append(f"{oid}: bramka -> Do zafakturowania, a naprawde stoi w zbiorczej")
        cc = fv.vat_country(sim) or "?"  # kraj stawki VAT (Pigu: kraj kupujacego)
        kind = "firma" if fv.is_firm(sim) else "prywatny"
        if real == "FS" and d["dest"] == "do_zafakturowania":
            by_country[(cc, kind, "do poprawy" if d["vat"] else "OK")] += 1
        for p, t in d["vat"]:
            vat_rows.append(f"{oid} [{real}] {cc} {kind} {p.get('sku') or '-'}: {p['tax_rate']} -> {t};"
                            f" zrodlo {src(o)}, dodane {day(o.get('date_add'))}")
        if d["mail"]:
            mail_rows.append(f"{oid} [{real}]: " + ("e-mail bez @ -> wyczyszczony" if not d["mail"]["email"] else "spacje usuniete"))
        if d["upd"]:
            fill_rows.append(f"{oid} [{real}]: brak nabywcy -> z dostawy {fv.mask(d['upd'])}")
        if d["warn"]:
            rates = sorted({float(p["tax_rate"]) for p in (sim.get("products") or []) if float(p["price_brutto"]) > 0})
            has_nip = "jest" if (sim.get("invoice_nip") or "").strip() else "brak"
            warn_rows.append(f"{oid} [{real}] {cc}: firma UE bez prefiksu VAT-UE (tylko ostrzezenie); NIP {has_nip},"
                             f" stawki {rates}; zrodlo {src(o)}")
    return stats, vat_rows, mail_rows, fill_rows, warn_rows, mismatch, errors, by_country


def fetch_all(since):
    out = {}
    for sid in STATUSES:
        for o in fv.fetch_orders(sid, since):
            out[o["order_id"]] = o
    return list(out.values())


def marketplace_list(orders):
    """Zamowienia Amazon / Kaufland z ostatnich dni: id, zrodlo, data, status, FS tak/nie (bez danych osobowych)."""
    rows = []
    for o in sorted(orders, key=lambda x: x["order_id"]):
        src_name = str(o.get("order_source") or "")
        if src_name not in ("amazon",) and not src_name.startswith("kaufland") and "pigu" not in src_name.lower():
            continue
        fs = "FS" if fv.taken_by_opsync(o) else "bez FS"
        em = str(o.get("email") or "")
        dom = em.split("@")[-1].lower() if "@" in em else "(brak @)"
        if dom not in ("gmail.com", "wp.pl", "o2.pl", "onet.pl", "interia.pl", "yahoo.com", "outlook.com", "hotmail.com"):
            dom = dom if any(k in dom for k in ("pigu", "kaufland", "amazon", "marketplace", "phhgroup", "hobbyhall")) else "(inna domena)"
        rows.append(f"{o['order_id']} {src(o)} dodane {day(o.get('date_add'))} status {o.get('order_status_id')} {fs}"
                    f" kraj dostawy {o.get('delivery_country_code') or '?'} faktury {o.get('invoice_country_code') or '-'}"
                    f" firma {'tak' if fv.is_firm(o) else 'nie'} VAT {sorted({float(p['tax_rate']) for p in (o.get('products') or [])})} e-mail @{dom}")
    return rows


def main():
    since = int(time.time()) - DAYS * 86400
    orders = fetch_all(since)
    mp = marketplace_list(orders)
    print(f"Amazon / Kaufland / Pigu w oknie: {len(mp)}")
    for r in mp:
        print("  " + r)
    stats, vat_rows, mail_rows, fill_rows, warn_rows, mismatch, errors, by_country = run(orders)
    print(f"PROBA BRAMKI VAT (tylko odczyt), zamowienia z ostatnich {DAYS} dni, statusy {STATUSES}")
    print(f"pobrano zamowien: {len(orders)}")
    for k in sorted(stats):
        print(f"  {k}: {stats[k]}")
    print("\nFS indywidualne wg kraju dostawy / rodzaju klienta (stawki OK albo do poprawy):")
    for k in sorted(by_country):
        print(f"  {k[0]} {k[1]} {k[2]}: {by_country[k]}")
    for title, rows in (("Poprawki VAT, ktore zrobilaby bramka", vat_rows),
                        ("E-mail, ktory bramka by poprawila", mail_rows),
                        ("Brak nabywcy - bramka skopiowalaby z dostawy", fill_rows),
                        ("Ostrzezenia (bez zmian)", warn_rows),
                        ("NIEZGODNOSCI z tym, co bylo naprawde", mismatch),
                        ("BLEDY funkcji bramki", errors)):
        print(f"\n{title}: {len(rows)}")
        for r in rows:
            print("  " + r)
    if errors:
        sys.exit(f"Bledy funkcji bramki: {len(errors)}")


if __name__ == "__main__":
    main()
