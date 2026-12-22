#!/usr/bin/env python3
"""Diagnostyka 22.12 (v2) - czy sklepy Shopify przysylaja zamowienia do Base (TYLKO ODCZYT, tylko metody get* + publiczne strony sklepow).
W logu tylko liczby, ID zamowien, numery sklepowe, SKU (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import Counter, defaultdict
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
now = int(time.time())
W = lambda ts: time.gmtime(int(ts) + 3600)
src = {}
for typ, d in call("getOrderSources", {}).get("sources", {}).items():
    for sid, name in (d.items() if isinstance(d, dict) else []):
        src[(typ, str(sid))] = name
out, p = {}, {"date_from": now - 57 * 86400, "get_unconfirmed_orders": True}
while True:
    b = call("getOrders", p).get("orders", [])
    new = [x for x in b if x["order_id"] not in out]
    for x in b: out[x["order_id"]] = x
    if len(b) < 100: break
    nd = max(int(x["date_add"]) for x in b)
    p["date_from"] = nd if new and nd > p["date_from"] else nd + 1
O = list(out.values())
days = [time.strftime("%Y-%m-%d", W(now - i * 86400)) for i in range(56, -1, -1)]
wd = {0: "pn", 1: "wt", 2: "sr", 3: "cz", 4: "pt", 5: "so", 6: "nd"}
for nm in ("elna-service.pl", "elna-baltics", "elna-serviceENG", "ELNA RO"):
    c = Counter(time.strftime("%Y-%m-%d", W(o["date_add"])) for o in O if o.get("order_source") == "shop" and src.get(("shop", str(o.get("order_source_id")))) == nm)
    print(f"\n== {nm}: zamowienia dzien po dniu (56 dni), zera: {sum(1 for d in days if not c[d])}")
    print("   " + " ".join(f"{d[8:10]}.{d[5:7]}{wd[time.strptime(d, '%Y-%m-%d').tm_wday]}:{c[d]}" for d in days))
    L = sorted((o for o in O if o.get("order_source") == "shop" and src.get(("shop", str(o.get("order_source_id")))) == nm), key=lambda o: int(o["date_add"]))[-14:]
    for o in L:
        print("     ", o["order_id"], "nr sklepu", o.get("shop_order_id"), "zewn.", (o.get("external_order_id") or "")[:24], "dodane", time.strftime("%d.%m %H:%M", W(o["date_add"])), "potw.", time.strftime("%d.%m %H:%M", W(o["date_confirmed"] or 0)), o.get("payment_method"))
print("\n== najwieksze przerwy miedzy zamowieniami elna-service.pl (56 dni, godziny)")
t = sorted(int(o["date_add"]) for o in O if o.get("order_source") == "shop" and src.get(("shop", str(o.get("order_source_id")))) == "elna-service.pl")
g = sorted(((b - a) / 3600, a) for a, b in zip(t, t[1:]))[-6:]
print("  ", [(round(h, 1), time.strftime("%d.%m %H:%M", W(a))) for h, a in g], "| teraz od ostatniego:", round((now - t[-1]) / 3600, 1), "h")
# --- publiczne strony sklepow
def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36", "Accept": "application/json,text/html"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r: return r.status, r.geturl(), r.read()
    except urllib.error.HTTPError as e: return e.code, url, b""
    except Exception as e: return type(e).__name__, url, b""
import urllib.error
for host in ("elna-service.pl", "www.elna-service.pl", "elna-baltics.com", "elna-service.com", "elnaservice.ro", "elna-ro.myshopify.com", "elnaservice.de"):
    s, u, b = get(f"https://{host}/products.json?limit=250")
    try:
        P = json.loads(b)["products"]
        v = [x for q in P for x in q["variants"]]
        off = [x.get("sku") for x in v if not x.get("available")]
        print(f"\n== {host}: HTTP {s}, koncowy host {urllib.parse.urlparse(u).netloc}, produkty {len(P)}, warianty {len(v)}, niedostepne {len(off)}: {sorted(set(map(str, off)))[:40]}")
    except Exception as e:
        print(f"\n== {host}: HTTP {s} -> {urllib.parse.urlparse(u).netloc}, brak products.json ({type(e).__name__}, {len(b)} B)")
