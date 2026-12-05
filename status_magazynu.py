#!/usr/bin/env python3
"""Robot MAX: status zamowienia w Base = etap zlecenia w magazynie W2S (decyzja Swiata 05.12).

Skad: W2S -> Zlecenia -> listy wg statusu (ten sam odczyt co etap_magazynu.py). Lista -> status w Base:
  Zlecenia do sprawdzenia           -> "Do sprawdzenia"
  Zlecenia do akceptacji            -> "Do akceptacji"
  Zlecenia do realizacji            -> "Do realizacji"
  Zlecenia w realizacji             -> "W realizacji"
  Zlecenia zarejestrowane           -> "Zarejestrowane"
  Zlecenia oczekujace na kuriera    -> "Oczekuje na kuriera"
  Zlecenia u kuriera                -> "U kuriera"     (FS + PDF z Optimy -> "Zrealizowane")
  Zlecenia zrealizowane (doreczone) -> "Doręczone"     (FS + PDF z Optimy -> "Zrealizowane")
  Zlecenia zwrocone do nadawcy      -> "Zwrot do nadawcy" (tez z "Zrealizowane")
  Zlecenia anulowane                -> NIC (Anulowane w Base = zwrot pieniedzy na Empik; anuluje tylko czlowiek)
Do tego pole "Magazyn – etap" jak w etap_magazynu.py (agent poczty czyta etap i date z tego pola):
pierwszy zapis - data z W2S, przy zmianie etapu - chwila, w ktorej robot zobaczyl zmiane
(u zrealizowanych zawsze data doreczenia z W2S).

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
  - partnerzy z faktura zbiorcza, BL Connect i zamowienia za 0 zl (jak fix_vat.is_monthly) - status nigdy, tylko pole
    (nie dostaja FS na zamowienie, "Doręczone" zapraszaloby do drugiej faktury).
  - tuz przed zapisem statusu swiezy odczyt zamowienia: inny status albo inna decyzja (np. regula 225874 dala
    "Do zafakturowania") -> status zostaje, nastepny przebieg.
  - zapis tylko setOrderStatus (tylko na statusy z listy wyzej) i setOrderFields (tylko pole "Magazyn – etap");
    inne metody zapisu zablokowane w kodzie; po zapisie ponowny odczyt i porownanie, roznica -> STOP.
  - to samo zamowienie na kilku listach -> najnowsze zlecenie; ta sama chwila: "do sprawdzenia" wygrywa
    (W2S pokazuje je tez w "do realizacji"), inne remisy -> pomijamy (raport).
Bezpieczniki (wtedy NIC nie zapisuje i konczy bledem): jak w etap_magazynu (logowanie W2S, strona sie zmienila,
wszystkie listy puste), brak ktoregos statusu w Base albo dwa o tej samej nazwie, status docelowy wsrod
chronionych, zmian wiecej niz MAX_WRITES (chyba ze PARTIAL=1 - wtedy tylko pierwsze MAX_WRITES, od najnowszych).
Domyslnie dry-run (tylko raport). Zapis: APPLY=1. Log: tylko numery zamowien i statusy (repo publiczne).
"""
import os, re, json, time, urllib.parse, urllib.request
from collections import Counter
from datetime import datetime, timedelta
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

STATUS_BY_LIST = {
    TOCHECK: "Do sprawdzenia",
    NEW: "Do akceptacji",
    TO_ACHIVE: "Do realizacji",
    IN_ACHIEVE: "W realizacji",
    REGISTERED: "Zarejestrowane",
    ORDERED: "Oczekuje na kuriera",
    IN_COURIER: "U kuriera",
    REALIZED: "Doręczone",
    RETURNED: "Zwrot do nadawcy",
}
ZREALIZOWANE = "Zrealizowane"
NO_FS_STATES = {"U kuriera", "Doręczone"}   # u kuriera / doreczone BEZ FS - biuro klika "Wystaw fakture (Optima)"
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
PARTNER_SKIP = "partner / 0 zl (faktura zbiorcza, bez FS na zamowienie) - status bez zmian"
MIRROR_NAMES = list(STATUS_BY_LIST.values())
ALL_NAMES = MIRROR_NAMES + [ZREALIZOWANE]
STAGE_BY_LIST = dict(em.LISTS)        # etap do pola "Magazyn – etap" (bez zmian wzgledem etap_magazynu)
assert set(STATUS_BY_LIST) | {CANCEL} == set(STAGE_BY_LIST), "listy W2S musza sie zgadzac z etap_magazynu.LISTS"

ALLOWED_TARGETS = set()   # wypelniane po odczycie statusow z Base; tylko na te statusy wolno pisac
FIELD_ID = None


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


