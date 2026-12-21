#!/usr/bin/env python3
"""Robot MAX: status zamowienia w Base = etap zlecenia w magazynie W2S (decyzja Swiata 05.12).

Skad: W2S -> Zlecenia -> listy wg statusu (ten sam odczyt co etap_magazynu.py). Lista -> status w Base:
  Zlecenia do sprawdzenia           -> "Do sprawdzenia"
  Zlecenia do akceptacji            -> "Do akceptacji"
  Zlecenia do realizacji            -> "Do realizacji"
  Zlecenia w realizacji             -> "W realizacji"
  Zlecenia zarejestrowane           -> "Zarejestrowane"
  Zlecenia oczekujace na kuriera    -> "Oczekuje na kuriera"
  Zlecenia u kuriera                -> "U kuriera – bez faktury"  (FS + PDF z Optimy -> "Zrealizowane")
  Zlecenia zrealizowane (doreczone) -> "Doręczone – bez faktury"  (FS + PDF z Optimy -> "Zrealizowane")
  Zlecenia zwrocone do nadawcy      -> "Zwrot do nadawcy" (tez z "Zrealizowane")
  Zlecenia anulowane                -> NIC (Anulowane w Base = zwrot pieniedzy na Empik; anuluje tylko czlowiek)
  (05.12: "U kuriera"/"Doręczone" przemianowane na "... – bez faktury"; stare nazwy dzialaja jako alias,
   wiec robot dziala i przed, i po zmianie nazwy w Base. Oba naraz = dwa statusy -> STOP.)
Do tego pole "Magazyn – etap" jak w etap_magazynu.py (agent poczty czyta etap i date z tego pola - format
"etap · dd.mm.yyyy HH:MM" zostaje bez zmian): pierwszy zapis - data z W2S, przy zmianie etapu - chwila,
w ktorej robot zobaczyl zmiane (u zrealizowanych zawsze data doreczenia z W2S).
Pole "Magazyn – alarm" (05.12, prosba Swiata "горить червоним"): zamowienie stoi na jednym etapie magazynu
(przyjęte / w realizacji / spakowane) dluzej niz norma w dniach roboczych (pon-pt bez swiat PL, od daty w polu
"Magazyn – etap") -> "⚠ N dni rob. – etap"; inaczej pole puste. "u kuriera"/"zrealizowane"/"zwrot" bez alarmu
(DHL/Apaczka zostaja w W2S "u kuriera" na zawsze - bylyby falszywe alarmy). Normy: ALARM_NORMS
("przyjęte=1,w realizacji=1,spakowane=1", domyslnie 1 dzien). Brak pola w Base -> alarmy wylaczone (komunikat).
Osobne pole, a nie dopisek w "Magazyn – etap": agent poczty czyta date z calej reszty po "·".
Alarm "do akceptacji finansowej" (06.12, 85032298 i 83353887 staly tak 5 i 13 dni niewidoczne w Base): zamowienie,
ktore W2S wzial z Base (status "Wysłane"), ale nie przyjal platnosci (lista Zamowienia -> "do akceptacji finansowej",
zlecenia jeszcze nie ma, magazyn go nie widzi) -> w polu "Magazyn – alarm" "⚠ N dni rob. – do akceptacji finansowej
(W2S)" po normie "akceptacja" (domyslnie 0.25 dnia = 6 h roboczych, od daty zamowienia w W2S). Status i pole
"Magazyn – etap" bez zmian (agent poczty). Zniknelo z listy -> alarm znika (ma zlecenie -> zwykly alarm etapu).
Lista nie otworzyla sie / nie wszystko przeczytane -> alarmy akceptacji bez zmian w tym przebiegu (reszta robota dziala).

Zasady:
  - status zmieniany TYLKO, gdy zamowienie jest w "Wysłane" (37715 - magazyn przyjal) albo w jednym
    z 9 statusow magazynu; z "Zrealizowane" tylko na "Zwrot do nadawcy". Nowe, Do wysylki, Anulowane,
    Do zafakturowania, Fakturowanie zbiorcze, Sprawdzenie VAT, Proforma i inne - nigdy.
  - faktura w toku (FS w Pole 2 albo [ZAIMPORTOWANE] w Pole 1, a PDF z Optimy jeszcze nie ma) -> zamowienia
    nie ruszam: OpSync konczy KSeF i PDF w statusie, ktory sam ustawil.
  - "U kuriera"/"Doręczone" bez FS (= biuro klika "Wystaw fakturę (Optima)") tylko dla zamowien od STATUS_FROM
    (domyslnie 26.11.2026 - od tego dnia FS wychodzi sama po paczce, regula 225874): starsze bez FS to przypadki
    reczne (fakturowane poza OpSync, CZK, WDT...) - status bez zmian, tylko pole; sprawdza czlowiek.
  - "U kuriera"/"Doręczone" tylko gdy na pewno nie ma faktury: PDF bez FS albo inny tekst w Pole 2 (poza MFN Amazon)
    -> status bez zmian, sprawdza czlowiek.
  - partnerzy z faktura zbiorcza i BL Connect (jak fix_vat.is_monthly) - status nigdy, tylko pole
    (nie dostaja FS na zamowienie, "Doręczone" zapraszaloby do drugiej faktury).
  - wlasne zamowienia za 0 zl (wymiana, reklamacja - nie partner, nie BL Connect; 21.12, prosba Swiata: 87688020
    stal tydzien w W2S "w realizacji", a w Base "Wysłane"): status jak etap magazynu; "u kuriera"/"doreczone" ->
    "Zrealizowane" (FS im sie nie nalezy, wiec nigdy "U kuriera"/"Doręczone – bez faktury").
  - tuz przed zapisem statusu swiezy odczyt zamowienia: inny status albo inna decyzja (np. regula 225874 dala
    "Do zafakturowania") -> status zostaje, nastepny przebieg.
  - zapis tylko setOrderStatus (tylko na statusy z listy wyzej) i setOrderFields (tylko pola "Magazyn – etap"
    i "Magazyn – alarm"); inne metody zapisu zablokowane w kodzie; po zapisie ponowny odczyt i porownanie,
    roznica -> STOP.
  - to samo zamowienie na kilku listach -> najnowsze zlecenie; ta sama chwila: "do sprawdzenia" wygrywa
    (W2S pokazuje je tez w "do realizacji"), inne remisy -> pomijamy (raport).
Bezpieczniki (wtedy NIC nie zapisuje i konczy bledem): jak w etap_magazynu (logowanie W2S, strona sie zmienila,
wszystkie listy puste), brak ktoregos statusu w Base albo dwa o tej samej nazwie, status docelowy wsrod
chronionych, zmian wiecej niz MAX_WRITES (chyba ze PARTIAL=1 - wtedy tylko pierwsze MAX_WRITES, od najnowszych).
Domyslnie dry-run (tylko raport). Zapis: APPLY=1. Log: tylko numery zamowien i statusy (repo publiczne).
"""
import os, re, json, time, urllib.parse, urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import etap_magazynu as em
import w2s_stock as ws

