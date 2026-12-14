#!/usr/bin/env python3
"""Jednorazowa diagnostyka 14.12 - TYLKO ODCZYT z Base (metody get*).
Repo jest PUBLICZNE: w logu tylko liczby, kody krajow, nazwy zrodel, statusow i metod platnosci, ID zamowien.
Zadnych imion, adresow, e-maili (tylko domena), telefonow.

1) zrodla zamowien i metody platnosci (W2S dostal "Brak" w platnosci przy Pigu 85824059),
2) Pigu: kraj dostawy / kraj do faktury, wspolny e-mail (jedna karta #892 w Optima), paczki, FS,
3) zamowienia Osobiscie/tel. (pytanie Swiata o zrodlo "Gmail"),
4) Niezafakturowane - tylko rodzaj bledu (bez tresci, bo w tresci bywaja dane klienta)."""
import os, re, json, time, urllib.request, urllib.parse
from collections import Counter, defaultdict

BASE_URL = "https://api.baselinker.com/connector.php"
DAYS = int(os.environ.get("DAYS", "60"))
PIGU_DAYS = int(os.environ.get("PIGU_DAYS", "75"))
NIEZAF = 177003
ERR_FIELD = os.environ.get("ERR_FIELD", "53397")


def bl(method, params):
    if not method.startswith("get"):
        raise RuntimeError(f"zablokowano metode zapisu: {method}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
            r = json.load(urllib.request.urlopen(req, timeout=60))
            if r.get("status") != "SUCCESS":
                raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
            return r
        except Exception as e:
            if attempt == 3:
                raise
            print(f"[retry] {method} {attempt}/3 ({type(e).__name__})")
            time.sleep(15)


def fetch(params, key):
    out, p = {}, dict(params)
    field = "date_confirmed_from" if "date_confirmed_from" in p else "date_from"
    while True:
        batch = bl("getOrders", p).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            return list(out.values())
        nd = max(int(x[key]) for x in batch)
        p[field] = nd if new and nd > p[field] else nd + 1


def total(o):
    s = sum(float(p.get("price_brutto") or 0) * float(p.get("quantity") or 0) for p in (o.get("products") or []))
    return round(s + float(o.get("delivery_price") or 0), 2)


def paid(o):
    return float(o.get("payment_done") or 0) >= total(o) - 0.01 and total(o) > 0


def pm(o):
    v = (o.get("payment_method") or "").strip()
    return v[:40] if v else "(puste)"


def domain(o):
    e = (o.get("email") or "").strip().lower()
    return e.split("@", 1)[1] if "@" in e else ("(puste)" if not e else "(bez @)")


def firm(o):
    return bool((o.get("invoice_nip") or "").strip() or (o.get("invoice_company") or "").strip())


def cnt(c, n=8):
    return ", ".join(f"{k}: {v}" for k, v in c.most_common(n)) or "-"


def dom_cnt(c, n=10):
    """Domeny e-mail: tylko te, ktore wystepuja >= 3 razy (domena prywatna moglaby wskazac osobe), reszta razem."""
    keep = Counter({k: v for k, v in c.items() if v >= 3})
    rest = sum(v for k, v in c.items() if v < 3)
    txt = cnt(keep, n)
    return txt + (f", (inne, kazda < 3): {rest}" if rest else "")


now = int(time.time())

# --- zrodla
src = bl("getOrderSources", {}).get("sources", {})
names = {}
print("=== Zrodla zamowien w Base (typ:id = nazwa)")
for typ, d in src.items():
    for sid, nm in (d or {}).items():
        names[(typ, str(sid))] = nm
        print(f"  {typ}:{sid} = {nm}")

st = {int(s["id"]): s.get("name", "") for s in bl("getOrderStatusList", {}).get("statuses", [])}


def sname(o):
    return names.get((o.get("order_source") or "", str(o.get("order_source_id") or 0)), f"{o.get('order_source')}:{o.get('order_source_id')}")


# --- zamowienia z DAYS dni
orders = fetch({"date_confirmed_from": now - DAYS * 86400, "get_unconfirmed_orders": False,
                "include_custom_extra_fields": True}, "date_confirmed")
print(f"\n=== Zamowienia potwierdzone z {DAYS} dni: {len(orders)}")
by = defaultdict(list)
for o in orders:
    by[sname(o)].append(o)
print("zrodlo | ile | metoda platnosci (ile) | pobranie | oplacone w calosci")
for k, lst in sorted(by.items(), key=lambda kv: -len(kv[1])):
    print(f"  {k} | {len(lst)} | {cnt(Counter(pm(o) for o in lst))} | "
          f"{sum(1 for o in lst if str(o.get('payment_method_cod')) in ('1', 'True', 'true'))} | "
          f"{sum(1 for o in lst if paid(o))}")

empty = [o for o in orders if pm(o) == "(puste)" or pm(o).lower() == "brak"]
print(f"\n=== Pusta albo 'Brak' metoda platnosci: {len(empty)} -> {cnt(Counter(sname(o) for o in empty), 20)}")
print("    w tym oplacone w calosci:", sum(1 for o in empty if paid(o)), "| nieoplacone:",
      sum(1 for o in empty if not paid(o)))
for o in sorted(empty, key=lambda x: -int(x["date_confirmed"])):
    print(f"    {o['order_id']} | {time.strftime('%Y-%m-%d', time.gmtime(int(o['date_confirmed'])))} | {sname(o)} | "
          f"{'oplacone' if paid(o) else 'NIEOPLACONE'} | status: {st.get(int(o['order_status_id']), o['order_status_id'])}")

# --- Pigu
pigu = fetch({"date_confirmed_from": now - PIGU_DAYS * 86400, "get_unconfirmed_orders": False,
              "filter_order_source": "pigu", "include_custom_extra_fields": True}, "date_confirmed")
pigu = [o for o in pigu if o.get("order_source") == "pigu"]  # na wypadek, gdyby filtr nie zadzialal
print(f"\n=== Pigu z {PIGU_DAYS} dni: {len(pigu)}")
print("  kraj dostawy:", cnt(Counter((o.get("delivery_country_code") or "?").upper() for o in pigu)))
print("  kraj do faktury:", cnt(Counter((o.get("invoice_country_code") or "(puste)").upper() for o in pigu)))
print("  firma (NIP/nazwa firmy):", sum(1 for o in pigu if firm(o)))
emails = [(o.get("email") or "").strip().lower() for o in pigu]
print(f"  e-mail: rozne adresy {len(set(emails))} na {len(pigu)} zamowien; domeny: {dom_cnt(Counter(domain(o) for o in pigu))}")
same = Counter(emails).most_common(1)
if same:
    print(f"  najczestszy jeden adres powtarza sie w {same[0][1]} zamowieniach")
hub = [o for o in pigu if "duchnice" in (o.get("delivery_city") or "").lower()]
print(f"  adres dostawy = magazyn Pigu Duchnice: {len(hub)}")
print("  metoda platnosci:", cnt(Counter(pm(o) for o in pigu)), "| oplacone w calosci:", sum(1 for o in pigu if paid(o)))
print("  id | potwierdzone | kraj fakt. | kraj dost. | Duchnice | status | FS w Pole 2 | paczka (kurier, tracking)")
for o in sorted(pigu, key=lambda x: int(x["date_confirmed"])):
    pk = bl("getOrderPackages", {"order_id": o["order_id"]}).get("packages", [])
    pk_txt = "; ".join(f"{p.get('courier_code') or '?'}{' +nr' if (p.get('courier_package_nr') or '').strip() else ' bez nr'}"
                       for p in pk) or "brak"
    fs = "FS" if "FS/" in (o.get("extra_field_2") or "") else "-"
    print(f"  {o['order_id']} | {time.strftime('%Y-%m-%d', time.gmtime(int(o['date_confirmed'])))} | "
          f"{(o.get('invoice_country_code') or '-').upper()} | {(o.get('delivery_country_code') or '-').upper()} | "
          f"{'tak' if o in hub else 'nie'} | {st.get(int(o['order_status_id']), o['order_status_id'])} | {fs} | {pk_txt}")
    time.sleep(0.7)

# --- Osobiscie/tel.
pers = [o for o in orders if o.get("order_source") == "personal"]
print(f"\n=== Osobiscie/tel. z {DAYS} dni: {len(pers)}")
print("  podzrodla:", cnt(Counter(sname(o) for o in pers)))
print("  metoda platnosci:", cnt(Counter(pm(o) for o in pers)), "| oplacone w calosci:", sum(1 for o in pers if paid(o)))
print("  domeny e-mail:", dom_cnt(Counter(domain(o) for o in pers), 12))
print("  status teraz:", cnt(Counter(st.get(int(o['order_status_id']), o['order_status_id']) for o in pers), 12))

# --- Niezafakturowane: tylko rodzaj bledu
nz = fetch({"status_id": NIEZAF, "date_from": now - 90 * 86400, "get_unconfirmed_orders": True,
            "include_custom_extra_fields": True}, "date_add")
print(f"\n=== Niezafakturowane: {len(nz)}")
for o in nz:
    err = str((o.get("custom_extra_fields") or {}).get(ERR_FIELD) or "")
    if re.search(r"Nieznana stawka VAT", err, re.I):
        kind = "stawka VAT nieznana dla kraju " + ",".join(sorted(set(re.findall(r"dla kraju '([A-Z]{2})'", err))))
    elif re.search(r"UstalKursWaluty|kurs\w* walut|notowani", err, re.I):
        kind = "kurs waluty"
    elif re.search(r"e-?mail", err, re.I):
        kind = "e-mail"
    elif re.search(r"NIP", err):
        kind = "NIP"
    elif not err:
        kind = "(pole bledu puste)"
    else:
        kind = "inny (dl. %d znakow)" % len(err)
    print(f"  {o['order_id']} | {sname(o)} | {(o.get('invoice_country_code') or '-').upper()}/"
          f"{(o.get('delivery_country_code') or '-').upper()} | {kind}")
print("\nkoniec")
