#!/usr/bin/env python3
"""Robot MAX: straznik (watchdog). Tylko odczyt Base API i GitHub API.

Sprawdza, czy stany i faktury nie zepsuly sie po cichu:
  1. ostatni udany przebieg keep-stock starszy niz 4 h
  2. ostatni udany przebieg fix-vat starszy niz 30 min
  3. stan produktu lub wariantu w Base < 50
  4. zamowienie w "Do zafakturowania" (166441) dluzej niz 1 h (+ czy e-mail ma "@")
  5. FS w Pole dodatkowe 2 bez PDF (faktura zewnetrzna) dluzej niz 2 h; kopie zamowien ("Stworz kopie")
     z cudzym numerem FS w Pole 2 ida do osobnej sekcji: ten sam numer FS w starszym zamowieniu albo
     FS z miesiaca wczesniejszego niz data dodania zamowienia (wlasna FS tak nie powstaje); kopia za 0 zl
     albo z uwaga sprzedawcy "bez nowej FV" / "ponowna wysylka" nie jest zglaszana (wymiana, 11.12).
     Okno: zamowienia od FS_CHECK_SINCE (start OpSync, 01.11.2026; najwyzej FS_CHECK_MAX_DAYS dni wstecz) -
     przy oknie LOOKBACK_DAYS (14 dni) nierozwiazana FS / kopia znikala z listy po 2 tygodniach (19.12).
  6. oplacone zamowienie w "Nowe" (37713) dluzej niz 24 h (lista dla Swiata)
  6a. magazyn trzyma zamowienie dluzej niz norma: pole WH_ALARM_FIELD_NAME ("Magazyn – alarm", wpisuje robot
     statusow magazynu: "⚠ N dni rob. – etap") niepuste - lista poranna dla Swiata/biura (21.12, 87688020: alarm
     byl 4 dni w karcie zamowienia, a nikt go nie widzial). Brak pola w Base = kontrola wylaczona.
  7. zamowienie w "Niezafakturowane" (177003, OpSync MarkFailedOrders - Optima nie wystawila FS), kazde
     (przyczyna jest w karcie zamowienia, w polu "Błąd faktury" - do logu NIE idzie, repo publiczne).
     Powtorna wysylka / wymiana (uwagi "bez nowej FV" / "ponowna wysylka" albo inne zamowienie z tym samym
     numerem z serwisu ma juz FS) - osobna sekcja "faktura NIE potrzebna, przycisku nie naciskac" (10.12).
     Blad kursu waluty (w polu "Błąd faktury (Optima)" jest UstalKursWaluty / brak notowania kursu - w Optima
     nie ma kursu NBP, zadna FS w walucie nie wyjdzie) - osobna sekcja PILNA, od razu w mailu (11.12).
     Przyczyna sprawdzona 11.12 (87059751): Optima pobiera kursy NBP tylko przy logowaniu do programu
     (parametr "Automatycznie pobieraj kursy walut" jest wlaczony), OpSync ich nie pobiera - wystarczy
     wejsc do Optimy, "Koniec pracy" i nacisnac przycisk faktury.
     Tresc bledu nie idzie do logu - tylko numer zamowienia.
  8. robot statusow magazynu (status-magazynu.yml): ostatni udany przebieg z zapisem (apply=1) starszy niz 2 h
     albo 2 ostatnie przebiegi z bledem (np. STOP). Wylaczenie pilnowania: zmienna repozytorium
     WATCH_STATUS_ROBOT=0 (np. gdy robot zostal wylaczony celowo w cron-job.org).
  9. bramka VAT (status GATE_STATUS_NAME, domyslnie "Sprawdzenie VAT", szukany po nazwie): zamowienie wisi
     w niej dluzej niz 40 min (robot VAT nie przepuscil go do "Do zafakturowania" - bez tego nie bedzie FS).
     Brak takiego statusu w Base = bramka wylaczona, nic nie sprawdzamy. Powtorna wysylka / wymiana (uwaga
     sprzedawcy "bez nowej FV" / "ponowna wysylka", robot VAT celowo jej nie przepuszcza, 11.12) - osobna
     sekcja poranna "faktura NIE potrzebna". Zamowienie Amazon (robot VAT trzyma je w bramce, bo Amazon sam
     wystawia fakture - VAT Calculation Service, 11.12; AMAZON_VCS=0 po wylaczeniu VCS) - osobna sekcja poranna.
  10. faktura nie doszla do Kaufland / Pigu / Allegro (Allegro od 19.12): Base przekazuje PDF z Optimy do zrodla zamowienia regulami
     "Wgrano plik z faktura (API)" -> "Przekaz fakture do zrodla zamowienia", ale przez API nie widac, czy sie
     udalo. Znacznik: pole dodatkowe MP_FIELD_NAME ("Faktura w serwisie"), ktore regula Base na zdarzenie
     "Przekazano fakture do zrodla zamowienia" ustawia na "tak" (albo biuro recznie po wgraniu PDF w kabinecie).
     Alarm: zamowienie z MP_SOURCES, PDF Optimy wgrany po MP_SINCE i dawniej niz MP_MAX_AGE (6 h), pole puste.
     Allegro (MP_WANT_INVOICE_SOURCES): tylko zamowienia, w ktorych kupujacy poprosil o fakture (want_invoice=1) -
     bez tego Allegro faktury nie przyjmuje (20.12: przekazanie udane dla 87685158 i 86365934 z prosba o FV,
     nieudane dla 86141319 i 88012187 bez prosby), wiec alarm bylby falszywy na zawsze.
     Brak pola w Base albo brak MP_SINCE = kontrola wylaczona (nic nie sprawdzamy, jak bramka VAT).
  11. robot "Shopify 100" (shop-stock.yml, startuje po kazdym przebiegu robota W2S): ostatni udany przebieg
     z zapisem (apply=1) starszy niz 2 h albo 2 ostatnie przebiegi z bledem. Wylaczenie: WATCH_SHOP_STOCK=0.
  12. zamowienie u kuriera / doreczone bez faktury (statusy NO_FV_STATUS_NAMES, szukane po nazwie): bez FS
     w Pole 2, wartosc > 0, nie partner (jak fix_vat.is_monthly), nie Amazon (VCS), bez uwagi "bez nowej FV" /
     "ponowna wysylka", w statusie dluzej niz NO_FV_MIN_AGE. Przyczyny z 19.12: kod rabatowy / pomocnika
     w Pole 1 (np. 86609071) - regula Base "FS po paczce" wymaga pustego Pole 1; brak paczki w Base
     (etykieta poza Base, 87489366) - regula nie startuje. W logu: numer, status, wiek i - tylko gdy Pole 1
     wyglada na kod (WIELKIE litery/cyfry) - ten kod; inna tresc Pole 1 = "pomocnik w Pole 1" (repo publiczne).
  13. nowy sposob platnosci w zamowieniach, ktorego nie ma w OpSync (Konfiguracja -> Zamowienia (2) -> Mapowanie
     form platnosci): FS dostaje wtedy forme domyslna "przelew", a od 22.12 na FS firmy z "przelew" jest tez numer
     konta - klient, ktory zaplacil online albo kurierowi, moglby zaplacic drugi raz. Lista znanych sposobow:
     PAY_METHODS_KNOWN (taka sama jak w OpSync) + zmienna PAY_METHODS_EXTRA (po srednikach); pusty sposob
     (Pigu) nie jest zglaszany. Wylaczenie: WATCH_PAY_METHODS=0.

Pilne (kazdy przebieg): roboty nie startuja / padaja (w tym robot statusow), stan < 50, zamowienie wisi
w bramce VAT bez powodu (9), blad samego straznika.
Poranne (4, 5, 6, 7, 10, 12, 13 oraz z 9: powtorki, Amazon i - od 14.12 - zatrzymane z powodem w danych zamowienia:
NIP w dostawie, kurier, e-mail, pozycja bez SKU): do e-maila tylko w przebiegu 09:00-11:59 czasu warszawskiego,
w pozostalych tylko log.
Jesli jest co wyslac: jeden e-mail na przebieg (SEND_MAIL=1) i kod wyjscia 1 (czerwony przebieg).
Tylko poranne poza oknem porannym: log, kod 0.
Wszystko w porzadku: brak e-maila, kod 0.
W logu i w e-mailu tylko numery zamowien, SKU i ID - bez imion, adresow i e-maili klientow (repo publiczne).
"""
import os, re, sys, json, time, calendar, smtplib, urllib.request, urllib.parse
from email.message import EmailMessage
import nabywca
from email.utils import formatdate
from datetime import datetime
from zoneinfo import ZoneInfo

