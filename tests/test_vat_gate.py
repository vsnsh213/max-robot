"""Bramka VAT (status "Sprawdzenie VAT"), bledny e-mail i pozycje bez SKU w robocie VAT (bez sieci).
python3 -m unittest discover -s tests -v"""
import os, sys, io, unittest, contextlib
from unittest import mock

os.environ.setdefault("BLT", "test-token-niezywy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fix_vat as fv

DO_ZAF, ZBIORCZE, GATE = 166441, 170391, 180001


def order(**kw):
    o = {"order_id": 1, "order_status_id": GATE, "delivery_country_code": "DE", "invoice_country_code": "",
         "invoice_nip": "", "invoice_company": "", "invoice_fullname": "Jan Test", "delivery_fullname": "Jan Test",
         "delivery_company": "", "email": "jan@example.com", "order_source": "shop",
         "products": [{"tax_rate": 0, "price_brutto": 100.0, "quantity": 1, "sku": "BE20406", "order_product_id": 11}],
         "date_add": 1000, "extra_field_1": "", "extra_field_2": ""}
    o.update(kw)
    return o


class Api:
    """Podmienia fv.call. by_status: {status_id: [zamowienia]}; fresh: {order_id: zamowienie przy ponownym odczycie}
    (domyslnie to samo, co w liscie); fail: metoda -> wyjatek przy pierwszym wywolaniu."""
    def __init__(self, by_status, statuses=None, fresh=None, fail=()):
        self.by_status = by_status
        self.statuses = [{"id": GATE, "name": "Sprawdzenie VAT"}] if statuses is None else statuses
        self.fresh = fresh or {}
        self.fail = set(fail)
        self.calls = []

    def __call__(self, method, params):
        self.calls.append((method, params))
        if method in self.fail:
            raise RuntimeError(f"{method}: blad testowy")
        if method == "getOrderStatusList":
            return {"statuses": self.statuses}
        if method == "getOrders":
            if "order_id" in params:
                oid = params["order_id"]
                if oid in self.fresh:
                    return {"orders": [self.fresh[oid]] if self.fresh[oid] else []}
                return {"orders": [x for lst in self.by_status.values() for x in lst if x["order_id"] == oid]}
            return {"orders": list(self.by_status.get(params["status_id"], []))}
        return {"status": "SUCCESS"}

    def writes(self):
        return [(m, p) for m, p in self.calls if m.startswith(("set", "add", "update", "delete"))]

    def statuses_set(self):
        return [(p["order_id"], p["status_id"]) for m, p in self.writes() if m == "setOrderStatus"]


def run(api, apply=True):
    out = io.StringIO()
    code = 0
    with mock.patch.object(fv, "call", api), mock.patch.object(fv, "APPLY", apply), contextlib.redirect_stdout(out):
        try:
            fv.main()
        except SystemExit as e:
            code = e.code or 1
    return out.getvalue(), code


class GateStatus(unittest.TestCase):
    def setUp(self):
        self.p = mock.patch.object(fv, "GATE_STATUS_NAME", "Sprawdzenie VAT")
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def gid(self, statuses):
        with mock.patch.object(fv, "call", Api({}, statuses=statuses)):
            return fv.gate_status_id()

    def test_found_by_name_ignoring_case_and_spaces(self):
        self.assertEqual(self.gid([{"id": 5, "name": "Nowe"}, {"id": GATE, "name": " sprawdzenie  VAT "}]), GATE)

    def test_missing_means_off(self):
        self.assertIsNone(self.gid([{"id": 5, "name": "Nowe"}]))

    def test_two_statuses_with_same_name_is_error(self):
        with self.assertRaises(RuntimeError):
            self.gid([{"id": GATE, "name": "Sprawdzenie VAT"}, {"id": GATE + 1, "name": "Sprawdzenie VAT"}])

    def test_gate_cannot_be_target_status(self):
        with self.assertRaises(RuntimeError):
            self.gid([{"id": DO_ZAF, "name": "Sprawdzenie VAT"}])

    def test_empty_name_disables_gate(self):
        with mock.patch.object(fv, "GATE_STATUS_NAME", ""):
            self.assertIsNone(self.gid([{"id": GATE, "name": ""}]))


class Gate(unittest.TestCase):
    def test_private_de_order_fixed_then_moved_to_do_zafakturowania(self):
        api = Api({GATE: [order()]})
        out, code = run(api)
        self.assertEqual(code, 0)
        w = api.writes()
        self.assertEqual([m for m, _ in w], ["setOrderProductFields", "setOrderStatus"])  # najpierw VAT, potem status
        self.assertEqual(w[0][1]["tax_rate"], 19)
        self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])
        self.assertIn("bramka", out)

    def test_correct_order_only_moved(self):
        ok = order(products=[{"tax_rate": 19, "price_brutto": 100.0, "quantity": 1, "sku": "X", "order_product_id": 1}])
        api = Api({GATE: [ok]})
        run(api)
        self.assertEqual(api.writes(), [("setOrderStatus", {"order_id": 1, "status_id": DO_ZAF})])

    def test_partner_goes_to_zbiorcze_not_to_optima(self):
        api = Api({GATE: [order(email="sklep@egrzejniki.pl")]})
        run(api)
        self.assertEqual(api.statuses_set(), [(1, ZBIORCZE)])
        self.assertEqual([m for m, _ in api.writes()], ["setOrderStatus"])

    def test_nalokalu_blconnect_and_zero_value_go_to_zbiorcze(self):
        orders = [order(order_id=1, order_source="blconnect"),
                  order(order_id=2, delivery_company="Gardhill i Sverige AB"),
                  order(order_id=3, products=[{"tax_rate": 23, "price_brutto": 0.0, "quantity": 1, "sku": "R",
                                               "order_product_id": 3}])]
        api = Api({GATE: orders})
        run(api)
        self.assertEqual(sorted(api.statuses_set()), [(1, ZBIORCZE), (2, ZBIORCZE), (3, ZBIORCZE)])

    def test_order_without_products_key_no_error(self):
        # 06.12: prawdziwe zamowienie testowe bez pozycji - Base nie zwrocil klucza "products" -> KeyError i blad przebiegu
        o = order(order_id=85973316)
        del o["products"]
        api = Api({GATE: [o]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertNotIn("BLAD", out)
        self.assertEqual(api.statuses_set(), [(85973316, ZBIORCZE)])     # 0 zl -> nie do Optimy

    def test_order_with_empty_products_no_error(self):
        api = Api({GATE: [order(products=[])]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.statuses_set(), [(1, ZBIORCZE)])

    def test_do_zafakturowania_order_without_products_no_error(self):
        o = order(order_status_id=DO_ZAF)
        del o["products"]
        api = Api({DO_ZAF: [o]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertNotIn("BLAD", out)
        self.assertEqual(api.statuses_set(), [(1, ZBIORCZE)])

    def test_order_with_opsync_marker_stays_in_gate(self):
        api = Api({GATE: [order(extra_field_2="FS/12/12/2026")]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("zostaje w bramce", out)

    def test_status_changed_during_run_no_write(self):
        api = Api({GATE: [order()]}, fresh={1: order(order_status_id=37715)})
        run(api)
        self.assertEqual(api.writes(), [])

    def test_vat_write_error_keeps_order_in_gate_and_fails_run(self):
        api = Api({GATE: [order()]}, fail={"setOrderProductFields"})
        out, code = run(api)
        self.assertNotEqual(code, 0)
        self.assertEqual(api.statuses_set(), [])  # bez poprawki VAT nie idzie do Optimy
        self.assertIn("BLAD (bramka)", out)

    def test_error_on_one_order_does_not_stop_others(self):
        bad = order(order_id=1, products=[{"tax_rate": 0, "price_brutto": 100.0, "quantity": 1, "sku": "X",
                                           "order_product_id": 1}])
        good = order(order_id=2, products=[{"tax_rate": 19, "price_brutto": 100.0, "quantity": 1, "sku": "Y",
                                            "order_product_id": 2}])

        class FailFirst(Api):
            def __call__(self, method, params):
                if method == "setOrderProductFields" and params["order_id"] == 1:
                    self.calls.append((method, params))
                    raise RuntimeError("blad testowy")
                return super().__call__(method, params)
        api = FailFirst({GATE: [bad, good]})
        _, code = run(api)
        self.assertNotEqual(code, 0)
        self.assertEqual(api.statuses_set(), [(2, DO_ZAF)])

    def test_dry_run_no_writes(self):
        api = Api({GATE: [order()]})
        run(api, apply=False)
        self.assertEqual(api.writes(), [])

    def test_gate_missing_old_behaviour(self):
        api = Api({DO_ZAF: [order(order_status_id=DO_ZAF)], GATE: [order(order_id=9)]}, statuses=[])
        out, code = run(api)
        self.assertEqual(code, 0)
        self.assertIn("wylaczona", out)
        self.assertEqual(api.statuses_set(), [])  # w Do zafakturowania tylko poprawka VAT, bez zmiany statusu
        self.assertEqual([m for m, _ in api.writes()], ["setOrderProductFields"])
        self.assertNotIn(("getOrders", {"status_id": GATE}), [(m, {"status_id": p.get("status_id")}) for m, p in api.calls])

    def test_both_statuses_processed_in_one_run(self):
        api = Api({DO_ZAF: [order(order_id=1, order_status_id=DO_ZAF)], GATE: [order(order_id=2)]})
        run(api)
        self.assertEqual(api.statuses_set(), [(2, DO_ZAF)])
        self.assertEqual(sorted(p["order_id"] for m, p in api.writes() if m == "setOrderProductFields"), [1, 2])

    def test_gate_lookup_error_does_not_stop_do_zafakturowania(self):
        api = Api({DO_ZAF: [order(order_status_id=DO_ZAF)]}, fail={"getOrderStatusList"})
        out, code = run(api)
        self.assertNotEqual(code, 0)
        self.assertEqual([m for m, _ in api.writes()], ["setOrderProductFields"])
        self.assertIn("BLAD bramki", out)

    def test_summary_line_format_kept(self):
        out, _ = run(Api({GATE: [order()]}))
        self.assertRegex(out, r"orders in status: \d+, lines to change: \d+, errors: \d+, mode: APPLY")


class RepeatShipment(unittest.TestCase):
    """11.12: powtorna wysylka / wymiana (86395041: kopia Pigu z uwaga "Bez nowej FV" przeszla do faktury)."""
    NOTE = "PONOWNA WYSYLKA Pigu 160670417. NAKLEIC etykiete. Bez pobrania. Bez nowej FV."

    def test_admin_note_keeps_order_in_gate_without_any_write(self):
        api = Api({GATE: [order(order_id=86395041, admin_comments=self.NOTE)]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.writes(), [])                     # ani VAT, ani statusu
        self.assertIn("86395041: bramka - ZATRZYMANE (powtorna wysylka", out)
        for secret in ("PONOWNA", "160670417", "NAKLEIC"):     # repo publiczne - bez tresci uwag
            self.assertNotIn(secret, out)

    def test_note_variants_hold(self):
        for note in ("bez nowej faktury", "Bez FV", "bez faktury - wymiana", "Ponowna wysyłka towaru",
                     "ponowne wysylki 2 szt", "BEZ  NOWEJ  FV"):
            with self.subTest(note=note):
                api = Api({GATE: [order(admin_comments=note)]})
                run(api)
                self.assertEqual(api.writes(), [])

    def test_buyer_comment_does_not_hold(self):
        # kupujacy "prosze bez faktury" - FS i tak wychodzi (dokument sprzedazy), zamowienie idzie dalej
        api = Api({GATE: [order(user_comments="prosze bez faktury, ponowna wysylka")]})
        run(api)
        self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])

    def test_other_admin_notes_pass(self):
        for note in ("Bez pobrania", "bez FVAT marży? sprawdzić", "faktura na firme", "wysylka ponownie jutro?", ""):
            with self.subTest(note=note):
                api = Api({GATE: [order(admin_comments=note)]})
                run(api)
                self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])

    def test_partner_and_zero_value_unchanged(self):
        orders = [order(order_id=1, email="sklep@egrzejniki.pl", admin_comments=self.NOTE),
                  order(order_id=2, admin_comments=self.NOTE,
                        products=[{"tax_rate": 23, "price_brutto": 0.0, "quantity": 1, "sku": "R", "order_product_id": 3}])]
        api = Api({GATE: orders})
        run(api)
        self.assertEqual(sorted(api.statuses_set()), [(1, ZBIORCZE), (2, ZBIORCZE)])

    def test_opsync_marker_still_first(self):
        api = Api({GATE: [order(admin_comments=self.NOTE, extra_field_2="FS/12/12/2026")]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("ma juz znacznik OpSync", out)

    def test_do_zafakturowania_path_unchanged(self):
        # w "Do zafakturowania" zamowienie wstawil czlowiek (faktura ma byc) - poprawka VAT jak dotad
        api = Api({DO_ZAF: [order(order_status_id=DO_ZAF, admin_comments=self.NOTE)]})
        run(api)
        self.assertEqual([m for m, _ in api.writes()], ["setOrderProductFields"])

    def test_other_orders_in_gate_still_processed(self):
        api = Api({GATE: [order(order_id=1, admin_comments=self.NOTE), order(order_id=2)]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.statuses_set(), [(2, DO_ZAF)])

    def test_dry_run_reports_hold(self):
        api = Api({GATE: [order(admin_comments=self.NOTE)]})
        out, _ = run(api, apply=False)
        self.assertEqual(api.writes(), [])
        self.assertIn("ZATRZYMANE (powtorna wysylka", out)


class AmazonVcs(unittest.TestCase):
    """11.12: Amazon sam wystawia fakture (VAT Calculation Service) - nasza FS bylaby druga (4 zamowienia z listopada)."""
    AMZ = dict(order_source="amazon", extra_field_1="305-1234567-1234567", extra_field_2="Fulfillment: MFN")

    def test_amazon_order_stays_in_gate_without_any_write(self):
        api = Api({GATE: [order(order_id=90000001, **self.AMZ)]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.writes(), [])                     # ani VAT, ani statusu
        self.assertIn("90000001: bramka - ZATRZYMANE (Amazon", out)
        self.assertNotIn("305-1234567", out)

    def test_source_case_and_spaces(self):
        for src in ("Amazon", " amazon ", "AMAZON"):
            with self.subTest(src=src):
                api = Api({GATE: [order(order_source=src)]})
                run(api)
                self.assertEqual(api.writes(), [])

    def test_other_sources_pass(self):
        for src in ("shop", "allegro", "kaufland", "pigu", "erli", "empik", "amazonas", ""):
            with self.subTest(src=src):
                api = Api({GATE: [order(order_source=src)]})
                run(api)
                self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])

    def test_switch_off_after_vcs_deactivated(self):
        with mock.patch.object(fv, "AMAZON_VCS", False):
            api = Api({GATE: [order(**self.AMZ)]})
            run(api)
        self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])

    def test_opsync_marker_still_first(self):
        api = Api({GATE: [order(order_source="amazon", extra_field_2="FS/12/12/2026")]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("ma juz znacznik OpSync", out)

    def test_do_zafakturowania_path_unchanged(self):
        # w "Do zafakturowania" zamowienie wstawil czlowiek - robot jak dotad (tylko poprawka VAT)
        api = Api({DO_ZAF: [order(order_status_id=DO_ZAF, **self.AMZ)]})
        run(api)
        self.assertEqual([m for m, _ in api.writes()], ["setOrderProductFields"])

    def test_other_orders_in_gate_still_processed(self):
        api = Api({GATE: [order(order_id=1, **self.AMZ), order(order_id=2)]})
        out, code = run(api)
        self.assertEqual(code, 0, out)
        self.assertEqual(api.statuses_set(), [(2, DO_ZAF)])

    def test_dry_run_reports_hold(self):
        api = Api({GATE: [order(**self.AMZ)]})
        out, _ = run(api, apply=False)
        self.assertEqual(api.writes(), [])
        self.assertIn("ZATRZYMANE (Amazon", out)


class EmailFix(unittest.TestCase):
    """14.12: robot juz NIE czysci blednego e-maila - Optima odrzuca tez pusty e-mail (87563835: "'' nie jest
    prawidlowym adresem e-mail"). Spacje usuwa; pusty / bez adresu -> zamowienie zostaje w bramce (EMAIL)."""
    LINE = [{"tax_rate": 19, "price_brutto": 50.0, "quantity": 1, "sku": "X", "order_product_id": 1}]

    def test_name_instead_of_email_not_touched(self):
        self.assertEqual(fv.email_fix(order(email="MateuszKamiński")), {})

    def test_spaces_removed(self):
        self.assertEqual(fv.email_fix(order(email=" jan@wp.pl ")), {"email": "jan@wp.pl"})
        self.assertEqual(fv.email_fix(order(email="jan @wp.pl")), {"email": "jan@wp.pl"})

    def test_valid_and_empty_unchanged(self):
        self.assertEqual(fv.email_fix(order(email="jan@wp.pl")), {})
        self.assertEqual(fv.email_fix(order(email="")), {})
        self.assertEqual(fv.email_fix(order(email=None)), {})

    def test_whitespace_only_not_cleared(self):
        self.assertEqual(fv.email_fix(order(email="   ")), {})

    def test_unfixable_address_with_at_left_alone(self):
        self.assertEqual(fv.email_fix(order(email="jan@wp")), {})

    def test_gate_holds_bad_email_and_never_logs_it(self):
        api = Api({GATE: [order(email="MateuszKamiński", products=self.LINE)]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])                      # nic nie zapisane, status bez zmian
        self.assertIn("order 1: bramka - ZATRZYMANE (EMAIL)", out)
        self.assertNotIn("Mateusz", out)

    def test_gate_holds_empty_email(self):
        for e in ("", "   ", None, "jan@wp"):
            api = Api({GATE: [order(email=e, products=self.LINE)]})
            out, _ = run(api)
            self.assertEqual(api.writes(), [], repr(e))
            self.assertIn("ZATRZYMANE (EMAIL)", out, repr(e))

    def test_gate_releases_after_email_fixed(self):
        api = Api({GATE: [order(email="jan@example.com", products=self.LINE)]})
        run(api)
        self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])

    def test_do_zafakturowania_path_warns_without_writing_email(self):
        api = Api({DO_ZAF: [order(order_status_id=DO_ZAF, email="Jan Kowalski", products=self.LINE)]}, statuses=[])
        out, _ = run(api)
        self.assertEqual([m for m, _ in api.writes() if m == "setOrderFields"], [])
        self.assertIn("UWAGA (EMAIL)", out)
        self.assertNotIn("Kowalski", out)

    def test_buyer_copy_and_email_spaces_in_one_write(self):
        o = order(invoice_fullname="", email="jan @example.com", products=self.LINE)
        api = Api({GATE: [o]})
        run(api)
        first = api.writes()[0]
        self.assertEqual(first[0], "setOrderFields")
        self.assertEqual(first[1]["email"], "jan@example.com")
        self.assertEqual(first[1]["invoice_fullname"], "Jan Test")
        self.assertEqual(api.statuses_set(), [(1, DO_ZAF)])


class LineWithoutSku(unittest.TestCase):
    """14.12 (84402821): pozycja bez SKU -> OpSync "Pusty symbol produktu". Bramka trzyma zamowienie (BEZ_SKU)."""

    def test_gate_holds_line_without_sku(self):
        lines = [{"tax_rate": 21, "price_brutto": 425.0, "quantity": 1, "sku": "", "order_product_id": 5}]
        api = Api({GATE: [order(delivery_country_code="LT", products=lines)]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("ZATRZYMANE (BEZ_SKU)", out)

    def test_one_line_without_sku_among_others_holds_too(self):
        lines = [{"tax_rate": 19, "price_brutto": 50.0, "quantity": 1, "sku": "X", "order_product_id": 1},
                 {"tax_rate": 19, "price_brutto": 0.0, "quantity": 1, "sku": " ", "order_product_id": 2}]
        api = Api({GATE: [order(products=lines)]})
        out, _ = run(api)
        self.assertEqual(api.writes(), [])
        self.assertIn("ZATRZYMANE (BEZ_SKU)", out)

    def test_partner_without_sku_still_goes_to_zbiorcze(self):
        lines = [{"tax_rate": 0, "price_brutto": 50.0, "quantity": 1, "sku": "", "order_product_id": 1}]
        api = Api({GATE: [order(email="sklep@egrzejniki.pl", products=lines)]})
        run(api)
        self.assertEqual(api.statuses_set(), [(1, ZBIORCZE)])


if __name__ == "__main__":
    unittest.main()
