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
FS = re.compile(r"^FS/\d+/\d+/\d{4}$")
def f2(o): return (o.get("extra_field_2") or "").strip()


# v11: sprawdzenie PDF nowych faktur (szablon z kontem) - TYLKO ODCZYT, bez danych osobowych i bez numeru konta
import base64, io, subprocess, sys
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--user", "--break-system-packages", "pypdf"], check=True)
import site; sys.path.append(site.getusersitepackages())
from pypdf import PdfReader
def firma(o): return bool(re.sub(r"\D", "", str(o.get("invoice_nip") or "")))
OD = int(os.environ.get("OD_NR") or "148")
def nr(o):
    a = f2(o).split("/"); return int(a[3]) * 100 + int(a[2]), int(a[1])
kand = [o for o in orders if FS.match(f2(o)) and nr(o)[0] == 202612 and nr(o)[1] >= OD]
print("\n== PDF faktur od FS/%d/12/2026 (teraz %s)" % (OD, T(now)))
for o in sorted(kand, key=nr):
    inv = [x for x in call("getInvoices", {"order_id": o["order_id"], "get_external_invoices": True}).get("invoices", []) if (x.get("external_invoice_number") or "").strip()]
    info = "BRAK PDF"
    if inv:
        f = call("getInvoiceFile", {"invoice_id": inv[-1]["invoice_id"], "get_external": True})
        b = f.get("invoice", "")
        if b.startswith("data:"):
            b = b[5:]
            if "," in b[:100]: b = b.split(",", 1)[1]
        raw = base64.b64decode(b) if b else b""
        try:
            r = PdfReader(io.BytesIO(raw)); t = " ".join((pg.extract_text() or "") for pg in r.pages)
            tt = re.sub(r"\s+", " ", t)
            forma = [w for w in ("zap\u0142acono online", "pobranie", "przelew", "got\u00f3wka", "karta") if w in tt.lower()]
            konto = len(re.findall(r"Nr rachunku", tt))
            info = "PDF %d B, stron %d, nr zgodny %s, konto x%d, forma %s, MPP %s" % (len(raw), len(r.pages), "T" if f2(o) in tt.replace(" ", "") or f2(o) in tt else "N", konto, forma, "T" if "podzielonej" in tt.lower() else "N")
        except Exception as e:
            info = "PDF %d B, nie odczytany: %s" % (len(raw), type(e).__name__)
    print("  ", f2(o), o["order_id"], "|", src.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source")), "|", o.get("payment_method") or "(puste)", "|", o.get("currency"), "| firma", "T" if firma(o) else "N", "|", statuses.get(o["order_status_id"]), "|", info)
print("\n== czekaja na FS")
for o in orders:
    if o["order_status_id"] in (166441, 177003, 177134): print("  ", o["order_id"], statuses.get(o["order_status_id"]), T(o.get("date_in_status")), f2(o) or "-", "|", o.get("payment_method") or "(puste)", "| firma", "T" if firma(o) else "N")
print("\n== ostatnie zamowienia wedlug zrodla (od 19.12)")
D19 = calendar.timegm((2026, 12, 18, 23, 0, 0))
un = fetch({"date_from": D19, "get_unconfirmed_orders": True}, "date_add")
g = defaultdict(list)
for o in un:
    if int(o["date_add"]) >= D19: g[src.get((o.get("order_source"), str(o.get("order_source_id"))), o.get("order_source"))].append(int(o["date_add"]))
for k, v in sorted(g.items(), key=lambda x: -max(x[1])): print("  ", k, ":", len(v), "ostatnie", T(max(v)))
print("\n== zmiany statusu dzis (kandydaci na FS)")
DZIS = calendar.timegm((2026, 12, 21, 23, 0, 0))
for o in sorted(orders, key=lambda x: int(x.get("date_in_status") or 0)):
    if int(o.get("date_in_status") or 0) >= DZIS: print("  ", T(o["date_in_status"]), o["order_id"], statuses.get(o["order_status_id"]), "| paczka", "T" if (o.get("delivery_package_nr") or "").strip() else "N", "|", f2(o) or "-", "|", o.get("payment_method") or "(puste)", "| firma", "T" if firma(o) else "N")
print("\n== zamowienia na magazynie bez FS (nie partnerzy) - z tych moze byc nastepna FS")
ET = FID.get("Magazyn – etap"); 
for o in sorted(orders, key=lambda x: x["order_id"]):
    if FS.match(f2(o)): continue
    st = statuses.get(o["order_status_id"]) or ""
    if o["order_status_id"] in (37715, 177045, 177046, 177047, 177048, 177049, 177050, 37713, 166440) or st in ("Do wysłania",):
        if fv.is_monthly(o) if hasattr(fv, "is_monthly") else False: continue
        x = o.get("custom_extra_fields") or {}
        s = round(sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o.get("products") or []) + float(o.get("delivery_price") or 0), 2)
        if s <= 0: continue
        print("  ", o["order_id"], "|", st, "|", (x.get(str(ET)) or "-") if isinstance(x, dict) else "-", "|", o.get("order_source"), "|", o.get("payment_method") or "(puste)", "|", s, o.get("currency"), "| opl.", o.get("payment_done"), "| firma", "T" if firma(o) else "N", "| paczka", "T" if (o.get("delivery_package_nr") or "").strip() else "N")
