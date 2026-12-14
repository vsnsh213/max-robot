#!/usr/bin/env python3
"""Robot MAX: korekta stawek VAT w zamowieniach BaseLinker przed importem do Optimy (OpSync).

Dla zamowien w statusie STATUS_ID (domyslnie 166441 'Do zafakturowania'):
  - osoba prywatna (brak NIP/firmy) z dostawa do kraju UE (poza PL): stawka = stawka OSS kraju dostawy
  - osoba prywatna z dostawa do PL: 23%
  - polska firma (NIP/firma, kraj PL) z pozycja 0%: 23% (tylko pozycje 0%)
  - firmy z UE (WDT 0%) i kraje spoza UE: bez zmian
  - brak nazwy nabywcy w danych do faktury: kopiowane z adresu dostawy (imie/firma/adres)
  - Nalokalu, grzejniki.pl, Patroniak (egrzejniki), Gardhill, zamowienia BL Connect i zamowienia o wartosci 0: przeniesione do statusu
    'Fakturowanie zbiorcze' (faktura zbiorcza na koniec miesiaca, recznie)
Zamowienie juz zabrane przez OpSync ("[ZAIMPORTOWANE]" w Pole dodatkowe 1 albo numer FS w Pole dodatkowe 2)
jest pomijane: zmiana po imporcie do Optimy rozjechalaby Base z FS. Przed zapisem zamowienie jest czytane
ponownie, zeby nie zapisac, jesli OpSync zabral je w trakcie przebiegu.
Inne wpisy w Pole 1/2 (Amazon: nr zamowienia + "Fulfillment: MFN", Kaufland: "fulfilled_by_merchant",
notatki biura) NIE blokuja korekty - to nie sa znaczniki OpSync.
E-mail: spacje w adresie sa usuwane. E-mail pusty albo bez adresu (np. samo imie i nazwisko) NIE jest juz
czyszczony (14.12): Optima nie przyjmuje ani blednego, ani PUSTEGO e-maila (87563835: "'' nie jest prawidlowym
adresem e-mail" po wyczyszczeniu przez robota). Takie zamowienie zostaje w bramce z powodem EMAIL (nabywca.py),
straznik pisze, co zrobic; po wpisaniu e-maila robot sam puszcza je dalej. Tak samo pozycja bez SKU (BEZ_SKU).
Pigu (14.12): przed faktura robot wpisuje kupujacego jako adres dostawy (odbiorce na FS) - patrz hub_swap_fields.

Bramka VAT (06.12): reguly Base kieruja zamowienia do faktury na status GATE_STATUS_NAME ("Sprawdzenie VAT")
zamiast od razu na "Do zafakturowania". Robot robi tu te same poprawki i dopiero potem przenosi zamowienie
do "Do zafakturowania" (OpSync bierze tylko stamtad), partnerow i 0 zl - do "Fakturowanie zbiorcze".
Dzieki temu OpSync nigdy nie dostaje zamowienia przed korekta (koniec wyscigu robot :x4 / OpSync :x7).
Status bramki szukany po nazwie: brak takiego statusu w Base = bramka wylaczona, robot dziala jak dawniej.
Blad przy zamowieniu w bramce = zamowienie zostaje w bramce (straznik zglosi, jesli wisi za dlugo).
Powtorna wysylka / wymiana (11.12, po 86395041): w uwagach SPRZEDAWCY "bez nowej FV", "bez FV/faktury" albo
"ponowna wysylka" = biuro mowi, ze nowej faktury nie bedzie. Takie zamowienie zostaje w bramce bez zadnych zmian
(nie idzie do "Do zafakturowania" - inaczej druga FS na ta sama sprzedaz); straznik pisze rano, co zrobic.
Uwagi kupujacego tego nie wlaczaja ("prosze bez faktury" - FS i tak wychodzi). Partnerzy i 0 zl - jak dotad.
Amazon (11.12): w Seller Central wlaczony VAT Calculation Service - Amazon sam wystawia i wysyla fakture kupujacemu,
nasza FS bylaby druga faktura na ta sama sprzedaz (tak jest z 4 zamowieniami z listopada). Do decyzji ksiegowego
(wylaczyc VCS albo zostawic faktury Amazon) zamowienie Amazon zostaje w bramce bez zmian; straznik pisze rano.
Po wylaczeniu VCS: AMAZON_VCS=0 (robot przepuszcza Amazon jak inne zamowienia).
Cena brutto pozycji NIE jest zmieniana. Pozycje o cenie 0 sa pomijane.
Domyslnie tryb 'dry-run' (tylko raport). Zapis: APPLY=1.
"""
import os, re, sys, json, time, urllib.request, urllib.parse
import nabywca