BASE_URL = "https://api.baselinker.com/connector.php"
GH_API = "https://api.github.com"

STATUS_DO_ZAF = 166441
STATUS_NOWE = 37713
STATUS_NIEZAF = int(os.environ.get("STATUS_NIEZAF", "177003") or 177003)   # Niezafakturowane

KEEP_STOCK_MAX_AGE = 4 * 3600
# Ktory robot pilnuje stanow: "keep-stock" (stare "Stany 100") albo "w2s-stock" (prawdziwe stany z W2S).
# Przelaczenie bez commita: zmienna repozytorium STOCK_ROBOT (Settings -> Variables), patrz watchdog.yml.
STOCK_ROBOT = os.environ.get("STOCK_ROBOT", "w2s-stock").strip() or "w2s-stock"
W2S_STOCK_MAX_AGE = int(os.environ.get("W2S_STOCK_MAX_AGE", str(2 * 3600)))
FIX_VAT_MAX_AGE = 30 * 60
# Robot statusow magazynu (cron-job.org co 30 min, :15/:45) - alarm, gdy nie bylo udanego zapisu przez 2 h.
STATUS_ROBOT_MAX_AGE = int(os.environ.get("STATUS_ROBOT_MAX_AGE", str(2 * 3600)))
WATCH_STATUS_ROBOT = (os.environ.get("WATCH_STATUS_ROBOT", "1").strip() or "1") != "0"
# Robot "Shopify 100" (shop-stock.yml) startuje sam po kazdym przebiegu robota W2S (co 30 min) - alarm, gdy
# nie bylo udanego zapisu (apply=1) przez 2 h. Wylaczenie pilnowania: zmienna repozytorium WATCH_SHOP_STOCK=0.
SHOP_STOCK_MAX_AGE = int(os.environ.get("SHOP_STOCK_MAX_AGE", str(2 * 3600)))
WATCH_SHOP_STOCK = (os.environ.get("WATCH_SHOP_STOCK", "1").strip() or "1") != "0"
STOCK_MIN = int(os.environ.get("STOCK_MIN", "50"))
DO_ZAF_MAX_AGE = 3600
# bramka VAT (fix_vat.py): status szukany po nazwie; zamowienie dluzej niz GATE_MAX_AGE = nie idzie do faktury
GATE_STATUS_NAME = os.environ.get("GATE_STATUS_NAME", "Sprawdzenie VAT").strip()
GATE_MAX_AGE = int(os.environ.get("GATE_MAX_AGE", str(40 * 60)))
FS_NO_PDF_MAX_AGE = 2 * 3600
WDT_NOTE = "; ⚠ фирма ЕС без VAT-UE, а НДС 0% — проверить в VIES"
NOWE_MAX_AGE = 24 * 3600
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "14"))
# Powtorna wysylka / wymiana w "Niezafakturowane": szukamy innego zamowienia z tym samym numerem z serwisu
# i z FS w Pole 2 (oryginal bywa starszy niz LOOKBACK_DAYS).
REPEAT_LOOKBACK_DAYS = int(os.environ.get("REPEAT_LOOKBACK_DAYS", "60"))
# Pomocnik biura pisze w uwagach powtorki "PONOWNA WYSYLKA ... Bez nowej FV" (86395041, 10.12).
NO_FV_NOTE_RE = re.compile(r"\bbez\s+nowej\s+(?:fv|faktury)\b|\bponown\w*\s+wysy[lł]k\w*", re.I)
NO_FV_ADMIN_RE = re.compile(r"\bbez\s+(?:fv|faktury)\b", re.I)    # tylko w uwagach sprzedawcy
URGENT, MORNING = "urgent", "morning"
MORNING_HOURS = range(9, 12)  # 09:00-11:59 Europe/Warsaw
FS_RE = re.compile(r"^\s*FS/\d+/\d+/\d{4}\s*$")
FS_NUM_RE = re.compile(r"^\s*FS/\d+/(\d+)/(\d{4})\s*$")
# Kontrola 10: faktura do Kaufland / Pigu (pole-znacznik ustawiane regula Base).
MP_FIELD_NAME = os.environ.get("MP_FIELD_NAME", "Faktura w serwisie").strip()
WH_ALARM_FIELD_NAME = os.environ.get("WH_ALARM_FIELD_NAME", "Magazyn – alarm").strip()
WH_ALARM_DAYS = int(os.environ.get("WH_ALARM_DAYS", "45"))      # okno zamowien (jak robot statusow, DAYS=45)
# Kontrola 7: blad OpSync zapisany w polu dodatkowym zamowienia. Kurs waluty: OpSync nie ustalil kursu
# (UstalKursWaluty) - w Optima brak notowania NBP na dany dzien, FS w EUR/CZK/... nie wychodza (11.12, elna-baltics).
INVOICE_ERR_FIELD_NAME = os.environ.get("INVOICE_ERR_FIELD_NAME", "Błąd faktury (Optima)").strip()
RATE_ERR_RE = re.compile(r"UstalKursWaluty|notowani\w* kursu|kurs\w* walut", re.I)
MP_SOURCES = tuple(x.strip().lower() for x in
                   os.environ.get("MP_SOURCES", "kauflandpl,kauflandde,kauflandcz,kauflandsk,pigu,allegro").split(",")
                   if x.strip())
MP_MAX_AGE = int(os.environ.get("MP_MAX_AGE", str(6 * 3600)))
# Zrodla, w ktorych serwis przyjmuje fakture tylko, gdy kupujacy o nia poprosil (Base: want_invoice = "1").
MP_WANT_INVOICE_SOURCES = tuple(x.strip().lower() for x in
                                os.environ.get("MP_WANT_INVOICE_SOURCES", "allegro").split(",") if x.strip())
MP_SOURCE_RU = {"kauflandpl": "Kaufland PL", "kauflandde": "Kaufland DE", "kauflandcz": "Kaufland CZ",
                "kauflandsk": "Kaufland SK", "pigu": "Pigu", "allegro": "Allegro"}


