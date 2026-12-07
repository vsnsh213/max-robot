#!/usr/bin/env python3
"""Kopie zamowien po regule Base 229817 (06.12 17:41). TYLKO ODCZYT.

getJournalList (dziennik Base, ostatnie 3 dni): zdarzenia "kopiowanie zamowienia" (typ 17) i
"potwierdzenie" (typ 2). Dla kazdej kopii: czy Pole dodatkowe 1/2 sa puste (regula 229817 je czysci
przy potwierdzeniu), status, czy potwierdzona. W logu tylko numery, typy i znaczniki - bez danych osobowych.
"""
import os, time, re
os.environ["APPLY"] = "0"
import fix_vat as fv

SINCE = int(os.environ.get("SINCE", "0")) or int(time.time()) - 3 * 86400
FS_RE = re.compile(r"FS/\d+/\d+/\d{4}")


def journal(types):
    out, last = [], 1
    for _ in range(50):
        r = fv.call("getJournalList", {"last_log_id": last, "logs_types": types})
        logs = r.get("logs", [])
        if not logs:
            break
        out += logs
        last = max(int(x["log_id"]) for x in logs)
        if len(logs) < 100:
            break
    return out


def mark(v):
    v = str(v or "").strip()
    if not v:
        return "puste"
    if "ZAIMPORTOWANE" in v.upper():
        return "[ZAIMPORTOWANE]"
    m = FS_RE.search(v)
    return m.group(0) if m else "inny tekst"


def main():
    try:
        logs = journal([17])
    except Exception as e:
        print(f"getJournalList niedostepne: {type(e).__name__}: {str(e)[:160]}")
        return
    copies = [x for x in logs if int(x.get("date") or 0) >= SINCE]
    print(f"zdarzen 'kopia zamowienia' od {time.strftime('%d.%m %H:%M', time.localtime(SINCE))}: {len(copies)}")
    for x in sorted(copies, key=lambda x: int(x.get("date") or 0)):
        oid = int(x["order_id"])
        o = fv.fresh_order(oid)
        when = time.strftime("%d.%m %H:%M", time.localtime(int(x.get("date") or 0)))
        if not o:
            print(f"  {oid} ({when}): brak zamowienia (usuniete?)")
            continue
        print(f"  {oid} ({when}, obj {x.get('object_id')}): zrodlo {o.get('order_source')}, status {o.get('order_status_id')},"
              f" potwierdzone {'tak' if o.get('confirmed') else 'nie'}, Pole1 {mark(o.get('extra_field_1'))},"
              f" Pole2 {mark(o.get('extra_field_2'))}")


if __name__ == "__main__":
    main()
