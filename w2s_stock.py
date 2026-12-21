#!/usr/bin/env python3
"""Robot MAX: prawdziwe stany z magazynu W2S -> magazyn BaseLinker.

Skad stany: W2S -> Towary -> Towary magazynowe -> magazyn SPACELOG/W2SWMS -> "Generuj XML"
(<products><product><sku/><quantity/><reserved_quantity/></product>...).
quantity = wolny stan (na polce minus rezerwacje W2S), BEZ braku: sprawdzone 21.12 na wszystkich 14 SKU z brakiem -
"Ilość" w Towary magazynowe = suma dobrych lokalizacji (W_USZKODZONE nie wchodzi), a quantity w XML = Ilość minus
rezerwacja. Do 21.12 robot odejmowal brak drugi raz (29.11 zalozono, ze XML go zawiera) - w Base bylo o 25 szt mniej
(14 SKU), a BE21904, WE21908T, BE21902 mialy 0, choc dobre sztuki lezaly na polce.
Teraz brak NIE jest odejmowany (SUBTRACT_DAMAGED=0, domyslnie); lista uszkodzonych jest tylko w raporcie.
SUBTRACT_DAMAGED=1 (zmienna repo) przywraca stare liczenie (quantity - uszkodzone) z jego bezpiecznikami.

Zasady:
  - stan do Base = max(0, quantity)   (SUBTRACT_DAMAGED=1: max(0, quantity - uszkodzone))
  - SKU jest w W2S i w Base      -> zapis (wszystkie karty z tym SKU, warianty tez; zestawy pomijane)
  - SKU jest tylko w Base        -> NIE ruszamy (raport)
  - SKU jest tylko w W2S         -> nic (raport)
  - litery cyrylicy/greki w SKU zamieniane na lacinskie; SKU dalej nie-ASCII -> raport, pomijany
  - ten sam SKU kilka razy w XML -> sumujemy (raport)
  - pusty/zly <quantity>          -> SKU pomijany (raport); wiecej niz MAX_BAD_QTY -> STOP
  - SKU_MAP="W2S1=BASE1,..."      -> dodatkowa karta Base pod innym SKU (domyslnie puste)
Bezpieczniki (wtedy NIC nie zapisuje i konczy bledem):
  - XML ma mniej niz MIN_ROWS pozycji (90) albo jest nieczytelny
  - W2S prosi o dodatkowy kod / logowanie nieudane / strona sie zmienila
  - lista uszkodzonych niepelna, nieczytelna albo z SKU spoza XML
  - W2S nie zwrocil NOWEGO linku do pliku XML
Wiecej niz MAX_NEW_ZEROS (10) SKU z >0 na 0 w jednym przebiegu: NOWE ZERA przytrzymane (zostaje stan Base),
reszta zmian (wzrosty itd.) zapisana, e-mail, przebieg konczy sie bledem (straznik to widzi).
Limit zer w 24 h (MAX_NEW_ZEROS_24H): nadmiarowe nowe zera przytrzymane, reszta zapisana, e-mail.
Domyslnie dry-run (tylko raport). Zapis: APPLY=1. Test: ONLY_SKUS="BE20406,WE20406".
Log: tylko SKU i liczby (repo publiczne) - bez nazw towarow, bez hasel i tokenow.
"""
import os, re, json, hashlib, urllib.request, urllib.parse, urllib.error, http.cookiejar
import xml.etree.ElementTree as ET
import html as html_lib
from html.parser import HTMLParser

W2S = os.environ.get("W2S_URL", "https://w2s.way2send.pl")  # zmiana tylko w testach
LIST_URL = W2S + "/Tabs.aspx?MID=&TAB=&FID=FW2S_WAREHOUSECARGOS_VV_LIST&R=1"
# W2S nie loguje klientow, ktorzy nie przedstawiaja sie jak przegladarka (sprawdzone 29.11)
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
P = "ctl00$ContentPlaceHolder1$Simple1$"
WAREHOUSE_SELECT = P + "dddFWarehouseID"
WAREHOUSE_NAME = os.environ.get("W2S_WAREHOUSE", "SPACELOG/W2SWMS")
FILE_RE = re.compile(r'FileMan\.aspx\?O=G&(?:amp;)?ID=([0-9A-Fa-f-]{36})')

# cyrylica i greka podobne do lacinskich liter
CYR = str.maketrans("АВСЕНКМОРТХУІЅЈавсенкмортхуіѕјΑΒΕΗΙΚΜΝΟΡΤΧΥΖ",
                    "ABCEHKMOPTXYISJABCEHKMOPTXYISJABEHIKMNOPTXYZ")


def norm(sku):
    return (sku or "").strip().translate(CYR).upper()


def num(s):
    """Liczba calkowita w zapisie polskim W2S: przecinek = czesc dziesietna, spacja = tysiace.
    '5', '5,000', '5.0', '1 234' -> 5/5/5/1234; ulamek ('2,5'), puste, smieci -> None (problem)."""
    s = (s or "").replace("\xa0", " ").strip().replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return None
    try:
        f = float(s)
    except (ValueError, OverflowError):
        return None
    return int(f) if f == int(f) else None