def parse_since(v):
    """MP_SINCE: unix (cyfry) albo "RRRR-MM-DD GG:MM" czasu warszawskiego; puste/0/zle = None (kontrola wylaczona)."""
    v = (v or "").strip()
    if not v or v == "0":
        return None
    if v.isdigit():
        return int(v)
    try:
        return int(datetime.strptime(v, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Europe/Warsaw")).timestamp())
    except ValueError:
        return None


MP_SINCE = parse_since(os.environ.get("MP_SINCE", ""))
# Kontrola 5 (FS bez PDF i kopie): okno od startu OpSync, nie tylko LOOKBACK_DAYS (19.12: FS/40/12 i kopia
# 85026974 bez wlasnej FS po 14 dniach znikaly z listy, choc nikt ich nie naprawil).
FS_CHECK_SINCE = parse_since(os.environ.get("FS_CHECK_SINCE", "2026-11-01 00:00"))
FS_CHECK_MAX_DAYS = int(os.environ.get("FS_CHECK_MAX_DAYS", "120"))


def fs_check_since(now):
    """Poczatek okna kontroli 5: wczesniejszy z (FS_CHECK_SINCE, now - LOOKBACK_DAYS), ale nie dawniej niz
    FS_CHECK_MAX_DAYS dni. Bez FS_CHECK_SINCE (puste/0) - jak dawniej, LOOKBACK_DAYS."""
    rolling = now - LOOKBACK_DAYS * 86400
    if FS_CHECK_SINCE is None:
        return rolling
    return max(min(FS_CHECK_SINCE, rolling), now - FS_CHECK_MAX_DAYS * 86400)


# Kontrola 12: u kuriera / doreczone bez faktury (statusy robota statusow magazynu, szukane po nazwie).
NO_FV_STATUS_NAMES = tuple(x.strip() for x in
                           os.environ.get("NO_FV_STATUS_NAMES", "U kuriera – bez faktury|Doręczone – bez faktury")
                           .split("|") if x.strip())
NO_FV_MIN_AGE = int(os.environ.get("NO_FV_MIN_AGE", str(2 * 3600)))
# jak fix_vat.MONTHLY_KEYS / OWN_EMAILS (test pilnuje zgodnosci): partner = faktura zbiorcza, nie FS na zamowienie
# 13 (22.12): sposoby platnosci, ktore OpSync ma w "Mapowanie form platnosci" (pisownia dokladnie jak w Base)
PAY_METHODS_KNOWN = frozenset((
    "Przelew", "Allegro Finance", "PayU GPO", "Stripe Card Payments", "Cash on Delivery (COD)", "paypal", "Amazon",
    "PayU-Allegro Finance", "PayU - Allegro Finance", "Płatność przy odbiorze", "Apple Pay", "Viva.com Smart Checkout",
    "PayU", "Allegro (opłacone)", "shopify_payments", "PayU GPO — BLIK", "PayU GPO – BLIK", "Płatność z góry",
    "Pobranie", "COD"))
PAY_METHODS_EXTRA = frozenset(x.strip() for x in os.environ.get("PAY_METHODS_EXTRA", "").split(";") if x.strip())
WATCH_PAY_METHODS = (os.environ.get("WATCH_PAY_METHODS", "1").strip() or "1") != "0"

PARTNER_KEYS = ("nalokalu", "egrzejniki", "grzejniki.pl", "patroniak", "gardhill", "hill ceramic")
OWN_EMAILS = ("grzejniki.max@gmail.com",)
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,19}$")


def env_ids(name):
    return {int(x) for x in re.findall(r"\d+", os.environ.get(name, ""))}


# ---------- API (tylko odczyt) ----------

RETRIES = 3          # proby na kazde zapytanie do Base / GitHub
RETRY_PAUSE = 10     # sekund miedzy probami


def with_retry(label, fn):
    """Do RETRIES prob z przerwa RETRY_PAUSE s (chwilowy blad sieci = nie alarm).
    Dopiero po ostatniej nieudanej probie wyjatek idzie dalej."""
    for attempt in range(1, RETRIES + 1):
        try:
            return fn()
        except Exception as e:
            if attempt == RETRIES:
                raise
            print(f"[retry] {label}: proba {attempt}/{RETRIES} nieudana ({type(e).__name__}), ponawiam za {RETRY_PAUSE} s")
            time.sleep(RETRY_PAUSE)


def bl(method, params):
    if not method.startswith("get"):  # straznik nigdy nic nie zapisuje
        raise RuntimeError(f"zablokowano metode zapisu: {method}")
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()

    def once():
        req = urllib.request.Request(BASE_URL, data=data, headers={"X-BLToken": os.environ["BLT"]})
        r = json.load(urllib.request.urlopen(req, timeout=60))
        if r.get("status") != "SUCCESS":
            raise RuntimeError(f"Base {method}: {r.get('error_code')} {r.get('error_message')}")
        return r
    return with_retry(f"Base {method}", once)


def gh(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "max-robot-watchdog"}
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"

    def once():
        req = urllib.request.Request(GH_API + path, headers=headers)  # tylko GET
        return json.load(urllib.request.urlopen(req, timeout=30))
    return with_retry("GitHub " + path.split("?")[0].rsplit("/", 2)[-2], once)


# ---------- pobieranie danych ----------

RUNS_PAGE = 30   # fix-vat co 10 min -> 5 h historii, w2s co 30 min -> 15 h


def recent_runs(repo, workflow):
    """Ostatnie przebiegi workflow, od najnowszego.
    BEZ filtra status=/branch= w zapytaniu: 02.12 GitHub oddawal filtrowana liste z opoznieniem ponad 1 h
    (status=success pokazywal 17:04 UTC, a udane przebiegi byly o 18:14) i straznik wyslal falszywy alarm
    "Robot NDS nie startuje". Lista bez filtra jest aktualna - filtrujemy u siebie."""
    r = gh(f"/repos/{repo}/actions/workflows/{workflow}/runs?per_page={RUNS_PAGE}")
    return r.get("workflow_runs") or []


def last_success_time(repo, workflow, skip_title=None):
    """Czas zakonczenia ostatniego udanego przebiegu workflow (unix) albo None.
    skip_title: przebiegi z tym tekstem w nazwie nie licza sie (np. "apply=0" = robot nic nie zapisal)."""
    runs = [x for x in recent_runs(repo, workflow)
            if x.get("status") == "completed" and x.get("conclusion") == "success"
            and not (skip_title and skip_title in (x.get("display_title") or ""))]
    if not runs:
        return None
    ts = runs[0].get("updated_at") or runs[0].get("created_at")
    return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))


def last_conclusions(repo, workflow, n=2):
    """Wyniki (conclusion) n ostatnich zakonczonych przebiegow workflow, od najnowszego."""
    runs = [x for x in recent_runs(repo, workflow) if x.get("status") == "completed"]
    return [x.get("conclusion") for x in runs][:n]


def check_failed_in_row(name, conclusions, n=2):
    """Alarm, gdy n ostatnich zakonczonych przebiegow to bledy (nie czekamy na limit wieku)."""
    if len(conclusions) >= n and all(c in ("failure", "timed_out") for c in conclusions[:n]):
        return [f"{name}: {n} последних запуска подряд завершились ошибкой"]
    return []


def fetch_stock(inventory_id):
    out, page = {}, 1
    while True:
        r = bl("getInventoryProductsStock", {"inventory_id": inventory_id, "page": page})
        prods = r.get("products") or {}
        out.update(prods)
        if len(prods) < 1000:
            return out
        page += 1


def fetch_skus(inventory_id, product_ids):
    """SKU produktow i wariantow (tylko dla tych z problemem)."""
    skus = {}
    ids = sorted({int(p) for p in product_ids})
    for i in range(0, len(ids), 100):
        r = bl("getInventoryProductsData", {"inventory_id": inventory_id, "products": ids[i:i + 100]})
        for pid, p in (r.get("products") or {}).items():
            skus[str(pid)] = p.get("sku") or ""
            for vid, v in (p.get("variants") or {}).items():
                skus[str(vid)] = v.get("sku") or ""
    return skus


def fetch_orders(params, key):
    """Wszystkie zamowienia (getOrders zwraca max 100), bez gubienia tej samej sekundy na granicy."""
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


def fetch_external_invoices(since):
    """{order_id: (numer FS, date_add faktury)} - zamowienia, do ktorych wgrano PDF z Optimy
    (faktura z external_invoice_number)."""
    out, last = {}, None
    while True:
        p = {"date_from": since, "get_external_invoices": True}
        if last:
            p["id_from"] = last
        inv = bl("getInvoices", p).get("invoices", [])
        for x in inv:
            num = (x.get("external_invoice_number") or "").strip()
            if num:
                out[int(x["order_id"])] = (num, int(x.get("date_add") or 0))
        if len(inv) < 100:
            return out
        nl = max(int(x["invoice_id"]) for x in inv) + 1
        if last and nl <= last:
            return out
        last = nl


def fetch_external_invoice_orders(since):
    """order_id zamowien, do ktorych wgrano PDF z Optimy (faktura z external_invoice_number)."""
    return set(fetch_external_invoices(since))


# ---------- sprawdzenia (czyste funkcje, testowane bez sieci) ----------

def order_total(o):
    return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", []))
                 + float(o.get("delivery_price") or 0), 2)


def hours(sec):
    return f"{sec / 3600:.1f} ч"


def check_run_age(name, finished_at, max_age, now):
    if finished_at is None:
        return [f"{name}: нет ни одного успешного запуска"]
    age = now - finished_at
    if age > max_age:
        return [f"{name}: последний успешный запуск {hours(age)} назад (норма до {hours(max_age)})"]
    return []


def check_stock(stock, minimum):
    """stock: wynik getInventoryProductsStock. Produkt z wariantami - sprawdzamy warianty
    (stan rodzica to suma wariantow). Zwraca liste (id, id_rodzica albo None, stan) ponizej minimum."""
    bad = []
    for pid, s in sorted(stock.items(), key=lambda kv: int(kv[0])):
        variants = s.get("variants") or {}
        if variants:
            for vid, vs in sorted(variants.items(), key=lambda kv: int(kv[0])):
                q = sum(float(v) for v in (vs or {}).values())
                if q < minimum:
                    bad.append((int(vid), int(pid), q))
        else:
            q = sum(float(v) for v in (s.get("stock") or {}).values())
            if q < minimum:
                bad.append((int(pid), None, q))
    return bad


def format_stock(bad, skus):
    out = []
    for iid, parent, q in bad:
        where = f"вариант {iid} товара {parent}" if parent else f"товар {iid}"
        out.append(f"{skus.get(str(iid)) or 'без SKU'} — {where}: {q:g} шт")
    return out


