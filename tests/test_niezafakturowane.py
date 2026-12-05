"""Robot "niezafakturowane": Do zafakturowania > 60 min -> 177003, bez partnerow i 0 zl; OpSync stoi -> alarm.
Bez sieci. python3 -m unittest discover -s tests -v"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import niezafakturowane as m

NOW = 1_800_000_000


def order(oid, minutes, **kw):
    o = {"order_id": oid, "order_status_id": 166441, "date_add": NOW - 86400, "date_in_status": NOW - minutes * 60,
         "email": "jan@example.pl", "products": [{"price_brutto": "100", "quantity": "1"}], "delivery_price": "0",
         "order_source": "shop"}
    o.update(kw)
    return o


class Rules(unittest.TestCase):
    def test_skip_reasons(self):
        self.assertIsNone(m.skip_reason(order(1, 61), NOW))
        self.assertEqual(m.skip_reason(order(1, 30), NOW), "krocej niz 60 min")
        self.assertEqual(m.skip_reason(order(1, 90, email="sklep@egrzejniki.pl"), NOW), "partner")
        self.assertEqual(m.skip_reason(order(1, 90, invoice_company="NALOKALU Marek"), NOW), "partner")
        self.assertEqual(m.skip_reason(order(1, 90, delivery_company="Gardhill i Sverige AB"), NOW), "partner")
        self.assertEqual(m.skip_reason(order(1, 90, email="purchase@hillceramic.se"), NOW), "partner")
        self.assertEqual(m.skip_reason(order(1, 90, order_source="blconnect"), NOW), "partner")
        self.assertEqual(m.skip_reason(order(1, 90, products=[{"price_brutto": "0", "quantity": "1"}]), NOW), "0 zl")
        self.assertEqual(m.skip_reason(order(1, 90, extra_field_2="FS/12/12/2026"), NOW), "ma FS")
        self.assertEqual(m.skip_reason(order(1, 90, extra_field_1="[ZAIMPORTOWANE]"), NOW), "OpSync zaimportowal")
        self.assertEqual(m.skip_reason(order(1, 90, order_status_id=37715), NOW), "inny status")
        self.assertIsNone(m.skip_reason(order(1, 90, email="grzejniki.max@gmail.com"), NOW))   # wlasna skrzynka MAX

    def test_write_guard(self):
        for method, params in (("setOrderStatus", {"order_id": 1, "status_id": 37715}),
                               ("setOrderStatus", {"order_id": 1, "status_id": 177003, "x": 1}),
                               ("setOrderFields", {"order_id": 1, "extra_field_1": "x"}),
                               ("addInvoice", {"order_id": 1})):
            with self.assertRaises(RuntimeError, msg=method):
                m.bl(method, params)


class Main(unittest.TestCase):
    def run_main(self, orders, invoices, apply="1", status_after=177003):
        calls = []

        def fake_bl(method, params):
            calls.append((method, params))
            if method == "getInvoices":
                return {"invoices": [{"invoice_id": i} for i in range(invoices)]}
            if method == "getOrders" and "order_id" in params:
                return {"orders": [{"order_id": params["order_id"], "order_status_id": status_after}]}
            if method == "getOrders":
                return {"orders": orders}
            return {}
        with mock.patch.dict(os.environ, {"BLT": "t", "APPLY": apply}), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m.time, "sleep"), mock.patch.object(m, "send_mail") as mail:
            try:
                m.main(now=NOW)
            finally:
                self.mail = mail
        return calls

    def writes(self, calls):
        return [c for c in calls if not c[0].startswith("get")]

    def test_moves_only_eligible(self):
        calls = self.run_main([order(1, 90), order(2, 30), order(3, 90, email="sklep@egrzejniki.pl")], invoices=3)
        self.assertEqual(self.writes(calls), [("setOrderStatus", {"order_id": 1, "status_id": 177003})])

    def test_dry_run_moves_nothing(self):
        calls = self.run_main([order(1, 90)], invoices=3, apply="0")
        self.assertEqual(self.writes(calls), [])

    def test_opsync_stopped_alarm_and_no_moves(self):
        captured = []

        def fake_bl(method, params):
            captured.append(method)
            if method == "getInvoices":
                return {"invoices": []}
            return {"orders": [order(1, 90), order(2, 120)]}
        with mock.patch.dict(os.environ, {"BLT": "t", "APPLY": "1"}), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m, "send_mail") as mail:
            with self.assertRaises(SystemExit) as e:
                m.main(now=NOW)
        self.assertIn("brak faktur", str(e.exception))
        mail.assert_called_once()
        self.assertNotIn("setOrderStatus", captured)

    def test_nothing_to_move_no_alarm_even_without_invoices(self):
        calls = self.run_main([order(1, 30)], invoices=0)
        self.assertEqual(self.writes(calls), [])
        self.mail.assert_not_called()

    def test_verify_after_move(self):
        with self.assertRaises(SystemExit) as e:
            self.run_main([order(1, 90), order(2, 90)], invoices=1, status_after=166441)
        self.assertIn("po zmianie", str(e.exception))


if __name__ == "__main__":
    unittest.main()