TOKEN = os.environ["BLT"]
STATUS_ID = int(os.environ.get("STATUS_ID", "166441"))
APPLY = os.environ.get("APPLY") == "1"
# bramka VAT: status, z ktorego robot przepuszcza zamowienia do STATUS_ID (szukany po nazwie, patrz wyzej)
GATE_STATUS_NAME = os.environ.get("GATE_STATUS_NAME", "Sprawdzenie VAT").strip()
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
OSS = {'AT':20,'BE':21,'BG':20,'CY':19,'CZ':21,'DE':19,'DK':25,'EE':24,'GR':24,'ES':21,'FI':25.5,'FR':20,
       'HR':25,'HU':27,'IE':23,'IT':22,'LT':21,'LU':17,'LV':21,'MT':18,'NL':21,'PT':23,'RO':21,'SE':25,'SI':22,'SK':23}

def call(method, params):
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
    r = json.load(urllib.request.urlopen(req, timeout=60))
    if r.get("status") != "SUCCESS":
        raise RuntimeError(f"{method}: {r}")
    return r

MONTHLY_STATUS_ID = int(os.environ.get("MONTHLY_STATUS_ID", "170391"))
# "egrzejniki" / "grzejniki.pl" zamiast samego "grzejniki": samo slowo "grzejniki" lapalo kazda firme
# z "grzejniki" w nazwie (np. "Grzejniki Kowalski") i przenosilo ja do zbiorczej bez FS.
MONTHLY_KEYS = ("nalokalu", "egrzejniki", "grzejniki.pl", "patroniak", "gardhill", "hill ceramic")
OWN_EMAILS = ("grzejniki.max@gmail.com",)  # wlasna skrzynka MAX - nie jest partnerem

def is_monthly(o):
    txt = " ".join(str(o.get(k, "")) for k in ("invoice_company", "delivery_company", "invoice_fullname", "email")).lower()
    for e in OWN_EMAILS:
        txt = txt.replace(e, " ")
    if any(k in txt for k in MONTHLY_KEYS):
        return True
    if o.get("order_source") == "blconnect":
        return True
    # zamowienie bez pozycji (np. reczne/testowe) - Base moze w ogole nie zwrocic klucza "products"
    return sum(float(p["price_brutto"]) * float(p["quantity"]) for p in (o.get("products") or [])) == 0

INV_FIELDS = (("invoice_fullname", "delivery_fullname"), ("invoice_company", "delivery_company"),
              ("invoice_address", "delivery_address"), ("invoice_postcode", "delivery_postcode"),
              ("invoice_city", "delivery_city"), ("invoice_country_code", "delivery_country_code"))

def fill_invoice_data(o):
    """Jesli w danych do faktury nie ma ani imienia, ani firmy - przepisz z adresu dostawy."""
    if (o.get("invoice_fullname") or "").strip() or (o.get("invoice_company") or "").strip():
        return {}
    upd = {}
    for inv, dlv in INV_FIELDS:
        if not (o.get(inv) or "").strip() and (o.get(dlv) or "").strip():
            upd[inv] = o[dlv]
    return upd

def is_firm(o):
    return bool((o.get("invoice_nip") or "").strip()) or bool((o.get("invoice_company") or "").strip())

# Pigu: regula Base #11 przepisuje adres dostawy na magazyn Pigu w Polsce (Duchnice), a Pigu wiezie towar
# dalej do kupujacego (LT/LV/EE/FI). To sprzedaz wysylkowa WSTO (dostawca zleca transport Pigu), wiec VAT
# kraju kupujacego (OSS). OpSync tez wybiera procedure OSS po kraju PLATNIKA (regula podatkowa "Kraj
# nabywcy: UE bez PL, tylko osoba"), wiec stawka musi byc kraju z danych do faktury - inaczej FS OSS-LT z 23%.
HUB_DELIVERY_SOURCES = ("pigu",)