def check_do_zaf(orders, now, max_age=DO_ZAF_MAX_AGE):
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        if o.get("order_status_id") not in (None, STATUS_DO_ZAF):
            continue
        age = now - int(o.get("date_in_status") or now)
        if age > max_age:
            out.append((o["order_id"], age, "@" in (o.get("email") or "")))
    return out


def _norm_name(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def gate_status_id():
    """id statusu bramki VAT po nazwie albo None (brak statusu = bramka wylaczona)."""
    if not GATE_STATUS_NAME:
        return None
    hits = [s for s in bl("getOrderStatusList", {}).get("statuses", [])
            if _norm_name(s.get("name")) == _norm_name(GATE_STATUS_NAME)]
    if len(hits) > 1:
        raise RuntimeError(f"{len(hits)} statusy o nazwie '{GATE_STATUS_NAME}'")
    return int(hits[0]["id"]) if hits else None


def invoice_err_field_id():
    """id pola dodatkowego z bledem OpSync (INVOICE_ERR_FIELD_NAME) po nazwie (str) albo None."""
    if not INVOICE_ERR_FIELD_NAME:
        return None
    hits = [f for f in bl("getOrderExtraFields", {}).get("extra_fields", [])
            if _norm_name(f.get("name")) == _norm_name(INVOICE_ERR_FIELD_NAME)]
    if len(hits) > 1:
        raise RuntimeError(f"{len(hits)} pola dodatkowe o nazwie '{INVOICE_ERR_FIELD_NAME}'")
    return str(hits[0].get("extra_field_id") or hits[0].get("id")) if hits else None


def rate_error(o, field_id):
    """True, gdy OpSync nie ustalil kursu waluty (brak kursu NBP w Optima). Tresci pola nie zwracamy."""
    if not field_id:
        return False
    txt = str((o.get("custom_extra_fields") or {}).get(str(field_id)) or "")
    return bool(RATE_ERR_RE.search(txt))


# Rodzaj bledu OpSync z pola "Błąd faktury (Optima)" (14.12) -> krotka podpowiedz w porannym raporcie.
# Tresci pola nigdy nie wypisujemy (bywaja w niej dane klienta), tylko rodzaj.
ERR_KINDS = (
    ("STAWKA", re.compile(r"Nieznana stawka VAT", re.I)),
    ("BEZ_SKU", re.compile(r"Pusty symbol produktu", re.I)),
    ("EMAIL", re.compile(r"adres\w* e-?mail|e-?mail\w*\s+jest nieprawid", re.I)),
)
ERR_HINT_RU = {
    "STAWKA_PIGU": "Pigu: получателем на FS был склад Pigu в PL, а ставка страны покупателя — с 14.12 робот НДС сам "
                   "ставит покупателя получателем: нажать «Wystaw fakturę (Optima)»",
    "STAWKA": "ставка VAT не подходит к стране получателя (адрес доставки) — проверить страну доставки и ставку",
    "BEZ_SKU": "у товара нет SKU — в заказе заменить товар на вариант из каталога (с SKU) и нажать «Wystaw fakturę (Optima)»",
    "EMAIL": "в E-mail нет адреса — вписать e-mail клиента (пустое поле Optima тоже не принимает) и нажать "
             "«Wystaw fakturę (Optima)»",
}


def err_kind(o, field_id):
    """Klucz ERR_HINT_RU dla znanego bledu OpSync albo '' (nieznany / brak pola). Tresci pola nie zwracamy."""
    if not field_id:
        return ""
    txt = str((o.get("custom_extra_fields") or {}).get(str(field_id)) or "")
    for kind, rx in ERR_KINDS:
        if rx.search(txt):
            if kind == "STAWKA" and (o.get("order_source") or "").strip().lower() == "pigu":
                return "STAWKA_PIGU"
            return kind
    return ""


def mp_field_id():
    """id pola dodatkowego MP_FIELD_NAME po nazwie (str) albo None (brak pola = kontrola 10 wylaczona)."""
    if not MP_FIELD_NAME:
        return None
    hits = [f for f in bl("getOrderExtraFields", {}).get("extra_fields", [])
            if _norm_name(f.get("name")) == _norm_name(MP_FIELD_NAME)]
    if len(hits) > 1:
        raise RuntimeError(f"{len(hits)} pola dodatkowe o nazwie '{MP_FIELD_NAME}'")
    return str(hits[0].get("extra_field_id") or hits[0].get("id")) if hits else None


def wh_alarm_field_id():
    """id pola WH_ALARM_FIELD_NAME ("Magazyn – alarm") po nazwie (str) albo None (brak pola = kontrola 6a wylaczona)."""
    if not WH_ALARM_FIELD_NAME:
        return None
    hits = [f for f in bl("getOrderExtraFields", {}).get("extra_fields", [])
            if _norm_name(f.get("name")) == _norm_name(WH_ALARM_FIELD_NAME)]
    if len(hits) > 1:
        raise RuntimeError(f"{len(hits)} pola dodatkowe o nazwie '{WH_ALARM_FIELD_NAME}'")
    return str(hits[0].get("extra_field_id") or hits[0].get("id")) if hits else None


def status_names():
    """{id statusu: nazwa} wszystkich statusow zamowien Base."""
    return {int(st["id"]): st.get("name") or str(st["id"])
            for st in bl("getOrderStatusList", {}).get("statuses", []) if st.get("id") is not None}


def check_wh_alarm(orders, field_id, names=None):
    """[(id, tekst alarmu, nazwa statusu)] - zamowienia z niepustym polem "Magazyn – alarm", najdluzej stojace
    pierwsze. Tekst pola pisze robot statusow magazynu ("⚠ N dni rob. – etap") - bez danych osobowych."""
    names = names or {}
    out = []
    for o in orders:
        txt = str((o.get("custom_extra_fields") or {}).get(str(field_id)) or "").strip()
        if not txt:
            continue
        sid = o.get("order_status_id")
        out.append((o["order_id"], txt, names.get(int(sid), str(sid)) if sid is not None else "?"))

    def days(row):
        m = re.search(r"(\d+)", row[1])
        return int(m.group(1)) if m else 0
    return sorted(out, key=lambda r: (-days(r), r[0]))


def pay_method_label(name):
    """Nazwa sposobu platnosci do logu. Pole wypelnia tez biuro recznie, a repo jest publiczne: dlugi wpis,
    e-mail albo ciag cyfr (telefon, konto) nie idzie do logu."""
    return "(ręczny wpis)" if len(name) > 40 or "@" in name or re.search(r"\d{4,}", name) else name


def check_pay_methods(orders, known=None):
    """[(sposob platnosci, ile zamowien, numer najnowszego)] - sposoby spoza mapowania OpSync, najczestsze pierwsze."""
    known = PAY_METHODS_KNOWN | PAY_METHODS_EXTRA if known is None else known
    hits = {}
    for o in orders:
        name = str(o.get("payment_method") or "").strip()
        if name and name not in known:
            hits.setdefault(pay_method_label(name), []).append(o["order_id"])
    return sorted(((n, len(ids), max(ids)) for n, ids in hits.items()), key=lambda r: (-r[1], r[0]))


def check_mp_invoice(orders, invoices, field_id, now, since, sources=None, max_age=None):
    """Zamowienia z Kaufland / Pigu, w ktorych PDF Optimy wgrano po `since` i dawniej niz max_age,
    a pole-znacznik (Base: "Przekazano fakture do zrodla zamowienia") jest puste.
    Zwraca [(id, zrodlo, numer FS, wiek)]. Wiek liczony od date_add faktury (OpSync dodaje fakture razem z PDF)."""
    sources = MP_SOURCES if sources is None else sources
    max_age = MP_MAX_AGE if max_age is None else max_age
    by_id = {o["order_id"]: o for o in orders}
    out = []
    for oid in sorted(invoices):
        num, added = invoices[oid]
        o = by_id.get(oid)
        if not o or not added or added < since:
            continue
        src = str(o.get("order_source") or "").lower()
        if src not in sources:
            continue
        if src in MP_WANT_INVOICE_SOURCES and str(o.get("want_invoice") or "0").strip() != "1":
            continue                                   # Allegro: kupujacy nie prosil o FV - serwis jej nie przyjmie
        mark = str((o.get("custom_extra_fields") or {}).get(str(field_id)) or "").strip()
        if mark:
            continue
        age = now - added
        if age > max_age:
            out.append((oid, src, num, age))
    return out


def check_gate(orders, gate_id, now, max_age=GATE_MAX_AGE):
    """Zamowienia w bramce VAT dluzej niz max_age: (id, wiek w statusie)."""
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        if o.get("order_status_id") not in (None, gate_id):
            continue
        age = now - int(o.get("date_in_status") or now)
        if age > max_age:
            out.append((o["order_id"], age))
    return out


def no_invoice_reason(o, fs_by_ext=None):
    """Powtorna wysylka / wymiana bez nowej faktury -> krotki powod (BEZ danych klienta i tresci uwag), inaczej None.
    1) w uwagach: "bez nowej FV", "ponowna wysylka" (albo "bez FV"/"bez faktury" w uwagach sprzedawcy);
    2) inne zamowienie z tego samego zrodla i z tym samym numerem z serwisu ma juz FS w Pole 2."""
    admin, user = o.get("admin_comments") or "", o.get("user_comments") or ""
    if NO_FV_NOTE_RE.search(admin) or NO_FV_NOTE_RE.search(user) or NO_FV_ADMIN_RE.search(admin):
        return "в заметке заказа «bez nowej FV» / «ponowna wysyłka»"
    ext = str(o.get("external_order_id") or "").strip()
    if ext and fs_by_ext:
        key = (str(o.get("order_source_id") or ""), ext)
        other = sorted((oid, fs) for oid, fs in fs_by_ext.get(key, ()) if oid != o["order_id"])
        if other:
            return f"у заказа {other[0][0]} с тем же номером с площадки уже есть {other[0][1]}"
    return None


# Amazon VCS - jak fix_vat.amazon_vcs (test pilnuje zgodnosci): robot NDS trzyma takie zamowienie w bramce
AMAZON_VCS = os.environ.get("AMAZON_VCS", "1").strip() != "0"


def gate_amazon(o):
    return AMAZON_VCS and (o.get("order_source") or "").strip().lower() == "amazon"


def gate_no_fv(o):
    """Kopia fix_vat.no_new_invoice (test pilnuje zgodnosci): uwaga SPRZEDAWCY "bez nowej FV" / "bez FV" /
    "ponowna wysylka" - robot VAT takiego zamowienia nie przepuszcza z bramki do faktury (11.12)."""
    admin = o.get("admin_comments") or ""
    return bool(NO_FV_NOTE_RE.search(admin) or NO_FV_ADMIN_RE.search(admin))


def fs_by_external_id(orders):
    """{(order_source_id, external_order_id): [(order_id, FS)]} dla zamowien z FS w Pole 2."""
    out = {}
    for x in orders:
        fs, ext = (x.get("extra_field_2") or "").strip(), str(x.get("external_order_id") or "").strip()
        if ext and FS_RE.match(fs):
            out.setdefault((str(x.get("order_source_id") or ""), ext), []).append((x["order_id"], fs.strip()))
    return out


def check_niezaf(orders, now, fs_by_ext=None, err_field=None):
    """Kazde zamowienie w "Niezafakturowane" (OpSync nie wystawil FS):
    (id, wiek w statusie, czy e-mail ma @, powod "nie wystawiac" albo None, blad kursu waluty True/False,
    rodzaj znanego bledu - klucz ERR_HINT_RU albo '')."""
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        if o.get("order_status_id") not in (None, STATUS_NIEZAF):
            continue
        age = now - int(o.get("date_in_status") or now)
        out.append((o["order_id"], age, "@" in (o.get("email") or ""), no_invoice_reason(o, fs_by_ext),
                    rate_error(o, err_field), err_kind(o, err_field)))
    return out


# Kraje UE razem z PL - jak fix_vat.EU; test pilnuje, ze ponizsza kopia daje te same wyniki co fix_vat.
EU_COUNTRIES = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "GR", "ES", "FI", "FR", "HR", "HU", "IE", "IT", "LT",
                "LU", "LV", "MT", "NL", "PT", "RO", "SE", "SI", "SK", "PL"}