# ---------------- W2S ----------------
class FormParser(HTMLParser):
    """Pola pierwszego <form>: inputs (bez disabled), textarea, select z opcjami; linki."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields, self.selects, self.links = [], {}, []
        self._sel = self._opt = self._ta = None
        self._forms = 0

    def _close_opt(self):
        if self._sel and self._opt is not None:
            self.selects[self._sel].append((self._opt[0], self._opt[1].strip(), self._opt[2]))
        self._opt = None

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "form":
            self._forms += 1
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if self._forms > 1 or "disabled" in a:
            return
        if tag == "input" and a.get("name"):
            t = (a.get("type") or "text").lower()
            if t in ("checkbox", "radio") and "checked" not in a:
                return
            self.fields.append((a["name"], a.get("value") or "", t))
        elif tag == "button" and a.get("name"):
            self.fields.append((a["name"], a.get("value") or "", "submit"))
        elif tag == "textarea" and a.get("name"):
            self._ta = [a["name"], ""]
        elif tag == "select" and a.get("name"):
            self._sel = a["name"]
            self.selects[self._sel] = []
        elif tag == "option" and self._sel:
            self._close_opt()                         # <option> bez </option>
            self._opt = [a.get("value"), "", "selected" in a]

    def handle_data(self, d):
        if self._opt is not None:
            self._opt[1] += d
        if self._ta is not None:
            self._ta[1] += d

    def handle_endtag(self, tag):
        if tag == "option":
            self._close_opt()
        elif tag == "select":
            self._close_opt()
            self._sel = None
        elif tag == "textarea" and self._ta:
            self.fields.append((self._ta[0], self._ta[1], "textarea"))
            self._ta = None

    def close(self):
        super().close()
        self._close_opt()


def form_data(html, click=None, overrides=None, clear_filters=False):
    """Dane formularza jak przy kliknieciu przycisku `click` w przegladarce.
    clear_filters: wszystkie pola filtrow (txtF_*, dddF*) puste - poza tymi z overrides."""
    fp = FormParser()
    fp.feed(html)
    fp.close()
    data = []
    for name, val, t in fp.fields:
        if t in ("submit", "button", "image"):
            if name == click:
                data.append((name, val))
            continue
        if clear_filters and t in ("checkbox", "radio") and name.startswith(P) and name not in (overrides or {}):
            continue                                 # zaznaczony filtr-checkbox -> odznacz
        data.append((name, val))
    for name, opts in fp.selects.items():
        sel = [o for o in opts if o[2]] or opts[:1]
        v = sel[0][0] if sel else ""
        data.append((name, v if v is not None else (sel[0][1] if sel else "")))
    ov = dict(overrides or {})
    out = []
    for k, v in data:
        if k in ov:
            v = ov.pop(k)
        elif clear_filters and (k.startswith(P + "txtF_") or k.startswith(P + "dddF")):
            v = ""
        out.append((k, v))
    out += list(ov.items())
    return out, fp


class RowParser(HTMLParser):
    """Wiersze wszystkich tabel jako listy tekstow komorek; zagniezdzone <tr> to osobne wiersze."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._stack = [], []          # stos wierszy (zagniezdzone tabele)

    def handle_starttag(self, tag, a):
        if tag == "tr":
            self._stack.append({"cells": [], "cell": None})
        elif tag in ("td", "th") and self._stack:
            self._stack[-1]["cell"] = ""

    def handle_data(self, d):
        for r in self._stack:
            if r["cell"] is not None:
                r["cell"] += d

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._stack and self._stack[-1]["cell"] is not None:
            r = self._stack[-1]
            r["cells"].append(re.sub(r"\s+", " ", r["cell"]).strip())
            r["cell"] = None
        elif tag == "tr" and self._stack:
            self.rows.append(self._stack.pop()["cells"])


DMG_RE = re.compile(r"\bW_USZKODZ\w*\s*\(\s*([^)]*)\)", re.I)   # W_USZKODZONE, W_USZKODZONE_2, ...


def parse_damaged(html):
    """Lista z filtrem USZKODZ -> ({SKU: szt}, liczba wierszy towarow, problemy).
    Kolumny po naglowku ("Index", "Lokalizacja"), nie po pozycji."""
    rp = RowParser()
    rp.feed(html)
    hdrs = [r for r in rp.rows if "Index" in r and "Lokalizacja" in r]
    if not hdrs:
        return {}, 0, ["brak naglowka tabeli (Index/Lokalizacja)"]
    hdr = max(hdrs, key=len)                         # tabela danych ma najwiecej kolumn
    ii, li, n = hdr.index("Index"), hdr.index("Lokalizacja"), len(hdr)
    out, rows, problems, seen = {}, 0, [], set()
    # uwaga: duplikat = caly identyczny wiersz (dwie partie z tym samym tekstem lokalizacji to 2 wiersze)
    for r in rp.rows:
        if r is hdr or len(r) != n or r == hdr:
            continue
        sku, loc = norm(r[ii]), r[li]
        if not sku or "W_" not in loc.upper():       # nie wiersz towaru (np. panel filtrow)
            continue
        rows += 1
        if tuple(r) in seen:                        # dokladnie ten sam wiersz drugi raz
            continue
        seen.add(tuple(r))
        found = DMG_RE.findall(loc)
        q = [num(x) for x in found]
        if not found or None in q:
            problems.append(f"{sku}: nie umiem odczytac uszkodzonych z '{loc[:60]}'")
            continue
        out[sku] = out.get(sku, 0) + sum(q)
    return out, rows, problems


