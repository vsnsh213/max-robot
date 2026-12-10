#!/usr/bin/env python3
"""Robot MAX: witryna Shopify - w sklepach Shopify kazda pozycja ma stan TARGET (100 szt).

Decyzja Swiatoslawa 10.12.2026 (rozmowa): na wszystkich Shopify zawsze 100 szt - to witryna pod
reklame (klient wchodzi z reklamy i towar ma byc "w magazynie"), a na marketplace'ach stany 1:1
z magazynem W2S. Ten robot NIE dotyka katalogu Base ani magazynu bl_18177 (stany marketplace'ow
pisze dalej w2s_stock.py) - pisze tylko do samych sklepow Shopify.

Jak: Base API zapisuje stan bezposrednio w sklepie (magazyn zewnetrzny sklepu "shop_<id>",
metoda updateExternalStorageProductsQuantity). Zeby Base co godzine nie nadpisywal tego
prawdziwym stanem, w integracji danego sklepu w Base (Integracje -> sklep -> Ustawienia -> Stany)
musi byc "Synchronizacja wylaczona". Robot nie widzi tego ustawienia (brak w API).

Zasady:
  - tylko sklepy z listy STORAGES (storage_id przez przecinek, np. shop_6008577);
    pusta lista -> tylko lista magazynow zewnetrznych konta i koniec (nic nie zapisuje)
  - pozycja (wariant albo produkt bez wariantow) ze stanem < TARGET -> TARGET; >= TARGET bez zmian
  - SKU zawierajace ktorys z SKIP_CONTAINS -> nie ruszamy. Domyslnie GE20604SATIN i GE20406SATIN
    (zlote satyny Fluger 4 i Wertykal 6): Swiat 10.12 20:00 - w Shopify maja byc 0, zmienia je sam
  - ZERO_SKUS (tylko reczny przebieg, dokladne SKU, max 10) -> ustaw 0 jeden raz, z KONTROLA;
    harmonogram tego nie ustawia, wiec reczne zmiany Swiata zostaja
  - ONLY_SKUS -> tylko te SKU (test na 1-2 pozycjach)
  - wiecej niz MAX_WRITES zapisow w jednym sklepie -> STOP (cos nie tak z lista produktow)
Domyslnie dry-run (raport). Zapis: APPLY=1, po zapisie KONTROLA ponownym odczytem ze sklepu.
Repo jest publiczne: log pokazuje tylko SKU i liczby (bez cen, nazw klientow itp.).
"""
import os, json, time, urllib.request, urllib.parse, urllib.error

API = "https://api.baselinker.com/connector.php"
MAX_PAGES = 50
DEFAULT_SKIP = ("GE20604SATIN", "GE20406SATIN")  # Swiat 10.12 20:00: zlote satyny = 0, zmienia recznie
MAX_ZERO = 10
TIMEOUT_CODE = "ERROR_STORAGE_TIMEOUT"  # Base nie doczekal sie odpowiedzi sklepu (Shopify) - mozna ponowic


class ApiError(Exception):
    def __init__(self, method, code, message):
        super().__init__(f"{method}: {code} {message}")
        self.method, self.code, self.message = method, code, message


def env_list(name, default=""):
    return [s.strip() for s in (os.environ.get(name, default) or "").split(",") if s.strip()]


def cfg():
    return {
        "token": os.environ.get("BLT", ""),
        "apply": os.environ.get("APPLY") == "1",
        "target": int(os.environ.get("TARGET") or "100"),
        "storages": env_list("STORAGES"),
        "skip": [s.upper() for s in env_list("SKIP_CONTAINS", ",".join(DEFAULT_SKIP))],
        "zero": {s.upper() for s in env_list("ZERO_SKUS")},
        "only": {s.upper() for s in env_list("ONLY_SKUS")},
        "max_writes": int(os.environ.get("MAX_WRITES") or "3000"),
        "recheck_wait": int(os.environ.get("RECHECK_WAIT") or "15"),
        # Base -> Shopify zapisuje pozycja po pozycji; 100 naraz = ERROR_STORAGE_TIMEOUT (10.12),
        # 1 naraz dziala. Paczki po BATCH, timeout paczki = ponowienie w kolejnym przebiegu.
        "batch": int(os.environ.get("BATCH") or "10"),
        "passes": int(os.environ.get("PASSES") or "3"),
        "timeout_wait": int(os.environ.get("TIMEOUT_WAIT") or "10"),
    }


def call(token, method, params, tries=3, pause=10):
    """Base API. Odczyty i updateExternalStorageProductsQuantity (ustawia wartosc, nie dodaje,
    wiec powtorka jest bezpieczna) maja 3 proby przy bledzie sieci."""
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(tries):
        try:
            req = urllib.request.Request(API, data=data, headers={"X-BLToken": token})
            r = json.load(urllib.request.urlopen(req, timeout=60))
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
            if i == tries - 1:
                raise SystemExit(f"STOP: Base {method}: blad po {tries} probach ({type(e).__name__})")
            print(f"  Base {method}: blad sieci ({type(e).__name__}), ponawiam za {pause} s")
            time.sleep(pause)
    if r.get("status") != "SUCCESS":
        raise ApiError(method, r.get("error_code"), r.get("error_message"))
    return r