def vat_country(o):
    """Kraj, ktorego stawke VAT dostaje osoba prywatna: kraj dostawy; dla Pigu - kraj z danych do faktury
    (gdy pusty - kraj dostawy, jak dotad)."""
    if o.get("order_source") in HUB_DELIVERY_SOURCES:
        inv = (o.get("invoice_country_code") or "").strip().upper()
        if inv:
            return inv
    return (o.get("delivery_country_code") or "").strip().upper()

def country_mismatch(o):
    """Osoba prywatna (poza Pigu), kraj z danych do faktury inny niz kraj dostawy: OpSync wybiera procedure
    (OSS / brak reguly) po kraju platnika, a stawka idzie po kraju dostawy - FS do sprawdzenia. Tylko ostrzezenie."""
    if is_firm(o) or o.get("order_source") in HUB_DELIVERY_SOURCES:
        return False
    inv = (o.get("invoice_country_code") or "").strip().upper()
    dlv = (o.get("delivery_country_code") or "").strip().upper()
    return bool(inv and dlv and inv != dlv)

# Pigu - odbiorca na FS (14.12): Optima w procedurze OSS liczy stawke VAT dla kraju ODBIORCY na FS, a OpSync bierze
# odbiorce z adresu dostawy - czyli z magazynu Pigu w Duchnicach (regula Base 219254) -> blad OpSync "Nieznana stawka
# VAT '21' dla kraju 'PL'" (85824059 i 86395041; sprawdzone w Optima na FS/48/11/2026: odbiorca = magazyn Pigu, PL).
# Gdy paczka ma juz numer (etykieta z adresem magazynu jest wydrukowana), adres dostawy nie jest potrzebny do wysylki:
# robot wpisuje do adresu dostawy dane kupujacego z "Dane do faktury" -> odbiorca na FS = kupujacy, kraj OSS = kraj
# stawki. Stary adres (magazyn Pigu) dopisuje do uwag sprzedawcy (np. do ponownej wysylki). Bez paczki z numerem
# zamowienie czeka w bramce (adres magazynu jeszcze potrzebny, a FS i tak by nie wyszla).
HUB_SWAP_FIELDS = ("fullname", "company", "address", "postcode", "city", "state")

def hub_swap_needed(o):
    """Pigu, osoba prywatna, kupujacy w UE poza PL (stawka OSS), a adres dostawy w innym kraju (magazyn Pigu w PL)."""
    if (o.get("order_source") or "").strip().lower() not in HUB_DELIVERY_SOURCES or is_firm(o):
        return False
    inv = (o.get("invoice_country_code") or "").strip().upper()
    dlv = (o.get("delivery_country_code") or "").strip().upper()
    return inv in OSS and inv != dlv

def hub_swap_fields(o):
    """{pole: wartosc} do setOrderFields (adres dostawy = dane kupujacego), {} gdy niepotrzebne,
    None gdy w danych do faktury brakuje imienia, adresu albo miasta (nie zgadujemy - zostaje w bramce)."""
    if not hub_swap_needed(o):
        return {}
    if not all((o.get("invoice_" + f) or "").strip() for f in ("fullname", "address", "city")):
        return None
    out = {"delivery_" + f: o.get("invoice_" + f) or "" for f in HUB_SWAP_FIELDS
           if (o.get("delivery_" + f) or "") != (o.get("invoice_" + f) or "")}
    out["delivery_country_code"] = (o.get("invoice_country_code") or "").strip().upper()
    return out

def hub_note(o, today):
    """Uwagi sprzedawcy + linia ze starym adresem dostawy (do ponownej wysylki). Tylko w zamowieniu, nie w logu."""
    old = ", ".join(str(o.get(k)).strip() for k in ("delivery_fullname", "delivery_company", "delivery_address",
                    "delivery_postcode", "delivery_city", "delivery_country_code") if str(o.get(k) or "").strip())
    line = (f"[robot VAT {today}] Adres dostawy zmieniony na dane kupującego (Pigu, faktura OSS: odbiorca = kupujący). "
            f"Paczka poszła do magazynu Pigu: {old}")
    admin = (o.get("admin_comments") or "").rstrip()
    return (admin + "\n" + line) if admin else line

