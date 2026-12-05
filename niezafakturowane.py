#!/usr/bin/env python3
"""Robot MAX: zamowienia, ktore OpSync nie zafakturowal -> status "Niezafakturowane".

ZAPASOWA DROGA - NIE WLACZAC (decyzja 05.12). Glowna droga: OpSync sam ustawia 177003 (MarkFailedOrders).
Jesli kiedys wlaczyc - najpierw zmienic bezpiecznik: dzialac tylko pn-pt 8-20 (Europe/Warsaw),
"OpSync zywy" = byla faktura w ostatnich 3 godzinach roboczych (pn-pt 8-20), a nie w ostatnich 60 min.
Teraz (60 min zegarowych) w nocy i w weekend alarm szedlby przy kazdym przebiegu.

Zamowienia w statusie FROM_STATUS (166441 "Do zafakturowania") dluzej niz MAX_AGE_MIN (60) minut
-> status TO_STATUS (177003 "Niezafakturowane").
Nie ruszamy:
  - partnerow (egrzejniki, NALOKALU, Gardhill / Hill Ceramic, Patroniak; zamowienia z BaseLinker Connect) -
    rozliczani zbiorczo, ich zamowienia nie dostaja FS od razu
  - zamowien na 0 zl (produkty + dostawa)
  - zamowien, ktore OpSync wlasnie bierze: FS w Pole dodatkowe 2 albo [ZAIMPORTOWANE] w Pole 1
Bezpiecznik: jezeli w ostatniej godzinie w Base nie pojawila sie ZADNA faktura (getInvoices), OpSync stoi -
nikogo nie przenosimy, tylko alarm (e-mail jak straznik) i przebieg konczy sie bledem.
Zmienia TYLKO status (setOrderStatus na TO_STATUS); po zmianie ponowny odczyt i porownanie.
Domyslnie dry-run (tylko raport). Zapis: APPLY=1. Log: numery zamowien Base (repo publiczne), bez danych klientow.
"""
import os, sys, json, time, smtplib, urllib.parse, urllib.request
from email.message import EmailMessage
from email.utils import formatdate

import w2s_stock as ws

BASE_URL = "https://api.baselinker.com/connector.php"
FROM_STATUS = int(os.environ.get("FROM_STATUS", "166441"))
TO_STATUS = int(os.environ.get("TO_STATUS", "177003"))
MAX_AGE_MIN = int(os.environ.get("MAX_AGE_MIN", "60"))
INVOICE_WINDOW_MIN = int(os.environ.get("INVOICE_WINDOW_MIN", "60"))
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "60"))
MAX_MOVES = int(os.environ.get("MAX_MOVES", "50"))
# partnerzy (jak MONTHLY_KEYS w fix_vat.py + hillceramic w adresie e-mail)
PARTNER_KEYS = ("nalokalu", "egrzejniki", "grzejniki.pl", "patroniak", "gardhill", "hill ceramic", "hillceramic")
OWN_EMAILS = ("grzejniki.max@gmail.com",)
FS_FIELD, IMPORT_FIELD = "extra_field_2", "extra_field_1"


