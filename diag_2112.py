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

print("\n== metody platnosci wg sklepu (57 dni): ile, pierwsze, ostatnie")
g = defaultdict(list)
for o in O:
    g[(o.get("order_source"), src.get((o.get("order_source"), str(o.get("order_source_id")))), o.get("payment_method") or "(puste)", str(o.get("payment_method_cod")))].append((int(o["date_add"]), o["order_id"]))
for k, v in sorted(g.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]), -len(kv[1]))):
    v.sort(); print(f"   {len(v):4d}  {k[0]}:{k[1]} | {k[2]!r} cod={k[3]} | {time.strftime('%d.%m', W(v[0][0]))} .. {time.strftime('%d.%m', W(v[-1][0]))} (ost. {v[-1][1]})")