TZ = ZoneInfo("Europe/Warsaw")
BASE_URL = "https://api.baselinker.com/connector.php"
DAYS = int(os.environ.get("DAYS", "45"))
MAX_WRITES = int(os.environ.get("MAX_WRITES", "60"))     # zamowien do zmiany w przebiegu
PARTIAL = os.environ.get("PARTIAL") == "1"
ONLY_ORDERS = {int(x) for x in re.findall(r"\d+", os.environ.get("ONLY_ORDERS", ""))}
PAUSE = float(os.environ.get("PAUSE", "0.8"))            # przerwa miedzy zapytaniami zapisu (limit Base 100/min)
FS_RE = re.compile(r"^\s*FS/\d+/\d+/\d{4}\s*$")

WYSLANE = 37715
# nigdy nie moga byc statusem docelowym (Nowe, Do wysylki, Anulowane, Przykladowy, Do zafakturowania,
# Fakturowanie zbiorcze, Sprawdzenie VAT, Proforma)
PROTECTED = {37713, 37714, 37716, 37717, 166441, 170391, 176116, 177001}

TOCHECK, NEW, TO_ACHIVE, IN_ACHIEVE = "W2S_Orders_TOCHECK", "W2S_Orders_NEW", "W2S_Orders_TO_ACHIVE", "W2S_Orders_IN_ACHIEVE"
REGISTERED, ORDERED, IN_COURIER = "W2S_Orders_REGISTERED", "W2S_Orders_ORDERED", "W2S_Orders_IN_COURIER"
REALIZED, RETURNED, CANCEL = "W2S_Orders_REALIZED", "W2S_Orders_RETURNED_TO_SENDER", "W2S_Orders_CANCEL"

U_KURIERA = "U kuriera – bez faktury"
DORECZONE = "Doręczone – bez faktury"
STATUS_BY_LIST = {
    TOCHECK: "Do sprawdzenia",
    NEW: "Do akceptacji",
    TO_ACHIVE: "Do realizacji",
    IN_ACHIEVE: "W realizacji",
    REGISTERED: "Zarejestrowane",
    ORDERED: "Oczekuje na kuriera",
    IN_COURIER: U_KURIERA,
    REALIZED: DORECZONE,
    RETURNED: "Zwrot do nadawcy",
}
ZREALIZOWANE = "Zrealizowane"
NO_FS_STATES = {U_KURIERA, DORECZONE}   # u kuriera / doreczone BEZ FS - biuro klika "Wystaw fakture (Optima)"
# stare nazwy (do 05.12) - ten sam status przed zmiana nazwy w Base
ALIASES = {U_KURIERA: ("U kuriera",), DORECZONE: ("Doręczone",)}
# Starsze zamowienia (przed automatem "FS po paczce", regula 225874 dziala od 26.11.2026) mogly dostac fakture
# poza OpSync (bez numeru w Pole 2) - takim NIE ustawiamy "U kuriera"/"Doreczone" (zaproszenie do klikniecia),
# zeby nikt nie wystawil drugiej faktury. Status bez zmian, tylko pole.
# Dry-run 05.12: od 01.11 zostaly bez FS tylko 2 zamowienia zwykle (83547784 CZK reczne, 81517943 WDT LT) - obie
# z przed 26.11, faktura mogla byc zrobiona recznie -> nie zapraszamy do klikniecia, zglaszamy czlowiekowi.
STATUS_FROM = os.environ.get("STATUS_FROM", "2026-11-26")
# partnerzy z faktura zbiorcza (jak fix_vat.is_monthly) - tylko do raportu
MONTHLY_KEYS = ("nalokalu", "egrzejniki", "grzejniki.pl", "patroniak", "gardhill", "hill ceramic")
OWN_EMAILS = ("grzejniki.max@gmail.com",)
# Partner z faktura zbiorcza / BL Connect / zamowienie za 0 zl: nigdy nie dostaje FS na zamowienie, wiec status
# "U kuriera"/"Doreczone" (= kliknij "Wystaw fakture") bylby zaproszeniem do drugiej faktury. Dry-run 05.12:
# 51 z 53 takich zamowien to partnerzy/0 zl. Ich statusow robot nie rusza wcale (jak "zbiorcze" w planie), tylko pole.
PARTNER_SKIP = "partner / BL Connect (faktura zbiorcza, bez FS na zamowienie) - status bez zmian"
MIRROR_NAMES = list(STATUS_BY_LIST.values())
ALL_NAMES = MIRROR_NAMES + [ZREALIZOWANE]
STAGE_BY_LIST = dict(em.LISTS)        # etap do pola "Magazyn – etap" (bez zmian wzgledem etap_magazynu)
assert set(STATUS_BY_LIST) | {CANCEL} == set(STAGE_BY_LIST), "listy W2S musza sie zgadzac z etap_magazynu.LISTS"