def as_list(prods):
    """Base zwraca produkty raz jako liste, raz jako slownik po ID - ujednolicamy do listy."""
    if isinstance(prods, dict):
        out = []
        for k, v in prods.items():
            v = dict(v or {})
            v.setdefault("product_id", k)
            out.append(v)
        return out
    return list(prods or [])


def num(x, default=0):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return default


def read_quantities(api, sid):
    """{product_id: {"q": ilosc, "variants": {variant_id: ilosc}}} - wszystkie strony."""
    out, page = {}, 1
    while True:
        prods = as_list(api("getExternalStorageProductsQuantity", {"storage_id": sid, "page": page}).get("products"))
        new = 0
        for p in prods:
            pid = str(p.get("product_id"))
            if pid in out:
                continue
            new += 1
            vs = {}
            for v in p.get("variants") or []:
                if isinstance(v, dict):
                    vs[str(v.get("variant_id"))] = num(v.get("quantity"))
                elif isinstance(v, (list, tuple)) and len(v) >= 2:  # dokumentacja: [id, ilosc]
                    vs[str(v[0])] = num(v[1])
            out[pid] = {"q": num(p.get("quantity")), "variants": vs}
        if not prods or not new:  # pusta strona albo ta sama strona drugi raz (API bez stronicowania)
            return out
        page += 1
        if page > MAX_PAGES:
            raise SystemExit(f"STOP: {sid}: ponad {MAX_PAGES} stron produktow - cos nie tak")


def read_skus(api, sid, ids):
    """{product_id: (sku_produktu, {variant_id: sku_wariantu})} przez getExternalStorageProductsData."""
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 100):
        chunk = [int(x) if str(x).isdigit() else x for x in ids[i:i + 100]]
        for p in as_list(api("getExternalStorageProductsData", {"storage_id": sid, "products": chunk}).get("products")):
            vs = {}
            for v in p.get("variants") or []:
                if isinstance(v, dict):
                    vs[str(v.get("variant_id"))] = (v.get("sku") or "").strip()
            out[str(p.get("product_id"))] = ((p.get("sku") or "").strip(), vs)
    return out


def items(qty, skus):
    """[(product_id, variant_id lub 0, sku, ilosc)] - wariant osobno, produkt bez wariantow jako 0."""
    out = []
    for pid, d in qty.items():
        psku, vskus = skus.get(pid, ("", {}))
        if d["variants"]:
            for vid, q in d["variants"].items():
                out.append((pid, vid, vskus.get(vid) or psku, q))
        else:
            out.append((pid, "0", psku, d["q"]))
    return out


def plan(its, c):
    """-> (zapisy [[pid, vid, TARGET]], raport)."""
    writes, rep = [], {"ok": 0, "skip": [], "set": [], "no_sku": 0, "zero_before": 0,
                       "zero_set": [], "zero_ok": 0}
    for pid, vid, sku, q in its:
        s = sku.upper()
        if c["only"] and s not in c["only"]:
            continue
        if s and s in c.get("zero", ()):
            if q == 0:
                rep["zero_ok"] += 1
            else:
                writes.append([str(pid), int(vid), 0])
                rep["zero_set"].append(f"{sku}: {q} -> 0")
            continue
        if any(k in s for k in c["skip"]):
            rep["skip"].append(f"{sku}={q}")
            continue
        if not s:
            rep["no_sku"] += 1
        if q >= c["target"]:
            rep["ok"] += 1
            continue
        if q <= 0:
            rep["zero_before"] += 1
        writes.append([str(pid), int(vid), c["target"]])
        rep["set"].append(f"{sku or 'bez SKU ' + str(pid)}: {q} -> {c['target']}")
    return writes, rep


def below_target(api, sid, writes, target):
    """Pozycje z listy zapisow, ktore po ponownym odczycie ze sklepu nie maja zadanej wartosci:
    zapis 0 -> musi byc dokladnie 0, zapis TARGET -> co najmniej TARGET."""
    qty = read_quantities(api, sid)
    bad = []
    for w in writes:
        pid, vid, want = str(w[0]), w[1], w[2]
        d = qty.get(pid)
        q = None if d is None else (d["q"] if not vid else d["variants"].get(str(vid)))
        if q is None or (q != 0 if want == 0 else q < want):
            bad.append((w, q))
    return bad


