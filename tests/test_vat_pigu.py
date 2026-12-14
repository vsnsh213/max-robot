"""Pigu: stawka VAT kraju kupujacego (OSS), mimo ze adres dostawy to magazyn Pigu w Polsce (bez sieci).
python3 -m unittest discover -s tests -v"""
import os, sys, io, unittest, contextlib
from unittest import mock

os.environ.setdefault("BLT", "test-token-niezywy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fix_vat as fv
import batch_invoice as bi

DO_ZAF, GATE = 166441, 180001


def prod(rate, price=100.0, opid=11):
    return {"tax_rate": rate, "price_brutto": price, "quantity": 1, "sku": "BE20406", "order_product_id": opid}


def pigu(**kw):
    # tak wyglada zamowienie Pigu po regule Base 219254: dostawa = magazyn Pigu w PL, kupujacy w danych do faktury
    # (dane fikcyjne)
    o = {"order_id": 1, "order_status_id": GATE, "order_source": "pigu", "order_source_id": 4552,
         "delivery_country_code": "PL", "invoice_country_code": "LT", "invoice_nip": "", "invoice_company": "",
         "invoice_fullname": "Jonas Test", "invoice_address": "Testo g. 1", "invoice_postcode": "01001",
         "invoice_city": "Vilnius", "invoice_state": "",
         "delivery_fullname": "Hub Test", "delivery_company": "HUBTEST/PIGU", "delivery_address": "Testowa 1",
         "delivery_postcode": "05-850", "delivery_city": "Duchnice", "delivery_state": "",
         "email": "hub@example.com", "admin_comments": "", "products": [prod(23)], "date_add": 1000,
         "extra_field_1": "", "extra_field_2": ""}
    o.update(kw)
    return o


def rates(o):
    return [t for _, t in fv.vat_changes(o)]


class PiguRates(unittest.TestCase):
    def test_buyer_country_rate_not_pl(self):
        self.assertEqual(rates(pigu(invoice_country_code="LT")), [21])
        self.assertEqual(rates(pigu(invoice_country_code="LV")), [21])
        self.assertEqual(rates(pigu(invoice_country_code="EE")), [24])
        self.assertEqual(rates(pigu(invoice_country_code="FI")), [25.5])

    def test_lowercase_and_spaces_in_country(self):
        self.assertEqual(rates(pigu(invoice_country_code=" lt ")), [21])

    def test_zero_rate_also_fixed(self):
        self.assertEqual(rates(pigu(products=[prod(0)])), [21])

    def test_already_right_no_change(self):
        self.assertEqual(rates(pigu(products=[prod(21)])), [])
        self.assertEqual(rates(pigu(invoice_country_code="EE", products=[prod(24)])), [])

    def test_zero_price_line_skipped(self):
        self.assertEqual(rates(pigu(products=[prod(23, price=0)])), [])

    def test_no_invoice_country_falls_back_to_delivery(self):
        self.assertEqual(fv.vat_country(pigu(invoice_country_code="")), "PL")
        self.assertEqual(rates(pigu(invoice_country_code="", products=[prod(0)])), [23])
        self.assertEqual(rates(pigu(invoice_country_code="")), [])

    def test_buyer_in_pl_gets_23(self):
        self.assertEqual(rates(pigu(invoice_country_code="PL", products=[prod(0)])), [23])

    def test_buyer_outside_eu_untouched(self):
        self.assertEqual(rates(pigu(invoice_country_code="NO")), [])

    def test_pigu_firm_untouched(self):
        firm = pigu(invoice_country_code="LV", invoice_company="SIA Test", invoice_nip="LV40003000000",
                    products=[prod(0)])
        self.assertTrue(fv.is_firm(firm))
        self.assertEqual(rates(firm), [])
        self.assertFalse(fv.eu_firm_without_vat_id(firm))

    def test_rates_table_for_pigu_countries(self):
        self.assertEqual({c: fv.OSS[c] for c in ("LT", "LV", "EE", "FI")},
                         {"LT": 21, "LV": 21, "EE": 24, "FI": 25.5})


class OtherSourcesUnchanged(unittest.TestCase):
    def shop(self, **kw):
        return pigu(order_source="shop", order_source_id=6008578, **kw)

    def test_shop_still_by_delivery_country(self):
        self.assertEqual(fv.vat_country(self.shop(invoice_country_code="LT", delivery_country_code="PL")), "PL")
        self.assertEqual(rates(self.shop(invoice_country_code="LT", delivery_country_code="PL", products=[prod(0)])), [23])
        self.assertEqual(rates(self.shop(invoice_country_code="GB", delivery_country_code="LT", products=[prod(0)])), [21])

    def test_shop_same_country(self):
        self.assertEqual(rates(self.shop(invoice_country_code="LT", delivery_country_code="LT", products=[prod(0)])), [21])
        self.assertEqual(rates(self.shop(invoice_country_code="", delivery_country_code="DE", products=[prod(0)])), [19])


class CountryMismatchWarning(unittest.TestCase):
    def test_flag(self):
        shop = dict(order_source="shop", order_source_id=6008578)
        self.assertTrue(fv.country_mismatch(pigu(invoice_country_code="GB", delivery_country_code="LT", **shop)))
        self.assertTrue(fv.country_mismatch(pigu(invoice_country_code="LT", delivery_country_code="PL", **shop)))
        self.assertFalse(fv.country_mismatch(pigu()))  # Pigu ma wlasna regule
        self.assertFalse(fv.country_mismatch(pigu(invoice_country_code="LT", delivery_country_code="LT", **shop)))
        self.assertFalse(fv.country_mismatch(pigu(invoice_country_code="", delivery_country_code="LT", **shop)))
        self.assertFalse(fv.country_mismatch(pigu(invoice_country_code="DE", delivery_country_code="LT",
                                                  invoice_company="GmbH", **shop)))  # firma - nie dotyczy


class Api:
    def __init__(self, by_status, packages=None):
        self.by_status, self.calls = by_status, []
        # domyslnie paczka z numerem (etykieta wydrukowana), jak przy wejsciu do bramki po "Utworzono przesylke"
        self.packages = [{"courier_code": "dhl", "courier_package_nr": "JJDTEST1"}] if packages is None else packages

    def __call__(self, method, params):
        self.calls.append((method, params))
        if method == "getOrderPackages":
            return {"packages": self.packages}
        if method == "getOrderStatusList":
            return {"statuses": [{"id": GATE, "name": "Sprawdzenie VAT"}]}
        if method == "getOrders":
            if "order_id" in params:
                return {"orders": [x for lst in self.by_status.values() for x in lst if x["order_id"] == params["order_id"]]}
            return {"orders": list(self.by_status.get(params["status_id"], []))}
        return {"status": "SUCCESS"}

    def writes(self):
        return [(m, p) for m, p in self.calls if m.startswith(("set", "add", "update", "delete"))]


def run(api, apply=True):
    out = io.StringIO()
    with mock.patch.object(fv, "call", api), mock.patch.object(fv, "APPLY", apply), \
            mock.patch.object(fv, "GATE_STATUS_NAME", "Sprawdzenie VAT"), contextlib.redirect_stdout(out):
        fv.main()
    return out.getvalue()


class GateWithPigu(unittest.TestCase):
    def test_gate_swaps_recipient_then_vat_then_status(self):
        api = Api({GATE: [pigu(invoice_country_code="LV", invoice_city="Riga")]})
        out = run(api)
        w = api.writes()
        # najpierw odbiorca (adres dostawy = kupujacy), potem VAT, na koncu status
        self.assertEqual([m for m, _ in w], ["setOrderFields", "setOrderProductFields", "setOrderStatus"])
        f = w[0][1]
        self.assertEqual(f["delivery_country_code"], "LV")
        self.assertEqual((f["delivery_fullname"], f["delivery_company"], f["delivery_address"],
                          f["delivery_postcode"], f["delivery_city"]), ("Jonas Test", "", "Testo g. 1", "01001", "Riga"))
        self.assertIn("Paczka poszła do magazynu Pigu: Hub Test, HUBTEST/PIGU, Testowa 1, 05-850, Duchnice, PL",
                      f["admin_comments"])
        self.assertFalse(fv.no_new_invoice({"admin_comments": f["admin_comments"]}))  # notatka nie blokuje FS
        self.assertEqual(w[1][1]["tax_rate"], 21)
        self.assertEqual(w[2][1]["status_id"], DO_ZAF)
        self.assertIn("order 1 LV BE20406: VAT 23 -> 21", out)  # log z krajem stawki, nie z PL dostawy
        self.assertIn("Pigu - adres dostawy = dane kupujacego (kraj LV)", out)
        for secret in ("Jonas", "Testo", "Riga", "Hub Test", "Duchnice", "Vilnius"):
            self.assertNotIn(secret, out)  # zadnych danych osobowych ani adresow w publicznym logu

    def test_existing_seller_note_kept(self):
        api = Api({GATE: [pigu(admin_comments="pilne")]})
        run(api)
        note = api.writes()[0][1]["admin_comments"]
        self.assertTrue(note.startswith("pilne\n[robot VAT "), note)

    def test_gate_dry_run_no_writes(self):
        api = Api({GATE: [pigu()]})
        out = run(api, apply=False)
        self.assertEqual(api.writes(), [])
        self.assertIn("VAT 23 -> 21", out)
        self.assertIn("Pigu - adres dostawy = dane kupujacego (kraj LT)", out)

    def test_no_parcel_number_holds_in_gate(self):
        for pk in ([], [{"courier_code": "dhl", "courier_package_nr": ""}]):
            api = Api({GATE: [pigu()]}, packages=pk)
            out = run(api)
            self.assertEqual(api.writes(), [], pk)
            self.assertIn("ZATRZYMANE (Pigu: paczka bez numeru", out)

    def test_missing_buyer_address_holds(self):
        api = Api({GATE: [pigu(invoice_address="")]})
        out = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("ZATRZYMANE (Pigu: w danych do faktury brak", out)

    def test_already_swapped_goes_on_without_second_note(self):
        done = pigu(delivery_country_code="LT", delivery_fullname="Jonas Test", delivery_company="",
                    delivery_address="Testo g. 1", delivery_postcode="01001", delivery_city="Vilnius",
                    products=[prod(21)])
        api = Api({GATE: [done]})
        run(api)
        self.assertEqual([m for m, _ in api.writes()], ["setOrderStatus"])
        self.assertNotIn(("getOrderPackages", {"order_id": 1}), api.calls)

    def test_firm_and_other_sources_not_swapped(self):
        firm = pigu(invoice_company="SIA Test", invoice_nip="LV40003000000", invoice_country_code="LV",
                    products=[prod(0)])
        shop = pigu(order_source="shop", order_source_id=6008578, products=[prod(23)], invoice_country_code="LT",
                    delivery_country_code="LT")
        self.assertEqual(fv.hub_swap_fields(firm), {})
        self.assertEqual(fv.hub_swap_fields(shop), {})
        self.assertEqual(fv.hub_swap_fields(pigu(invoice_country_code="PL")), {})   # kupujacy w PL - krajowa
        self.assertEqual(fv.hub_swap_fields(pigu(invoice_country_code="NO")), {})   # poza UE
        self.assertIsNone(fv.hub_swap_fields(pigu(invoice_city="")))

    def test_mismatch_warning_logged_without_personal_data(self):
        shop = pigu(order_source="shop", order_source_id=6008578, invoice_country_code="GB",
                    delivery_country_code="LT", products=[prod(21)])
        api = Api({GATE: [shop]})
        out = run(api)
        self.assertIn("UWAGA kraj z danych do faktury GB inny niz kraj dostawy LT", out)
        self.assertNotIn("Jonas", out)
        self.assertEqual([m for m, _ in api.writes()], ["setOrderStatus"])  # ostrzezenie nic nie blokuje

    def test_do_zafakturowania_path_only_warns(self):
        api = Api({DO_ZAF: [pigu(order_status_id=DO_ZAF)]})
        out = run(api)
        self.assertIn("UWAGA Pigu w 'Do zafakturowania' bez bramki", out)
        self.assertNotIn("delivery_country_code", str(api.writes()))


class BatchInvoiceLog(unittest.TestCase):
    def _run(self, o):
        def api(method, params):
            if method == "getOrderStatusList":
                return {"statuses": [{"id": 37715, "name": "Wysłane"}]}
            if method == "getOrders":
                return {"orders": [o]}
            return {"status": "SUCCESS"}

        out = io.StringIO()
        with mock.patch.object(fv, "call", api), mock.patch.dict(os.environ, {"IDS": "1", "REQUIRE_PACKAGE": "0"}), \
                mock.patch.object(bi.time, "sleep", lambda s: None), contextlib.redirect_stdout(out):
            bi.main()
        return out.getvalue()

    def test_batch_skips_pigu_private_buyer(self):
        out = self._run(pigu(order_status_id=37715, invoice_country_code="EE"))
        self.assertIn("1: Pigu (osoba prywatna) - tylko przez bramke VAT", out)
        self.assertIn("do faktury: 0, pominiete: 1", out)

    def test_batch_still_handles_pigu_firm(self):
        out = self._run(pigu(order_status_id=37715, invoice_country_code="LV", invoice_company="SIA Test",
                             invoice_nip="LV40003000000", products=[prod(0)]))
        self.assertIn("1: -> Do zafakturowania", out)


if __name__ == "__main__":
    unittest.main()