def records_count(html):
    """Liczba z 'Rekordów N' (dopuszcza ':' i spacje w liczbie); None gdy brak/niejednoznaczne."""
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = txt.replace("&#243;", "ó").replace("&oacute;", "ó").replace("&nbsp;", " ")
    c = {num(m) for m in re.findall(r"Rekord[óo]w\s*:?\s*(\d{1,3}(?:[ \xa0]\d{3})+(?!\d)|\d+)", txt)}
    c.discard(None)
    return c.pop() if len(c) == 1 else None


class W2SClient:
    def __init__(self, login, password):
        self.login, self.password = login, password
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.op.addheaders = [("User-Agent", BROWSER_UA)]
        self.list_url = LIST_URL

    def get_bytes(self, url):
        return retry(lambda: self._get_bytes(url), f"W2S GET {url.split('?')[0]}")

    def _get_bytes(self, url):
        with self.op.open(url, timeout=90) as r:
            return r.read()

    def get(self, url):
        return self.get_bytes(url).decode("utf-8", "replace")

    def post(self, url, pairs):
        body = urllib.parse.urlencode(pairs).encode()
        with self.op.open(urllib.request.Request(url, data=body), timeout=180) as r:
            return r.read().decode("utf-8", "replace")

    def final_url(self, url):
        """GET z przekierowaniami: (adres koncowy, html)."""
        def go():
            with self.op.open(url, timeout=90) as r:
                return r.geturl(), r.read().decode("utf-8", "replace")
        return retry(go, f"W2S GET {url.split('?')[0]}")

    def session_ok(self):
        """Czy sesja W2S jest zalogowana: strona startowa nie wraca do logowania."""
        url, html = self.final_url(W2S + "/default.aspx")
        return "login.aspx" not in url.lower() and not re.search(r'name\s*=\s*["\']?[\w$:]*txtLogin\b', html)

    def mask(self, text):
        for s in {self.login, self.login.strip(), self.password, self.password.strip()}:
            if s:                                    # W2S moglby powtorzyc login/haslo (tez WIELKIMI literami)
                text = re.sub(re.escape(s), "***", text, flags=re.I)
        return text

    def login_diag(self, before, after):
        """Co W2S pokazal po logowaniu (bez hasel): komunikat, alerty, nowe teksty i pola, ciasteczka."""
        def vis(h):
            h = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", h)
            return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", h))).strip()

        def names(h):
            return set(re.findall(r'(?i)<(?:input|select|textarea)\b[^>]*\bname\s*=\s*["\']?([\w$:.-]+)', h))
        # maskowanie PRZED obcieciem [:N] (inaczej zostaje poczatek hasla) i po odkodowaniu &amp; itp.
        m = re.search(r'id\s*=\s*["\']?lblError\b[^>]*>(.*?)</span>', after, re.S)
        err = self.mask(vis(m.group(1))) if m else ""
        alerts = [self.mask(html_lib.unescape(a)) for a in re.findall(r"alert\(\s*['\"](.{1,150}?)['\"]\s*\)", after)]
        old_words = set(vis(before).split())
        new_text = self.mask(" ".join(w for w in vis(after).split() if w not in old_words))
        parts = [f"komunikat='{err[:120] or 'brak'}'"]
        if alerts:
            parts.append("alert=" + " | ".join(a[:120] for a in alerts[:3]))
        parts.append(f"nowy tekst='{new_text[:300] or 'brak'}'")
        extra = sorted(names(after) - names(before))
        if extra:
            parts.append("nowe pola=" + ",".join(extra[:15]))
        parts.append("ciasteczka=" + ",".join(f"{c.name}:{'jest' if c.value else 'puste'}" for c in self.jar))
        return self.mask("; ".join(parts))

    def do_login(self):
        html = self.get(W2S + "/Login.aspx")
        pairs, _ = form_data(html)
        enc = dict(pairs).get("htxPasswordEncrypted", "false").lower() == "true"
        pw = hashlib.sha1(self.password.encode()).hexdigest().upper() if enc else self.password
        pairs, _ = form_data(html, click="btnLogin", overrides={
            "txtLogin": self.login, "txtPassword": pw,
            "__EVENTTARGET": "btnLogin", "__EVENTARGUMENT": ""})
        resp = self.post(W2S + "/Login.aspx", pairs)
        if re.search(r'(name|id)\s*=\s*["\']?[\w$:]*txtAddCode', resp):
            raise SystemExit("STOP: W2S prosi o dodatkowy kod przy logowaniu - robot tego nie obsluzy")
        if not re.search(r'name\s*=\s*["\']?[\w$:]*txtPassword\b', resp):
            return
        # strona logowania wrocila - sprawdz, czy mimo to sesja jest zalogowana (np. przekierowanie przez JS)
        if self.session_ok():
            print("W2S: zalogowano (strona logowania wrocila, ale sesja dziala)")
            return
        raise SystemExit("STOP: logowanie do W2S nieudane - W2S: " + self.login_diag(html, resp) +
                         f". Spacje na poczatku/koncu sekretow: "
                         f"{self.login != self.login.strip() or self.password != self.password.strip()}")

    def set_cookie(self, name, value):
        host = urllib.parse.urlparse(W2S).hostname
        self.jar.set_cookie(http.cookiejar.Cookie(
            0, name, value, None, False, host, False, False, "/", True, False, None, True, None, None, {}))

    def open_window(self, url, html):
        """W2S przekierowuje nowe 'okno' na red.aspx ('Prosze czekac'), ktore skryptem ustawia
        ciasteczka okna i wraca na strone z &wn=<nazwa okna>. Robimy to samo co ten skrypt."""
        m = re.search(r'<form\b[^>]*\baction\s*=\s*"([^"]*red\.aspx[^"]*)"', html, re.I)
        if not m:
            raise SystemExit("STOP: W2S pokazal strone 'Prosze czekac' bez adresu docelowego - strona sie zmienila")
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(html_lib.unescape(m.group(1))).query)
        target, wn = (qs.get("q") or [""])[0], (qs.get("wnq") or [""])[0]
        t, base = urllib.parse.urlparse(target), urllib.parse.urlparse(W2S)
        # dokladnie ten sam schemat i host:port co W2S (bez http://, innego portu, '\' i '@' w adresie)
        same_site = (t.scheme, t.netloc) == (base.scheme, base.netloc) and "\\" not in target and "@" not in t.netloc
        if not re.fullmatch(r"[\w-]{1,40}", wn) or not same_site:
            raise SystemExit("STOP: W2S pokazal strone 'Prosze czekac' z nieznanym adresem - strona sie zmienila")
        self.set_cookie("**" + wn, "NEW")
        self.set_cookie("*" + wn, wn)
        return target + "&wn=" + wn

    def list_page(self):
        url, html = self.final_url(LIST_URL)
        if "red.aspx" in url.lower():
            url, html = self.final_url(self.open_window(url, html))
            if "red.aspx" in url.lower():
                raise SystemExit("STOP: W2S ciagle pokazuje 'Prosze czekac' - robot nie otworzyl listy towarow")
        if re.search(r'name\s*=\s*["\']?[\w$:]*txtPassword\b', html):
            raise SystemExit("STOP: W2S wylogowal przy otwieraniu listy towarow")
        if P + "btcDownloadXML" not in html:
            raise SystemExit("STOP: na stronie W2S nie ma przycisku 'Generuj XML' - strona sie zmienila")
        self.list_url = url
        return html

    def warehouse_value(self, html):
        _, fp = form_data(html)
        hits = [v for v, text, _ in fp.selects.get(WAREHOUSE_SELECT, [])
                if text.strip().upper() == WAREHOUSE_NAME.upper()]
        if len(hits) != 1 or not hits[0]:
            raise SystemExit(f"STOP: magazyn {WAREHOUSE_NAME} nie znaleziony jednoznacznie w W2S")
        return hits[0]

    def stock_xml(self):
        """Surowe bajty XML (kodowanie czyta parser XML z naglowka)."""
        html = self.list_page()
        wh = self.warehouse_value(html)
        before = set(FILE_RE.findall(html))
        pairs, _ = form_data(html, click=P + "btcDownloadXML", clear_filters=True, overrides={
            WAREHOUSE_SELECT: wh, "__EVENTTARGET": "", "__EVENTARGUMENT": ""})
        resp = self.post(self.list_url, pairs)
        new = set(FILE_RE.findall(resp)) - before
        if len(new) != 1:
            raise SystemExit(f"STOP: W2S nie zwrocil jednego NOWEGO linku do XML (nowych: {len(new)})")
        return self.get_bytes(W2S + "/FileMan.aspx?O=G&ID=" + new.pop())

    def damaged(self):
        """{SKU: sztuk w lokalizacji W_USZKODZONE} - lista z filtrem lokalizacji USZKODZ."""
        html = self.list_page()
        wh = self.warehouse_value(html)
        pairs, _ = form_data(html, click=P + "btcRefreshBTN", clear_filters=True, overrides={
            WAREHOUSE_SELECT: wh, P + "txtF_Location": "USZKODZ", "__EVENTTARGET": "", "__EVENTARGUMENT": ""})
        resp = self.post(self.list_url, pairs)
        total = records_count(resp)
        if total == 0:
            return {}
        dmg, nrows, problems = parse_damaged(resp)
        if problems:
            raise SystemExit("STOP: lista uszkodzonych nieczytelna: " + "; ".join(problems[:5]))
        if total is None or nrows != total:
            raise SystemExit(f"STOP: lista uszkodzonych niepelna/niejasna (wierszy {nrows}, W2S: {total})")
        return dmg