ALLOWED_TARGETS = set()   # wypelniane po odczycie statusow z Base; tylko na te statusy wolno pisac
FIELD_ID = None
ALARM_FIELD_ID = None     # pole "Magazyn – alarm"; None = alarmy wylaczone
ALARM_FIELD_NAME = os.environ.get("ALARM_FIELD_NAME", "Magazyn – alarm")
# W2S -> Zamowienia -> "Zamówienia do akceptacji finansowej": zamowienia, ktorych W2S nie przyjal (brak zlecenia)
AKC_URL = ws.W2S + "/Tabs.aspx?MID=&TAB=&FID=FW2S_COMMISSIONS_ToFinancialAccept_LIST&R=1"
AKC_STAGE = "do akceptacji finansowej (W2S)"      # koncowka tekstu alarmu; norma: klucz "akceptacja"
AKC_W2S = "do akceptacji finansowej"


def parse_norms(s):
    """'przyjęte=1,w realizacji=2' (ulamki z kropka: 0.5) -> {etap: dni robocze}; etapy bez alarmu nie wchodza.
    Domyslnie 1 dzien (akceptacja platnosci w W2S - 0.25); najmniej 0.25 (6 h roboczych)."""
    out = {"przyjęte": 1.0, "w realizacji": 1.0, "spakowane": 1.0, "akceptacja": 0.25}
    for part in re.split(r"[,;]", s or ""):
        if "=" not in part:
            continue
        k, v = (x.strip() for x in part.split("=", 1))
        k = k.lower().replace("przyjete", "przyjęte")
        if k in out:
            try:
                out[k] = max(0.25, float(v))
            except ValueError:
                pass
    return out


ALARM_NORMS = parse_norms(os.environ.get("ALARM_NORMS", ""))


# ---------------- W2S ----------------
def pick(rows):
    """rows: [(tgr, oid, data_utworzenia, status_w2s, realiz)] -> ({oid: (tgr, data, status, realiz)}, remisy).
    Najnowsze zlecenie wygrywa; ta sama chwila: lista "do sprawdzenia" wygrywa, inna rozna lista -> remis."""
    best, ties = {}, set()
    for tgr, oid, date, status, realiz in rows:
        cur = best.get(oid)
        if cur is None or date > cur[1]:
            best[oid] = (tgr, date, status, realiz)
            ties.discard(oid)
        elif date == cur[1] and tgr != cur[0]:
            if TOCHECK in (tgr, cur[0]):
                best[oid] = (TOCHECK, date, status if tgr == TOCHECK else cur[2], realiz or cur[3])
            else:
                ties.add(oid)
    for oid in ties:
        best.pop(oid, None)
    return best, ties


def collect(client, cutoff):
    rows, per_list = [], {}
    for tgr, _ in em.LISTS:
        got = client.list_rows(tgr, cutoff)
        per_list[tgr] = len(got)
        rows += [(tgr, oid, date, status, realiz) for oid, date, status, _, realiz in got]
    best, ties = pick(rows)
    return best, ties, per_list


def _col(row, name):
    for i, x in enumerate(row):
        if em.norm_name(x) == em.norm_name(name):
            return i
    return None


def parse_akc(html):
    """Strona listy W2S "Zamówienia do akceptacji finansowej" -> ({order_id Base: data zamowienia}, wierszy zamowien
    na stronie) albo None, gdy nie ma naglowka tabeli. Kolumny po naglowku (naglowek to osobna tabela), nie po
    pozycji; tylko wiersze ze zrodlem BASELINKER."""
    rp = ws.RowParser()
    rp.feed(html)
    hdr = None
    for r in rp.rows:
        if all(_col(r, n) is not None for n in ("Nr Zamówienia", "Data Zamówienia", "Źródło")):
            if hdr is None or len(r) > len(hdr):
                hdr = r
    if hdr is None:
        return None
    io_, id_, is_, n = _col(hdr, "Nr Zamówienia"), _col(hdr, "Data Zamówienia"), _col(hdr, "Źródło"), len(hdr)
    out, rows = {}, 0
    for r in rp.rows:
        if r is hdr or len(r) != n or not re.fullmatch(r"\d{6,10}", r[io_]):
            continue
        rows += 1
        if "BASELINKER" in r[is_].upper() and em.DATE_RE.match(r[id_]):
            out[int(r[io_])] = r[id_]
    return out, rows