def has_parcel(order_id):
    """Paczka z numerem nadawczym (etykieta wydrukowana) - dopiero wtedy wolno zmienic adres dostawy."""
    return any((p.get("courier_package_nr") or "").strip()
               for p in call("getOrderPackages", {"order_id": order_id}).get("packages") or [])

def target_rate(o):
    if is_firm(o):
        return None
    c = vat_country(o)
    return 23 if c == "PL" else OSS.get(c)

def is_pl_firm(o):
    """Firma z Polski: NIP bez obcego prefiksu i kraj nabywcy (lub dostawy) = PL."""
    if not is_firm(o):
        return False
    nip = re.sub(r"[^0-9A-Za-z]", "", o.get("invoice_nip") or "").upper()
    if nip[:2].isalpha() and nip[:2] != "PL":
        return False
    c = (o.get("invoice_country_code") or o.get("delivery_country_code") or "").upper()
    return c == "PL"

EU = set(OSS) | {"PL"}

def eu_firm_without_vat_id(o):
    """Firma spoza PL w UE bez numeru VAT-UE z prefiksem kraju: 0% (WDT) jest watpliwe.
    Robot tego NIE zmienia (decyzja ksiegowej) - tylko ostrzega w raporcie."""
    if not is_firm(o) or is_pl_firm(o):
        return False
    c = (o.get("invoice_country_code") or o.get("delivery_country_code") or "").upper()
    if c not in EU:
        return False
    nip = re.sub(r"[^0-9A-Za-z]", "", o.get("invoice_nip") or "").upper()
    return not (nip[:2].isalpha() and nip[:2] != "PL")

def vat_changes(o):
    """Lista (pozycja, nowa_stawka). Prywatni: stawka PL/OSS. Polska firma: tylko 0% -> 23%."""
    t = target_rate(o)
    pl_firm = t is None and is_pl_firm(o)
    out = []
    for p in (o.get("products") or []):
        if float(p["price_brutto"]) <= 0:
            continue
        cur = float(p["tax_rate"])
        if t is not None and cur != t:
            out.append((p, t))
        elif pl_firm and cur == 0:
            out.append((p, 23))
    return out

def fetch_orders(status_id, since, key="date_add", param="date_from", unconfirmed=True):
    """Pobiera WSZYSTKIE zamowienia ze statusu (getOrders zwraca max 100).
    Kolejna strona od max(data) - bez +1, zeby nie zgubic zamowien z ta sama sekunda
    na granicy stron; duplikaty usuwane po order_id."""
    out, d = {}, since
    while True:
        batch = call("getOrders", {"status_id": status_id, param: d, "get_unconfirmed_orders": unconfirmed}).get("orders", [])
        new = [x for x in batch if x["order_id"] not in out]
        for x in batch:
            out[x["order_id"]] = x
        if len(batch) < 100:
            break
        nd = max(int(x[key]) for x in batch)
        d = nd if new and nd > d else nd + 1  # zabezpieczenie przed petla
    return list(out.values())

# znaczniki OpSync: Pole 1 "[ZAIMPORTOWANE]", Pole 2 numer FS (FS/12/11/2026, tez stary format FS/1/2026)
OPSYNC_FS_RE = re.compile(r"\bFS/\d+/(\d+/)?\d{4}\b")

def taken_by_opsync(o):
    """True, jesli OpSync juz zaimportowal zamowienie do Optimy (nie wolno go zmieniac)."""
    p1 = str(o.get("extra_field_1") or "").upper()
    p2 = str(o.get("extra_field_2") or "")
    return "ZAIMPORTOWANE" in p1 or bool(OPSYNC_FS_RE.search(p2))