def parse_xml(raw):
    """-> ({SKU: {qty, reserved}}, problemy). raw: bajty (albo str w testach)."""
    if isinstance(raw, str):
        raw = raw.strip().encode("utf-8")
    root = ET.fromstring(raw.strip())
    out, problems = {}, {"bad_qty": [], "dup": [], "non_ascii": []}
    for p in root.iter("product"):
        raw_sku = p.findtext("sku") or ""
        sku = norm(raw_sku)
        if not sku:
            continue
        if not sku.isascii():
            problems["non_ascii"].append(raw_sku)
            continue
        q = num(p.findtext("quantity"))
        r = num(p.findtext("reserved_quantity")) or 0
        if q is None:
            problems["bad_qty"].append(sku)
            continue
        if sku in out:
            problems["dup"].append(sku)
            out[sku] = {"qty": out[sku]["qty"] + q, "reserved": out[sku]["reserved"] + r}
        else:
            out[sku] = {"qty": q, "reserved": r}
    return out, problems


def retry(fn, what, tries=3, pause=10):
    """3 proby przy bledach sieci (jak w watchdog.py). POST do W2S NIE jest powtarzany."""
    import time
    for i in range(tries):
        try:
            return fn()
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
            # ValueError = odpowiedz nie-JSON (np. strona HTML przy przeciazeniu Base)
            if i == tries - 1:
                end = ("ZAPIS MOGL PRZEJSC - sprawdz stany w Base" if "updateInventoryProductsStock" in what
                       else "nic nie zapisuje")
                raise SystemExit(f"STOP: {what}: blad po {tries} probach ({type(e).__name__}) - {end}")
            print(f"  {what}: blad sieci ({type(e).__name__}), ponawiam za {pause} s")
            time.sleep(pause)