# ---------------- Base ----------------
def bl(method, params):
    """Base API. Zapis: tylko setOrderStatus na status z ALLOWED_TARGETS i setOrderFields z jednym polem FIELD_ID."""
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
            if keys != {"custom_extra_fields"} or len(cf) != 1 or FIELD_ID is None or str(next(iter(cf))) != str(FIELD_ID):
                raise RuntimeError("setOrderFields: wolno tylko jedno pole 'Magazyn – etap'")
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
    """{nazwa: id} dla ALL_NAMES (dokladnie 1 status o tej nazwie), [brakujace], [podwojne]."""
    ids, missing, dup = {}, [], []
    for name in ALL_NAMES:
        hits = [s for s in statuses if norm(s.get("name")) == norm(name)]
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


def no_fs_report(changes, orders, ids):
    """Raport: ile zamowien dostanie "U kuriera"/"Doreczone" (bez FS) - wg miesiaca zamowienia i czy partner."""
    no_fs_ids = {ids[n] for n in NO_FS_STATES if n in ids}
    by, oids = Counter(), []
    for oid, _, new, _, _, _ in changes:
        if new is None or new not in no_fs_ids:
            continue
        o = orders.get(oid, {})
        month = datetime.fromtimestamp(int(o.get("date_add") or 0), TZ).strftime("%Y-%m")
        by[(month, "partner/0 zl" if is_partner(o) else "zwykle")] += 1
        oids.append(oid)
    return by, oids


def plan(best, orders, pdf_ids, ids, fid, now, only=frozenset(), from_ts=None, skip_ids=None):
    """[(oid, stary status, nowy status|None, stara wartosc pola, nowa wartosc|None, status W2S)], Counter powodow, brak w Base.
    skip_ids (slownik) - jesli podany, dostaje numery zamowien dla kazdego powodu (do raportu dry-run)."""
    changes, skips, missing = [], Counter(), []
    for oid, (tgr, date, w2s_status, realiz) in sorted(best.items(), reverse=True):   # od najnowszych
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
        new_val = field_value(tgr, date, realiz, old_val, now) if fid else None
        if new_sid is None and new_val is None:
            continue
        changes.append((oid, int(o.get("order_status_id") or 0), new_sid, old_val, new_val, w2s_status))
    return changes, skips, missing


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


def verify(oid, want_sid, want_val, fid):
    o = get_order(oid)
    if o is None:
        raise SystemExit(f"STOP: {oid}: po zapisie nie widze zamowienia w Base")
    if want_sid is not None and int(o.get("order_status_id") or 0) != want_sid:
        raise SystemExit(f"STOP: {oid}: po zapisie status {o.get('order_status_id')}, a mial byc {want_sid}")
    if want_val is not None and em.current_value(o, fid) != want_val:
        raise SystemExit(f"STOP: {oid}: po zapisie pole '{em.current_value(o, fid)}', a mialo byc '{want_val}'")


def main():
    global FIELD_ID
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
    FIELD_ID = em.field_id(bl("getOrderExtraFields", {}).get("extra_fields", []))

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

    since = int((now - timedelta(days=DAYS + 30)).timestamp())
    orders = em.fetch_orders(since)
    pdf_ids = fetch_pdf_orders(since)
    skip_ids = {}
    changes, skips, missing = plan(best, orders, pdf_ids, ids, FIELD_ID, now, ONLY_ORDERS, skip_ids=skip_ids)
    now_st = Counter(names.get(int(orders[o].get("order_status_id") or 0), "?") for o in best
                     if o in orders and (not ONLY_ORDERS or o in ONLY_ORDERS))
    print("Teraz w Base (zamowienia z W2S): " + ", ".join(f"{k}: {v}" for k, v in now_st.most_common()))

    trans = Counter((names.get(old, old), names.get(new, "BRAK" if new == -1 else new)) for _, old, new, _, _, _ in changes
                    if new is not None)
    n_field = sum(1 for c_ in changes if c_[4] is not None)
    print(f"Zamowien z W2S: {len(best)}{' (tylko ONLY_ORDERS)' if ONLY_ORDERS else ''}; do zmiany: {len(changes)} "
          f"(status: {sum(trans.values())}, pole: {n_field}); nie ma w Base: {len(missing)}; "
          f"tryb: {'APPLY' if apply else 'DRY-RUN'}")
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
    for oid, old, new, oldv, newv, st in changes[:80]:
        s = f"{names.get(old, old)} -> {names.get(new, 'BRAK' if new == -1 else new)}" if new is not None else "status bez zmian"
        print(f"  {oid}: W2S '{st}' | {s} | pole '{oldv or '-'}' -> '{newv if newv is not None else '(bez zmian)'}'")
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
    for oid, old, new, _, newv, _ in todo:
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
        if newv is not None:
            bl("setOrderFields", {"order_id": oid, "custom_extra_fields": {FIELD_ID: newv}})
            time.sleep(PAUSE)
        verify(oid, new, newv, FIELD_ID)
        done += 1
        time.sleep(PAUSE)
    print(f"Zapisano i sprawdzono: {done}" + (f" (w tym {held} bez zmiany statusu - zmienil sie w trakcie)" if held else ""))


if __name__ == "__main__":
    main()