def fresh_order(order_id):
    """Swieze dane zamowienia tuz przed zapisem (None, jesli nie ma)."""
    for x in call("getOrders", {"order_id": order_id, "get_unconfirmed_orders": True}).get("orders", []):
        if x["order_id"] == order_id:
            return x
    return None

def still_safe(o, expected=None):
    """Ponowny odczyt przed zapisem: nadal w oczekiwanym statusie (domyslnie STATUS_ID)
    i nie zabrane przez OpSync."""
    expected = STATUS_ID if expected is None else expected
    f = fresh_order(o["order_id"])
    if f is None or int(f.get("order_status_id", expected)) != expected or taken_by_opsync(f):
        print(f"order {o['order_id']}: POMINIETO - w trakcie przebiegu zabrane przez OpSync lub zmieniony status", flush=True)
        return False
    return True

def mask(upd):
    """Do logu (repo publiczne!) tylko nazwy pol, bez danych osobowych."""
    return sorted(upd)

def _norm_name(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())

# Powtorna wysylka / wymiana: 10.12 kopia Pigu 86395041 z uwaga "PONOWNA WYSYLKA ... Bez nowej FV" przeszla przez
# bramke do "Do zafakturowania" (OpSync jej nie wystawil tylko przez blad Optimy). Te same wzorce co w watchdog.py
# (NO_FV_NOTE_RE + NO_FV_ADMIN_RE), ale tylko uwagi sprzedawcy - test pilnuje zgodnosci ze straznikiem.
NO_FV_NOTE_RE = re.compile(r"\bbez\s+nowej\s+(?:fv|faktury)\b|\bponown\w*\s+wysy[lł]k\w*", re.I)
NO_FV_ADMIN_RE = re.compile(r"\bbez\s+(?:fv|faktury)\b", re.I)

def no_new_invoice(o):
    """True: biuro w uwagach sprzedawcy napisalo, ze faktury nie bedzie (powtorna wysylka / wymiana)."""
    admin = o.get("admin_comments") or ""
    return bool(NO_FV_NOTE_RE.search(admin) or NO_FV_ADMIN_RE.search(admin))

# Amazon: VAT Calculation Service w Seller Central (sprawdzone 11.12: "Active tax calculation") - patrz wyzej
AMAZON_VCS = os.environ.get("AMAZON_VCS", "1").strip() != "0"

def amazon_vcs(o):
    """True: zamowienie Amazon, a Amazon sam wystawia fakture (VCS) - nasza FS bylaby druga."""
    return AMAZON_VCS and (o.get("order_source") or "").strip().lower() == "amazon"

def gate_status_id():
    """id statusu bramki (po nazwie GATE_STATUS_NAME) albo None, gdy bramki nie ma w Base.
    Dwa statusy o tej nazwie = blad konfiguracji (wyjatek - przebieg na czerwono)."""
    if not GATE_STATUS_NAME:
        return None
    hits = [s for s in call("getOrderStatusList", {}).get("statuses", [])
            if _norm_name(s.get("name")) == _norm_name(GATE_STATUS_NAME)]
    if len(hits) > 1:
        raise RuntimeError(f"bramka: {len(hits)} statusy o nazwie '{GATE_STATUS_NAME}' - zostaw jeden")
    if not hits:
        return None
    gid = int(hits[0]["id"])
    if gid in (STATUS_ID, MONTHLY_STATUS_ID):
        raise RuntimeError(f"bramka: status {gid} nie moze byc jednoczesnie bramka i statusem docelowym")
    return gid

def email_fix(o):
    """{'email': nowy} albo {}. Tylko usuwa spacje, gdy dopiero bez nich jest poprawny adres.
    Pusty / bez '@' / nienaprawialny - bez zmian (14.12: pusty e-mail Optima tez odrzuca), zamowienie zatrzymuje
    nabywca.doubt (EMAIL)."""
    cur = o.get("email") or ""
    fixed = re.sub(r"\s+", "", cur)
    if fixed and fixed != cur and EMAIL_RE.fullmatch(fixed):
        return {"email": fixed}
    return {}