def bl(method, params):
    """Base API. Zapis tylko setOrderStatus na TO_STATUS; reszta zapisu zablokowana."""
    if not method.startswith("get"):
        if method != "setOrderStatus" or int(params.get("status_id", 0)) != TO_STATUS or set(params) != {"order_id", "status_id"}:
            raise RuntimeError(f"zablokowano zapis: {method} {sorted(params)}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()

    def once():
        req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
        r = json.load(urllib.request.urlopen(req, timeout=60))
        if r.get("status") != "SUCCESS":
            raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
        return r
    return ws.retry(once, f"Base {method}")


def fetch_orders(status_id, since):
    out, p = {}, {"status_id": status_id, "date_from": since, "get_unconfirmed_orders": True}
    while True:
        batch = bl("getOrders", p).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            return list(out.values())
        nd = max(int(x["date_add"]) for x in batch)
        p["date_from"] = nd if new and nd > p["date_from"] else nd + 1


def invoices_since(since):
    """Ile faktur pojawilo sie w Base od `since` (wlasne i z Optimy przez OpSync)."""
    n, last = 0, None
    while True:
        p = {"date_from": since, "get_external_invoices": True}
        if last:
            p["id_from"] = last
        inv = bl("getInvoices", p).get("invoices", [])
        n += len(inv)
        if len(inv) < 100:
            return n
        nl = max(int(x["invoice_id"]) for x in inv) + 1
        if last and nl <= last:
            return n
        last = nl


def is_partner(o):
    if o.get("order_source") == "blconnect":
        return True
    txt = " ".join(str(o.get(k) or "") for k in ("invoice_company", "delivery_company", "invoice_fullname",
                                                   "delivery_fullname", "email")).lower()
    for e in OWN_EMAILS:
        txt = txt.replace(e, " ")
    return any(k in txt for k in PARTNER_KEYS)


def order_total(o):
    return round(sum(float(p.get("price_brutto") or 0) * float(p.get("quantity") or 0) for p in o.get("products") or [])
                 + float(o.get("delivery_price") or 0), 2)


def skip_reason(o, now):
    if int(o.get("order_status_id") or 0) != FROM_STATUS:
        return "inny status"
    age = now - int(o.get("date_in_status") or now)
    if age < MAX_AGE_MIN * 60:
        return f"krocej niz {MAX_AGE_MIN} min"
    if is_partner(o):
        return "partner"
    if order_total(o) == 0:
        return "0 zl"
    if "FS/" in str(o.get(FS_FIELD) or ""):
        return "ma FS"
    if "ZAIMPORTOWANE" in str(o.get(IMPORT_FIELD) or "").upper():
        return "OpSync zaimportowal"
    return None


def send_mail(subject, text):
    user, pw, to = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASS"), os.environ.get("MAIL_TO")
    if not (user and pw and to):
        print("(e-mail niewyslany: brak SMTP_USER/SMTP_PASS/MAIL_TO)")
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"], msg["Date"] = subject, user, to, formatdate(localtime=True)
    msg.set_content(text)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)


def main(now=None):
    now = int(now or time.time())
    apply = os.environ.get("APPLY") == "1"
    orders = fetch_orders(FROM_STATUS, now - LOOKBACK_DAYS * 86400)
    moves, skipped = [], {}
    for o in sorted(orders, key=lambda x: x["order_id"]):
        why = skip_reason(o, now)
        if why:
            skipped.setdefault(why, []).append(o["order_id"])
        else:
            moves.append(o)
    n_inv = invoices_since(now - INVOICE_WINDOW_MIN * 60)
    print(f"W '{FROM_STATUS}': {len(orders)}; do przeniesienia na {TO_STATUS}: {len(moves)}; "
          f"faktur w Base w ostatnich {INVOICE_WINDOW_MIN} min: {n_inv}; tryb: {'APPLY' if apply else 'DRY-RUN'}")
    for why, ids in sorted(skipped.items()):
        print(f"  pominiete ({why}): {len(ids)} {ids[:20]}{' ...' if len(ids) > 20 else ''}")
    for o in moves:
        print(f"  {o['order_id']}: {(now - int(o['date_in_status'])) // 60} min w Do zafakturowania -> {TO_STATUS}")
    if not moves:
        return
    if n_inv == 0:
        text = (f"Niezafakturowane: {len(moves)} zamowien w 'Do zafakturowania' dluzej niz {MAX_AGE_MIN} min, "
                f"a w ostatnich {INVOICE_WINDOW_MIN} min nie wyszla zadna faktura - OpSync chyba stoi. "
                f"Nikogo nie przenosze. Zamowienia: {', '.join(str(o['order_id']) for o in moves[:30])}")
        print("ALARM: " + text)
        if apply:
            send_mail("MAX robot: OpSync stoi? (niezafakturowane)", text)
        raise SystemExit("STOP: brak faktur w ostatniej godzinie - nikogo nie przenosze")
    if not apply:
        return
    if len(moves) > MAX_MOVES:
        raise SystemExit(f"STOP: {len(moves)} zamowien > MAX_MOVES={MAX_MOVES} - nic nie zmieniam")
    done = 0
    for o in moves:
        oid = o["order_id"]
        bl("setOrderStatus", {"order_id": oid, "status_id": TO_STATUS})
        got = bl("getOrders", {"order_id": oid, "get_unconfirmed_orders": True}).get("orders", [])
        st = int(got[0].get("order_status_id") or 0) if got else 0
        if st != TO_STATUS:
            raise SystemExit(f"STOP: {oid}: po zmianie status w Base = {st}, mialo byc {TO_STATUS} (zmieniono {done})")
        done += 1
        time.sleep(0.7)
    print(f"Przeniesiono i sprawdzono: {done}")


if __name__ == "__main__":
    main()
