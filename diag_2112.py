#!/usr/bin/env python3
"""Diagnostyka 22.12 v12 - nowa kontrola straznika "nowy sposob platnosci" na prawdziwych danych. TYLKO ODCZYT, bez e-maila."""
import os, time
import watchdog as wd
real = wd.bl
def ro(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    return real(method, params)
wd.bl = ro
now = int(time.time())
for days in (14, 52):
    orders = wd.fetch_orders({"date_confirmed_from": now - days * 86400, "get_unconfirmed_orders": False}, "date_confirmed")
    print("== %d dni: zamowien %d, nowe sposoby: %s" % (days, len(orders), wd.check_pay_methods(orders)))
un = wd.fetch_orders({"date_from": now - 14 * 86400, "get_unconfirmed_orders": True}, "date_add")
print("== takze niepotwierdzone 14 dni:", len(un), wd.check_pay_methods(un))
