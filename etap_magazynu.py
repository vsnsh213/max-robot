#!/usr/bin/env python3
"""Robot MAX: etap zlecenia w magazynie W2S -> pole dodatkowe zamowienia Base "Magazyn – etap".

Skad: W2S -> Zlecenia -> listy wg statusu (logowanie jak w w2s_stock). Kolumna "Zamówienie" = numer zamowienia
Base (tylko wiersze ze zrodlem BASELINKER). Lista -> etap:
  do sprawdzenia / do akceptacji / do realizacji -> przyjęte
  w realizacji                                    -> w realizacji
  zarejestrowane / oczekujące na kuriera          -> spakowane
  u kuriera                                       -> u kuriera
  zrealizowane                                    -> zrealizowane
  zwrócone do nadawcy                             -> zwrot
  anulowane                                       -> anulowane
Wartosc pola: "etap · dd.mm.yyyy HH:MM" - "Data realiz. zle." z W2S, jesli jest (u zrealizowanych = chwila
doreczenia, sprawdzone z trackingiem DPD 05.12), inaczej data utworzenia zlecenia.
Zlecenia anulowane W2S pokazuje BEZ numeru zamowienia Base (kolumna pusta) - takich nie da sie przypisac,
etap "anulowane" pojawi sie tylko, gdy W2S zostawi numer.

Zasady:
  - pisze TYLKO pole "Magazyn – etap" (setOrderFields z jednym polem custom_extra_fields);
    statusu zamowienia NIE zmienia nigdy (setOrderStatus i inne metody zapisu - zablokowane w kodzie)
  - zapis tylko gdy etap sie zmienil (sama data nie jest zmiana); po zapisie ponowny odczyt i porownanie
  - to samo zamowienie na kilku listach -> najnowsze zlecenie (data utworzenia); remis -> pomijamy (raport)
  - z kazdej listy tylko zlecenia z ostatnich DAYS dni (listy sa od najnowszych; konczymy na starszej stronie)
Bezpieczniki (wtedy NIC nie zapisuje i konczy bledem):
  - logowanie do W2S nieudane / dodatkowy kod / W2S wylogowal / strona sie zmienila
  - ktorakolwiek lista nie otworzyla sie albo nie ma naglowka tabeli
  - wszystkie listy razem puste
  - pola "Magazyn – etap" nie ma w Base (getOrderExtraFields) albo jest kilka o tej nazwie
  - po zapisie odczyt pokazuje inna wartosc -> STOP (dalszych zapisow nie ma)
Domyslnie dry-run (tylko raport). Zapis: APPLY=1. Log: tylko numery zamowien Base i etapy (repo publiczne).
"""
import os, re, sys, json, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import w2s_stock as ws

TZ = ZoneInfo("Europe/Warsaw")
BASE_URL = "https://api.baselinker.com/connector.php"
FIELD_NAME = os.environ.get("FIELD_NAME", "Magazyn – etap")
DAYS = int(os.environ.get("DAYS", "45"))
MAX_PAGES = int(os.environ.get("MAX_PAGES", "40"))      # na liste
MAX_WRITES = int(os.environ.get("MAX_WRITES", "300"))   # na przebieg
GRID = ws.P + "myGrid2"

# lista W2S (TGR) -> etap w Base; kolejnosc = jak w menu W2S
LISTS = [
    ("W2S_Orders_TOCHECK", "przyjęte"),            # Zlecenia do sprawdzenia
    ("W2S_Orders_NEW", "przyjęte"),                # Zlecenia do akceptacji
    ("W2S_Orders_TO_ACHIVE", "przyjęte"),          # Zlecenia do realizacji
    ("W2S_Orders_IN_ACHIEVE", "w realizacji"),     # Zlecenia w realizacji
    ("W2S_Orders_REGISTERED", "spakowane"),        # Zlecenia zarejestrowane
    ("W2S_Orders_ORDERED", "spakowane"),           # Zlecenia oczekujące na kuriera
    ("W2S_Orders_IN_COURIER", "u kuriera"),        # Zlecenia u kuriera
    ("W2S_Orders_REALIZED", "zrealizowane"),       # Zlecenia zrealizowane
    ("W2S_Orders_RETURNED_TO_SENDER", "zwrot"),    # Zlecenia zwrócone do nadawcy
    ("W2S_Orders_CANCEL", "anulowane"),            # Zlecenia anulowane
]
STAGES = {s for _, s in LISTS}

ZLEC_RE = re.compile(r"^[A-Z0-9]+/Z/\d+/\d{4}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?$")
ORDER_RE = re.compile(r"^\s*(\d{6,10})")


def list_url(tgr):
    return f"{ws.W2S}/Tabs3.aspx?TGR={tgr}&TAB=L&R=1"


