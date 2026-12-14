#!/usr/bin/env python3
"""Dry 14.12 (6): zamowienia Media Expert (tergpl) i eMAG w Base - TYLKO ODCZYT (get*).
W logu bez danych osobowych: ID zamowienia, data, status, kraj dostawy, sposob platnosci/dostawy, liczba pozycji, SKU."""
import json, os, time, urllib.parse, urllib.request
TOKEN = os.environ["BLT"]
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())

src = call("getOrderSources", {}).get("sources", {})
print("zrodla z 'tergpl'/'emag'/'media':", {k: v for k, v in src.items() if any(x in k.lower() for x in ("tergpl", "emag", "media"))})
st = {s["id"]: s["name"] for s in call("getOrderStatusList", {}).get("statuses", [])}
since = int(time.time()) - 120 * 86400
for kind in [k for k in src if any(x in k.lower() for x in ("tergpl", "emag"))]:
    for sid in src[kind]:
        got, last = [], since
        while True:
            r = call("getOrders", {"date_confirmed_from": last, "filter_order_source": kind, "filter_order_source_id": int(sid),
                                    "get_unconfirmed_orders": True})
            o = r.get("orders", [])
            got += o
            if len(o) < 100: break
            last = o[-1]["date_confirmed"] + 1
        print(f"{kind}:{sid} ({src[kind][sid]}) - zamowien 120 dni: {len(got)}")
        for x in got:
            print("  ", x["order_id"], time.strftime("%d.%m %H:%M", time.localtime(x.get("date_add", 0))),
                  "|", st.get(x.get("order_status_id"), x.get("order_status_id")),
                  "| potw.:", x.get("confirmed"), "| kraj dost.:", x.get("delivery_country_code"),
                  "| platnosc:", repr(x.get("payment_method")), "| zaplacono:", x.get("payment_done"), "/",
                  round(sum(p["price_brutto"] * p["quantity"] for p in x.get("products", [])) + x.get("delivery_price", 0), 2),
                  x.get("currency"), "| dostawa:", repr(x.get("delivery_method")),
                  "| SKU:", [p.get("sku") for p in x.get("products", [])],
                  "| Pole2:", "FS" if "FS/" in str(x.get("extra_field_2") or "") else "-")
print("koniec")
