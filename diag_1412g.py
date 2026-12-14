#!/usr/bin/env python3
"""Dry 14.12 (7): jacy kurierzy / formaty numerow w paczkach W2S (APACZKA) - TYLKO ODCZYT (get*).
Bez danych osobowych: ID zamowienia, zrodlo, kod kuriera, KLASA numeru (bez pelnego numeru)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import Counter, defaultdict
TOKEN = os.environ["BLT"]
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())
def klasa(nr):
    nr = (nr or "").strip()
    if not nr: return "BRAK"
    if re.fullmatch(r"\d{13}U", nr): return "DPD(13cyfr+U)"
    if re.fullmatch(r"\d{14}", nr): return "14cyfr(DPD/GLS?)"
    if re.fullmatch(r"\d{24}", nr): return "INPOST(24cyfry)"
    if re.fullmatch(r"\d{10,11}", nr): return "10-11cyfr(DHL/GLS?)"
    if re.fullmatch(r"JJD\d+", nr): return "DHL(JJD)"
    if re.fullmatch(r"1Z\w+", nr): return "UPS(1Z)"
    if re.fullmatch(r"[A-Z]{2}\d{9}[A-Z]{2}", nr): return "POCZTA(S10)"
    return "inny(" + re.sub(r"\d", "9", re.sub(r"[A-Z]", "A", nr))[:20] + ")"
since = int(time.time()) - 30 * 86400
got, last = [], since
while True:
    r = call("getOrders", {"date_confirmed_from": last, "get_unconfirmed_orders": False})
    o = r.get("orders", [])
    got += o
    if len(o) < 100: break
    last = o[-1]["date_confirmed"] + 1
print("zamowien 30 dni:", len(got))
cnt = Counter(); przyk = defaultdict(list)
for x in got:
    mod = x.get("delivery_package_module") or "-"
    k = klasa(x.get("delivery_package_nr"))
    src = x.get("order_source")
    cnt[(src, mod, k)] += 1
    if len(przyk[(src, mod)]) < 3 and k != "BRAK":
        przyk[(src, mod)].append(x["order_id"])
for (src, mod, k), n in sorted(cnt.items(), key=lambda t: (-t[1])):
    print(f"  {src:10s} | kurier {mod:12s} | {k:22s} | {n}")
print("przyklady (order_id) per zrodlo/kurier:")
for (src, mod), ids in sorted(przyk.items()):
    print(f"  {src:10s} | {mod:12s} | {ids}")
print("koniec")