def read_akc(client):
    """{order_id: data zamowienia} z listy W2S "do akceptacji finansowej" albo None, gdy lista nie otworzyla sie
    albo nie wszystko przeczytane (wtedy alarmow akceptacji w tym przebiegu nie ruszamy). Funkcja dodatkowa:
    zaden jej blad nie zatrzymuje robota statusow."""
    def give_up(why):
        print(f"W2S {AKC_W2S}: {why} - alarmy akceptacji bez zmian w tym przebiegu")
        return None
    try:
        url, html = client.final_url(AKC_URL)
        if "red.aspx" in url.lower():
            url, html = client.final_url(client.open_window(url, html))
        if "red.aspx" in url.lower():
            return give_up("strona 'Prosze czekac' - lista nie otworzyla sie")
        if re.search(r'name\s*=\s*["\']?[\w$:]*txtPassword\b', html):
            return give_up("W2S wylogowal")
        total = ws.records_count(html)
        out, seen, page = {}, 0, 1
        while True:
            got = parse_akc(html)
            if got is None:
                if page == 1 and total == 0:
                    return {}                                     # pusta lista bez tabeli
                return give_up("brak tabeli (strona sie zmienila?)")
            rows, n = got
            out.update(rows)
            seen += n
            if total is not None and seen >= total:
                break
            page += 1
            if n == 0 or page > em.MAX_PAGES or not em.next_page_exists(html, page):
                break
            pairs, _ = ws.form_data(html, overrides={"__EVENTTARGET": em.GRID, "__EVENTARGUMENT": f"page${page}"})
            html = client.post(url, pairs)
        if total is not None and seen != total:
            return give_up(f"przeczytano {seen} z {total} zamowien")
        return out
    except (Exception, SystemExit) as e:                          # tez STOP z open_window - nie zatrzymuje robota
        return give_up(f"blad {type(e).__name__}: {str(e)[:120]}")


