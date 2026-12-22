#!/usr/bin/env python3
"""Diagnostyka 23.12 - ciaglosc numerow zamowien sklepow Shopify w Base. TYLKO ODCZYT (get*).
W logu: numery zamowien i daty - bez imion, adresow, e-maili (repo publiczne)."""
import json, os, re, time, urllib.parse, urllib.request
from collections import defaultdict
BLT = os.environ["BLT"]
def bl(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": BLT})
            j = json.load(urllib.request.urlopen(req, timeout=90))
            if j.get("status") != "SUCCESS": raise RuntimeError(f"{method}: {j.get('error_code')}")
            return j
        except Exception:
            if i == 4: raise
            time.sleep(6 * (i + 1))
src = {}
for typ, d in bl("getOrderSources", {}).get("sources", {}).items():
    for sid, name in (d.items() if isinstance(d, dict) else []): src[(typ, str(sid))] = name
frm, bo = int(time.time()) - 60 * 86400, {}
while True:
    r = bl("getOrders", {"date_from": frm, "get_unconfirmed_orders": True}).get("orders", [])
    for o in r: bo[o["order_id"]] = o
    if len(r) < 100: break
    nf = max(int(o["date_add"]) for o in r); frm = nf if nf > frm else nf + 1
T = lambda ts: time.strftime("%d.%m %H:%M", time.localtime(int(ts or 0) + 3600))
by = defaultdict(list)
for o in bo.values():
    if o.get("order_source") == "shop":
        by[src.get(("shop", str(o.get("order_source_id"))), o.get("order_source_id"))].append(o)
print("zamowien (60 dni):", len(bo))
for name, lst in sorted(by.items(), key=lambda x: str(x[0])):
    nums = {}
    for o in lst:
        for k in ("external_order_id", "shop_order_id"):
            m = re.fullmatch(r"#?(\d{3,6})", str(o.get(k) or ""))
            if m: nums.setdefault(int(m.group(1)), []).append(o); break
    if not nums:
        print("==", name, len(lst), "brak numerow; przyklad pol:", str(lst[0].get("external_order_id"))[:20], str(lst[0].get("shop_order_id"))[:20]); continue
    hi = max(nums); odst = sorted(n for n in nums if n < hi - 1500); [print('     numer spoza zakresu:', n, [o['order_id'] for o in nums[n]], T(nums[n][0]['date_add'])) for n in odst]
    for n in odst: nums.pop(n)
    lo = min(nums)
    bez = [o['order_id'] for o in lst if not any(o in v for v in nums.values())]; print('     bez numeru:', bez[:10])
    miss = [n for n in range(lo, hi + 1) if n not in nums]
    dup = {n: [o["order_id"] for o in v] for n, v in nums.items() if len(v) > 1}
    print(f"== {name}: {len(lst)} zam., numery {lo}-{hi} (ostatnie {T(nums[hi][0]['date_add'])}), brakuje {len(miss)}: {miss[:40]}, podwojne: {dict(list(dup.items())[:10])}")
    for n in miss[:15]:
        a = max((k for k in nums if k < n), default=None); b = min((k for k in nums if k > n), default=None)
        print(f"     {n}: miedzy {a} ({T(nums[a][0]['date_add']) if a else '-'}) a {b} ({T(nums[b][0]['date_add']) if b else '-'})")
print("== zamowienia spoza sklepow, ktore Base dopisal do sklepu (shop_order_id != 0), 60 dni")
mb = {1400,1401,1404,1405,1407,1409,1411,1414,1416,1417,1421,1422}
got = {}
for o in sorted(bo.values(), key=lambda x: x["date_add"]):
    s = str(o.get("shop_order_id") or "0")
    if o.get("order_source") != "shop" and s not in ("0", ""):
        m = re.search(r"(\d{3,6})$", s)
        n = int(m.group(1)) if m else None
        if n in mb: got.setdefault(n, []).append(o["order_id"])
        print("  ", o["order_id"], o.get("order_source"), T(o["date_add"]), "nr w sklepie", s[-14:])
print("brakujace numery Baltyki odnalezione:", {k: got.get(k) for k in sorted(mb)})
print("bez numeru w sklepie PL:", [(o["order_id"], T(o["date_add"]), str(o.get("external_order_id"))[:20], str(o.get("shop_order_id"))[:20]) for o in bo.values() if o["order_id"] in (82888055, 85026974, 81526459, 84465004)])