print("\n== przerwy w zamowieniach sklepow (>= 18 h), od 01.11")
for nm in ("shop:elna-service.pl", "shop:elna-baltics"):
    t = sorted(int(o["date_add"]) for o in orders if src.get((o.get("order_source"), str(o.get("order_source_id")))) == nm)
    t.append(now)
    print("  ", nm, "| zamowien", len(t) - 1)
    for a, b in zip(t, t[1:]):
        lim = 18 if nm.endswith(".pl") else 48
        if b - a >= lim * 3600: print("      ", T(a), "->", T(b), "|", round((b - a) / 3600, 1), "h")
print("\n== elna-service.pl: zamowienia wg platnosci - pierwsze i ostatnie, liczba od 01.11 / od 10.12")
pm = defaultdict(list)
for o in orders:
    if src.get((o.get("order_source"), str(o.get("order_source_id")))) == "shop:elna-service.pl": pm[o.get("payment_method") or "(puste)"].append(int(o["date_add"]))
D10 = calendar.timegm((2026, 12, 10, 0, 0, 0)) - 3600
for k, v in sorted(pm.items(), key=lambda x: -len(x[1])): print("  ", k, "| od 01.11:", len(v), "| od 10.12:", sum(1 for t in v if t >= D10), "| pierwsze", T(min(v)), "| ostatnie", T(max(v)))
print("== dziennie od 10.12 (PL):", " ".join(f"{d}:{n}" for d, n in sorted(Counter(T(t)[:5] for v in pm.values() for t in v if t >= D10).items())))
wk = defaultdict(int)
for v in pm.values():
    for t in v: wk[T(t)[3:5] + "." + T(t)[:2]] += 1
days = sorted(wk.items()); print("== dni z mniej niz 3 zamowieniami:", [d for d, n in days if n < 3], "| srednio", round(sum(wk.values()) / max(1, len(wk)), 1))
print("\n== SKU pozycji bez ceny zakupu w EKONOMIKA 12/2026")
KEY = ("50x42", "Trapezium 8 z timerem", "szczotkowany ELNA Vertical 6", "Ladder 6 White")
for o in sorted(orders, key=lambda x: x["order_id"]):
    if int(o["date_add"]) < calendar.timegm((2026, 12, 1, 0, 0, 0)) - 3600: continue
    for p in o.get("products") or []:
        if any(k.lower() in (p.get("name") or "").lower() for k in KEY): print("  ", o["order_id"], "|", o.get("order_source"), "|", p.get("sku") or "(brak SKU)", "|", p.get("name"), "|", p.get("quantity"), "|", p.get("price_brutto"), o.get("currency"))