def _is_firm(o):
    return bool((o.get("invoice_nip") or "").strip()) or bool((o.get("invoice_company") or "").strip())


def eu_firm_without_vat_id(o):
    """Kopia fix_vat.eu_firm_without_vat_id: firma z UE (nie PL) bez numeru VAT-UE z prefiksem kraju."""
    if not _is_firm(o):
        return False
    nip = re.sub(r"[^0-9A-Za-z]", "", o.get("invoice_nip") or "").upper()
    c = (o.get("invoice_country_code") or o.get("delivery_country_code") or "").upper()
    if not (nip[:2].isalpha() and nip[:2] != "PL") and c == "PL":
        return False                       # polska firma
    if c not in EU_COUNTRIES:
        return False
    return not (nip[:2].isalpha() and nip[:2] != "PL")


def wdt_doubtful(o):
    """FS z 0% (WDT) dla firmy z UE bez numeru VAT-UE - 0% tylko przy waznym VAT-UE (VIES). Decyduje ksiegowa."""
    if not eu_firm_without_vat_id(o):
        return False
    return any(float(p.get("tax_rate") or 0) == 0 and float(p.get("price_brutto") or 0) > 0
               for p in (o.get("products") or []))


def fs_copy_of(o, fs, owners):
    """Kopia zamowienia ("Stworz kopie zamowienia") niesie w Pole 2 numer FS oryginalu - Base przepisuje pola,
    a OpSync widzi "FS jest" i wlasnej faktury nie wystawia. Zwraca: numer starszego zamowienia z tym samym
    numerem FS (int), True gdy FS jest z miesiaca wczesniejszego niz data dodania zamowienia (wlasna FS
    nie mogla tak powstac; oryginal poza oknem LOOKBACK_DAYS), albo None (zwykle FS bez PDF)."""
    older = [x for x in owners.get(fs, ()) if x < o["order_id"]]
    if older:
        return min(older)
    m, add = FS_NUM_RE.match(fs), int(o.get("date_add") or 0)
    if m and add:
        d = datetime.fromtimestamp(add, ZoneInfo("Europe/Warsaw"))
        if (int(m.group(2)), int(m.group(1))) < (d.year, d.month):
            return True
    return None


def check_fs_without_pdf(orders, pdf_order_ids, now, ignore=frozenset(), max_age=FS_NO_PDF_MAX_AGE):
    """FS w Pole dodatkowe 2, a PDF z Optimy nie wgrany. Wiek liczony od date_in_status
    (OpSync wpisuje FS i zmienia status w tym samym kroku). Czwarty element: FS z 0% dla firmy z UE
    bez VAT-UE (do sprawdzenia w VIES przed wyslaniem do KSeF - PDF firmy przychodzi dopiero po KSeF).
    Piaty element: fs_copy_of - kopia zamowienia z cudzym numerem FS (None = zwykle FS bez PDF)."""
    owners = {}
    for o in orders:
        fs = (o.get("extra_field_2") or "").strip()
        if FS_RE.match(fs):
            owners.setdefault(fs, []).append(o["order_id"])
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        fs = (o.get("extra_field_2") or "").strip()
        if not FS_RE.match(fs) or o["order_id"] in pdf_order_ids or o["order_id"] in ignore:
            continue
        age = now - int(o.get("date_in_status") or now)
        if age > max_age:
            copy_of = fs_copy_of(o, fs, owners)
            # kopia, ktora z zalozenia nie dostaje wlasnej FS (11.12, 85618694): wymiana za 0 zl albo uwaga
            # sprzedawcy "bez nowej FV" / "ponowna wysylka" - to nie problem, nie zglaszamy (bez listy wyjatkow)
            if copy_of and (order_total(o) == 0 or gate_no_fv(o)):
                continue
            out.append((o["order_id"], fs, age, wdt_doubtful(o), copy_of))
    return out


def copy_line(oid, num, copy_of):
    src = f"копия заказа {copy_of}" if copy_of is not True else "FS из прошлого месяца, заказ новее — копия"
    return f"{oid}: {num} — {src}"


def check_nowe_paid(orders, now, max_age=NOWE_MAX_AGE):
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        if o.get("order_status_id") not in (None, STATUS_NOWE):
            continue
        total = order_total(o)
        paid = float(o.get("payment_done") or 0)
        if total > 0 and paid + 0.01 >= total:
            age = now - int(o.get("date_in_status") or now)
            if age > max_age:
                out.append((o["order_id"], age))
    return out