# ---------------- Base ----------------
def bl(token, method, params):
    """Wywolanie Base API. Odczyty i updateInventoryProductsStock (ustawia wartosc, wiec powtorka
    jest bezpieczna) maja 3 proby przy bledzie sieci."""
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()

    def once():
        req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data,
                                     headers={"X-BLToken": token})
        return json.load(urllib.request.urlopen(req, timeout=60))
    r = retry(once, f"Base {method}")
    if r.get("status") != "SUCCESS":
        raise RuntimeError(f"{method}: {r.get('error_code')} {r.get('error_message')}")
    return r


def paged(token, method, params):
    out, page = {}, 1
    while True:
        prods = bl(token, method, dict(params, page=page)).get("products") or {}
        out.update({str(k): v for k, v in prods.items()})
        if len(prods) < 1000:
            return out
        page += 1


def base_items(token):
    """-> inv_id, wh, items[(id, sku, stan)], info{bundles, no_sku_variants, reservations}."""
    invs = bl(token, "getInventories", {})["inventories"]
    if len(invs) != 1:
        raise SystemExit(f"STOP: oczekiwano 1 katalogu, jest {len(invs)}")
    inv = invs[0]
    whs = inv.get("warehouses") or []
    if len(whs) != 1:
        raise SystemExit(f"STOP: oczekiwano 1 magazynu w katalogu, jest {whs}")
    inv_id, wh = inv["inventory_id"], whs[0]
    lst = paged(token, "getInventoryProductsList", {"inventory_id": inv_id})
    stock = paged(token, "getInventoryProductsStock", {"inventory_id": inv_id})
    ids = list(stock)
    vsku, bundles = {}, set()
    for i in range(0, len(ids), 100):               # is_bundle i SKU wariantow sa tylko w ProductsData
        data = bl(token, "getInventoryProductsData",
                  {"inventory_id": inv_id, "products": [int(x) for x in ids[i:i + 100]]}).get("products") or {}
        for pid, d in data.items():
            if d.get("is_bundle"):
                bundles.add(str(pid))
            for vid, v in (d.get("variants") or {}).items():
                vsku[str(vid)] = v.get("sku") or ""
    items, info = [], {"bundles": [], "no_sku": [], "reservations": 0, "parents": set(), "res_skus": []}
    for pid, s in stock.items():
        meta = lst.get(pid) or {}
        if pid in bundles:
            info["bundles"].append(meta.get("sku") or pid)
            continue
        res = s.get("reservations") or {}
        r = sum(int(float(v or 0)) for v in res.values()) if isinstance(res, dict) else 0
        info["reservations"] += r
        if r:
            info["res_skus"].append(meta.get("sku") or pid)
        if s.get("variants"):
            if meta.get("sku"):
                info["parents"].add(norm(meta["sku"]))
            for vid, vst in s["variants"].items():
                vs = vsku.get(str(vid), "")
                if not vs:
                    info["no_sku"].append(f"wariant {vid} (rodzic {meta.get('sku') or pid})")
                items.append((str(vid), vs, int(float((vst or {}).get(wh, 0)))))
        else:
            if not meta.get("sku"):
                info["no_sku"].append(f"produkt {pid}")
            items.append((pid, meta.get("sku") or "", int(float((s.get("stock") or {}).get(wh, 0)))))
    return inv_id, wh, items, info


# ---------------- plan ----------------
def plan(w2s, dmg, items, sku_map=None, only=None):
    sku_map = {norm(k): norm(v) for k, v in (sku_map or {}).items()}
    target = {s: max(0, d["qty"] - dmg.get(s, 0)) for s, d in w2s.items()}
    for a, b in sku_map.items():                    # alias tylko gdy b nie ma wlasnego stanu w W2S
        if a in target and b not in w2s:
            target[b] = target[a]
    writes, same, base_only, rows, seen = {}, 0, [], [], set()
    for iid, sku, now in items:
        n = norm(sku)
        if not n or (only and n not in only):
            continue
        if n not in target:
            base_only.append(f"{n}={now}")
            continue
        seen.add(n)
        t = target[n]
        rows.append((n, iid, now, t))
        if t != now:
            writes[iid] = t
        else:
            same += 1
    w2s_only = sorted(s for s in target if s not in seen and (not only or s in only))
    return writes, same, base_only, w2s_only, rows


def parse_map(s):
    out = {}
    for part in (s or "").split(","):
        if "=" in part:
            a, b = part.split("=", 1)
            out[a.strip()] = b.strip()
    return out


