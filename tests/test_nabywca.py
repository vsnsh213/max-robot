"""Nabywca przed FS (07.12): NIP tylko w adresie dostawy / kurier jako firma -> zatrzymanie w bramce.
python3 -m unittest discover -s tests -v"""
import os, sys, unittest
from unittest import mock

os.environ.setdefault("BLT", "test-token-niezywy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import nabywca as nb
import fix_vat as fv
from test_vat_gate import order, Api, run, GATE, DO_ZAF

FIRMA = "Kancelaria Testowa Jan Test NIP 1234563218"   # poprawna suma kontrolna


class Detect(unittest.TestCase):
    def test_nip_checksum(self):
        self.assertTrue(nb.nip_valid("1234563218"))
        self.assertFalse(nb.nip_valid("1234563219"))
        self.assertFalse(nb.nip_valid("123"))

    def test_nip_only_in_delivery_company(self):
        self.assertEqual(nb.doubt(order(delivery_company=FIRMA)), "NIP_W_DOSTAWIE")

    def test_nip_formats(self):
        for txt in ("NIP: 123-456-32-18", "nip PL 123 456 32 18", "Firma X, NIP:1234563218"):
            self.assertEqual(nb.doubt(order(delivery_company=txt)), "NIP_W_DOSTAWIE", txt)

    def test_nip_in_invoice_name_without_nip_field(self):
        self.assertEqual(nb.doubt(order(invoice_fullname="Jan Test NIP 1234563218")), "NIP_W_DOSTAWIE")

    def test_ok_when_invoice_nip_filled(self):
        self.assertEqual(nb.doubt(order(delivery_company=FIRMA, invoice_nip="1234563218",
                                        invoice_company="Kancelaria Testowa")), "")

    def test_invalid_checksum_or_no_word_nip_is_ignored(self):
        self.assertEqual(nb.doubt(order(delivery_company="Firma NIP 1234563219")), "")
        self.assertEqual(nb.doubt(order(delivery_company="Biuro 1234563218")), "")

    def test_courier_as_invoice_company(self):
        for c in ("DPD", "dpd", "DPD Polska Sp. z o.o.", "InPost", "Paczkomat InPost", "Poczta Polska"):
            self.assertEqual(nb.doubt(order(invoice_company=c)), "KURIER_JAKO_FIRMA", c)

    def test_not_courier(self):
        for c in ("Dpdex Studio", "Studio DPD Design", "UPSIDE sp. z o.o.", "Jan Test"):
            self.assertEqual(nb.doubt(order(invoice_company=c)), "", c)

    def test_reasons_have_texts(self):
        for k in ("NIP_W_DOSTAWIE", "KURIER_JAKO_FIRMA", "EMAIL", "BEZ_SKU"):
            self.assertIn(k, nb.REASON_PL)
            self.assertIn(k, nb.REASON_RU)

    def test_email(self):
        for bad in ("", "   ", None, "MichalJankowski", "Jan Kowalski", "jan@wp", "@wp.pl"):
            self.assertEqual(nb.doubt(order(email=bad)), "EMAIL", repr(bad))
        for good in ("jan@wp.pl", " jan@wp.pl ", "jan @wp.pl", "x+y@allegromail.pl"):
            self.assertEqual(nb.doubt(order(email=good)), "", repr(good))

    def test_email_regex_same_as_robot(self):
        self.assertEqual(nb.EMAIL_RE.pattern, fv.EMAIL_RE.pattern)

    def test_line_without_sku(self):
        line = {"tax_rate": 21, "price_brutto": 425.0, "quantity": 1, "order_product_id": 5}
        self.assertEqual(nb.doubt(order(products=[dict(line, sku="")])), "BEZ_SKU")
        self.assertEqual(nb.doubt(order(products=[dict(line, sku="  ")])), "BEZ_SKU")
        self.assertEqual(nb.doubt(order(products=[dict(line)])), "BEZ_SKU")          # brak klucza sku
        self.assertEqual(nb.doubt(order(products=[dict(line, sku="GE20406SATIN")])), "")
        self.assertEqual(nb.doubt(order(products=[])), "")

    def test_buyer_reasons_come_first(self):
        self.assertEqual(nb.doubt(order(invoice_company="DPD", email="")), "KURIER_JAKO_FIRMA")


class Gate(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(fv, "GATE_STATUS_NAME", "Sprawdzenie VAT")
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def test_gate_holds_order_with_nip_only_in_delivery(self):
        o = order(order_id=7, delivery_company=FIRMA, delivery_country_code="PL")
        api = Api({GATE: [o]})
        out, code = run(api)
        self.assertEqual(code, 0)
        self.assertEqual(api.writes(), [])                 # nic nie zapisane, status bez zmian
        self.assertIn("order 7: bramka - ZATRZYMANE (NIP_W_DOSTAWIE)", out)
        self.assertNotIn("1234563218", out)                # NIP nie idzie do logu (repo publiczne)

    def test_gate_holds_courier_copied_from_delivery(self):
        # brak danych do faktury -> robot kopiuje z dostawy, a tam "DPD" jako firma -> zatrzymane
        o = order(order_id=8, invoice_fullname="", delivery_company="DPD", delivery_country_code="PL")
        api = Api({GATE: [o]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("order 8: bramka - ZATRZYMANE (KURIER_JAKO_FIRMA)", out)

    def test_gate_passes_after_data_fixed(self):
        o = order(order_id=9, delivery_company=FIRMA, invoice_company="Kancelaria Testowa",
                  invoice_nip="1234563218", delivery_country_code="PL",
                  products=[{"tax_rate": 23, "price_brutto": 100.0, "quantity": 1, "sku": "BE20406", "order_product_id": 11}])
        api = Api({GATE: [o]})
        out, _ = run(api)
        self.assertIn((9, DO_ZAF), api.statuses_set())

    def test_normal_order_still_passes(self):
        o = order(order_id=10, delivery_country_code="PL",
                  products=[{"tax_rate": 23, "price_brutto": 100.0, "quantity": 1, "sku": "BE20406", "order_product_id": 11}])
        api = Api({GATE: [o]})
        run(api)
        self.assertIn((10, DO_ZAF), api.statuses_set())


if __name__ == "__main__":
    unittest.main()
