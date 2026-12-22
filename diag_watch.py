#!/usr/bin/env python3
"""Czeka na pierwsza fakture FS >= OD_NR z PDF (TYLKO ODCZYT, tylko metody get*). W logu tylko ID zamowien, statusy, numery FS."""
import json, os, re, sys, time, urllib.parse, urllib.request, calendar
TOKEN = os.environ["BLT"]
OD = int(os.environ.get("OD_NR") or "149")
KONIEC = time.time() + 60 * int(os.environ.get("WATCH_MIN") or "80")
def call(method, params):
    if not method.startswith("get"): raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    for i in range(5):
        try:
            req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
            with urllib.request.urlopen(req, timeout=60) as r: j = json.loads(r.read().decode())
            if j.get("status") != "SUCCESS": raise RuntimeError(f"{method}: {j.get('error_code')}")
            return j
        except Exception as e:
            if i == 4: raise
            time.sleep(8 * (i + 1))
T = lambda ts: time.strftime("%d.%m %H:%M:%S", time.localtime(int(ts) + 3600))
st = {s["id"]: s["name"] for s in call("getOrderStatusList", {})["statuses"]}
OD_DATY = calendar.timegm((2026, 12, 1, 0, 0, 0)) - 3600
last = {}
PIERWSZY = True
while time.time() < KONIEC:
    out, p = {}, {"date_confirmed_from": OD_DATY, "get_unconfirmed_orders": False}
    while True:
        b = call("getOrders", p).get("orders", [])
        n0 = len(out)
        for x in b: out[x["order_id"]] = x
        if len(b) < 100: break
        nd = max(int(x["date_confirmed"]) for x in b)
        p["date_confirmed_from"] = nd if len(out) > n0 and nd > p["date_confirmed_from"] else nd + 1
    hit = []
    for i, o in out.items():
        m = re.match(r"^FS/(\d+)/12/2026$", (o.get("extra_field_2") or "").strip())
        if m and int(m.group(1)) >= OD: hit.append((int(m.group(1)), o))
        key = (o["order_status_id"], bool((o.get("delivery_package_nr") or "").strip()), (o.get("extra_field_2") or "").strip())
        if not PIERWSZY and last.get(i) != key: print(T(time.time()), "zmiana", i, "|", st.get(key[0]), "| paczka", "T" if key[1] else "N", "|", key[2] or "-", flush=True)
        last[i] = key
    PIERWSZY = False
    ok = []
    for n, o in sorted(hit, key=lambda x: x[0]):
        inv = [x for x in call("getInvoices", {"order_id": o["order_id"], "get_external_invoices": True}).get("invoices", []) if (x.get("external_invoice_number") or "").strip()]
        print(T(time.time()), "FS/%d" % n, o["order_id"], "| PDF", "T" if inv else "N", flush=True)
        if inv: ok.append(n)
    if ok: print("ZNALEZIONO", ok); sys.exit(0)
    time.sleep(120)
print("BRAK nowej FS do", T(time.time()))