# ---------------- limit nowych zer w 24 h ----------------
DAY = 24 * 3600


def load_state(path):
    """Stan miedzy przebiegami (cache GitHub Actions): {"zeros": {SKU: czas zapisu zera}, "held_mail": [...]}.
    Brak/uszkodzony plik -> pusty stan (limit liczy wtedy tylko biezacy przebieg)."""
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        zeros = {str(k): int(v) for k, v in (st.get("zeros") or {}).items()}
        return {"zeros": zeros, "held_mail": sorted(str(x) for x in st.get("held_mail") or [])}, True
    except (OSError, ValueError, TypeError, AttributeError):
        return {"zeros": {}, "held_mail": []}, False


def save_state(path, st, now):
    st = {"zeros": {k: v for k, v in st["zeros"].items() if now - v < DAY}, "held_mail": st["held_mail"]}
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, sort_keys=True)
    os.replace(tmp, path)


def hold_new_zeros(rows, writes, new_zeros, recent, limit):
    """Gdy (zera z ostatnich 24 h + nowe zera) > limit: NOWYCH zer nie zapisujemy (zostaje stan Base),
    reszta zmian (w tym wzrosty) idzie normalnie. -> lista przytrzymanych SKU."""
    if not new_zeros or len(set(recent) | set(new_zeros)) <= limit:
        return []
    held = set(new_zeros)
    for n, iid, now, t in rows:
        if n in held and t == 0 and now > 0:
            writes.pop(iid, None)
    return sorted(held)


def send_mail(subject, text):
    """E-mail przez SMTP (te same sekrety co straznik). Bez SMTP_USER/SMTP_PASS -> blad."""
    import smtplib
    from email.message import EmailMessage
    from email.utils import formatdate
    user, pw = os.environ.get("SMTP_USER", ""), os.environ.get("SMTP_PASS", "")
    if not user or not pw:
        raise RuntimeError("brak SMTP_USER/SMTP_PASS")
    msg = EmailMessage()
    msg["Subject"], msg["From"] = subject, os.environ.get("MAIL_FROM") or user
    msg["To"], msg["Date"] = os.environ.get("MAIL_TO", "biuro@elna-service.pl"), formatdate(localtime=True)
    msg.set_content(text)
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "465")),
                          timeout=30) as smtp:
        smtp.login(user, pw)
        smtp.send_message(msg)