def monthly_partner(o):
    """Kopia fix_vat.is_monthly (test pilnuje zgodnosci): partner / BL Connect / zamowienie bez wartosci pozycji
    - faktura zbiorcza raz w miesiacu, nie FS na zamowienie."""
    txt = " ".join(str(o.get(k, "")) for k in ("invoice_company", "delivery_company", "invoice_fullname", "email")).lower()
    for e in OWN_EMAILS:
        txt = txt.replace(e, " ")
    if any(k in txt for k in PARTNER_KEYS):
        return True
    if o.get("order_source") == "blconnect":
        return True
    return sum(float(p["price_brutto"]) * float(p["quantity"]) for p in (o.get("products") or [])) == 0


def no_fv_status_ids():
    """{id: nazwa} statusow NO_FV_STATUS_NAMES (po nazwie). Brak statusow w Base = kontrola 12 wylaczona."""
    want = {_norm_name(n): n for n in NO_FV_STATUS_NAMES}
    out = {}
    for st in bl("getOrderStatusList", {}).get("statuses", []):
        n = _norm_name(st.get("name"))
        if n in want:
            if n in {_norm_name(v) for v in out.values()}:
                raise RuntimeError(f"2 statusy o nazwie '{want[n]}'")
            out[int(st["id"])] = st.get("name")
    return out


def pole1_hint(o):
    """Krotka podpowiedz o Pole 1 (regula Base "FS po paczce" wymaga pustego Pole 1). Tresc tylko, gdy to kod."""
    v = (o.get("extra_field_1") or "").strip()
    if not v:
        return ""
    if CODE_RE.match(v):
        return f"; в Pole 1 код «{v}» — из-за него правило не выставило FS"
    return "; в Pole 1 пометка — из-за неё правило не выставило FS"


def check_shipped_without_fs(orders, status_names, now, min_age=NO_FV_MIN_AGE):
    """Zamowienia w statusach status_names ({id: nazwa}) bez FS w Pole 2, ktore powinny miec fakture:
    wartosc > 0, nie partner, nie Amazon (VCS), bez uwagi "bez nowej FV" / "ponowna wysylka", w statusie
    dluzej niz min_age. Zwraca [(id, nazwa statusu, wiek, podpowiedz Pole 1)]."""
    out = []
    for o in sorted(orders, key=lambda o: o["order_id"]):
        sid = o.get("order_status_id")
        if sid not in status_names:
            continue
        if FS_RE.match((o.get("extra_field_2") or "").strip()):
            continue                                   # FS jest (brak PDF - kontrola 5)
        if order_total(o) <= 0 or monthly_partner(o) or gate_amazon(o) or no_invoice_reason(o):
            continue
        age = now - int(o.get("date_in_status") or now)
        if age > min_age:
            out.append((o["order_id"], status_names[sid], age, pole1_hint(o)))
    return out


# ---------- raport ----------

def build_report(sections):
    """sections: lista (tytul, [linie], co zrobic, rodzaj). Puste sekcje pomijane. Zwraca tekst albo ''."""
    parts = []
    for title, lines, todo, *_ in sections:
        if not lines:
            continue
        parts.append(f"❗ {title}\n" + "\n".join(f"  - {l}" for l in lines) + f"\n  Что сделать: {todo}")
    if not parts:
        return ""
    head = f"Сторож MAX, {time.strftime('%d.%m.%Y %H:%M', time.localtime())}: найдено проблем: {len(parts)}."
    return head + "\n\n" + "\n\n".join(parts) + "\n\n(письмо автоматическое, репо max-robot, workflow watchdog.yml)"


def send_mail(text, n):
    msg = EmailMessage()
    msg["Subject"] = f"[MAX сторож] проблем: {n}"
    msg["From"] = os.environ.get("MAIL_FROM") or os.environ["SMTP_USER"]
    msg["To"] = os.environ.get("MAIL_TO", "biuro@elna-service.pl")
    msg["Date"] = formatdate(localtime=True)
    msg.set_content(text)
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                          int(os.environ.get("SMTP_PORT", "465")), timeout=30) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(msg)