# ---------------- W2S ----------------
def parse_rows(html):
    """Wiersze zlecen z siatki: [(order_id_base, data_utworzenia, status_w2s, nr_zlecenia, data_realizacji)],
    liczba wszystkich wierszy zlecen (tez nie-BASELINKER). Kolumny: nr zlecenia (MAX/Z/...), zamowienie+zrodlo,
    data utworzenia, data realizacji (pusta, jesli jeszcze nie ma), status."""
    rp = ws.RowParser()
    rp.feed(html)
    out, total = [], 0
    for r in rp.rows:
        if len(r) < 5 or not ZLEC_RE.match(r[0]):
            continue
        total += 1
        m = ORDER_RE.match(r[1])
        if not m or "BASELINKER" not in r[1].upper():     # tylko zamowienia z Base
            continue
        if not DATE_RE.match(r[2]):
            continue
        realiz = r[3] if DATE_RE.match(r[3] or "") else ""
        out.append((int(m.group(1)), r[2], r[4], r[0], realiz))
    return out, total


def has_grid(html):
    return bool(re.search(r'id\s*=\s*["\']?ctl00_ContentPlaceHolder1_Simple1_myGrid2\b', html)) \
        or "Nr zlecenia" in html


def next_page_exists(html, page):
    return f"'page${page}'" in html or f"&#39;page${page}&#39;" in html


class W2SOrders(ws.W2SClient):
    def open_list(self, tgr):
        url, html = self.final_url(list_url(tgr))
        if "red.aspx" in url.lower():
            url, html = self.final_url(self.open_window(url, html))
            if "red.aspx" in url.lower():
                raise SystemExit(f"STOP: W2S ciagle pokazuje 'Prosze czekac' - lista {tgr} nie otworzyla sie")
        if re.search(r'name\s*=\s*["\']?[\w$:]*txtPassword\b', html):
            raise SystemExit(f"STOP: W2S wylogowal przy otwieraniu listy {tgr}")
        if not has_grid(html):
            raise SystemExit(f"STOP: lista {tgr} bez tabeli zlecen - strona sie zmienila")
        return url, html

    def list_rows(self, tgr, cutoff):
        """Zlecenia z listy od najnowszych do `cutoff` (str 'YYYY-MM-DD HH:MM:SS'). -> [(oid, data, status, nr, realiz)]"""
        url, html = self.open_list(tgr)
        rows, page = [], 1
        while True:
            got, total = parse_rows(html)
            if total and not got and page == 1:
                print(f"  {tgr}: {total} zlecen bez numeru zamowienia Base (W2S czysci go np. przy anulowaniu)")
            rows += [r for r in got if r[1] >= cutoff]
            if not got and total == 0:
                break
            oldest = min((r[1] for r in got), default=None)
            if oldest is not None and oldest < cutoff:
                break
            page += 1
            if page > MAX_PAGES:
                raise SystemExit(f"STOP: lista {tgr} ma wiecej niz {MAX_PAGES} stron w {DAYS} dniach - zwieksz MAX_PAGES")
            if not next_page_exists(html, page):
                break
            pairs, _ = ws.form_data(html, overrides={"__EVENTTARGET": GRID, "__EVENTARGUMENT": f"page${page}"})
            html = self.post(url, pairs)
            if re.search(r'name\s*=\s*["\']?[\w$:]*txtPassword\b', html):
                raise SystemExit(f"STOP: W2S wylogowal na stronie {page} listy {tgr}")
            if not has_grid(html):
                raise SystemExit(f"STOP: strona {page} listy {tgr} bez tabeli zlecen")
        return rows


def collect(client, cutoff):
    """{order_id: (etap, data_utworzenia, status_w2s, data_realizacji)} ze wszystkich list; najnowsze zlecenie
    (data utworzenia) wygrywa; remis dat przy roznych etapach -> pomijane."""
    best, ties, per_list = {}, set(), {}
    for tgr, stage in LISTS:
        rows = client.list_rows(tgr, cutoff)
        per_list[tgr] = len(rows)
        for oid, date, status, _, realiz in rows:
            cur = best.get(oid)
            if cur is None or date > cur[1]:
                best[oid] = (stage, date, status, realiz)
                ties.discard(oid)
            elif date == cur[1] and stage != cur[0]:
                ties.add(oid)
    for oid in ties:
        best.pop(oid, None)
    return best, ties, per_list


# ---------------- Base ----------------
WRITE_OK = {"setOrderFields"}