def warn_country(o):
    if country_mismatch(o):
        inv = (o.get("invoice_country_code") or "").strip().upper()
        dlv = (o.get("delivery_country_code") or "").strip().upper()
        print(f"order {o['order_id']}: UWAGA kraj z danych do faktury {inv} inny niz kraj dostawy {dlv} - "
              f"OpSync wybiera procedure po kraju platnika, stawka idzie po kraju dostawy; FS sprawdzic", flush=True)

def describe(o, upd, mail, vat):
    """Log zmian (bez danych osobowych)."""
    if upd:
        print(f"order {o['order_id']}: brak nabywcy -> kopiuje z dostawy pola {mask(upd)}", flush=True)
    if mail:
        print(f"order {o['order_id']}: e-mail poprawiony (spacje)", flush=True)
    for p, t in vat:
        print(f"order {o['order_id']} {vat_country(o)} {p['sku']}: VAT {p['tax_rate']} -> {t}", flush=True)

def write_fixes(o, upd, mail, vat, extra=None):
    fields = dict(upd, **mail, **(extra or {}))
    if fields:
        call("setOrderFields", dict(order_id=o["order_id"], **fields))
    for p, t in vat:
        call("setOrderProductFields", {"order_id": o["order_id"], "order_product_id": p["order_product_id"], "tax_rate": t})

def run_status(status_id, since, handler, label, errors):
    """Przetwarza wszystkie zamowienia ze statusu; blad jednego zamowienia nie zatrzymuje pozostalych."""
    orders = fetch_orders(status_id, since)
    changes = 0
    for o in orders:
        try:
            changes += handler(o)
        except Exception as e:
            errors.append(o["order_id"])
            print(f"order {o['order_id']}: BLAD ({label}) {e}", flush=True)
    return orders, changes

def main():
    since = int(time.time()) - 45 * 86400
    errors = []
    orders, changes = run_status(STATUS_ID, since, process_order, "Do zafakturowania", errors)
    try:
        gid = gate_status_id()
    except Exception as e:
        gid = None
        errors.append("bramka")
        print(f"BLAD bramki: {e}", flush=True)
    if gid is None:
        print(f"bramka '{GATE_STATUS_NAME}': brak statusu w Base - wylaczona", flush=True)
    else:
        gate, gch = run_status(gid, since, lambda o: process_gate_order(o, gid), "bramka", errors)
        changes += gch
        print(f"bramka '{GATE_STATUS_NAME}' (status {gid}): zamowien {len(gate)}", flush=True)
    print(f"orders in status: {len(orders)}, lines to change: {changes}, errors: {len(errors)}, mode: {'APPLY' if APPLY else 'DRY-RUN'}")
    if errors:
        sys.exit(f"Bledy w zamowieniach: {errors}")

def process_order(o):
    if taken_by_opsync(o):
        print(f"order {o['order_id']}: POMINIETO - juz zaimportowane przez OpSync (Pole 1/2), bez zmian", flush=True)
        return 0
    if is_monthly(o):
        print(f"order {o['order_id']} -> status 'Fakturowanie zbiorcze'", flush=True)
        if APPLY and still_safe(o):
            call("setOrderStatus", {"order_id": o["order_id"], "status_id": MONTHLY_STATUS_ID})
        return 1
    upd = fill_invoice_data(o)
    mail = email_fix(o)
    if eu_firm_without_vat_id(o):
        print(f"order {o['order_id']}: UWAGA firma z UE bez numeru VAT-UE (prefiks kraju) - 0% WDT watpliwe, sprawdzic", flush=True)
    warn_country(o)
    why = nabywca.doubt(dict(o, **upd, **mail))
    if why:
        print(f"order {o['order_id']}: UWAGA ({why}) {nabywca.REASON_PL[why]} - FS sprawdzic", flush=True)
    if hub_swap_needed(o):
        print(f"order {o['order_id']}: UWAGA Pigu w 'Do zafakturowania' bez bramki - odbiorca na FS = magazyn Pigu w PL, "
              f"FS nie wyjdzie; przeniesc do bramki ('Sprawdzenie VAT')", flush=True)
    # stawka liczona z danych PRZED skopiowaniem nabywcy: firma z adresu dostawy nie ma NIP,
    # wiec dla niej poprawna jest stawka jak dla osoby prywatnej (OSS), nie WDT 0%
    vat = vat_changes(o)
    describe(o, upd, mail, vat)
    changes = (1 if upd else 0) + (1 if mail else 0) + len(vat)
    if APPLY and changes and still_safe(o):
        write_fixes(o, upd, mail, vat)
    return changes