def collect(now):
    repo = os.environ.get("REPO", "vsnsh213/max-robot")
    inv_id = int(os.environ.get("INVENTORY_ID", "6095"))
    sections, errors = [], []

    def safe(label, fn):
        try:
            return fn()
        except Exception as e:  # blad jednej kontroli nie zatrzymuje pozostalych
            errors.append(f"{label}: {type(e).__name__}: {str(e)[:200]}")
            return None

    mode = STOCK_ROBOT.strip().lower()
    if mode not in ("keep-stock", "w2s-stock"):  # literowka w zmiennej nie moze przejsc po cichu
        errors.append(f"STOCK_ROBOT='{STOCK_ROBOT[:30]}' - nieznana wartosc (keep-stock albo w2s-stock); "
                      "pilnuje keep-stock")
    w2s_mode = mode == "w2s-stock"
    if w2s_mode:
        ks = safe("GitHub w2s-stock", lambda: check_run_age("Робот остатков W2S → Base (w2s-stock, с записью apply=1)",
                  last_success_time(repo, "w2s-stock.yml", "apply=0"), W2S_STOCK_MAX_AGE, now))
    else:
        ks = safe("GitHub keep-stock", lambda: check_run_age("Робот «Stany 100» (keep-stock)",
                  last_success_time(repo, "keep-stock.yml"), KEEP_STOCK_MAX_AGE, now))
    fv = safe("GitHub fix-vat", lambda: check_run_age("Робот НДС (fix-vat)",
              last_success_time(repo, "fix-vat.yml"), FIX_VAT_MAX_AGE, now))
    sr = None
    if WATCH_STATUS_ROBOT:  # "apply=0" = przebieg na sucho, nic nie zapisal - nie liczy sie
        sr = safe("GitHub status-magazynu", lambda: check_run_age(
            "Робот статусов склада (status-magazynu, с записью apply=1)",
            last_success_time(repo, "status-magazynu.yml", "apply=0"), STATUS_ROBOT_MAX_AGE, now))
    sh = None
    if WATCH_SHOP_STOCK:  # startuje po robocie W2S; "apply=0" = przebieg na sucho - nie liczy sie
        sh = safe("GitHub shop-stock", lambda: check_run_age(
            "Робот Shopify 100 (shop-stock, с записью apply=1)",
            last_success_time(repo, "shop-stock.yml", "apply=0"), SHOP_STOCK_MAX_AGE, now))
    sections.append(("Роботы не запускаются", (ks or []) + (fv or []) + (sr or []) + (sh or []),
                     "проверить cron-job.org (Robot VAT / " + ("Robot stany W2S — в теле запроса должно быть apply=1"
                                                                 if w2s_mode else "Robot Stany 100") +
                     (" / Robot status magazynu" if WATCH_STATUS_ROBOT else "") +
                     ") и вкладку Actions в GitHub" +
                     ("; робот Shopify 100 стартует сам после каждого запуска «Stany z W2S»" if WATCH_SHOP_STOCK
                      else ""), URGENT))
    if WATCH_SHOP_STOCK:  # STOP robota Shopify (np. blad API Base) - nie czekamy 2 h
        shf = safe("GitHub shop-stock (bledy)", lambda: check_failed_in_row(
            "Робот Shopify 100 (shop-stock)", last_conclusions(repo, "shop-stock.yml", 2), 2))
        sections.append(("Робот Shopify 100 падает", shf or [],
                         "открыть лог последнего запуска «Shopify 100» в Actions: строка STOP объясняет причину; "
                         "пока робот падает, в магазинах Shopify не держится 100 и не обновляется остаток "
                         "золотых сатинов (маркетплейсы и фактуры работают как раньше)", URGENT))
    if WATCH_STATUS_ROBOT:  # STOP robota statusow (np. > 100 zmian, W2S nie wpuszcza) - nie czekamy 2 h
        sf = safe("GitHub status-magazynu (bledy)", lambda: check_failed_in_row(
            "Робот статусов склада (status-magazynu)", last_conclusions(repo, "status-magazynu.yml", 2), 2))
        sections.append(("Робот статусов склада падает", sf or [],
                         "открыть лог последнего запуска «Status magazynu» в Actions: строка STOP объясняет причину; "
                         "пока робот падает, статусы и пометки склада в Base не обновляются "
                         "(фактуры и площадки работают как раньше)", URGENT))
    if w2s_mode:  # STOP robota (np. W2S nie wpuszcza, za duzo zer) - nie czekamy 2 h na limit wieku
        wf = safe("GitHub w2s-stock (bledy)", lambda: check_failed_in_row(
            "Робот остатков W2S → Base (w2s-stock)", last_conclusions(repo, "w2s-stock.yml", 2), 2))
        sections.append(("Робот остатков W2S падает", wf or [],
                         "открыть лог последнего запуска w2s-stock в Actions: строка STOP объясняет причину; "
                         "пока робот падает, остатки в Base не обновляются", URGENT))

    mk = safe("GitHub invoices-mirakl (bledy)", lambda: check_failed_in_row(
        "Робот фактур Empik / Media Expert (invoices-mirakl)", last_conclusions(repo, "invoices-mirakl.yml", 2), 2))
    sections.append(("Робот фактур Empik / Media Expert падает", mk or [],
                     "открыть лог последнего запуска invoices-mirakl в Actions; пока робот падает, "
                     "фактуры на Empik / Media Expert не загружаются", URGENT))

    def stock_check():
        bad = check_stock(fetch_stock(inv_id), STOCK_MIN)
        skus = fetch_skus(inv_id, {parent or iid for iid, parent, _ in bad}) if bad else {}
        return format_stock(bad, skus)
    if not w2s_mode:  # przy prawdziwych stanach z W2S male stany i zera sa normalne - nie alarmujemy
        sections.append((f"Остаток в Base ниже {STOCK_MIN}", safe("Base остатки", stock_check) or [],
                         "проверить, пишет ли склад остатки и работает ли «Stany 100»; товар может выпасть из продажи", URGENT))

    def gate_check():
        gid = gate_status_id()
        if gid is None:
            return []
        orders = fetch_orders({"status_id": gid, "date_from": now - 90 * 86400, "get_unconfirmed_orders": True},
                              "date_add")
        by_id = {o["order_id"]: o for o in orders}
        return [(oid, age, nabywca.doubt(by_id.get(oid) or {}), gate_no_fv(by_id.get(oid) or {}),
                 gate_amazon(by_id.get(oid) or {}))
                for oid, age in check_gate(orders, gid, now)]
    gt = safe("Base bramka VAT", gate_check)
    sections.append((f"Заказ завис в «{GATE_STATUS_NAME}» дольше {GATE_MAX_AGE // 60} мин — к фактуре не идёт",
                     [f"{oid}: {hours(age)}" for oid, age, why, rep, amz in (gt or []) if not rep and not amz and not why],
                     "робот НДС каждые 10 мин переводит заказы из этого статуса в «Do zafakturowania»; открыть лог "
                     "«Korekta VAT» в GitHub Actions — строка с номером заказа (BLAD / POMINIETO / ZATRZYMANE) "
                     "объясняет причину", URGENT))
    # 14.12: zatrzymane z powodem w danych zamowienia (NIP w dostawie, kurier, e-mail, pozycja bez SKU) - to praca
    # dla biura, nie awaria robota: raz rano, z instrukcja (FS i tak by nie wyszla albo wyszla na zlego nabywce)
    sections.append((f"Заказ ждёт в «{GATE_STATUS_NAME}» — исправить данные заказа, робот сам пропустит к фактуре",
                     [f"{oid}: {hours(age)} — {nabywca.REASON_RU[why]}"
                      for oid, age, why, rep, amz in (gt or []) if why and not rep and not amz],
                     "после исправления заказа робот НДС в течение 10 мин сам переведёт его в «Do zafakturowania», "
                     "нажимать ничего не нужно", MORNING))
    sections.append((f"Повторная отправка / обмен в «{GATE_STATUS_NAME}» — новая фактура НЕ нужна",
                     [f"{oid}: {hours(age)}" for oid, age, why, rep, amz in (gt or []) if rep and not amz],
                     "в «Uwagi sprzedawcy» написано «bez nowej FV» / «bez FV» / «ponowna wysyłka» — робот НДС такой "
                     "заказ к фактуре не пускает (иначе вторая фактура на ту же продажу). Если фактура правда не нужна — "
                     "перевести заказ в «U kuriera – bez faktury» (или «Doręczone – bez faktury»), строка пропадёт; "
                     "если нужна — убрать эти слова из «Uwagi sprzedawcy», робот сам пропустит заказ к фактуре за 10 мин",
                     MORNING))
    sections.append((f"Заказ Amazon в «{GATE_STATUS_NAME}» — фактуру выставляет сам Amazon",
                     [f"{oid}: {hours(age)}" for oid, age, why, rep, amz in (gt or []) if amz],
                     "в Seller Central включён VAT Calculation Service: Amazon сам выставляет и отправляет покупателю "
                     "фактуру, наша FS из Optima была бы второй на ту же продажу. Робот НДС такие заказы к фактуре не "
                     "пускает, пока бухгалтер не решит: выключить VCS (тогда фактуры наши) или оставить фактуры Amazon. "
                     "До решения заказ не трогать и в «Do zafakturowania» вручную не переводить",
                     MORNING))

    dz = safe("Base Do zafakturowania", lambda: check_do_zaf(
        fetch_orders({"status_id": STATUS_DO_ZAF, "date_from": now - 90 * 86400, "get_unconfirmed_orders": True},
                     "date_add"), now))
    sections.append(("Заказ висит в «Do zafakturowania» дольше 1 ч",
                     [f"{oid}: {hours(age)}, e-mail {'с @' if at else 'БЕЗ @ (OpSync падает на пустом/неверном e-mail)'}"
                      for oid, age, at in (dz or [])],
                     "проверить e-mail и данные заказа; посмотреть журнал OpSync на сервере Optima", MORNING))

    def niezaf_check():
        nz_orders = fetch_orders({"status_id": STATUS_NIEZAF, "date_from": now - 90 * 86400,
                                  "get_unconfirmed_orders": True, "include_custom_extra_fields": True}, "date_add")
        fs_ext, err_field = {}, None
        if nz_orders:                                     # oryginal powtorki szukamy tylko, gdy jest co sprawdzac
            fs_ext = fs_by_external_id(fetch_orders(
                {"date_confirmed_from": now - REPEAT_LOOKBACK_DAYS * 86400, "get_unconfirmed_orders": False},
                "date_confirmed"))
            err_field = safe("Base pole bledu faktury", invoice_err_field_id)  # brak pola = jak dotad, bez sekcji kursu
        return check_niezaf(nz_orders, now, fs_ext, err_field)
    nz = safe("Base Niezafakturowane", niezaf_check)
    sections.append(("Optima не нашла курс валюты — фактура в валюте (EUR и др.) не выходит",
                     [f"{oid}: {hours(age)}" for oid, age, at, why, rate, kind in (nz or []) if rate and not why],
                     "в Optima нет курса NBP за прошлый рабочий день: Optima качает курсы только когда кто-то "
                     "входит в программу (параметр «Automatycznie pobieraj kursy walut» уже включён), а OpSync "
                     "их не качает. Пока курса нет, НИ ОДНА фактура в валюте не выйдет. Что сделать: войти в "
                     "Optima (курсы скачаются сами при входе; проверить в Ogólne → Kursy walut, тип NBP) → "
                     "«Koniec pracy» (пока Optima открыта, OpSync не работает) → на этих заказах нажать "
                     "«Wystaw fakturę (Optima)»", URGENT))
    sections.append(("Заказ в «Niezafakturowane» — Optima не выставила FS",
                     [f"{oid}: {hours(age)}, e-mail {'с @' if at else 'БЕЗ @'}"
                      + (f" — {ERR_HINT_RU[kind]}" if kind in ERR_HINT_RU else "")
                      for oid, age, at, why, rate, kind in (nz or []) if not why and not rate],
                     "открыть заказ: причина в поле «Błąd faktury»; исправить данные (e-mail — вписать адрес клиента: "
                     "пустое поле Optima тоже не принимает) и нажать «Wystaw fakturę (Optima)»", MORNING))
    sections.append(("Повторная отправка / обмен в «Niezafakturowane» — новая фактура НЕ нужна",
                     [f"{oid}: {hours(age)}, {why}" for oid, age, at, why, rate, kind in (nz or []) if why],
                     "кнопку «Wystaw fakturę (Optima)» НЕ нажимать — будет вторая фактура на ту же продажу. "
                     "Если фактура правда не нужна — перевести заказ в «U kuriera – bez faktury» "
                     "(или «Doręczone – bez faktury»), строка пропадёт; если нужна — сообщить", MORNING))

    def fs_check():
        since = fs_check_since(now)
        orders = fetch_orders({"date_confirmed_from": since, "get_unconfirmed_orders": False}, "date_confirmed")
        pdf = fetch_external_invoice_orders(since)
        return check_fs_without_pdf(orders, pdf, now, env_ids("IGNORE_FS_ORDERS"))
    fs = safe("Base FS bez PDF", fs_check)
    sections.append(("FS есть в Pole 2, а PDF Optima в заказе нет дольше 2 ч",
                     [f"{oid}: {num}, {hours(age)}" + (WDT_NOTE if doubt else "")
                      for oid, num, age, doubt, copy_of in (fs or []) if not copy_of],
                     "Лёхе: проверить FS в Optima (KSeF/буфер) и почему OpSync не загрузил PDF; строка с ⚠ — "
                     "фирма из ЕС без номера VAT-UE, а НДС 0%: 0% можно только при действующем VAT-UE (VIES), "
                     "решить до отправки в KSeF", MORNING))
    sections.append(("Копия заказа: в Pole 2 номер чужой FS, своей фактуры у копии нет",
                     [copy_line(oid, num, copy_of) for oid, num, age, doubt, copy_of in (fs or []) if copy_of],
                     "это не сбой OpSync: при «Stwórz kopię zamówienia» Base переносит в копию Pole 1/Pole 2 оригинала. "
                     "Если по копии нужна своя фактура — очистить в ней Pole 1 и Pole 2 и нажать «Wystaw fakturę (Optima)»; "
                     "если фактура не нужна (обмен, повторная отправка) — дописать в «Uwagi sprzedawcy» «bez nowej FV», "
                     "строка пропадёт (копии за 0 zł сторож пропускает сам)", MORNING))

    def shipped_no_fs():
        ids = no_fv_status_ids()
        if not ids:                                    # brak statusow w Base = kontrola wylaczona
            return []
        orders = []
        for sid in ids:
            orders += fetch_orders({"status_id": sid, "date_from": now - 90 * 86400,
                                    "get_unconfirmed_orders": True}, "date_add")
        return check_shipped_without_fs(orders, ids, now)
    nf = safe("Base u kuriera bez faktury", shipped_no_fs)
    sections.append(("Заказ у курьера / доставлен, а фактуры нет",
                     [f"{oid}: {st}, {hours(age)}{hint}" for oid, st, age, hint in (nf or [])],
                     "Лёхе / офису: открыть заказ. Если фактура нужна — нажать «Wystaw fakturę (Optima)» "
                     "(розовая кнопка; код дизайнера в Pole 1 можно не трогать). Если фактура не нужна (обмен, "
                     "повторная отправка, оплачено вне заказа) — дописать в «Uwagi sprzedawcy» «bez nowej FV», "
                     "строка пропадёт", MORNING))

    def mp_check():
        fid = mp_field_id()
        if fid is None or MP_SINCE is None:          # brak pola albo daty startu = kontrola wylaczona
            return []
        since = max(MP_SINCE, now - LOOKBACK_DAYS * 86400)
        invoices = fetch_external_invoices(since)
        orders = fetch_orders({"date_confirmed_from": now - LOOKBACK_DAYS * 86400, "get_unconfirmed_orders": False,
                               "include_custom_extra_fields": True}, "date_confirmed")
        return check_mp_invoice(orders, invoices, fid, now, MP_SINCE)
    mp = safe("Base faktura Kaufland/Pigu", mp_check)
    sections.append((f"Фактура не дошла до Kaufland / Pigu / Allegro дольше {MP_MAX_AGE // 3600} ч",
                     [f"{oid}: {MP_SOURCE_RU.get(src, src)}, {num}, {hours(age)}" for oid, src, num, age in (mp or [])],
                     "Base не подтвердил, что PDF фактуры ушёл на площадку. Allegro: в заказе кнопка «Wyslij fakture "
                     "do Allegro» (только если покупатель просил фактуру). Остальные: Base → Zamówienia → Faktury → у этой "
                     "фактуры значок «Przekaż fakturę do źródła zamówienia» (повторить) или загрузить PDF вручную "
                     "в кабинете площадки (Kaufland Seller Portal → Orders → заказ → Upload invoice; Pigu — кабинет PHH; "
                     "Allegro — Sales Center → заказ → «Dodaj fakturę»). "
                     f"После ручной загрузки в заказе (режим редактирования) поставить поле «{MP_FIELD_NAME}» = tak — "
                     "строка пропадёт", MORNING))

    pm = safe("Base sposoby platnosci", lambda: check_pay_methods(fetch_orders(
        {"date_confirmed_from": now - LOOKBACK_DAYS * 86400, "get_unconfirmed_orders": False},
        "date_confirmed"))) if WATCH_PAY_METHODS else None
    sections.append(("Новый способ оплаты в заказах — его нет в настройках OpSync",
                     [f"«{name}»: заказов {n}, последний {oid}" for name, n, oid in (pm or [])],
                     "пока способа нет в OpSync, на фактуре стоит «przelew», а у фирмы печатается и номер счёта: клиент, "
                     "который уже заплатил онлайн или курьеру, может заплатить второй раз. Добавить способ в OpSync "
                     "(Konfiguracja → Zamówienia (2) → Mapowanie form płatności) и в PAY_METHODS_KNOWN в watchdog.py; "
                     "если это ручной заказ — выбрать в Base способ оплаты из списка", MORNING))

    nw = safe("Base Nowe", lambda: check_nowe_paid(
        fetch_orders({"status_id": STATUS_NOWE, "date_from": now - 90 * 86400, "get_unconfirmed_orders": True},
                     "date_add"), now))
    sections.append(("Оплаченные заказы в «Nowe» дольше 24 ч (для Свята)",
                     [f"{oid}: {hours(age)}" for oid, age in (nw or [])],
                     "перевести в «Do wysłania», чтобы склад их забрал", MORNING))

    def wh_alarm_check():
        fid = wh_alarm_field_id()
        if fid is None:                               # brak pola w Base = kontrola wylaczona
            return []
        orders = fetch_orders({"date_confirmed_from": now - WH_ALARM_DAYS * 86400, "get_unconfirmed_orders": False,
                               "include_custom_extra_fields": True}, "date_confirmed")
        return check_wh_alarm(orders, fid, status_names())
    wa = safe("Base alarm magazynu", wh_alarm_check)
    sections.append(("Склад держит заказ дольше нормы (для Свята)",
                     [f"{oid}: {txt} (статус в Base: {st})" for oid, txt, st in (wa or [])],
                     "заказ стоит на одном этапе склада дольше нормы (норма — 1 рабочий день). Открыть заказ в W2S "
                     "(Zlecenia → номер заказа Base) и спросить склад, что мешает: чаще всего нет товара на полке, "
                     "заказ не упакован или ждёт оплаты («do akceptacji finansowej»). Строка пропадёт сама, "
                     "когда склад сдвинет заказ дальше", MORNING))

    sections.append(("Сторож не смог проверить", errors,
                     "посмотреть лог запуска watchdog в GitHub Actions", URGENT))
    return sections


