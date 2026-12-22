#!/usr/bin/env python3
"""Diagnostyka 22.12 - calosciowy audyt zamowien i faktur (TYLKO ODCZYT, tylko metody get*).
W logu tylko ID zamowien, zrodla, statusy, numery FS, kwoty, SKU, kody krajow - bez imion, adresow, e-maili, NIP (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request, calendar
from collections import Counter, defaultdict
os.environ.setdefault("BLT", "")
import fix_vat as fv
import nabywca as nb
TOKEN = os.environ["BLT"]
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('error_message')}")
            return j
        except Exception as e:
            if i == 4: raise
            print("  ponawiam", method, type(e).__name__); time.sleep(6 * (i + 1))
fv.call = call
now = int(time.time())
SINCE = calendar.timegm((2026, 11, 1, 0, 0, 0)) - 3600
T = lambda ts: time.strftime("%d.%m %H:%M", time.localtime(int(ts or 0) + 3600))
statuses = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
src = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in (d.items() if isinstance(d, dict) else []):
        src[(typ, str(sid))] = f"{typ}:{name}"
xf = {str(f.get("extra_field_id") or f.get("id")): f.get("name") for f in call("getOrderExtraFields", {}).get("extra_fields", [])}
print("pola dodatkowe:", xf)
FID = {n: k for k, n in xf.items()}
def fetch(params, key):
    out, p = {}, dict(params)
    field = "date_confirmed_from" if "date_confirmed_from" in p else "date_from"
    while True:
        b = call("getOrders", p).get("orders", [])
        new = [x for x in b if x["order_id"] not in out]
        for x in b: out[x["order_id"]] = x
        if len(b) < 100: return list(out.values())
        nd = max(int(x[key]) for x in b)
        p[field] = nd if new and nd > p[field] else nd + 1
orders = fetch({"date_confirmed_from": SINCE, "get_unconfirmed_orders": False, "include_custom_extra_fields": True}, "date_confirmed")
unconf = [o for o in fetch({"date_from": now - 60 * 86400, "get_unconfirmed_orders": True, "include_custom_extra_fields": True}, "date_add") if not o.get("confirmed")]
inv, last = [], None
while True:
    p = {"date_from": SINCE, "get_external_invoices": True}
    if last: p["id_from"] = last
    b = call("getInvoices", p).get("invoices", [])
    inv += b
    if len(b) < 100: break
    last = max(int(x["invoice_id"]) for x in b) + 1
seen = set(); inv = [x for x in inv if not (x["invoice_id"] in seen or seen.add(x["invoice_id"]))]
print(f"zamowien potwierdzonych od 01.11: {len(orders)}; niepotwierdzonych 60 dni: {len(unconf)}; faktur w Base: {len(inv)}")
if inv:
    print("pola faktury:", sorted(k for k in inv[-1].keys()))
byo = defaultdict(list)
for x in inv: byo[int(x["order_id"])].append(x)
def S(o): return src.get((o.get("order_source"), str(o.get("order_source_id"))), f"{o.get('order_source')}:{o.get('order_source_id')}")
def st(o): return statuses.get(o.get("order_status_id"), str(o.get("order_status_id")))
def tot(o): return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", [])) + float(o.get("delivery_price") or 0), 2)
def f2(o): return (o.get("extra_field_2") or "").strip()
def f1(o): return (o.get("extra_field_1") or "").strip()
def cx(o, name): return str((o.get("custom_extra_fields") or {}).get(FID.get(name, ""), "") or "").strip()
FS = re.compile(r"^FS/(\d+)/(\d+)/(\d{4})$")
def R(o, extra=""): return f"   {o['order_id']} {T(o['date_confirmed'] or o['date_add'])} | {S(o)} | {st(o)} | {tot(o)} {o.get('currency')} | P2 {f2(o)[:22] or '-'} | etap {cx(o,'Magazyn – etap')[:34] or '-'} {extra}"
# ---------------------------------------------------------------- 1. zrodla
print("\n== 1. ZRODLA: ile zamowien 7/30 dni, ostatnie zamowienie")
g = defaultdict(list)
for o in orders + unconf: g[S(o)].append(int(o["date_add"]))
for k in sorted(set(src.values()) | set(g)):
    v = sorted(g.get(k, []))
    print(f"   {k:42s} 7d {sum(1 for t in v if t > now-7*86400):3d}  30d {sum(1 for t in v if t > now-30*86400):3d}  ostatnie {T(v[-1]) if v else '-'}")
# ---------------------------------------------------------------- 2. faktury
ext = [x for x in inv if (x.get("external_invoice_number") or "").strip()]
own = [x for x in inv if not (x.get("external_invoice_number") or "").strip()]
print(f"\n== 2. FAKTURY: z Optimy (PDF) {len(ext)}, wlasne Base {len(own)}; typy wlasnych: {Counter((x.get('type'), x.get('series_id')) for x in own)}")
fsnum = defaultdict(set)
for o in orders:
    if FS.match(f2(o)): fsnum[f2(o)].add(o["order_id"])
print("   ten sam numer FS w Pole 2 kilku zamowien:", {k: sorted(v) for k, v in fsnum.items() if len(v) > 1})
en = defaultdict(set)
for x in ext: en[x["external_invoice_number"].strip()].add(int(x["order_id"]))
print("   ten sam numer PDF w kilku zamowieniach:", {k: sorted(v) for k, v in en.items() if len(v) > 1})
print("   zamowienia z >1 PDF z Optimy:", {k: [x["external_invoice_number"] for x in v if x.get("external_invoice_number")] for k, v in byo.items() if sum(1 for x in v if x.get("external_invoice_number")) > 1})
O = {o["order_id"]: o for o in orders}
mm = []; nopdf = []; nums = defaultdict(set)
for o in orders:
    m = FS.match(f2(o))
    pdf = [x for x in byo.get(o["order_id"], []) if (x.get("external_invoice_number") or "").strip()]
    if m:
        nums[(int(m.group(3)), int(m.group(2)))].add(int(m.group(1)))
        if not pdf: nopdf.append(o)
        elif pdf[0]["external_invoice_number"].strip() != f2(o): mm.append(R(o, f"PDF {pdf[0]['external_invoice_number']} != Pole2"))
    elif pdf: mm.append(R(o, f"PDF {pdf[0]['external_invoice_number']}, a Pole2 bez FS"))
for (y, m), s in sorted(nums.items()):
    miss = [i for i in range(1, max(s) + 1) if i not in s]
    print(f"   FS {m}/{y}: {len(s)} szt., max {max(s)}, brakujace w Base: {miss[:60]}")
print("   PDF/Pole2 rozjazd:", len(mm)); [print(r) for r in mm]
print("   FS w Pole2 bez PDF:", len(nopdf)); [print(R(o)) for o in nopdf]
bad = []
for o in orders:
    for x in byo.get(o["order_id"], []):
        if (x.get("external_invoice_number") or "").strip():
            tb = round(float(x.get("total_price_brutto") or 0), 2)
            if abs(tb - tot(o)) > 0.02 or (x.get("currency") or "") != (o.get("currency") or ""):
                bad.append(R(o, f"faktura {tb} {x.get('currency')}"))
print("   suma/waluta faktury != zamowienie:", len(bad)); [print(r) for r in bad]
# ---------------------------------------------------------------- 3. VAT
print("\n== 3. STAWKI VAT (zamowienia z FS od 01.11)")
v = []
for o in orders:
    if not FS.match(f2(o)): continue
    try: r = fv.target_rate(o)
    except Exception as e: r = None
    rates = sorted({float(p.get("tax_rate") or 0) for p in o.get("products", []) if float(p.get("price_brutto") or 0) > 0})
    if r is not None and rates and rates != [float(r)]:
        v.append(R(o, f"| kraj f/d {o.get('invoice_country_code')}/{o.get('delivery_country_code')} firma={'T' if fv.is_firm(o) else 'N'} stawki {rates} oczekiwana {r}"))
print("   inna stawka niz oczekiwana:", len(v)); [print(x) for x in v]
# ---------------------------------------------------------------- 4. wyslane bez FS
print("\n== 4. WYSLANE / DORECZONE BEZ FS (wartosc > 0, nie partner, nie Amazon)")
SHIP = {"U kuriera – bez faktury", "Doręczone – bez faktury", "Zrealizowane", "Oczekuje na kuriera", "Wysłane", "Zarejestrowane", "Zwrot do nadawcy"}
n = 0
for o in orders:
    if st(o) in SHIP and tot(o) > 0 and not FS.match(f2(o)) and not fv.is_monthly(o) and o.get("order_source") != "amazon":
        n += 1; print(R(o, f"| P1 {'pusty' if not f1(o) else ('ZAIMP' if 'ZAIMP' in f1(o) else 'inne')} paczka {'T' if (o.get('delivery_package_nr') or '').strip() else 'N'}"))
print("   razem", n)
# ---------------------------------------------------------------- 5. droga PDF do kupujacego
print("\n== 5. DROGA PDF DO KUPUJACEGO (FS z PDF od 01.12)")
D1 = calendar.timegm((2026, 12, 1, 0, 0, 0)) - 3600
MAILSRC = {"shop", "empik", "arena", "erli_connector", "erli", "kauflandpl", "kauflandde", "kauflandcz", "kauflandsk", "ceneo", "mediaexpert", "personal"}
cnt = Counter(); prob = []
for o in orders:
    pdf = [x for x in byo.get(o["order_id"], []) if (x.get("external_invoice_number") or "").strip()]
    if not pdf or int(pdf[0]["date_add"]) < D1: continue
    s = o.get("order_source"); mark = cx(o, "Faktura w serwisie"); em = "@" in (o.get("email") or "")
    want = str(o.get("want_invoice")) == "1"
    cnt[(s, "znacznik" if mark else "-", "mail" if em else "brak@", "chceFV" if want else "nie")] += 1
    if s in ("kauflandpl", "kauflandde", "kauflandcz", "kauflandsk", "pigu", "emag") and not mark: prob.append(R(o, "| brak znacznika, PDF " + T(pdf[0]["date_add"])))
    if s == "allegro" and want and not mark: prob.append(R(o, "| Allegro chce FV, brak znacznika, PDF " + T(pdf[0]["date_add"])))
    if s in MAILSRC and not em: prob.append(R(o, "| zrodlo mailowe, a e-mail bez @"))
for k, c in sorted(cnt.items(), key=str): print("  ", c, k)
print("   do sprawdzenia:", len(prob)); [print(x) for x in prob]
print("   numery zamowien ze zrodel MAILOWYCH z PDF od 01.12 (do porownania z Wyslane w biuro@):")
L = []
for o in orders:
    pdf = [x for x in byo.get(o["order_id"], []) if (x.get("external_invoice_number") or "").strip()]
    if pdf and int(pdf[0]["date_add"]) >= D1 and o.get("order_source") in MAILSRC:
        L.append(f"{o['order_id']}({o.get('order_source')[:4]},{T(pdf[0]['date_add'])[:5]})")
print("   ", len(L)); [print("    ", " ".join(L[i:i+9])) for i in range(0, len(L), 9)]
# ---------------------------------------------------------------- 6. numery przesylek
print("\n== 6. WYSLANE BEZ NUMERU PRZESYLKI W BASE (od 01.12, wartosc > 0)")
n = 0; pk = Counter()
for o in orders:
    if int(o["date_confirmed"]) < D1: continue
    e = cx(o, "Magazyn – etap")
    if e.startswith(("u kuriera", "zrealizowane")):
        has = bool((o.get("delivery_package_nr") or "").strip())
        pk[(S(o), "nr" if has else "BRAK")] += 1
        if not has and tot(o) > 0: n += 1; print(R(o))
print("   razem", n, "|", dict((f"{a} {b}", c) for (a, b), c in sorted(pk.items())))
# ---------------------------------------------------------------- 7. pozycje bez powiazania
print("\n== 7. POZYCJE BEZ POWIAZANIA Z KATALOGIEM / BEZ SKU (od 01.12)")
c7 = defaultdict(list)
for o in orders + unconf:
    if int(o["date_add"]) < D1: continue
    for p in o.get("products", []):
        pid = str(p.get("product_id") or "0"); sku = (p.get("sku") or "").strip()
        if pid in ("0", "") or not sku:
            c7[(S(o), p.get("storage"), str(p.get("storage_id")), sku or "BEZ SKU", "pid0" if pid in ("0", "") else "pid")].append(o["order_id"])
for k, ids in sorted(c7.items(), key=lambda kv: -len(kv[1])): print("  ", len(ids), k, ids[:6])
# ---------------------------------------------------------------- 8. statusy / wiszace
print("\n== 8. WISZACE")
print("   statusy:", dict(Counter(st(o) for o in orders + unconf)))
for o in sorted(unconf, key=lambda o: o["date_add"]): print(R(o, "| NIEPOTWIERDZONE"))
for o in orders:
    if st(o) in ("Nowe zamówienia", "Do wysłania", "Niezafakturowane", "Sprawdzenie VAT", "Do zafakturowania", "Przykładowy status", "AI – do sprawdzenia", "Proforma – czeka na wpłatę"):
        print(R(o, f"| oplacono {o.get('payment_done')} w statusie od {T(o['date_in_status'])}"))
# ---------------------------------------------------------------- 9. duble zamowien
print("\n== 9. MOZLIWE DUBLE ZAMOWIEN (od 01.12: ten sam nr zewnetrzny albo ten sam e-mail+SKU w 72 h)")
ex = defaultdict(list); em = defaultdict(list)
for o in orders + unconf:
    if int(o["date_add"]) < D1 or st(o) == "Anulowane": continue
    if (o.get("external_order_id") or "").strip(): ex[(o.get("order_source"), o["external_order_id"].strip())].append(o["order_id"])
    k = ((o.get("email") or "").strip().lower(), tuple(sorted((p.get("sku") or "") for p in o.get("products", []))))
    if "@" in k[0] and "egrzejniki" not in k[0] and "elna" not in k[0]: em[k].append((int(o["date_add"]), o["order_id"]))
print("   nr zewn.:", [v for v in ex.values() if len(v) > 1])
print("   e-mail+SKU:", [[i for _, i in sorted(v)] for v in em.values() if len(v) > 1 and max(v)[0] - min(v)[0] < 72 * 3600])
# ---------------------------------------------------------------- 10. czas do faktury
print("\n== 10. OD UTWORZENIA FS W BASE: ostatnie 15 PDF")
for x in sorted(ext, key=lambda x: int(x["date_add"]))[-15:]:
    o = O.get(int(x["order_id"]))
    print(f"   {x['external_invoice_number']:16s} zam {x['order_id']} PDF {T(x['date_add'])} | {S(o) if o else '?'} | {st(o) if o else '?'} | firma={'T' if o and fv.is_firm(o) else 'N'}")