# ---------------- Base ----------------
def bl(method, params):
    """Base API. Zapis: tylko setOrderStatus na status z ALLOWED_TARGETS i setOrderFields z polami
    FIELD_ID ("Magazyn – etap") i/lub ALARM_FIELD_ID ("Magazyn – alarm") - zadnych innych."""
    if not method.startswith("get"):
        if method == "setOrderStatus":
            if set(params) != {"order_id", "status_id"}:
                raise RuntimeError(f"setOrderStatus: niedozwolone parametry {sorted(params)}")
            sid = int(params["status_id"])
            if sid in PROTECTED or sid not in ALLOWED_TARGETS:
                raise RuntimeError(f"setOrderStatus: status {sid} niedozwolony")
        elif method == "setOrderFields":
            keys = set(params) - {"order_id"}
            cf = params.get("custom_extra_fields") or {}
            allowed = {str(x) for x in (FIELD_ID, ALARM_FIELD_ID) if x is not None}
            if keys != {"custom_extra_fields"} or not cf or not {str(k) for k in cf} <= allowed:
                raise RuntimeError("setOrderFields: wolno tylko pola 'Magazyn – etap' i 'Magazyn – alarm'")
        else:
            raise RuntimeError(f"zablokowano metode zapisu: {method}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()

    def once():
        req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
        r = json.load(urllib.request.urlopen(req, timeout=60))
        if r.get("status") != "SUCCESS":
            raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
        return r
    if method.startswith("get"):
        return ws.retry(once, f"Base {method}")
    return once()          # zapisu nie powtarzamy po cichu - po zapisie i tak jest odczyt i porownanie


def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[‐-―−-]", "-", (s or "").strip().lower()))


def resolve_status_ids(statuses):
    """{nazwa: id} dla ALL_NAMES (dokladnie 1 status o tej nazwie albo jej starej nazwie z ALIASES),
    [brakujace], [podwojne]. Nowa i stara nazwa naraz = dwa statusy -> podwojne (STOP)."""
    ids, missing, dup = {}, [], []
    for name in ALL_NAMES:
        wanted = {norm(name)} | {norm(a) for a in ALIASES.get(name, ())}
        hits = [s for s in statuses if norm(s.get("name")) in wanted]
        if len(hits) == 1:
            ids[name] = int(hits[0]["id"])
        elif not hits:
            missing.append(name)
        else:
            dup.append(name)
    return ids, missing, dup


def fetch_pdf_orders(since):
    """order_id zamowien z wgranym PDF z Optimy (faktura z external_invoice_number) - jak w watchdog.py."""
    out, last = set(), None
    while True:
        p = {"date_from": since, "get_external_invoices": True}
        if last:
            p["id_from"] = last
        inv = bl("getInvoices", p).get("invoices", [])
        for x in inv:
            if (x.get("external_invoice_number") or "").strip():
                out.add(int(x["order_id"]))
        if len(inv) < 100:
            return out
        nl = max(int(x["invoice_id"]) for x in inv) + 1
        if last and nl <= last:
            return out
        last = nl


def invoice_state(o, pdf_ids):
    """'gotowa' (FS + PDF), 'w toku' (FS albo [ZAIMPORTOWANE], PDF jeszcze nie),
    'niejasna' (PDF bez numeru FS w Pole 2 albo w Pole 2 inny tekst niz FS/MFN), 'brak' (nic albo samo MFN)."""
    pd2 = (o.get("extra_field_2") or "").strip()
    fs = bool(FS_RE.match(pd2))
    imported = "ZAIMPORTOWANE" in (o.get("extra_field_1") or "").upper()
    pdf = int(o["order_id"]) in pdf_ids
    if fs and pdf:
        return "gotowa"
    if fs or imported:
        return "w toku"
    if pdf or "FS/" in pd2.upper():
        return "niejasna"                       # PDF jest, a numeru FS nie ma / FS z dopiskiem
    if pd2 and "MFN" not in pd2.upper():        # Amazon MFN w Pole 2 = jeszcze bez faktury (regula 225292)
        return "niejasna"
    return "brak"


def target_name(tgr, inv):
    if tgr in (IN_COURIER, REALIZED) and inv == "gotowa":
        return ZREALIZOWANE
    return STATUS_BY_LIST.get(tgr)


def status_from_ts(s=None):
    return int(datetime.strptime(s or STATUS_FROM, "%Y-%m-%d").replace(tzinfo=TZ).timestamp())


def is_partner(o):
    """Jak fix_vat.is_monthly: partner z faktura zbiorcza, BL Connect albo zamowienie za 0 zl."""
    txt = " ".join(str(o.get(k, "")) for k in ("invoice_company", "delivery_company", "invoice_fullname", "email")).lower()
    for e in OWN_EMAILS:
        txt = txt.replace(e, " ")
    if any(k in txt for k in MONTHLY_KEYS):
        return True
    if o.get("order_source") == "blconnect":
        return True
    return sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", [])) == 0


def is_zero_own(o):
    """Wlasne zamowienie za 0 zl (wymiana, reklamacja): bez wartosci pozycji, ale nie partner z faktura zbiorcza
    i nie BL Connect. FS sie nie nalezy - status jak magazyn, po kurierze "Zrealizowane" (21.12)."""
    txt = " ".join(str(o.get(k, "")) for k in ("invoice_company", "delivery_company", "invoice_fullname", "email")).lower()
    for e in OWN_EMAILS:
        txt = txt.replace(e, " ")
    if any(k in txt for k in MONTHLY_KEYS) or o.get("order_source") == "blconnect":
        return False
    return sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", [])) == 0


def status_decision(o, tgr, inv, ids, from_ts=None):
    """(nowy status_id albo None, powod pominiecia albo None)."""
    cur = int(o.get("order_status_id") or 0)
    if tgr == CANCEL:
        return None, "anulowane w W2S (status w Base zostaje)"
    mirror = {ids[n] for n in MIRROR_NAMES if n in ids}
    zreal = ids.get(ZREALIZOWANE)
    if zreal is not None and cur == zreal:
        if tgr == RETURNED and STATUS_BY_LIST[RETURNED] in ids:
            return ids[STATUS_BY_LIST[RETURNED]], None
        return None, None                                  # zamkniete - nic nie robimy
    if cur != WYSLANE and cur not in mirror:
        return None, f"status chroniony {cur}"
    if is_zero_own(o):
        name = ZREALIZOWANE if tgr in (IN_COURIER, REALIZED) else STATUS_BY_LIST.get(tgr)
        new = ids.get(name, -1)
        return (None, None) if new == cur else (new, None)
    if is_partner(o):
        return None, PARTNER_SKIP
    if inv == "w toku":
        return None, "faktura w toku (FS/import bez PDF) - czekam na OpSync"
    name = target_name(tgr, inv)
    if name in NO_FS_STATES and inv == "niejasna":
        # "U kuriera"/"Doreczone" = kliknij "Wystaw fakture" - tylko gdy na pewno nie ma zadnej faktury
        return None, "u kuriera/doreczone, ale PDF bez FS albo inny tekst w Pole 2 - status bez zmian, sprawdzic recznie"
    if name in NO_FS_STATES and int(o.get("date_add") or 0) < (from_ts if from_ts is not None else status_from_ts()):
        return None, f"zamowienie sprzed {STATUS_FROM} bez FS w Pole 2 (faktura mogla byc poza OpSync) - status bez zmian"
    new = ids.get(name, -1)                                # -1 = statusu jeszcze nie ma w Base (dry-run)
    if new == cur:
        return None, None
    return new, None


def field_value(tgr, date, realiz, old, now):
    """Nowa wartosc pola albo None (bez zmiany). Pierwszy zapis - data z W2S; zmiana etapu - teraz
    (zrealizowane - zawsze data doreczenia z W2S)."""
    stage = STAGE_BY_LIST[tgr]
    if em.stage_of_value(old) == stage:
        return None
    if not old or realiz:
        return em.value_for(stage, date, realiz)
    return f"{stage} · {now:%d.%m.%Y %H:%M}"


def easter(y):
    """Niedziela Wielkanocna (kalendarz gregorianski)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    mm = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * mm + 114) // 31
    return date(y, month, (h + l_ - 7 * mm + 114) % 31 + 1)


def pl_holidays(y):
    """Dni ustawowo wolne w Polsce (od 2025 tez Wigilia 24.12)."""
    e = easter(y)
    return {date(y, 1, 1), date(y, 1, 6), e, e + timedelta(days=1), date(y, 5, 1), date(y, 5, 3),
            e + timedelta(days=49), e + timedelta(days=60), date(y, 8, 15), date(y, 11, 1), date(y, 11, 11),
            date(y, 12, 24), date(y, 12, 25), date(y, 12, 26)}


def workdays_between(start, end):
    """Czas roboczy miedzy start i end w dniach (pon-pt bez swiat PL, liczone po zegarze Warszawy)."""
    if end <= start:
        return 0.0
    total, day, hol = 0.0, start.date(), {}
    while day <= end.date():
        if day.year not in hol:
            hol[day.year] = pl_holidays(day.year)
        if day.weekday() < 5 and day not in hol[day.year]:
            d0 = datetime(day.year, day.month, day.day, tzinfo=TZ)
            d1 = d0 + timedelta(days=1)
            lo, hi = max(start, d0), min(end, d1)
            if hi > lo:
                total += (hi - lo).total_seconds() / 86400
        day += timedelta(days=1)
    return total


def date_of_value(value):
    """Data z pola "Magazyn – etap" ("etap · dd.mm.yyyy HH:MM") albo None."""
    _, sep, tail = (value or "").partition("·")
    if not sep:
        return None
    try:
        return datetime.strptime(tail.strip()[:16], "%d.%m.%Y %H:%M").replace(tzinfo=TZ)
    except ValueError:
        return None


def alarm_value(tgr, etap_value, now, norms=None):
    """Tekst do pola "Magazyn – alarm": '⚠ N dni rob. – etap', gdy zamowienie stoi na etapie magazynu dluzej
    niz norma (dni robocze od daty w "Magazyn – etap"); '' gdy wszystko w normie albo etap bez alarmu."""
    norms = ALARM_NORMS if norms is None else norms
    stage = STAGE_BY_LIST.get(tgr)
    limit = norms.get(stage)
    start = date_of_value(etap_value)
    if limit is None or start is None or em.stage_of_value(etap_value) != stage:
        return ""
    wd = workdays_between(start, now)
    if wd < limit:
        return ""
    n = max(1, int(wd))
    return f"⚠ {n} {'dzień' if n == 1 else 'dni'} rob. – {stage}"


def akc_alarm(w2s_date, now, norms=None):
    """Alarm dla zamowienia z listy W2S "do akceptacji finansowej": dni robocze od daty zamowienia w W2S
    ('2026-12-01 12:23:24'); '' w normie (klucz "akceptacja") albo gdy daty nie da sie odczytac."""
    norms = ALARM_NORMS if norms is None else norms
    limit = norms.get("akceptacja")
    try:
        start = datetime.strptime((w2s_date or "")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    except ValueError:
        return ""
    wd = workdays_between(start, now)
    if limit is None or wd < limit:
        return ""
    n = max(1, int(wd))
    return f"⚠ {n} {'dzień' if n == 1 else 'dni'} rob. – {AKC_STAGE}"


def no_fs_report(changes, orders, ids):
    """Raport: ile zamowien dostanie "U kuriera"/"Doreczone" (bez FS) - wg miesiaca zamowienia i czy partner."""
    no_fs_ids = {ids[n] for n in NO_FS_STATES if n in ids}
    by, oids = Counter(), []
    for oid, _, new, *_ in changes:
        if new is None or new not in no_fs_ids:
            continue
        o = orders.get(oid, {})
        month = datetime.fromtimestamp(int(o.get("date_add") or 0), TZ).strftime("%Y-%m")
        by[(month, "partner/0 zl" if is_partner(o) else "zwykle")] += 1
        oids.append(oid)
    return by, oids


def plan(best, orders, pdf_ids, ids, fid, now, only=frozenset(), from_ts=None, skip_ids=None, alarm_fid=None):
    """[(oid, stary status, nowy status|None, stara wartosc pola, nowa wartosc|None, status W2S,
    stary alarm, nowy alarm|None)], Counter powodow, brak w Base.
    skip_ids (slownik) - jesli podany, dostaje numery zamowien dla kazdego powodu (do raportu dry-run).
    alarm_fid - pole "Magazyn – alarm" (None = alarmy wylaczone, nowy alarm zawsze None)."""
    changes, skips, missing = [], Counter(), []
    for oid, (tgr, wdate, w2s_status, realiz) in sorted(best.items(), reverse=True):   # od najnowszych
        if only and oid not in only:
            continue
        o = orders.get(oid)
        if o is None:
            missing.append(oid)
            continue
        inv = invoice_state(o, pdf_ids)
        new_sid, why = status_decision(o, tgr, inv, ids, from_ts)
        if why:
            skips[why] += 1
            if skip_ids is not None:
                skip_ids.setdefault(why, []).append(oid)
        old_val = em.current_value(o, fid) if fid else ""
        new_val = field_value(tgr, wdate, realiz, old_val, now) if fid else None
        old_alarm = em.current_value(o, alarm_fid) if alarm_fid else ""
        new_alarm = None
        if alarm_fid and fid:
            want = alarm_value(tgr, new_val if new_val is not None else old_val, now)
            new_alarm = want if want != old_alarm else None
        if new_sid is None and new_val is None and new_alarm is None:
            continue
        changes.append((oid, int(o.get("order_status_id") or 0), new_sid, old_val, new_val, w2s_status,
                        old_alarm, new_alarm))
    return changes, skips, missing


def plan_akc(akc, best, orders, now, fid, alarm_fid, only=frozenset(), norms=None):
    """Zmiany (jak w plan(), tylko pole "Magazyn – alarm") dla zamowien, ktorych W2S nie przyjal (lista "do akceptacji
    finansowej", zlecenia brak): alarm po normie; zamowienie zniknelo z listy -> alarm akceptacji znika.
    Zamowienia ze zleceniem (best) liczy plan(). akc=None (lista nie przeczytana) albo brak pola alarmu -> nic."""
    if akc is None or not alarm_fid:
        return []
    changes = []
    for oid, o in sorted(orders.items(), reverse=True):        # od najnowszych
        if (only and oid not in only) or oid in best:
            continue
        old = em.current_value(o, alarm_fid)
        if oid in akc:
            want = akc_alarm(akc[oid], now, norms)
        elif AKC_STAGE in old:
            want = ""                                           # juz nie czeka na akceptacje (np. anulowane w W2S)
        else:
            continue
        if want != old:
            changes.append((oid, int(o.get("order_status_id") or 0), None,
                            em.current_value(o, fid) if fid else "", None, AKC_W2S, old, want))
    return changes


def get_order(oid):
    got = bl("getOrders", {"order_id": oid, "get_unconfirmed_orders": True,
                           "include_custom_extra_fields": True}).get("orders", [])
    return got[0] if got else None


def recheck(fresh, old, new, tgr, pdf_ids, ids):
    """Tuz przed zapisem statusu - swiezy odczyt zamowienia. Zapisujemy tylko, gdy status jest ten sam co w planie
    i decyzja wychodzi ta sama (np. regula 225874 mogla w miedzyczasie dac 'Do zafakturowania' po paczce,
    a OpSync wpisac FS). Inaczej None - status zostaje, zajmie sie nim nastepny przebieg."""
    if fresh is None or int(fresh.get("order_status_id") or 0) != old:
        return None
    new2, _ = status_decision(fresh, tgr, invoice_state(fresh, pdf_ids), ids)
    return new if new2 == new else None


def verify(oid, want_sid, want_val, fid, want_alarm=None, alarm_fid=None):
    o = get_order(oid)
    if o is None:
        raise SystemExit(f"STOP: {oid}: po zapisie nie widze zamowienia w Base")
    if want_sid is not None and int(o.get("order_status_id") or 0) != want_sid:
        raise SystemExit(f"STOP: {oid}: po zapisie status {o.get('order_status_id')}, a mial byc {want_sid}")
    if want_val is not None and em.current_value(o, fid) != want_val:
        raise SystemExit(f"STOP: {oid}: po zapisie pole '{em.current_value(o, fid)}', a mialo byc '{want_val}'")
    if want_alarm is not None and alarm_fid and em.current_value(o, alarm_fid) != want_alarm:
        raise SystemExit(f"STOP: {oid}: po zapisie alarm '{em.current_value(o, alarm_fid)}', "
                         f"a mial byc '{want_alarm}'")


def alarm_field_id(fields):
    """Id pola "Magazyn – alarm" albo None (brak pola / kilka o tej nazwie - alarmy wylaczone, komunikat)."""
    hits = [f for f in fields if em.norm_name(f.get("name")) == em.norm_name(ALARM_FIELD_NAME)]
    if len(hits) == 1:
        return str(hits[0].get("extra_field_id") or hits[0].get("id"))
    print(f"Pole '{ALARM_FIELD_NAME}' w Base: znaleziono {len(hits)} (ma byc 1) - alarmy wylaczone")
    return None


def main():
    global FIELD_ID, ALARM_FIELD_ID
    apply = os.environ.get("APPLY") == "1"
    login, pw = os.environ.get("W2S_LOGIN", ""), os.environ.get("W2S_PASSWORD", "")
    if not login or not pw:
        raise SystemExit("STOP: brak sekretow W2S_LOGIN / W2S_PASSWORD")
    now = datetime.now(TZ)

    statuses = bl("getOrderStatusList", {}).get("statuses", [])
    names = {int(s["id"]): s.get("name", "") for s in statuses}
    ids, missing_st, dup_st = resolve_status_ids(statuses)
    print("Statusy magazynu w Base: " + ", ".join(f"{n}={ids.get(n, 'BRAK')}" for n in ALL_NAMES))
    if dup_st:
        raise SystemExit(f"STOP: kilka statusow o tej samej nazwie: {dup_st}")
    bad = {n: i for n, i in ids.items() if i in PROTECTED or i == WYSLANE}
    if bad:
        raise SystemExit(f"STOP: status docelowy wsrod chronionych: {bad}")
    if missing_st:
        if apply:
            raise SystemExit(f"STOP: w Base brak statusow {missing_st} - nic nie zapisuje")
        print(f"(dry-run) w Base jeszcze nie ma: {missing_st}")
    ALLOWED_TARGETS.clear()
    ALLOWED_TARGETS.update(ids.values())
    fields = bl("getOrderExtraFields", {}).get("extra_fields", [])
    FIELD_ID = em.field_id(fields)
    ALARM_FIELD_ID = alarm_field_id(fields)
    if ALARM_FIELD_ID == FIELD_ID:
        raise SystemExit("STOP: pole alarmu to samo co 'Magazyn – etap'")
    if ALARM_FIELD_ID:
        print(f"Alarm: pole '{ALARM_FIELD_NAME}' = id {ALARM_FIELD_ID}; normy (dni robocze): "
              + ", ".join(f"{k} {v:g}" for k, v in ALARM_NORMS.items()))

    cutoff = (now - timedelta(days=DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    c = em.W2SOrders(login, pw)
    c.do_login()
    best, ties, per_list = collect(c, cutoff)
    print("W2S listy (zlecen z Base w %d dniach): %s" % (DAYS, ", ".join(f"{k.replace('W2S_Orders_', '')}={v}"
                                                                     for k, v in per_list.items())))
    if not best:
        raise SystemExit("STOP: wszystkie listy W2S puste - nic nie zapisuje")
    if ties:
        print(f"Pominiete (to samo zamowienie na dwoch listach w tej samej chwili): {sorted(ties)}")
    akc = read_akc(c) if ALARM_FIELD_ID else None                 # od razu, poki sesja W2S swieza
    if akc is not None:
        print(f"W2S {AKC_W2S}: {len(akc)} zamowien z Base" + (f" -> {sorted(akc)[:40]}" if akc else ""))

    since = int((now - timedelta(days=DAYS + 30)).timestamp())
    orders = em.fetch_orders(since)
    pdf_ids = fetch_pdf_orders(since)
    skip_ids = {}
    changes, skips, missing = plan(best, orders, pdf_ids, ids, FIELD_ID, now, ONLY_ORDERS, skip_ids=skip_ids,
                                   alarm_fid=ALARM_FIELD_ID)
    akc_changes = plan_akc(akc, best, orders, now, FIELD_ID, ALARM_FIELD_ID, ONLY_ORDERS)
    if akc_changes:                                               # razem, od najnowszych (PARTIAL bierze poczatek)
        changes = sorted(changes + akc_changes, key=lambda c_: c_[0], reverse=True)
    now_st = Counter(names.get(int(orders[o].get("order_status_id") or 0), "?") for o in best
                     if o in orders and (not ONLY_ORDERS or o in ONLY_ORDERS))
    print("Teraz w Base (zamowienia z W2S): " + ", ".join(f"{k}: {v}" for k, v in now_st.most_common()))

    trans = Counter((names.get(old, old), names.get(new, "BRAK" if new == -1 else new)) for _, old, new, *_ in changes
                    if new is not None)
    n_field = sum(1 for c_ in changes if c_[4] is not None)
    n_alarm_on = sum(1 for c_ in changes if c_[7])
    n_alarm_off = sum(1 for c_ in changes if c_[7] == "")
    print(f"Zamowien z W2S: {len(best)}{' (tylko ONLY_ORDERS)' if ONLY_ORDERS else ''}; do zmiany: {len(changes)} "
          f"(status: {sum(trans.values())}, pole: {n_field}, alarm: +{n_alarm_on}/-{n_alarm_off}); "
          f"nie ma w Base: {len(missing)}; tryb: {'APPLY' if apply else 'DRY-RUN'}")
    for (a, b), n in sorted(trans.items(), key=lambda x: -x[1]):
        print(f"  status {a} -> {b}: {n}")
    for why, n in skips.most_common():
        lst = skip_ids.get(why, [])
        print(f"  pomijam: {why}: {n}" + (f" -> {lst[:40]}{' ...' if len(lst) > 40 else ''}" if n <= 40 or "w toku" in why else ""))
    by, nofs = no_fs_report(changes, orders, ids)
    if nofs:
        print(f"  bez FS -> U kuriera / Doręczone: {len(nofs)} (zamowienia od {STATUS_FROM}); wg miesiaca: "
              + ", ".join(f"{m} {k}: {n}" for (m, k), n in sorted(by.items())))
        print(f"    numery: {nofs[:120]}{' ...' if len(nofs) > 120 else ''}")
    for oid, old, new, oldv, newv, st, olda, newa in changes[:80]:
        s = f"{names.get(old, old)} -> {names.get(new, 'BRAK' if new == -1 else new)}" if new is not None else "status bez zmian"
        a = "" if newa is None else f" | alarm '{olda or '-'}' -> '{newa or '(pusty)'}'"
        print(f"  {oid}: W2S '{st}' | {s} | pole '{oldv or '-'}' -> '{newv if newv is not None else '(bez zmian)'}'{a}")
    if len(changes) > 80:
        print(f"  ... i jeszcze {len(changes) - 80}")
    if missing:
        print(f"  brak w Base: {missing[:30]}{' ...' if len(missing) > 30 else ''}")
    if not apply:
        return
    todo = changes
    if len(changes) > MAX_WRITES:
        if not PARTIAL:
            raise SystemExit(f"STOP: {len(changes)} zmian > MAX_WRITES={MAX_WRITES} - nic nie zapisuje "
                             f"(PARTIAL=1 = tylko pierwsze {MAX_WRITES}, od najnowszych)")
        todo = changes[:MAX_WRITES]
        print(f"PARTIAL: zapisuje {len(todo)} z {len(changes)}, reszta w nastepnym przebiegu")
    done = held = 0
    for oid, old, new, _, newv, _, _, newa in todo:
        if new is not None:
            fresh = get_order(oid)
            if fresh is None:
                print(f"  {oid}: nie widze zamowienia w Base - pomijam")
                continue
            if recheck(fresh, old, new, best[oid][0], pdf_ids, ids) is None:
                print(f"  {oid}: status/faktura zmienily sie w trakcie (teraz status {fresh.get('order_status_id')}) "
                      f"- status bez zmian, nastepny przebieg")
                new, held = None, held + 1
            else:
                bl("setOrderStatus", {"order_id": oid, "status_id": new})
            time.sleep(PAUSE)
        cf = {}
        if newv is not None:
            cf[FIELD_ID] = newv
        if newa is not None and ALARM_FIELD_ID:
            cf[ALARM_FIELD_ID] = newa
        if cf:
            bl("setOrderFields", {"order_id": oid, "custom_extra_fields": cf})
            time.sleep(PAUSE)
        verify(oid, new, newv, FIELD_ID, newa, ALARM_FIELD_ID)
        done += 1
        time.sleep(PAUSE)
    print(f"Zapisano i sprawdzono: {done}" + (f" (w tym {held} bez zmiany statusu - zmienil sie w trakcie)" if held else ""))


if __name__ == "__main__":
    main()