def process_gate_order(o, gate_id):
    """Zamowienie w bramce: te same poprawki co wyzej, potem dalej - do Do zafakturowania
    (albo Fakturowanie zbiorcze). Status zmieniany dopiero po udanych zapisach poprawek."""
    oid = o["order_id"]
    if taken_by_opsync(o):
        print(f"order {oid}: bramka - POMINIETO, ma juz znacznik OpSync (Pole 1/2) - zostaje w bramce, sprawdzic recznie", flush=True)
        return 0
    if amazon_vcs(o):
        # nic nie zapisujemy: Amazon sam wystawia fakture (VCS), czekamy na decyzje ksiegowego (straznik pisze rano)
        print(f"order {oid}: bramka - ZATRZYMANE (Amazon: fakture wystawia Amazon, VAT Calculation Service) - "
              f"nie idzie do faktury", flush=True)
        return 0
    if is_monthly(o):
        print(f"order {oid}: bramka -> status 'Fakturowanie zbiorcze'", flush=True)
        if APPLY and still_safe(o, gate_id):
            call("setOrderStatus", {"order_id": oid, "status_id": MONTHLY_STATUS_ID})
        return 1
    if no_new_invoice(o):
        # nic nie zapisujemy (ani VAT, ani statusu): zamowienie czeka w bramce na decyzje biura (straznik pisze rano);
        # w logu bez tresci uwag - repo publiczne
        print(f"order {oid}: bramka - ZATRZYMANE (powtorna wysylka: w uwagach sprzedawcy 'bez nowej FV' / "
              f"'ponowna wysylka') - nie idzie do faktury", flush=True)
        return 0
    upd = fill_invoice_data(o)
    mail = email_fix(o)
    if eu_firm_without_vat_id(o):
        print(f"order {oid}: UWAGA firma z UE bez numeru VAT-UE (prefiks kraju) - 0% WDT watpliwe, sprawdzic", flush=True)
    warn_country(o)
    why = nabywca.doubt(dict(o, **upd, **mail))
    if why:
        # FS by nie wyszla albo wyszlaby na zlego nabywce - nic nie zapisujemy, zostaje w bramce (straznik zglosi z powodem)
        print(f"order {oid}: bramka - ZATRZYMANE ({why}): {nabywca.REASON_PL[why]} - poprawic dane zamowienia", flush=True)
        return 0
    swap = hub_swap_fields(o)
    if swap is None:
        print(f"order {oid}: bramka - ZATRZYMANE (Pigu: w danych do faktury brak imienia, adresu albo miasta kupujacego - "
              f"odbiorca na FS bylby magazynem Pigu w PL i FS nie wyjdzie) - uzupelnic dane do faktury", flush=True)
        return 0
    if swap and not has_parcel(oid):
        print(f"order {oid}: bramka - ZATRZYMANE (Pigu: paczka bez numeru - adres magazynu Pigu jeszcze potrzebny do "
              f"wysylki; po nadaniu robot sam wpisze kupujacego jako odbiorce i pusci do faktury)", flush=True)
        return 0
    vat = vat_changes(o)
    describe(o, upd, mail, vat)
    if swap:
        print(f"order {oid}: Pigu - adres dostawy = dane kupujacego (kraj {swap['delivery_country_code']}), "
              f"stary adres w uwagach sprzedawcy", flush=True)
    print(f"order {oid}: bramka -> status 'Do zafakturowania'", flush=True)
    if APPLY and still_safe(o, gate_id):
        extra = dict(swap, admin_comments=hub_note(o, time.strftime("%d.%m.%Y"))) if swap else None
        write_fixes(o, upd, mail, vat, extra)
        call("setOrderStatus", {"order_id": oid, "status_id": STATUS_ID})
    return (1 if upd else 0) + (1 if mail else 0) + len(vat) + (1 if swap else 0) + 1

if __name__ == "__main__":
    main()