def is_morning(now):
    """Przebieg w oknie 09:00-11:59 czasu warszawskiego (niezaleznie od TZ maszyny)."""
    return datetime.fromtimestamp(now, ZoneInfo("Europe/Warsaw")).hour in MORNING_HOURS


def split_sections(sections, morning):
    """Zwraca (do e-maila, tylko do logu). Poranne ida do e-maila tylko rano."""
    mail, log_only = [], []
    for sec in sections:
        if not sec[1]:
            continue
        kind = sec[3] if len(sec) > 3 else URGENT
        (mail if kind == URGENT or morning else log_only).append(sec)
    return mail, log_only


def main(now=None):
    now = now or int(time.time())
    sections = collect(now)
    mail, log_only = split_sections(sections, is_morning(now))
    if log_only:
        print("Только в лог (утренние проверки, в письмо попадут в запуске 09:00–11:59):")
        print(build_report(log_only))
        print()
    if not mail:
        print("Срочных проблем нет, письмо не отправляется.")
        return 0
    text = build_report(mail)
    print(text)
    if os.environ.get("SEND_MAIL") == "1":
        try:
            send_mail(text, len(mail))
            print(f"\nПисьмо отправлено на {os.environ.get('MAIL_TO', 'biuro@elna-service.pl')}.")
        except Exception as e:
            print(f"\nПИСЬМО НЕ ОТПРАВЛЕНО: {type(e).__name__}: {str(e)[:200]}")
    else:
        print("\n(SEND_MAIL != 1: письмо не отправляется, только лог)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
