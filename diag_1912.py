#!/usr/bin/env python3
"""Diagnostyka 19.12 - pelny przeglad mechanizmu (TYLKO ODCZYT, tylko metody get*).
W logu tylko ID zamowien, zrodla, statusy, numery FS - bez imion, adresow, e-maili (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import Counter, defaultdict
TOKEN = os.environ["BLT"]
DAYS = int(os.environ.get("DAYS", "21"))
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(4):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS":
                raise RuntimeError(f"{method}: {j.get('error_code')} {j.get('error_message')}")
            return j
        except Exception as e:
            if i == 3: raise
            print("  ponawiam", method, type(e).__name__); time.sleep(5 * (i + 1))
now = int(time.time())
since = now - DAYS * 86400
H = 3600
statuses = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
src_names = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in d.items():
        src_names[(typ, str(sid))] = name
fields = {str(f.get("extra_field_id") or f.get("id")): f["name"] for f in call("getOrderExtraFields", {}).get("extra_fields", [])}
print("pola dodatkowe:", fields)
fid = {v: k for k, v in fields.items()}
F_SERW = fid.get("Faktura w serwisie"); F_ETAP = next((k for k, v in fields.items() if v.startswith("Magazyn") and "etap" in v), None)
F_ERR = next((k for k, v in fields.items() if v.startswith("Błąd faktury")), None)
# --- zamowienia
orders, last = [], since
while True:
    r = call("getOrders", {"date_confirmed_from": last, "get_unconfirmed_orders": False, "include_custom_extra_fields": True})
    o = r.get("orders", [])
    orders += o
    if len(o) < 100: break
    last = o[-1]["date_confirmed"] + 1
seen = set(); orders = [x for x in orders if not (x["order_id"] in seen or seen.add(x["order_id"]))]
print(f"\n== zamowien potwierdzonych {DAYS} dni: {len(orders)}")
# --- faktury (zewnetrzne = PDF Optima, wewnetrzne Base)
inv_all, lastid = [], None
while True:
    p = {"date_from": since - 10 * 86400, "get_external_invoices": True}
    if lastid: p["id_from"] = lastid
    inv = call("getInvoices", p).get("invoices", [])
    inv_all += inv
    if len(inv) < 100: break
    nl = max(int(x["invoice_id"]) for x in inv) + 1
    if lastid and nl <= lastid: break
    lastid = nl
ext = defaultdict(list); internal = []
for x in inv_all:
    n = (x.get("external_invoice_number") or "").strip()
    if n: ext[int(x["order_id"])].append((n, int(x.get("date_add") or 0)))
    else: internal.append(x)
print(f"faktur w Base (od {DAYS+10} dni): {len(inv_all)}, z PDF Optima (zewn.): {sum(len(v) for v in ext.values())}, wewnetrznych Base: {len(internal)}")
c = Counter((x.get("type"), str(x.get("series_id")), (x.get("number") or "")[:3]) for x in internal)
print("  wewnetrzne Base (typ, seria, prefiks numeru):", dict(c))
for x in internal[-8:]:
    print("   ", x.get("invoice_id"), x.get("type"), x.get("number"), "order", x.get("order_id"), time.strftime("%d.%m %H:%M", time.localtime(int(x.get("date_add") or 0))))
dbl = {k: v for k, v in ext.items() if len(v) > 1}
print("zamowienia z >1 PDF Optima (podwojna faktura?):", {k: [n for n, _ in v] for k, v in dbl.items()} or "brak")
# FS w Pole 2 - duplikaty numerow
by_fs = defaultdict(list)
for o in orders:
    fs = (o.get("extra_field_2") or "").strip()
    if fs.startswith("FS"): by_fs[fs].append(o["order_id"])
print("ten sam FS w kilku zamowieniach:", {k: v for k, v in by_fs.items() if len(v) > 1} or "brak")
# luki w numeracji FS/x/12/2026 i 11/2026
for mm in ("11", "12"):
    nums = sorted({int(m.group(1)) for k in list(by_fs) + [n for v in ext.values() for n, _ in v] for m in [re.match(rf"FS/(\d+)/{mm}/2026$", k)] if m})
    if nums:
        miss = [n for n in range(nums[0], nums[-1] + 1) if n not in nums]
        print(f"FS/../{mm}/2026 w Base: {nums[0]}..{nums[-1]} ({len(nums)} szt.), brak w Base: {miss}")
# --- per zrodlo
def src_of(o):
    return src_names.get((o.get("order_source"), str(o.get("order_source_id"))), f"{o.get('order_source')}|{o.get('order_source_id')}")
def total(o):
    return round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products", [])) + float(o.get("delivery_price") or 0), 2)
SHIPPED = {k for k, v in statuses.items() if v.startswith(("Wysłane", "U kuriera", "Doręczone", "Zrealizowane", "Zwrot"))}
NOFV = {k for k, v in statuses.items() if v.startswith(("Fakturowanie zbiorcze", "Anulowane", "Przykładowy"))}
tab = defaultdict(Counter)
problems = defaultdict(list)
for o in orders:
    s = src_of(o); st = statuses.get(o["order_status_id"], str(o["order_status_id"]))
    t = tab[s]; t["zam"] += 1
    cf = o.get("custom_extra_fields") or {}
    fs = (o.get("extra_field_2") or "").strip()
    has_fs = fs.startswith("FS"); has_pdf = o["order_id"] in ext
    if st.startswith("Anulowane"): t["anul"] += 1; continue
    tot = total(o)
    if has_fs: t["FS"] += 1
    if has_pdf: t["PDF"] += 1
    if F_SERW and str(cf.get(F_SERW) or "").strip(): t["w_serwisie"] += 1
    age_st = (now - int(o.get("date_in_status") or now)) / H
    age_c = (now - int(o.get("date_confirmed") or now)) / H
    if has_fs and not has_pdf: problems["FS bez PDF"].append((o["order_id"], s, fs, st))
    if has_pdf and not has_fs: problems["PDF bez FS w Pole 2"].append((o["order_id"], s, ext[o["order_id"]][0][0], st))
    if has_pdf and has_fs and ext[o["order_id"]][0][0] != fs: problems["Pole 2 != numer PDF"].append((o["order_id"], s, fs, ext[o["order_id"]][0][0]))
    if o["order_status_id"] in SHIPPED and not has_fs and tot >= 0.01 and age_st > 6:
        problems["wysłane >6h bez FS"].append((o["order_id"], s, st, f"{age_st:.0f}h", (o.get("extra_field_1") or "")[:20]))
    if o["order_status_id"] in SHIPPED and not (o.get("delivery_package_nr") or "").strip() and age_st > 6:
        problems["wysłane bez numeru paczki"].append((o["order_id"], s, st))
    if tot >= 0.01 and float(o.get("payment_done") or 0) + 0.01 < tot and o["order_status_id"] in SHIPPED:
        problems["wysłane, nieopłacone w Base"].append((o["order_id"], s, st, f"{o.get('payment_done')}/{tot} {o.get('currency')}", o.get("payment_method", "")[:20]))
    for p in o.get("products", []):
        if not (p.get("sku") or "").strip():
            problems["pozycja bez SKU"].append((o["order_id"], s, st, (p.get("name") or "")[:30])); break
    if st.startswith(("Nowe", "Do sprawdzenia")) and age_st > 24:
        problems[f"w '{st}' >24h"].append((o["order_id"], s, f"{age_st:.0f}h"))
    if st.startswith("Proforma") and age_st > 72:
        problems["Proforma czeka >3 dni"].append((o["order_id"], s, f"{age_st/24:.0f} dni"))
    if st.startswith(("Do zafakturowania", "Sprawdzenie VAT")) and age_st > 2:
        problems[f"w '{st}' >2h"].append((o["order_id"], s, f"{age_st:.0f}h"))
    if F_ERR and str(cf.get(F_ERR) or "").strip() and not has_fs:
        problems["Błąd faktury wypełniony"].append((o["order_id"], s, st, str(cf.get(F_ERR))[:80]))
    t["st:" + st[:14]] += 1
print("\n== per zrodlo (zam / anul / FS / PDF / Faktura w serwisie)")
for s, t in sorted(tab.items(), key=lambda kv: -kv[1]["zam"]):
    sts = {k[3:]: v for k, v in t.items() if k.startswith("st:")}
    print(f"  {s[:28]:28s} zam {t['zam']:3d} anul {t['anul']:2d} FS {t['FS']:3d} PDF {t['PDF']:3d} serwis {t['w_serwisie']:3d} | {sts}")
print("\n== problemy")
for k, v in problems.items():
    print(f"-- {k}: {len(v)}")
    for x in v[:40]: print("   ", x)
# marketplace: PDF jest, znacznik 'Faktura w serwisie' pusty (Kaufland/Pigu/eMAG)
if F_SERW:
    print("\n== PDF wgrany >3h temu, a 'Faktura w serwisie' pusta (kaufland/pigu/emag):")
    for o in orders:
        src = str(o.get("order_source")).lower()
        if not any(k in src for k in ("kaufland", "pigu", "emag")): continue
        if o["order_id"] in ext and not str((o.get("custom_extra_fields") or {}).get(F_SERW) or "").strip():
            added = ext[o["order_id"]][0][1]
            if now - added > 3 * H: print("   ", o["order_id"], src_of(o), ext[o["order_id"]][0][0], f"{(now-added)/H:.0f}h")
# katalog: stany
inv_id = None
for i in call("getInventories", {}).get("inventories", []):
    if i.get("is_default"): inv_id = i["inventory_id"]
print("\nkatalog domyslny:", inv_id)
def flags(o):
    em = (o.get("email") or "").lower(); co = (o.get("delivery_company") or "") + " " + (o.get("invoice_company") or "")
    com = ((o.get("admin_comments") or "") + " " + (o.get("user_comments") or "")).lower()
    f = []
    if not em.strip(): f.append("email-pusty")
    if "egrzejniki" in em: f.append("egrzejniki")
    if "hillceramic" in em: f.append("hillceramic")
    if "gardhill" in co.lower(): f.append("Gardhill")
    if (o.get("invoice_nip") or "").strip(): f.append("NIP")
    if "fv" in com or "faktur" in com: f.append("uwagi:FV/faktura")
    f.append("pay:" + (o.get("payment_method") or "-")[:18]); f.append(f"{total(o)}{o.get('currency')}")
    return f
print("\n== szczegoly: wyslane >6h bez FS")
byid = {o["order_id"]: o for o in orders}
for x in problems.get("wysłane >6h bez FS", []):
    o = byid[x[0]]; print("   ", x[0], x[1], x[2], flags(o), "Pole1=", (o.get("extra_field_1") or "")[:15])
print("\n== NALOKALU od 17.12 12:40 (unix 1797593... )")
T0 = int(time.mktime(time.strptime("2026-12-17 12:40", "%Y-%m-%d %H:%M")))
for o in orders:
    if src_of(o) == "NALOKALU" and int(o.get("date_add") or 0) >= T0 - 3600:
        print("   ", o["order_id"], statuses.get(o["order_status_id"]), f"zapl {o.get('payment_done')}/{total(o)}", time.strftime("%d.%m %H:%M", time.localtime(int(o.get("date_add") or 0))))
print("\n== ELNA RO wszystkie")
for o in orders:
    if src_of(o) == "ELNA RO":
        print("   ", o["order_id"], statuses.get(o["order_status_id"]), f"zapl {o.get('payment_done')}/{total(o)} {o.get('currency')}", o.get("payment_method"), "kraj", o.get("delivery_country_code"), time.strftime("%d.%m", time.localtime(int(o.get("date_add") or 0))), [p.get("sku") for p in o.get("products", [])])
print("\n== przyklady zamowien z PDF per zrodlo (do sprawdzenia wysylki FS klientowi / na platforme)")
ex = defaultdict(list)
for o in sorted(orders, key=lambda o: -int(o.get("date_confirmed") or 0)):
    if o["order_id"] in ext and len(ex[src_of(o)]) < 4:
        ex[src_of(o)].append((o["order_id"], ext[o["order_id"]][0][0], time.strftime("%d.%m %H:%M", time.localtime(ext[o["order_id"]][0][1]))))
for k, v in ex.items(): print("   ", k, v)
print("\n== order_source techniczne:", Counter((o.get("order_source"), str(o.get("order_source_id"))) for o in orders))
print("\n== Allegro: want_invoice / PDF")
for o in orders:
    if o.get("order_source") == "allegro":
        print("   ", o["order_id"], statuses.get(o["order_status_id"]), "want_invoice=", o.get("want_invoice"), "NIP" if (o.get("invoice_nip") or "").strip() else "-", "PDF" if o["order_id"] in ext else "brakPDF", (o.get("extra_field_2") or "")[:16])
print("\n== Pole 1 (inne niz ZAIMPORTOWANE)")
for o in orders:
    v = (o.get("extra_field_1") or "").strip()
    if v and "ZAIMPORTOWANE" not in v:
        print("   ", o["order_id"], src_of(o), statuses.get(o["order_status_id"]), "Pole1=", v[:20], "FS" if (o.get("extra_field_2") or "").startswith("FS") else "brakFS", total(o))
print("\n== partnerzy (egrzejniki / gardhill / hillceramic) wg statusu: liczba, suma")
pc = defaultdict(lambda: [0, 0.0, []])
for o in orders:
    em = (o.get("email") or "").lower(); co = ((o.get("delivery_company") or "") + (o.get("invoice_company") or "")).lower()
    k = "egrzejniki" if "egrzejniki" in em else ("gardhill" if "gardhill" in co or "hillceramic" in em else None)
    if not k: continue
    st = statuses.get(o["order_status_id"]); fs = (o.get("extra_field_2") or "").startswith("FS")
    x = pc[(k, st, fs)]; x[0] += 1; x[1] += total(o); x[2].append(o["order_id"])
for k, v in sorted(pc.items()): print("   ", k, v[0], round(v[1], 2), v[2][:20])
print("\n== NALOKALU 88813447 i ELNA RO (nie anulowane)")
for o in orders:
    if o["order_id"] == 88813447 or (src_of(o) == "ELNA RO" and not statuses.get(o["order_status_id"], "").startswith("Anul")):
        print("   ", o["order_id"], src_of(o), statuses.get(o["order_status_id"]), "zapl", o.get("payment_done"), "suma", total(o), o.get("currency"), "dostawa", o.get("delivery_price"), "poz", len(o.get("products", [])), [ (p.get("sku"), p.get("price_brutto"), p.get("quantity")) for p in o.get("products", [])], "pay:", o.get("payment_method"), "dodane", time.strftime("%d.%m %H:%M", time.localtime(int(o.get("date_add") or 0))))
print("\n== ostatnie 25 zamowien")
for o in sorted(orders, key=lambda o: -int(o.get("date_add") or 0))[:25]:
    print("   ", o["order_id"], src_of(o)[:16], statuses.get(o["order_status_id"]), time.strftime("%d.%m %H:%M", time.localtime(int(o.get("date_add") or 0))), "w statusie", f"{(now-int(o.get('date_in_status') or now))/H:.0f}h", "zapl", o.get("payment_done"), "/", total(o), (o.get("extra_field_2") or "")[:14])
print("\n== stany katalogu 6095 (wybrane SKU) + zera")
prods, page = {}, 1
while True:
    r = call("getInventoryProductsList", {"inventory_id": 6095, "page": page})
    pr = r.get("products", {})
    prods.update(pr)
    if len(pr) < 1000: break
    page += 1
st = {}
page = 1
while True:
    r = call("getInventoryProductsStock", {"inventory_id": 6095, "page": page})
    d = r.get("products", {})
    st.update(d)
    if len(d) < 1000: break
    page += 1
sku2 = {v.get("sku"): k for k, v in prods.items()}
for s_ in ("WE20404", "CE20406", "GE20604", "BE20404", "CE21409", "CE20604", "WE20406", "BE21908T"):
    pid = sku2.get(s_)
    print("   ", s_, pid, (st.get(pid) or st.get(int(pid) if pid else 0) or {}).get("stock") if pid else "brak karty")
zero = [v.get("sku") for k, v in prods.items() if sum(((st.get(k) or st.get(int(k)) or {}).get("stock") or {}).values()) == 0]
print("   kart:", len(prods), "z zerem:", len(zero), sorted(z for z in zero if z)[:60])
print("koniec")