def bl(method, params):
    """Base API. Zapis tylko setOrderFields z jednym polem custom_extra_fields; reszta zapisu zablokowana."""
    if not method.startswith("get"):
        if method not in WRITE_OK:
            raise RuntimeError(f"zablokowano metode zapisu: {method}")
        keys = set(params) - {"order_id"}
        if keys != {"custom_extra_fields"} or len(params["custom_extra_fields"]) != 1:
            raise RuntimeError(f"setOrderFields: wolno tylko jedno pole 'Magazyn – etap', dostal {sorted(keys)}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()

    def once():
        req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
        r = json.load(urllib.request.urlopen(req, timeout=60))
        if r.get("status") != "SUCCESS":
            raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
        return r
    return ws.retry(once, f"Base {method}")


def norm_name(s):
    return re.sub(r"\s+", " ", re.sub(r"[‐-―−-]", "-", (s or "").strip().lower()))


def field_id(fields):
    hits = [f for f in fields if norm_name(f.get("name")) == norm_name(FIELD_NAME)]
    if len(hits) != 1:
        raise SystemExit(f"STOP: pole '{FIELD_NAME}' w Base: znaleziono {len(hits)} (ma byc dokladnie 1)")
    return str(hits[0].get("extra_field_id"))


def fetch_orders(date_from):
    out, p = {}, {"date_from": date_from, "get_unconfirmed_orders": True, "include_custom_extra_fields": True}
    while True:
        batch = bl("getOrders", p).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            return out
        nd = max(int(x["date_add"]) for x in batch)
        p["date_from"] = nd if new and nd > p["date_from"] else nd + 1


def current_value(order, fid):
    v = (order.get("custom_extra_fields") or {})
    return str(v.get(fid) or v.get(int(fid)) or "").strip() if isinstance(v, dict) else ""


def stage_of_value(value):
    return value.split("·")[0].strip().lower()


def value_for(stage, w2s_date, realiz=""):
    d = datetime.strptime((realiz or w2s_date)[:16], "%Y-%m-%d %H:%M")
    return f"{stage} · {d:%d.%m.%Y %H:%M}"


def plan(best, orders, fid):
    """[(oid, stara wartosc, nowa wartosc, status_w2s)] - tylko gdzie etap sie zmienil; + brak w Base."""
    writes, missing = [], []
    for oid, (stage, date, status, realiz) in sorted(best.items()):
        o = orders.get(oid)
        if o is None:
            missing.append(oid)
            continue
        old = current_value(o, fid)
        if stage_of_value(old) == stage:
            continue
        writes.append((oid, old, value_for(stage, date, realiz), status))
    return writes, missing


def main():
    apply = os.environ.get("APPLY") == "1"
    login, pw = os.environ.get("W2S_LOGIN", ""), os.environ.get("W2S_PASSWORD", "")
    if not login or not pw:
        raise SystemExit("STOP: brak sekretow W2S_LOGIN / W2S_PASSWORD")
    now = datetime.now(TZ)
    cutoff = (now - timedelta(days=DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    c = W2SOrders(login, pw)
    c.do_login()
    best, ties, per_list = collect(c, cutoff)
    print("W2S listy (zlecen z Base w %d dniach): %s" % (DAYS, ", ".join(f"{k.replace('W2S_Orders_', '')}={v}"
                                                                     for k, v in per_list.items())))
    if not best:
        raise SystemExit("STOP: wszystkie listy W2S puste - nic nie zapisuje")
    if ties:
        print(f"Pominiete (to samo zamowienie na dwoch listach w tej samej chwili): {sorted(ties)}")
    fid = field_id(bl("getOrderExtraFields", {}).get("extra_fields", []))
    orders = fetch_orders(int((now - timedelta(days=DAYS + 30)).timestamp()))
    writes, missing = plan(best, orders, fid)
    print(f"Pole '{FIELD_NAME}' = id {fid}; zamowien z W2S: {len(best)}, do zmiany: {len(writes)}, "
          f"nie ma w Base ({DAYS + 30} dni): {len(missing)}; tryb: {'APPLY' if apply else 'DRY-RUN'}")
    for oid, old, new, status in writes:
        print(f"  {oid}: W2S '{status}' | bylo '{old or '-'}' -> '{new}'")
    if missing:
        print(f"  brak w Base: {missing[:30]}{' ...' if len(missing) > 30 else ''}")
    if not apply:
        return
    if len(writes) > MAX_WRITES:
        raise SystemExit(f"STOP: {len(writes)} zmian > MAX_WRITES={MAX_WRITES} - nic nie zapisuje")
    done = 0
    for oid, old, new, _ in writes:
        bl("setOrderFields", {"order_id": oid, "custom_extra_fields": {fid: new}})
        got = bl("getOrders", {"order_id": oid, "get_unconfirmed_orders": True,
                               "include_custom_extra_fields": True}).get("orders", [])
        val = current_value(got[0], fid) if got else ""
        if val != new:
            raise SystemExit(f"STOP: {oid}: po zapisie w Base jest '{val}', a mialo byc '{new}' (zapisano {done})")
        done += 1
        time.sleep(0.7)
    print(f"Zapisano i sprawdzono: {done}")


if __name__ == "__main__":
    main()