def main():
    apply = os.environ.get("APPLY", "").strip() == "1"
    min_rows = int(os.environ.get("MIN_ROWS") or "90")
    max_new_zeros = int(os.environ.get("MAX_NEW_ZEROS") or "10")
    max_bad_qty = int(os.environ.get("MAX_BAD_QTY") or "3")
    only = {norm(x) for x in (os.environ.get("ONLY_SKUS") or "").split(",") if x.strip()}
    sku_map = parse_map(os.environ.get("SKU_MAP"))
    verbose = os.environ.get("VERBOSE", "").strip() == "1"     # pelna tabela (repo publiczne!)
    allow_empty_dmg = os.environ.get("ALLOW_EMPTY_DAMAGED", "").strip() == "1"
    subtract_dmg = os.environ.get("SUBTRACT_DAMAGED", "").strip() == "1"    # 21.12: domyslnie NIE (patrz opis)
    tol = int(os.environ.get("VERIFY_TOLERANCE") or "2")
    zero_limit = int(os.environ.get("MAX_NEW_ZEROS_24H") or "15")
    state_path = (os.environ.get("STATE_FILE") or "").strip()
    now_ts = int(os.environ.get("NOW_TS") or 0) or int(__import__("time").time())

    missing = [k for k in ("W2S_LOGIN", "W2S_PASSWORD", "BLT") if not (os.environ.get(k) or "").strip()]
    if missing:
        raise SystemExit(f"STOP: brak sekretow: {', '.join(missing)} (GitHub -> Settings -> Secrets)")
    cli = W2SClient(os.environ["W2S_LOGIN"], os.environ["W2S_PASSWORD"])
    cli.do_login()
    print("W2S: zalogowano")
    try:
        w2s, prob = parse_xml(cli.stock_xml())
    except ET.ParseError as e:
        raise SystemExit(f"STOP: XML z W2S nieczytelny: {e}")
    print(f"W2S XML: {len(w2s)} SKU; zle ilosci: {prob['bad_qty']}; powtorzone (zsumowane): {prob['dup']}; "
          f"SKU nie-ASCII (pominiete): {prob['non_ascii']}")
    if len(w2s) < min_rows:
        raise SystemExit(f"STOP: XML ma {len(w2s)} SKU (< {min_rows}) - nic nie zapisuje")
    if len(prob["bad_qty"]) > max_bad_qty:
        raise SystemExit(f"STOP: {len(prob['bad_qty'])} SKU bez poprawnej ilosci - nic nie zapisuje")
    if subtract_dmg:
        dmg = cli.damaged()
        print(f"W2S uszkodzone: {len(dmg)} SKU, {sum(dmg.values())} szt" + (f": {dmg}" if verbose else "")
              + " - ODEJMOWANE (SUBTRACT_DAMAGED=1)")
        if not dmg:
            print("UWAGA: lista uszkodzonych PUSTA - sprawdz w W2S, czy to prawda")
            if apply and not allow_empty_dmg:
                raise SystemExit("STOP: pusta lista uszkodzonych przy zapisie (29.11 bylo 14 SKU / 25 szt) - "
                                 "jesli to prawda, uruchom z ALLOW_EMPTY_DAMAGED=1")
        unknown = sorted(set(dmg) - set(w2s))
        if unknown:
            raise SystemExit(f"STOP: uszkodzone dla SKU spoza XML: {unknown} - pola SKU/Index sie nie zgadzaja?")
    else:
        dmg = {}                                    # quantity w XML jest juz bez braku (sprawdzone 21.12)
        try:
            d = cli.damaged()
            print(f"W2S uszkodzone (tylko raport, NIE odejmowane - quantity w XML jest juz bez nich): "
                  f"{len(d)} SKU, {sum(d.values())} szt" + (f": {d}" if verbose else ""))
        except SystemExit as e:                     # lista braku nie wplywa na stany - nie blokuje przebiegu
            print(f"UWAGA: lista uszkodzonych nieczytelna (tylko raport, stany bez zmian w liczeniu): {e}")
    bad_map = sorted(k for k in sku_map if norm(k) not in w2s)
    if bad_map:
        print("UWAGA: SKU_MAP - nie ma w W2S:", bad_map)

    inv_id, wh, items, info = base_items(os.environ["BLT"])
    print(f"Base: katalog {inv_id}, magazyn {wh}, pozycji: {len(items)}; zestawy (pomijane): {info['bundles']}; "
          f"bez SKU: {info['no_sku']}; rezerwacje Base: {info['reservations']}")
    if info["reservations"]:
        # Rezerwacja Base = zamowienie w statusie Base, ktory rezerwuje towar (jeszcze nie w W2S). Base wysyla na
        # marketplace'y stan minus rezerwacja - to poprawne. Robot NIE dodaje rezerwacji z powrotem: sprawdzone 02.12,
        # rezerwacje Base i W2S dotycza roznych zamowien (W2S: zamowienia przyjete przez magazyn), wiec nie ma
        # podwojnego odejmowania. Gdyby ten sam SKU mial rezerwacje w obu - widac to w tej linii i w XML W2S.
        print(f"Rezerwacje Base (zamowienia jeszcze nie w W2S) na SKU: {', '.join(sorted(set(info['res_skus'])))}")
    writes, same, base_only, w2s_only, rows = plan(w2s, dmg, items, sku_map, only)

    if verbose:
        print(f"\n{'SKU':16}{'Base teraz':>11}{'W2S->Base':>11}")
        for n, iid, now, t in sorted(rows):
            print(f"{n:16}{now:>11}{t:>11}{'  <- zmiana' if t != now else ''}")
    zero_cards = [n for n, iid, now, t in rows if t == 0 and now > 0]
    new_zeros = sorted(set(zero_cards))                    # liczymy SKU, nie karty (dubel = 1)
    print(f"\nKart dopasowanych: {len(rows)}, do zmiany: {len(writes)}, bez zmian: {same}; "
          f"nowe zera (z >0 na 0): {len(new_zeros)} SKU / {len(zero_cards)} kart: {', '.join(new_zeros)}")
    print(f"Tylko w Base (NIE ruszam): {len(base_only)}: "
          f"{', '.join(base_only if verbose else [b.split('=')[0] for b in base_only])}")
    changed = sorted({n for n, iid, now, t in rows if t != now})
    if changed and not verbose:                          # tylko SKU, bez ilosci (repo publiczne)
        print(f"Zmienione SKU: {', '.join(changed)}")
    par = [x for x in w2s_only if x in info["parents"]]
    w2s_only = [x for x in w2s_only if x not in info["parents"]]
    if par:
        print(f"W W2S, a w Base to RODZIC z wariantami (stan rodzica nie jest zapisywany): {', '.join(par)}")
    w2s_free = {s: max(0, (w2s.get(s) or {"qty": 0})["qty"] - dmg.get(s, 0)) for s in w2s_only}
    print(f"Tylko w W2S (brak karty w Base): {len(w2s_only)}: {', '.join(w2s_only)}")
    on_shelf = [s for s in w2s_only if w2s_free[s] > 0]
    if on_shelf:
        print(f"UWAGA: na polce W2S (wolne > 0), a bez karty w Base - nie w sprzedazy: "
              f"{len(on_shelf)}: {', '.join(on_shelf)}")

    # Za duzo nowych zer naraz = podejrzane (inwentaryzacja / blad W2S). Wczesniej STOP blokowal WSZYSTKO,
    # takze wzrosty (towar, ktory przyszedl, nie wchodzil do sprzedazy). Teraz: przytrzymujemy WSZYSTKIE nowe
    # zera (zostaje poprzedni stan w Base), reszte zapisujemy, przebieg konczy sie bledem (straznik + e-mail).
    force_hold = len(new_zeros) > max_new_zeros
    stop_msg = (f"STOP: {len(new_zeros)} SKU spadloby z >0 na 0 (> {max_new_zeros}) - "
                f"nowe zera przytrzymane, reszta zmian zapisana")
    if force_hold:
        print(f"UWAGA: {len(new_zeros)} SKU naraz z >0 na 0 (> {max_new_zeros}) - NIE zapisuje zadnych nowych zer, "
              f"reszta zmian (w tym wzrosty) idzie normalnie")
    state, state_ok = load_state(state_path) if state_path else ({"zeros": {}, "held_mail": []}, False)
    if not state_ok:
        print("UWAGA: brak zapisanego stanu zer z poprzednich przebiegow - limit 24 h liczy tylko ten przebieg")
    recent = {k: v for k, v in state["zeros"].items() if now_ts - v < DAY}
    held = hold_new_zeros(rows, writes, new_zeros, recent, -1 if force_hold else zero_limit)
    if held and not force_hold:
        print(f"LIMIT ZER 24 h: zera z 24 h {len(recent)} + nowe {len(new_zeros)} > {zero_limit} - "
              f"NIE zapisuje nowych zer ({len(held)} SKU): {', '.join(held)}; reszta zmian idzie normalnie")

    if not apply:
        print("DRY-RUN: nic nie zapisano")
        if force_hold:
            raise SystemExit(stop_msg + " (dry-run: nic nie zapisano)")
        return
    mail_err = None
    if held and held != state["held_mail"]:              # e-mail tylko gdy zmienila sie lista przytrzymanych
        if force_hold:
            subject = f"[MAX stany W2S] {len(held)} SKU naraz do zera - zera przytrzymane"
            body = (f"Robot stanow W2S -> Base: w jednym przebiegu {len(held)} SKU spadloby z >0 na 0 "
                    f"(limit {max_new_zeros} naraz). To podejrzane (inwentaryzacja w W2S? blad W2S?).\n"
                    f"Tych zer NIE wpisano do Base (zostal poprzedni stan, towar dalej w sprzedazy):\n\n"
                    + "\n".join(held) +
                    "\n\nPozostale zmiany stanow (w tym wzrosty) zostaly zapisane.\n"
                    "Co zrobic: sprawdzic w W2S, czy te zera sa prawdziwe. Jesli tak - podniesc na chwile "
                    "MAX_NEW_ZEROS w w2s-stock.yml.\n\n"
                    "(e-mail automatyczny, repo max-robot, workflow w2s-stock.yml)")
        else:
            subject = f"[MAX stany W2S] przytrzymane zera: {len(held)} SKU"
            body = (f"Robot stanow W2S -> Base: w ostatnich 24 h robot wpisal juz {len(recent)} zer "
                    f"(limit {zero_limit}).\nTe SKU wedlug W2S maja teraz 0, ale w Base NIE zostaly wyzerowane "
                    f"(zostal poprzedni stan):\n\n" + "\n".join(held) +
                    "\n\nPozostale zmiany stanow (w tym wzrosty) zostaly zapisane.\n"
                    "Co zrobic: sprawdzic w W2S, czy te zera sa prawdziwe. Jesli tak - poczekac (po 24 h robot "
                    "je zapisze) albo podniesc zmienna repozytorium MAX_NEW_ZEROS_24H.\n\n"
                    "(e-mail automatyczny, repo max-robot, workflow w2s-stock.yml)")
        try:
            send_mail(subject, body)
            print(f"E-mail o przytrzymanych zerach wyslany na {os.environ.get('MAIL_TO', 'biuro@elna-service.pl')}")
            state["held_mail"] = held
        except Exception as e:                           # zapis i tak idzie; na koncu przebieg konczy sie bledem
            mail_err = f"{type(e).__name__}: {str(e)[:150]}"
            print(f"E-MAIL NIE WYSLANY: {mail_err}")
    elif not held:
        state["held_mail"] = []
    if not writes:
        print("Nic do zapisu")
        if state_path:
            save_state(state_path, state, now_ts)
        if force_hold:
            raise SystemExit(stop_msg + (f"; e-mail NIE wyslany ({mail_err})" if mail_err else ""))
        if mail_err:
            raise SystemExit(f"STOP: e-mail o przytrzymanych zerach nie wyslany ({mail_err})")
        return
    keys = list(writes)
    warn = {}
    for i in range(0, len(keys), 1000):
        upd = {k: {wh: writes[k]} for k in keys[i:i + 1000]}
        r = bl(os.environ["BLT"], "updateInventoryProductsStock", {"inventory_id": inv_id, "products": upd})
        warn.update(r.get("warnings") or {})
        print(f"ZAPISANO: {r.get('counter', len(upd))}")
    for n in new_zeros:                                  # zapisane zera (nie przytrzymane) licza sie do limitu 24 h
        if n not in held:
            state["zeros"][n] = now_ts
    if state_path:
        save_state(state_path, state, now_ts)
    _, _, after, _ = base_items(os.environ["BLT"])
    nowv = {iid: q for iid, _, q in after}
    # zamowienie w trakcie moze zmniejszyc stan o 1-2 szt: to nie blad zapisu
    bad = {iid: (nowv.get(iid), t) for iid, t in writes.items()
           if nowv.get(iid) is None or not (max(0, t - tol) <= nowv[iid] <= t)}
    if bad or warn:
        raise SystemExit(f"KONTROLA po zapisie: rozne od planu {bad}, ostrzezenia {warn}")
    print("KONTROLA po zapisie: OK")
    if force_hold:
        raise SystemExit(stop_msg + (f"; e-mail NIE wyslany ({mail_err})" if mail_err else ""))
    if mail_err:
        raise SystemExit(f"STOP: e-mail o przytrzymanych zerach nie wyslany ({mail_err}) - zmiany zapisane")


if __name__ == "__main__":
    main()
