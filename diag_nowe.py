#!/usr/bin/env python3
"""Diagnostyka 23.12 - zamowienia w 'Nowe zamowienia' i platnosci. TYLKO ODCZYT (get*), bez danych osobowych."""
import json, os, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
BLT = os.environ["BLT"]; TZ = timezone(timedelta(hours=1))
def bl(method, params):
    if not method.startswith("get"): raise RuntimeError("zablokowano zapis: " + method)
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
st = {s["id"]: s["name"] for s in bl("getOrderStatusList", {})["statuses"]}
t = lambda x: datetime.fromtimestamp(int(x), TZ).strftime("%d.%m %H:%M") if x else "-"
nowe = [k for k, v in st.items() if v.strip().lower().startswith("nowe")]
rows = []
for sid in nowe:
    rows += bl("getOrders", {"status_id": sid, "date_from": int(time.time()) - 60*86400, "get_unconfirmed_orders": True, "include_custom_extra_fields": True})["orders"]
for oid in (88213002, 88760817):
    if not any(o["order_id"] == oid for o in rows):
        rows += bl("getOrders", {"order_id": oid, "get_unconfirmed_orders": True, "include_custom_extra_fields": True})["orders"]
for o in rows:
    suma = sum(float(p["price_brutto"]) * float(p["quantity"]) for p in o["products"]) + float(o.get("delivery_price") or 0)
    ce = o.get("custom_extra_fields") or {}
    etap = ce.get("53378") if isinstance(ce, dict) else ""
    print(o["order_id"], "|", st.get(o["order_status_id"]), "| dodane", t(o["date_add"]), "| w statusie od", t(o["date_in_status"]), "|", o["order_source"], o.get("order_source_id"), "|", o["payment_method"], "| COD", o.get("payment_method_cod"), "|", round(suma, 2), o["currency"], "| opl.", o.get("payment_done"), "|", o.get("delivery_method"), "|", o.get("delivery_country_code"), "| etap:", etap, "| paczka:", bool(o.get("delivery_package_nr")), "| SKU:", ", ".join(f'{p["sku"]}x{p["quantity"]}' for p in o["products"]), "| potw.:", o.get("confirmed"), "| uwagi (dl.):", len(o.get("admin_comments") or ""))