def write_all(api, sid, writes, c):
    """Zapis paczkami z ponowieniami. -> (pozycje nadal < TARGET, liczba timeoutow, ostrzezenia)."""
    pending, timeouts, warned = list(writes), 0, 0
    for n in range(1, c["passes"] + 1):
        size = max(1, c["batch"] // (2 ** (n - 1)))      # kolejny przebieg = mniejsze paczki
        saved = 0
        for i in range(0, len(pending), size):
            chunk = pending[i:i + size]
            try:
                r = api("updateExternalStorageProductsQuantity", {"storage_id": sid, "products": chunk})
            except ApiError as e:
                if e.code != TIMEOUT_CODE:
                    raise
                timeouts += 1
                print(f"  przebieg {n}: sklep nie odpowiedzial przy paczce {len(chunk)} pozycji - ponowie")
                time.sleep(c["timeout_wait"])
                continue
            w = r.get("warnings") or {}
            if w:
                warned += len(w) if isinstance(w, (dict, list)) else 1
                print(f"  ostrzezenia Base: {w}")
            saved += len(chunk)
        print(f"  przebieg {n}: wyslano {saved} z {len(pending)} pozycji (paczki po {size})")
        time.sleep(c["recheck_wait"])
        bad = below_target(api, sid, writes, c["target"])
        if not bad:
            return [], timeouts, warned
        pending = [w for w, _ in bad]
        print(f"  po przebiegu {n}: {len(pending)} pozycji nadal bez zadanej wartosci")
    return bad, timeouts, warned


def run(c, api):
    storages = {s.get("storage_id"): s for s in api("getExternalStoragesList", {}).get("storages") or []}
    print(f"TARGET={c['target']} APPLY={c['apply']} SKIP_CONTAINS={','.join(c['skip']) or '-'}"
          + (f" ONLY_SKUS={','.join(sorted(c['only']))}" if c["only"] else ""))
    print("Magazyny zewnetrzne konta Base:")
    for sid, s in sorted(storages.items()):
        can = "updateExternalStorageProductsQuantity" in (s.get("methods") or [])
        print(f"  {sid:16} {str(s.get('name'))[:40]:40} zapis stanow: {'tak' if can else 'NIE'}"
              f" write={s.get('write')}")
    if not c["storages"]:
        print("STORAGES puste - tylko lista, nic nie zapisuje")
        return 0
    if len(c.get("zero", ())) > MAX_ZERO:
        print(f"STOP: ZERO_SKUS ma {len(c['zero'])} SKU > {MAX_ZERO} - to ma byc kilka pozycji")
        return 1
    if c.get("zero"):
        print(f"ZERO_SKUS (ustaw 0 jeden raz): {','.join(sorted(c['zero']))}")
    errors = 0
    for sid in c["storages"]:
        print(f"\n== {sid} ({(storages.get(sid) or {}).get('name')})")
        s = storages.get(sid)
        if not s:
            print(f"  STOP sklepu: {sid} nie ma na liscie magazynow zewnetrznych")
            errors += 1
            continue
        if not sid.startswith("shop_"):
            print("  STOP sklepu: to nie jest sklep (shop_...)")
            errors += 1
            continue
        if "updateExternalStorageProductsQuantity" not in (s.get("methods") or []):
            print("  STOP sklepu: Base nie umie zapisac stanow w tym sklepie")
            errors += 1
            continue
        qty = read_quantities(api, sid)
        skus = read_skus(api, sid, qty.keys())
        its = items(qty, skus)
        writes, rep = plan(its, c)
        print(f"  produktow: {len(qty)}, pozycji (warianty osobno): {len(its)}")
        print(f"  juz >= {c['target']}: {rep['ok']}, do ustawienia {c['target']}: {len(writes) - len(rep['zero_set'])}"
              f" (w tym zero/minus: {rep['zero_before']}), pominiete ({','.join(c['skip'])}): {len(rep['skip'])}"
              f", bez SKU: {rep['no_sku']}")
        if c.get("zero"):
            print(f"  ZERO_SKUS: do ustawienia 0: {len(rep['zero_set'])}, juz 0: {rep['zero_ok']}")
            for line in rep["zero_set"]:
                print("    ZERO:", line)
        for line in rep["set"]:
            print("   ", line)
        for line in rep["skip"]:
            print("    POMINIETE:", line)
        if len(writes) > c["max_writes"]:
            print(f"  STOP sklepu: {len(writes)} zapisow > MAX_WRITES={c['max_writes']}")
            errors += 1
            continue
        if not c["apply"] or not writes:
            print("  DRY-RUN: nic nie zapisano" if writes and not c["apply"] else "  nic do zapisu")
            continue
        bad, timeouts, warned = write_all(api, sid, writes, c)
        if bad or warned:
            print(f"  KONTROLA: BLAD - po zapisie bez zadanej wartosci (100 / 0): "
                  + ", ".join(f"{w[0]}/{w[1]}={q}" for w, q in bad[:20])
                  + (f" (ostrzezen: {warned})" if warned else ""))
            errors += 1
        else:
            n0 = sum(1 for w in writes if w[2] == 0)
            print(f"  ZAPISANO i KONTROLA po zapisie: OK, {len(writes) - n0} pozycji ma >= {c['target']}"
                  + (f", {n0} pozycji = 0 (ZERO_SKUS)" if n0 else "")
                  + (f" (timeouty sklepu po drodze: {timeouts}, ponowione)" if timeouts else ""))
    return 1 if errors else 0


def main():
    c = cfg()
    if not c["token"]:
        raise SystemExit("STOP: brak BLT")
    try:
        rc = run(c, lambda m, p: call(c["token"], m, p))
    except ApiError as e:
        raise SystemExit(f"STOP: Base {e}")
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
