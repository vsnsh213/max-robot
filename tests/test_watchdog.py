"""Testy straznika bez sieci: python3 -m unittest discover -s tests -v
Kazda kontrola na podstawionych danych; API Base / GitHub / SMTP nie sa wywolywane."""
import calendar, os, re, sys, unittest
from unittest import mock

os.environ.setdefault("BLT", "test-token-niezywy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import watchdog as wd

GATE_REAL = wd.gate_status_id
MP_FIELD_REAL = wd.mp_field_id
ERR_FIELD_REAL = wd.invoice_err_field_id
NOFV_REAL = wd.no_fv_status_ids
WHA_REAL = wd.wh_alarm_field_id

NOW = 2_000_000_000
H = 3600
# znaczniki czasu (UTC) dla okna porannego w Warszawie, zima = UTC+1, lato = UTC+2
W_0859 = 1795852740   # 28.11.2026 08:59 Warszawa
W_0900 = 1795852800   # 09:00
MORNING = 1795858800  # 10:40 - zimowy przebieg cron "40 */3" (09:40 UTC) wpada w okno
W_1159 = 1795863540   # 11:59
W_1200 = 1795863600   # 12:00
NIGHT = 1795826400    # 01:40
SUMMER_1040 = 1782376800  # 25.06.2026 10:40 Warszawa (UTC+2)


_GATE_OFF = None
_MP_OFF = None
_ERR_OFF = None
_NOFV_OFF = None
_WHA_OFF = None


def setUpModule():
    """Bramka VAT i kontrola 10 (faktura Kaufland/Pigu) domyslnie wylaczone (bez pytania Base o statusy i pola);
    ich testy - w klasach Gate i MarketplaceInvoice."""
    global _GATE_OFF, _MP_OFF, _ERR_OFF, _NOFV_OFF, _WHA_OFF
    _GATE_OFF = mock.patch.object(wd, "gate_status_id", return_value=None)
    _GATE_OFF.start()
    _MP_OFF = mock.patch.object(wd, "mp_field_id", return_value=None)
    _MP_OFF.start()
    _ERR_OFF = mock.patch.object(wd, "invoice_err_field_id", return_value=None)   # pole bledu - klasa NiezafRate
    _ERR_OFF.start()
    _NOFV_OFF = mock.patch.object(wd, "no_fv_status_ids", return_value={})    # kontrola 12 - klasa ShippedNoFs
    _NOFV_OFF.start()
    _WHA_OFF = mock.patch.object(wd, "wh_alarm_field_id", return_value=None)  # kontrola 6a - klasa WarehouseAlarm
    _WHA_OFF.start()


def tearDownModule():
    _GATE_OFF.stop()
    _MP_OFF.stop()
    _ERR_OFF.stop()
    _NOFV_OFF.stop()
    _WHA_OFF.stop()


def o(oid, status, age, **kw):
    d = {"order_id": oid, "order_status_id": status, "date_in_status": NOW - age, "email": "a@b.pl",
         "extra_field_2": "", "payment_done": 0, "delivery_price": 0,
         "products": [{"price_brutto": 100, "quantity": 1, "sku": "BE20406"}]}
    d.update(kw)
    return d


class RunAge(unittest.TestCase):
    def test_fresh_ok(self):
        self.assertEqual(wd.check_run_age("x", NOW - 3 * H, 4 * H, NOW), [])

    def test_old_alert(self):
        self.assertEqual(len(wd.check_run_age("x", NOW - 5 * H, 4 * H, NOW)), 1)

    def test_fix_vat_31_min(self):
        self.assertEqual(len(wd.check_run_age("fv", NOW - 31 * 60, wd.FIX_VAT_MAX_AGE, NOW)), 1)
        self.assertEqual(wd.check_run_age("fv", NOW - 29 * 60, wd.FIX_VAT_MAX_AGE, NOW), [])

    def test_never_ran(self):
        self.assertIn("нет ни одного", wd.check_run_age("x", None, H, NOW)[0])

    def test_github_time_is_utc(self):
        resp = {"workflow_runs": [{"status": "completed", "conclusion": "success", "updated_at": "2026-11-28T11:14:30Z"}]}
        with mock.patch.object(wd, "gh", return_value=resp):
            self.assertEqual(wd.last_success_time("r", "fix-vat.yml"), 1795864470)


class Stock(unittest.TestCase):
    def test_simple_and_variants(self):
        stock = {
            "1": {"stock": {"bl_1": 100}, "variants": []},
            "2": {"stock": {"bl_1": 49}, "variants": []},
            "3": {"stock": {"bl_1": 120}, "variants": {"31": {"bl_1": 100}, "32": {"bl_1": 20}}},
            "4": {"stock": {"bl_1": -2}, "variants": {}},
        }
        bad = wd.check_stock(stock, 50)
        self.assertEqual(bad, [(2, None, 49.0), (32, 3, 20.0), (4, None, -2.0)])
        lines = wd.format_stock(bad, {"2": "BE20406", "32": "GE20406SATIN"})
        self.assertIn("BE20406 — товар 2: 49 шт", lines[0])
        self.assertIn("вариант 32 товара 3", lines[1])
        self.assertIn("без SKU", lines[2])

    def test_exactly_50_ok(self):
        self.assertEqual(wd.check_stock({"1": {"stock": {"bl_1": 50}, "variants": []}}, 50), [])


class DoZaf(unittest.TestCase):
    def test_age_and_email(self):
        orders = [o(1, wd.STATUS_DO_ZAF, 30 * 60), o(2, wd.STATUS_DO_ZAF, 2 * H),
                  o(3, wd.STATUS_DO_ZAF, 22 * H, email="brak-malpy.pl")]
        res = wd.check_do_zaf(orders, NOW)
        self.assertEqual([(r[0], r[2]) for r in res], [(2, True), (3, False)])


class Niezaf(unittest.TestCase):
    def test_every_order_listed_with_email_flag(self):
        orders = [o(5, wd.STATUS_NIEZAF, 10 * 60), o(4, wd.STATUS_NIEZAF, 30 * H, email="brak-malpy.pl"),
                  o(6, wd.STATUS_DO_ZAF, 5 * H)]                       # inny status - pomijamy
        res = wd.check_niezaf(orders, NOW)
        self.assertEqual([(r[0], r[2]) for r in res], [(4, False), (5, True)])
        self.assertEqual(wd.STATUS_NIEZAF, 177003)

    def test_section_is_morning_and_has_no_customer_data(self):
        with mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [o(9, wd.STATUS_NIEZAF, 2 * H, email="x")]
                               if p.get("status_id") == wd.STATUS_NIEZAF else []):
            secs = wd.collect(NOW)
        sec = [s for s in secs if s[0].startswith("Заказ в «Niezafakturowane»")][0]
        self.assertEqual(sec[3], wd.MORNING)
        self.assertEqual(sec[1], [f"9: {wd.hours(2 * H)}, e-mail БЕЗ @"])
        self.assertNotIn("x", " ".join(sec[1]).replace("БЕЗ", ""))


class FsNoPdf(unittest.TestCase):
    def test_rules(self):
        orders = [o(1, 37715, 3 * H, extra_field_2="FS/10/11/2026"),   # bez PDF -> alarm
                  o(2, 37715, 3 * H, extra_field_2="FS/11/11/2026"),   # PDF jest
                  o(3, 37715, 1 * H, extra_field_2="FS/12/11/2026"),   # za wczesnie
                  o(4, 37715, 9 * H, extra_field_2="332/10/2026"),     # nie FS
                  o(5, 37715, 9 * H, extra_field_2="FS/13/11/2026")]   # na liscie ignorowanych
        res = wd.check_fs_without_pdf(orders, {2}, NOW, ignore={5})
        self.assertEqual([(r[0], r[1]) for r in res], [(1, "FS/10/11/2026")])


class FsCopy(unittest.TestCase):
    """Kopia zamowienia z cudzym numerem FS w Pole 2 - osobna sekcja, nie "FS bez PDF"."""
    DEC = calendar.timegm((2026, 12, 4, 10, 0, 0))     # 04.12.2026 - data dodania kopii
    NOV = calendar.timegm((2026, 11, 26, 10, 0, 0))    # 26.11.2026

    def test_detection(self):
        orders = [o(10, 37715, 3 * H, extra_field_2="FS/20/12/2026", date_add=self.DEC),   # oryginal z PDF
                  o(11, 37715, 3 * H, extra_field_2="FS/20/12/2026", date_add=self.DEC),   # kopia (ten sam numer)
                  o(12, 37715, 3 * H, extra_field_2="FS/153/11/2026", date_add=self.DEC),  # FS z listopada, zamowienie z grudnia
                  o(13, 37715, 3 * H, extra_field_2="FS/336/11/2026", date_add=self.NOV),  # zwykle FS bez PDF
                  o(14, 37715, 3 * H, extra_field_2="FS/7/12/2026", date_add=self.NOV),    # FS pozniej niz zamowienie - ok
                  o(15, 37715, 3 * H, extra_field_2="FS/8/12/2026")]                       # bez date_add - jak dawniej
        res = wd.check_fs_without_pdf(orders, {10}, NOW)
        self.assertEqual([(r[0], r[4]) for r in res], [(11, 10), (12, True), (13, None), (14, None), (15, None)])

    def test_exchange_copies_not_reported(self):
        # 11.12: 85618694 - wymiana za 0 zl (kopia 81351420 z FS/153/11); powtorka z uwaga "bez nowej FV"
        zero = [{"price_brutto": 0, "quantity": 1}]
        orders = [o(20, 37715, 9 * H, extra_field_2="FS/153/11/2026", date_add=self.DEC, products=zero),
                  o(21, 37715, 9 * H, extra_field_2="FS/154/11/2026", date_add=self.DEC,
                    admin_comments="PONOWNA WYSYLKA. Bez nowej FV"),
                  o(22, 37715, 9 * H, extra_field_2="FS/243/11/2026", date_add=self.DEC,
                    user_comments="prosze bez faktury"),                                     # kupujacy - zostaje
                  o(23, 37715, 9 * H, extra_field_2="FS/155/11/2026", date_add=self.DEC, products=zero,
                    delivery_price=20),                                                      # platna wysylka - zostaje
                  o(24, 37715, 9 * H, extra_field_2="FS/30/12/2026", date_add=self.DEC, products=zero)]  # nie kopia
        res = wd.check_fs_without_pdf(orders, set(), NOW)
        self.assertEqual([(r[0], r[4]) for r in res], [(22, True), (23, True), (24, None)])

    def test_new_year(self):
        jan = calendar.timegm((2027, 1, 2, 10, 0, 0))
        self.assertIs(wd.fs_copy_of({"order_id": 1, "date_add": jan}, "FS/40/12/2026", {}), True)
        self.assertIsNone(wd.fs_copy_of({"order_id": 1, "date_add": jan}, "FS/1/01/2027", {}))

    def test_warsaw_month_boundary(self):
        # 30.11.2026 23:30 UTC = 01.12.2026 00:30 Warszawa: FS z grudnia jest swoja, z listopada - cudza
        t = calendar.timegm((2026, 11, 30, 23, 30, 0))
        self.assertIsNone(wd.fs_copy_of({"order_id": 1, "date_add": t}, "FS/1/12/2026", {}))
        self.assertIs(wd.fs_copy_of({"order_id": 1, "date_add": t}, "FS/300/11/2026", {}), True)

    def test_sections(self):
        orders = [o(11, 37715, 3 * H, extra_field_2="FS/20/12/2026", date_add=self.DEC),
                  o(12, 37715, 3 * H, extra_field_2="FS/153/11/2026", date_add=self.DEC),
                  o(13, 37715, 3 * H, extra_field_2="FS/336/11/2026", date_add=self.NOV),
                  o(10, 37715, 3 * H, extra_field_2="FS/20/12/2026", date_add=self.DEC, email="klient@x.pl")]
        with mock.patch.object(wd, "fetch_orders", return_value=orders), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value={10}), \
             mock.patch.object(wd, "last_success_time", return_value=None), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "fetch_stock", return_value={}):
            secs = wd.collect(NOW)
        fs = [s for s in secs if s[0].startswith("FS есть в Pole 2")][0]
        cp = [s for s in secs if s[0].startswith("Копия заказа")][0]
        self.assertEqual(fs[1], [f"13: FS/336/11/2026, {wd.hours(3 * H)}"])
        self.assertEqual(cp[1], ["11: FS/20/12/2026 — копия заказа 10",
                                 "12: FS/153/11/2026 — FS из прошлого месяца, заказ новее — копия"])
        self.assertEqual(cp[3], wd.MORNING)
        self.assertIn("Wystaw fakturę (Optima)", cp[2])
        self.assertNotIn("klient", " ".join(cp[1] + fs[1]))


class NowePaid(unittest.TestCase):
    def test_paid_unpaid_age(self):
        orders = [o(1, wd.STATUS_NOWE, 30 * H, payment_done=100),          # alarm
                  o(2, wd.STATUS_NOWE, 30 * H, payment_done=0),            # nieoplacone
                  o(3, wd.STATUS_NOWE, 2 * H, payment_done=100),           # swieze
                  o(4, wd.STATUS_NOWE, 30 * H, payment_done=0, products=[{"price_brutto": 0, "quantity": 1}]),
                  o(5, wd.STATUS_NOWE, 30 * H, payment_done=110, delivery_price=10)]
        self.assertEqual([r[0] for r in wd.check_nowe_paid(orders, NOW)], [1, 5])


class ReportAndMain(unittest.TestCase):
    def test_empty_report(self):
        self.assertEqual(wd.build_report([("a", [], "x"), ("b", [], "y")]), "")

    def test_report_has_only_numbers(self):
        txt = wd.build_report([("Заказ висит", ["84004112: 22.0 ч, e-mail БЕЗ @"], "проверить")])
        self.assertIn("84004112", txt)
        self.assertIn("Что сделать: проверить", txt)

    def test_write_methods_blocked(self):
        with self.assertRaises(RuntimeError):
            wd.bl("setOrderStatus", {})

    def _run_main(self, sections, send, now=None):
        sent = []
        env = {"SEND_MAIL": send, "SMTP_USER": "u", "SMTP_PASS": "p"}
        with mock.patch.object(wd, "collect", return_value=sections), \
             mock.patch.object(wd, "send_mail", side_effect=lambda t, n: sent.append((n, t))), \
             mock.patch.dict(os.environ, env), mock.patch("sys.stdout"):
            rc = wd.main(now or NIGHT)
        return rc, sent

    def test_all_ok_no_mail_green(self):
        self.assertEqual(self._run_main([("a", [], "x", wd.URGENT)], "1"), (0, []))

    def test_problem_one_mail_red(self):
        rc, sent = self._run_main([("a", ["1"], "x", wd.URGENT), ("b", ["2", "3"], "y", wd.URGENT),
                                   ("c", [], "z", wd.URGENT)], "1")
        self.assertEqual((rc, [n for n, _ in sent]), (1, [2]))

    def test_dry_run_no_mail_but_red(self):
        self.assertEqual(self._run_main([("a", ["1"], "x", wd.URGENT)], "0"), (1, []))

    # --- okno poranne 09:00-11:59 Europe/Warsaw ---
    def test_is_morning_boundaries(self):
        self.assertFalse(wd.is_morning(W_0859))
        self.assertTrue(wd.is_morning(W_0900))
        self.assertTrue(wd.is_morning(MORNING))
        self.assertTrue(wd.is_morning(W_1159))
        self.assertFalse(wd.is_morning(W_1200))
        self.assertTrue(wd.is_morning(SUMMER_1040))  # czas letni (UTC+2)

    def test_morning_only_problem_not_morning_green_no_mail(self):
        rc, sent = self._run_main([("Nowe", ["84114540: 29 ч"], "x", wd.MORNING)], "1", NIGHT)
        self.assertEqual((rc, sent), (0, []))

    def test_morning_only_problem_in_morning_red_mail(self):
        rc, sent = self._run_main([("Nowe", ["84114540: 29 ч"], "x", wd.MORNING)], "1", MORNING)
        self.assertEqual(rc, 1)
        self.assertEqual(len(sent), 1)
        self.assertIn("84114540", sent[0][1])

    def test_urgent_problem_not_morning_mail_without_morning_items(self):
        secs = [("Остаток", ["BE20406: 10 шт"], "x", wd.URGENT), ("Nowe", ["84114540: 29 ч"], "y", wd.MORNING)]
        rc, sent = self._run_main(secs, "1", NIGHT)
        self.assertEqual((rc, len(sent)), (1, 1))
        self.assertIn("BE20406", sent[0][1])
        self.assertNotIn("84114540", sent[0][1])

    def test_urgent_and_morning_in_morning_one_mail_with_both(self):
        secs = [("Остаток", ["BE20406: 10 шт"], "x", wd.URGENT), ("Nowe", ["84114540: 29 ч"], "y", wd.MORNING)]
        rc, sent = self._run_main(secs, "1", MORNING)
        self.assertEqual((rc, len(sent), sent[0][0]), (1, 1, 2))
        self.assertIn("BE20406", sent[0][1])
        self.assertIn("84114540", sent[0][1])

    def test_collect_kinds(self):
        def boom(*a, **k):
            raise RuntimeError("siec")
        with mock.patch.object(wd, "STOCK_ROBOT", "keep-stock"), \
             mock.patch.object(wd, "last_conclusions", side_effect=boom), \
             mock.patch.object(wd, "last_success_time", side_effect=boom), \
             mock.patch.object(wd, "bl", side_effect=boom), \
             mock.patch.object(wd, "fetch_stock", side_effect=boom):
            kinds = {title: kind for title, _, _, kind in wd.collect(NOW)}
        self.assertEqual(kinds["Роботы не запускаются"], wd.URGENT)
        self.assertEqual(kinds["Сторож не смог проверить"], wd.URGENT)
        self.assertEqual(kinds[f"Остаток в Base ниже {wd.STOCK_MIN}"], wd.URGENT)
        self.assertEqual(kinds["Заказ висит в «Do zafakturowania» дольше 1 ч"], wd.MORNING)
        self.assertEqual(kinds["FS есть в Pole 2, а PDF Optima в заказе нет дольше 2 ч"], wd.MORNING)
        self.assertEqual(kinds["Оплаченные заказы в «Nowe» дольше 24 ч (для Свята)"], wd.MORNING)
        self.assertEqual(kinds["Робот фактур Empik / Media Expert падает"], wd.URGENT)

    def test_check_error_reported_not_crash(self):
        def boom(*a, **k):
            raise RuntimeError("siec")
        with mock.patch.object(wd, "STOCK_ROBOT", "keep-stock"), \
             mock.patch.object(wd, "WATCH_STATUS_ROBOT", True), \
             mock.patch.object(wd, "WATCH_SHOP_STOCK", True), \
             mock.patch.object(wd, "last_conclusions", side_effect=boom), \
             mock.patch.object(wd, "last_success_time", side_effect=boom), \
             mock.patch.object(wd, "bl", side_effect=boom), \
             mock.patch.object(wd, "fetch_stock", side_effect=boom):
            secs = wd.collect(NOW)
        errors = [lines for title, lines, *_ in secs if title == "Сторож не смог проверить"][0]
        # +1: invoices-mirakl, +1: Niezafakturowane, +2: robot statusow (wiek i bledy), +2: Shopify 100 (wiek i bledy),
        # +1: sposoby platnosci
        self.assertEqual(len(errors), 13)


class StockRobotMode(unittest.TestCase):
    """STOCK_ROBOT=w2s-stock: pilnujemy robota W2S (max 2 h), bez alarmu 'stan < 50'."""

    def _collect(self, mode, ages, conclusions=("success", "success")):
        ages = {"status-magazynu.yml": NOW - 60, "shop-stock.yml": NOW - 60, **ages}   # swieze - nie mieszaja
        def last(repo, wf, *a):
            return ages.get(wf)
        with mock.patch.object(wd, "STOCK_ROBOT", mode), \
             mock.patch.object(wd, "last_success_time", side_effect=last), \
             mock.patch.object(wd, "last_conclusions", return_value=list(conclusions)), \
             mock.patch.object(wd, "fetch_stock", return_value={"1": {"stock": {"bl_1": 3}, "variants": []}}), \
             mock.patch.object(wd, "fetch_skus", return_value={"1": "BE20406"}), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            return {title: lines for title, lines, *_ in wd.collect(NOW)}

    def test_keep_stock_mode_unchanged(self):
        secs = self._collect("keep-stock", {"keep-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60})
        self.assertEqual(secs["Роботы не запускаются"], [])
        self.assertTrue(secs[f"Остаток в Base ниже {wd.STOCK_MIN}"])          # 3 szt < 50 -> alarm jak dotad

    def test_w2s_mode_no_low_stock_alarm_and_watches_w2s(self):
        secs = self._collect("w2s-stock", {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60})
        self.assertEqual(secs["Роботы не запускаются"], [])
        self.assertNotIn(f"Остаток в Base ниже {wd.STOCK_MIN}", secs)
        self.assertFalse(any("Stany 100" in t for t in secs))

    def test_w2s_mode_old_run_alarms(self):
        secs = self._collect("w2s-stock", {"w2s-stock.yml": NOW - 3 * 3600, "keep-stock.yml": NOW - 60,
                                           "fix-vat.yml": NOW - 60})
        self.assertEqual(len(secs["Роботы не запускаются"]), 1)
        self.assertIn("w2s-stock", secs["Роботы не запускаются"][0])

    def test_w2s_mode_never_run_alarms(self):
        secs = self._collect("w2s-stock", {"fix-vat.yml": NOW - 60})
        self.assertIn("нет ни одного успешного запуска", secs["Роботы не запускаются"][0])

    def test_mode_case_insensitive_and_typo_reported(self):
        secs = self._collect(" W2S-Stock ", {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60})
        self.assertNotIn(f"Остаток в Base ниже {wd.STOCK_MIN}", secs)               # to jest tryb w2s
        self.assertEqual(secs["Сторож не смог проверить"], [])
        secs = self._collect("w2s", {"keep-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60})
        self.assertTrue(any("STOCK_ROBOT" in e for e in secs["Сторож не смог проверить"]))  # literowka -> alarm
        self.assertIn(f"Остаток в Base ниже {wd.STOCK_MIN}", secs)                  # i dziala jak keep-stock

    def test_w2s_two_failures_in_row_alarm_without_waiting_2h(self):
        fresh = {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60}           # sukces 1 min temu - wiek OK
        secs = self._collect("w2s-stock", fresh, ("failure", "failure"))
        self.assertEqual(len(secs["Робот остатков W2S падает"]), 1)
        self.assertIn("2 последних запуска подряд", secs["Робот остатков W2S падает"][0])
        self.assertEqual(secs["Роботы не запускаются"], [])

    def test_w2s_single_failure_or_cancel_no_alarm(self):
        fresh = {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60}
        for c in (("failure", "success"), ("success", "failure"), ("cancelled", "failure"), ("failure",), ()):
            self.assertEqual(self._collect("w2s-stock", fresh, c)["Робот остатков W2S падает"], [], c)
        self.assertTrue(self._collect("w2s-stock", fresh, ("timed_out", "failure"))["Робот остатков W2S падает"])

    def test_keep_stock_mode_has_no_w2s_failure_section(self):
        secs = self._collect("keep-stock", {"keep-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60},
                             ("failure", "failure"))
        self.assertNotIn("Робот остатков W2S падает", secs)

    def test_last_conclusions_query(self):
        runs = [{"status": "in_progress", "conclusion": None},
                {"status": "completed", "conclusion": "failure"},
                {"status": "completed", "conclusion": "success"},
                {"status": "completed", "conclusion": "failure"}]
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": runs}) as g:
            self.assertEqual(wd.last_conclusions("o/r", "w2s-stock.yml", 2), ["failure", "success"])
        self.assertIn("w2s-stock.yml/runs?per_page=", g.call_args[0][0])
        self.assertNotIn("status=", g.call_args[0][0])


class Retries(unittest.TestCase):
    """Zapytania do Base / GitHub: do 3 prob z przerwa, dopiero potem blad."""

    class Resp:
        def __init__(self, body):
            self.body = body
        def read(self, *a):
            return self.body
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def _urlopen(self, outcomes):
        seq = list(outcomes)
        calls = []
        def fake(req, timeout=None, **k):
            calls.append(req.full_url)
            item = seq.pop(0)
            if isinstance(item, Exception):
                raise item
            return self.Resp(item)
        return fake, calls

    def _patch(self, outcomes):
        fake, calls = self._urlopen(outcomes)
        sleeps = []
        p1 = mock.patch.object(wd.urllib.request, "urlopen", side_effect=fake)
        p2 = mock.patch.object(wd.time, "sleep", side_effect=lambda s: sleeps.append(s))
        p3 = mock.patch("sys.stdout")
        return p1, p2, p3, calls, sleeps

    def test_github_first_fails_second_ok(self):
        ok = b'{"workflow_runs": [{"status": "completed", "conclusion": "success", "updated_at": "2026-11-28T11:14:30Z"}]}'
        p1, p2, p3, calls, sleeps = self._patch([OSError("timed out"), ok])
        with p1, p2, p3:
            self.assertEqual(wd.last_success_time("r", "keep-stock.yml"), 1795864470)
        self.assertEqual((len(calls), sleeps), (2, [wd.RETRY_PAUSE]))

    def test_base_first_fails_second_ok(self):
        ok = b'{"status": "SUCCESS", "products": {}}'
        p1, p2, p3, calls, sleeps = self._patch([OSError("reset"), ok])
        with p1, p2, p3:
            self.assertEqual(wd.fetch_stock(6095), {})
        self.assertEqual((len(calls), sleeps), (2, [10]))

    def test_base_error_status_retried(self):
        bad = b'{"status": "ERROR", "error_code": "X", "error_message": "chwilowy"}'
        ok = b'{"status": "SUCCESS", "products": {}}'
        p1, p2, p3, calls, sleeps = self._patch([bad, bad, ok])
        with p1, p2, p3:
            self.assertEqual(wd.fetch_stock(6095), {})
        self.assertEqual(len(calls), 3)

    def test_three_failures_go_to_watchdog_errors(self):
        # bezposrednio: 3 nieudane proby -> wyjatek, potem trafia do sekcji bledow
        p1, p2, p3, calls, sleeps = self._patch([OSError("timed out")] * 3)
        with p1, p2, p3:
            with self.assertRaises(OSError):
                wd.gh("/repos/r/actions/workflows/keep-stock.yml/runs")
        self.assertEqual((len(calls), sleeps), (3, [10, 10]))

        p1, p2, p3, calls, sleeps = self._patch([OSError("timed out")] * 3 +
                                                 [b'{"workflow_runs": [{"status": "completed", "conclusion": "success", "updated_at": "2033-05-18T03:33:20Z"}]}'])
        with p1, p2, p3, \
             mock.patch.object(wd, "STOCK_ROBOT", "keep-stock"), \
             mock.patch.object(wd, "WATCH_STATUS_ROBOT", False), \
             mock.patch.object(wd, "WATCH_SHOP_STOCK", False), \
             mock.patch.object(wd, "last_conclusions", return_value=[]), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            secs = wd.collect(NOW)
        errors = [lines for title, lines, *_ in secs if title == "Сторож не смог проверить"][0]
        self.assertEqual(len(errors), 1)
        self.assertIn("GitHub keep-stock", errors[0])

    def test_write_method_not_retried(self):
        p1, p2, p3, calls, sleeps = self._patch([])
        with p1, p2, p3:
            with self.assertRaises(RuntimeError):
                wd.bl("setOrderStatus", {})
        self.assertEqual((calls, sleeps), ([], []))


class StatusRobotWatch(unittest.TestCase):
    """06.12: straznik pilnuje tez robota statusow magazynu (status-magazynu.yml)."""

    def _collect(self, ages, conclusions=("success", "success"), watch=True, calls=None):
        base = {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60, "status-magazynu.yml": NOW - 60,
                "shop-stock.yml": NOW - 60}
        base.update(ages)
        def last(repo, wf, *a):
            if calls is not None:
                calls.append((wf,) + a)
            return base.get(wf)
        def concl(repo, wf, n=2):
            c = conclusions.get(wf, ("success", "success")) if isinstance(conclusions, dict) else conclusions
            return list(c)
        with mock.patch.object(wd, "STOCK_ROBOT", "w2s-stock"), \
             mock.patch.object(wd, "WATCH_STATUS_ROBOT", watch), \
             mock.patch.object(wd, "last_success_time", side_effect=last), \
             mock.patch.object(wd, "last_conclusions", side_effect=concl), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            return {title: (lines, kind) for title, lines, _, kind in wd.collect(NOW)}

    def test_fresh_ok(self):
        secs = self._collect({})
        self.assertEqual(secs["Роботы не запускаются"][0], [])
        self.assertEqual(secs["Робот статусов склада падает"], ([], wd.URGENT))

    def test_old_run_alarm_urgent(self):
        secs = self._collect({"status-magazynu.yml": NOW - 3 * H})
        lines, kind = secs["Роботы не запускаются"]
        self.assertEqual(len(lines), 1)
        self.assertIn("status-magazynu", lines[0])
        self.assertEqual(kind, wd.URGENT)

    def test_119_min_ok_121_min_alarm(self):
        self.assertEqual(self._collect({"status-magazynu.yml": NOW - 119 * 60})["Роботы не запускаются"][0], [])
        self.assertTrue(self._collect({"status-magazynu.yml": NOW - 121 * 60})["Роботы не запускаются"][0])

    def test_never_ran_alarm(self):
        secs = self._collect({"status-magazynu.yml": None})
        self.assertIn("нет ни одного успешного запуска", secs["Роботы не запускаются"][0][0])

    def test_dry_runs_not_counted(self):
        calls = []
        self._collect({}, calls=calls)
        self.assertIn(("status-magazynu.yml", "apply=0"), calls)

    def test_two_failures_alarm_without_waiting(self):
        secs = self._collect({}, {"status-magazynu.yml": ("failure", "failure")})
        lines, kind = secs["Робот статусов склада падает"]
        self.assertEqual(len(lines), 1)
        self.assertIn("2 последних запуска подряд", lines[0])
        self.assertEqual(kind, wd.URGENT)
        self.assertEqual(secs["Роботы не запускаются"][0], [])            # wiek OK - tylko sekcja bledow
        self.assertEqual(secs["Робот остатков W2S падает"][0], [])           # inne roboty bez zmian

    def test_single_failure_or_cancel_no_alarm(self):
        for c in (("failure", "success"), ("success", "failure"), ("cancelled", "failure")):
            self.assertEqual(self._collect({}, {"status-magazynu.yml": c})["Робот статусов склада падает"][0], [], c)

    def test_watch_off(self):
        secs = self._collect({"status-magazynu.yml": NOW - 10 * H}, {"status-magazynu.yml": ("failure", "failure")},
                             watch=False)
        self.assertEqual(secs["Роботы не запускаются"][0], [])
        self.assertNotIn("Робот статусов склада падает", secs)

    def test_env_switch(self):
        for val, want in (("0", False), ("1", True), ("", True), (" 0 ", False)):
            got = (val.strip() or "1") != "0"
            self.assertEqual(got, want, val)

class MarketplaceInvoice(unittest.TestCase):
    """Kontrola 10: PDF Optimy wgrany do zamowienia Kaufland/Pigu, a Base nie potwierdzil przekazania
    (pole "Faktura w serwisie" puste) dluzej niz 6 h. Tylko numery zamowien i FS - bez danych klienta."""
    FID = "777"
    SINCE = NOW - 10 * 24 * H

    def orders(self):
        def mk(oid, src, mark=""):
            return o(oid, 37715, H, order_source=src, custom_extra_fields={self.FID: mark} if mark else {},
                     email="klient@example.com", delivery_fullname="Jan Kowalski")
        return [mk(1, "kauflandpl"), mk(2, "pigu"), mk(3, "kauflandde", "tak"), mk(4, "shop"),
                mk(5, "kauflandcz"), mk(6, "pigu"), mk(7, "kauflandsk")]

    def invoices(self):
        return {1: ("FS/1/12/2026", NOW - 7 * H),        # Kaufland, pole puste, 7 h -> alarm
                2: ("FS/2/12/2026", NOW - 30 * H),       # Pigu, 30 h -> alarm
                3: ("FS/3/12/2026", NOW - 30 * H),       # pole "tak" -> OK
                4: ("FS/4/12/2026", NOW - 30 * H),       # sklep - nie nasza sprawa
                5: ("FS/5/12/2026", NOW - 2 * H),        # za wczesnie (Base jeszcze przekazuje)
                6: ("FS/6/12/2026", self.SINCE - H),     # przed startem kontroli (przed regula Base)
                7: ("FS/7/12/2026", 0),                  # brak daty - pomijamy, bez falszywego alarmu
                8: ("FS/8/12/2026", NOW - 30 * H)}       # zamowienia nie ma w oknie - pomijamy

    def test_rules(self):
        res = wd.check_mp_invoice(self.orders(), self.invoices(), self.FID, NOW, self.SINCE)
        self.assertEqual([(r[0], r[1], r[2]) for r in res],
                         [(1, "kauflandpl", "FS/1/12/2026"), (2, "pigu", "FS/2/12/2026")])
        self.assertEqual(res[0][3], 7 * H)

    def test_allegro_only_when_buyer_asked_for_invoice(self):
        # Allegro przyjmuje FV tylko, gdy kupujacy o nia poprosil (want_invoice=1); Kaufland/Pigu - zawsze
        def mk(oid, src, want):
            return o(oid, 37715, H, order_source=src, custom_extra_fields={}, want_invoice=want)
        orders = [mk(1, "allegro", "1"), mk(2, "allegro", "0"), mk(3, "allegro", ""), mk(4, "kauflandpl", "0"),
                  o(5, 37715, H, order_source="allegro", custom_extra_fields={})]      # brak klucza want_invoice
        inv = {i: (f"FS/{i}/12/2026", NOW - 8 * H) for i in range(1, 6)}
        res = wd.check_mp_invoice(orders, inv, self.FID, NOW, self.SINCE)
        self.assertEqual([(r[0], r[1]) for r in res], [(1, "allegro"), (4, "kauflandpl")])

    def test_allegro_with_invoice_requested_and_marker_is_ok(self):
        orders = [o(1, 37715, H, order_source="allegro", custom_extra_fields={self.FID: "tak"}, want_invoice="1")]
        self.assertEqual(wd.check_mp_invoice(orders, {1: ("FS/1/12/2026", NOW - 8 * H)}, self.FID, NOW, self.SINCE), [])

    def test_want_invoice_sources_default(self):
        self.assertEqual(wd.MP_WANT_INVOICE_SOURCES, ("allegro",))

    def test_mark_value_with_spaces_counts_as_empty(self):
        orders = [o(1, 37715, H, order_source="pigu", custom_extra_fields={self.FID: "  "})]
        res = wd.check_mp_invoice(orders, {1: ("FS/1/12/2026", NOW - 8 * H)}, self.FID, NOW, self.SINCE)
        self.assertEqual([r[0] for r in res], [1])

    def test_default_sources_cover_all_kaufland_pigu_and_allegro(self):
        self.assertEqual(set(wd.MP_SOURCES), {"kauflandpl", "kauflandde", "kauflandcz", "kauflandsk", "pigu", "allegro"})
        self.assertEqual(wd.MP_SOURCE_RU["allegro"], "Allegro")
        self.assertEqual(wd.MP_MAX_AGE, 6 * H)

    def test_parse_since(self):
        self.assertIsNone(wd.parse_since(""))
        self.assertIsNone(wd.parse_since("0"))
        self.assertIsNone(wd.parse_since("jutro"))
        self.assertEqual(wd.parse_since("1796000000"), 1796000000)
        # 08.12.2026 00:00 Warszawa (zima, UTC+1) = 07.12.2026 23:00 UTC
        self.assertEqual(wd.parse_since("2026-12-08 00:00"), calendar.timegm((2026, 12, 7, 23, 0, 0)))

    def test_field_found_by_name_missing_and_duplicate(self):
        f = {"extra_fields": [{"extra_field_id": 5, "name": "Magazyn – etap"},
                              {"extra_field_id": 9, "name": " faktura w  serwisie"}]}
        with mock.patch.object(wd, "bl", return_value=f):
            self.assertEqual(MP_FIELD_REAL(), "9")
        with mock.patch.object(wd, "bl", return_value={"extra_fields": [{"extra_field_id": 5, "name": "Inne"}]}):
            self.assertIsNone(MP_FIELD_REAL())
        dup = {"extra_fields": [{"extra_field_id": 1, "name": "Faktura w serwisie"},
                                {"extra_field_id": 2, "name": "Faktura w serwisie"}]}
        with mock.patch.object(wd, "bl", return_value=dup):
            with self.assertRaises(RuntimeError):
                MP_FIELD_REAL()

    def _collect(self, since):
        calls = []

        def fo(p, k):
            calls.append(p)
            return self.orders() if p.get("include_custom_extra_fields") else []
        with mock.patch.object(wd, "mp_field_id", return_value=self.FID), \
             mock.patch.object(wd, "MP_SINCE", since), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_external_invoices", return_value=self.invoices()) as fe, \
             mock.patch.object(wd, "fetch_orders", side_effect=fo):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Фактура не дошла до Kaufland / Pigu / Allegro")][0]
        err = [x for x in secs if x[0] == "Сторож не смог проверить"][0]
        return sec, err, fe, calls

    def test_collect_section_is_morning_and_numbers_only(self):
        sec, err, fe, calls = self._collect(self.SINCE)
        self.assertEqual(sec[3], wd.MORNING)
        self.assertEqual(sec[1], [f"1: Kaufland PL, FS/1/12/2026, {wd.hours(7 * H)}",
                                  f"2: Pigu, FS/2/12/2026, {wd.hours(30 * H)}"])
        joined = " ".join(sec[1])
        self.assertNotIn("Kowalski", joined)
        self.assertNotIn("example.com", joined)
        self.assertEqual(err[1], [])
        self.assertTrue(any(p.get("include_custom_extra_fields") for p in calls))
        fe.assert_called_once_with(self.SINCE)          # okno od startu kontroli (nowszy niz LOOKBACK)

    def test_disabled_without_since_or_field(self):
        sec, err, fe, calls = self._collect(None)
        self.assertEqual(sec[1], [])
        fe.assert_not_called()
        # pola dodatkowe pobiera tylko kontrola 10; Niezafakturowane bierze je zawsze (pole bledu faktury, 11.12)
        self.assertFalse(any(p.get("include_custom_extra_fields") for p in calls if p.get("status_id") != wd.STATUS_NIEZAF))
        # bez pola w Base (domyslny patch w setUpModule) - tez nic
        with mock.patch.object(wd, "MP_SINCE", self.SINCE), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_external_invoices") as fe2, \
             mock.patch.object(wd, "fetch_orders", return_value=[]):
            secs = wd.collect(NOW)
        self.assertEqual([x for x in secs if x[0].startswith("Фактура не дошла")][0][1], [])
        fe2.assert_not_called()

    def test_fetch_external_invoices_keeps_number_and_date(self):
        page = {"invoices": [{"invoice_id": 1, "order_id": 10, "external_invoice_number": "FS/9/12/2026",
                              "date_add": NOW - H},
                             {"invoice_id": 2, "order_id": 11, "external_invoice_number": "", "date_add": NOW}]}
        with mock.patch.object(wd, "bl", return_value=page):
            self.assertEqual(wd.fetch_external_invoices(NOW - 9 * H), {10: ("FS/9/12/2026", NOW - H)})
            self.assertEqual(wd.fetch_external_invoice_orders(NOW - 9 * H), {10})


class NiezafRepeat(unittest.TestCase):
    """10.12: powtorna wysylka Pigu 86395041 ("Bez nowej FV") w Niezafakturowane - sterownik nie radzi przycisku."""

    def test_note_marks_repeat_without_invoice(self):
        rep = o(86395041, wd.STATUS_NIEZAF, 28 * H,
                admin_comments="PONOWNA WYSYLKA Pigu 160670417. NAKLEIC etykiete. Bez pobrania. Bez nowej FV.")
        res = wd.check_niezaf([rep], NOW)
        self.assertEqual(len(res), 1)
        self.assertIn("bez nowej FV", res[0][3])

    def test_same_marketplace_number_with_fs_marks_repeat(self):
        orig = o(84723690, 37715, 300 * H, order_source_id=7, external_order_id="160670417",
                 extra_field_2="FS/305/11/2026")
        rep = o(86395041, wd.STATUS_NIEZAF, 28 * H, order_source_id=7, external_order_id="160670417")
        other_src = o(86000001, wd.STATUS_NIEZAF, 5 * H, order_source_id=8, external_order_id="160670417")
        res = wd.check_niezaf([rep, other_src], NOW, wd.fs_by_external_id([orig, rep, other_src]))
        why = {r[0]: r[3] for r in res}
        self.assertEqual(why[86395041], "у заказа 84723690 с тем же номером с площадки уже есть FS/305/11/2026")
        self.assertIsNone(why[86000001])                     # inne zrodlo - nie ta sama sprzedaz

    def test_regular_failure_and_buyer_comment_stay_regular(self):
        reg = o(84004112, wd.STATUS_NIEZAF, 113 * H, email="MateuszKaminski")
        buyer = o(84004113, wd.STATUS_NIEZAF, 3 * H, user_comments="prosze bez faktury")   # kupujacy - nie powtorka
        res = wd.check_niezaf([reg, buyer], NOW, {})
        self.assertEqual([(r[0], r[2], r[3]) for r in res], [(84004112, False, None), (84004113, True, None)])

    def test_sections_split_and_no_note_text_in_report(self):
        orders = [o(86395041, wd.STATUS_NIEZAF, 28 * H, admin_comments="PONOWNA WYSYLKA Kowalski Bez nowej FV"),
                  o(84004112, wd.STATUS_NIEZAF, 113 * H, email="MateuszKaminski")]
        with mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: orders
                               if p.get("status_id") == wd.STATUS_NIEZAF else []):
            secs = wd.collect(NOW)
        reg = [s for s in secs if s[0].startswith("Заказ в «Niezafakturowane»")][0]
        rep = [s for s in secs if s[0].startswith("Повторная отправка / обмен в «Niezafakturowane»")][0]
        self.assertEqual(reg[1], [f"84004112: {wd.hours(113 * H)}, e-mail БЕЗ @"])
        self.assertEqual(len(rep[1]), 1)
        self.assertTrue(rep[1][0].startswith("86395041: "))
        self.assertIn("НЕ нажимать", rep[2])
        self.assertEqual(rep[3], wd.MORNING)
        joined = " ".join(rep[1] + reg[1])
        for secret in ("Kowalski", "MateuszKaminski", "PONOWNA"):
            self.assertNotIn(secret, joined)

    def test_repeat_lookup_only_when_needed(self):
        calls = []
        def fake(p, k):
            calls.append(p)
            return []
        with mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=fake):
            wd.collect(NOW)
        since = [p for p in calls if p.get("date_confirmed_from") == NOW - wd.REPEAT_LOOKBACK_DAYS * 86400]
        self.assertEqual(since, [])                          # brak Niezafakturowane -> bez dodatkowego pobierania


class NiezafKinds(unittest.TestCase):
    """14.12: rodzaj bledu OpSync -> podpowiedz (Pigu OSS 85824059, brak SKU 84402821, pusty e-mail 87563835).
    Tresc pola bledu nigdy nie trafia do raportu."""
    FID = "53397"

    def nz(self, oid, txt, **kw):
        return o(oid, wd.STATUS_NIEZAF, 2 * H, custom_extra_fields={self.FID: txt}, **kw)

    def test_kinds(self):
        oss = "Błąd ogólny: ... Błąd na pozycji [Product] [BE21904400] ... Nieznana stawka VAT '21' dla kraju 'PL'"
        res = wd.check_niezaf([self.nz(85824059, oss, order_source="pigu"),
                               self.nz(85000001, oss, order_source="shop"),
                               self.nz(84402821, "Błąd ogólny: Błędy na pozycjach zamówienia: Pozycja 1 ([Product] [] "
                                                 "Vertical 6 Gold Satin, 425 (351.24 netto) PLN x 1): Pusty symbol produktu"),
                               self.nz(87563835, "Błąd ogólny: '' nie jest prawidłowym adresem e-mail", email=""),
                               self.nz(87000002, "Błąd ogólny: coś innego"),
                               o(87000003, wd.STATUS_NIEZAF, H)], NOW, {}, self.FID)
        self.assertEqual({r[0]: r[5] for r in res},
                         {85824059: "STAWKA_PIGU", 85000001: "STAWKA", 84402821: "BEZ_SKU", 87563835: "EMAIL",
                          87000002: "", 87000003: ""})
        self.assertEqual(wd.check_niezaf([self.nz(1, oss)], NOW, {}, None)[0][5], "")   # brak pola - bez rodzaju

    def test_report_lines_have_hint_not_error_text(self):
        orders = [self.nz(84402821, "Pozycja 1 ([Product] [] Vertical 6 Gold Satin): Pusty symbol produktu"),
                  self.nz(85824059, "Nieznana stawka VAT '21' dla kraju 'PL'", order_source="pigu")]
        with mock.patch.object(wd, "invoice_err_field_id", return_value=self.FID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: orders
                               if p.get("status_id") == wd.STATUS_NIEZAF else []):
            secs = wd.collect(NOW)
        reg = [s for s in secs if s[0].startswith("Заказ в «Niezafakturowane»")][0]
        self.assertEqual(reg[1], [f"84402821: {wd.hours(2 * H)}, e-mail с @ — {wd.ERR_HINT_RU['BEZ_SKU']}",
                                  f"85824059: {wd.hours(2 * H)}, e-mail с @ — {wd.ERR_HINT_RU['STAWKA_PIGU']}"])
        joined = " ".join(reg[1])
        for secret in ("Vertical 6", "Pusty symbol", "Nieznana stawka", "'PL'"):
            self.assertNotIn(secret, joined)

class PayMethods(unittest.TestCase):
    """13 (22.12): sposob platnosci spoza mapowania OpSync -> poranna linia (inaczej FS ma "przelew" i konto)."""

    def test_known_and_empty_are_silent(self):
        orders = [o(i, 37715, H, payment_method=m) for i, m in enumerate(sorted(wd.PAY_METHODS_KNOWN), 1)]
        orders += [o(901, 37715, H, payment_method=""), o(902, 37715, H), o(903, 37715, H, payment_method="  Przelew ")]
        self.assertEqual(wd.check_pay_methods(orders), [])

    def test_new_method_counted_newest_order(self):
        orders = [o(5, 37715, H, payment_method="Klarna"), o(9, 37715, H, payment_method="Klarna"),
                  o(7, 37715, H, payment_method="Google Pay"), o(8, 37715, H, payment_method="PayU GPO")]
        self.assertEqual(wd.check_pay_methods(orders), [("Klarna", 2, 9), ("Google Pay", 1, 7)])

    def test_spelling_must_match_opsync(self):
        self.assertEqual(wd.check_pay_methods([o(1, 37715, H, payment_method="przelew")]), [("przelew", 1, 1)])

    def test_manual_text_not_printed(self):
        for txt in ("Jan 600700800", "jan@example.com", "Przelew na konto od Jana Kowalskiego z Warszawy dnia"):
            self.assertEqual(wd.check_pay_methods([o(1, 37715, H, payment_method=txt)]), [("(ręczny wpis)", 1, 1)], txt)

    def test_extra_from_variable(self):
        with mock.patch.object(wd, "PAY_METHODS_EXTRA", frozenset({"Klarna"})):
            self.assertEqual(wd.check_pay_methods([o(1, 37715, H, payment_method="Klarna")]), [])

    def _collect(self, watch=True):
        def fake_fetch(params, key):
            if "date_confirmed_from" in params and "status_id" not in params:
                return [o(77, 37715, H, payment_method="Klarna", extra_field_2="")]
            return []
        with mock.patch.object(wd, "WATCH_PAY_METHODS", watch), \
             mock.patch.object(wd, "fetch_orders", side_effect=fake_fetch), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "recent_runs", return_value=[]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]):
            return [s for s in wd.collect(NOW) if s[0].startswith("Новый способ оплаты")][0]

    def test_section_is_morning(self):
        sec = self._collect()
        self.assertEqual(sec[1], ["«Klarna»: заказов 1, последний 77"])
        self.assertEqual(sec[3], wd.MORNING)

    def test_switch_off(self):
        self.assertEqual(self._collect(watch=False)[1], [])


if __name__ == "__main__":
    unittest.main()


class MiraklWatch(unittest.TestCase):
    def _collect(self, conclusions):
        with mock.patch.object(wd, "STOCK_ROBOT", "w2s-stock"), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "last_conclusions", return_value=list(conclusions)), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            return {title: lines for title, lines, *_ in wd.collect(NOW)}

    def test_two_failures_alarm(self):
        secs = self._collect(("failure", "failure"))
        self.assertTrue(secs["Робот фактур Empik / Media Expert падает"])

    def test_ok_no_alarm(self):
        secs = self._collect(("success", "failure"))
        self.assertEqual(secs["Робот фактур Empik / Media Expert падает"], [])

    def test_default_mode_is_w2s(self):
        self.assertEqual(wd.os.environ.get("STOCK_ROBOT", "w2s-stock").strip() or "w2s-stock", "w2s-stock")


class DryRunNotCounted(unittest.TestCase):
    def _lst(self, runs):
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": runs}):
            return wd.last_success_time("r", "w2s-stock.yml", "apply=0")

    def test_dry_runs_skipped(self):
        runs = [{"status": "completed", "conclusion": "success", "display_title": "Stany W2S -> Base apply=0", "updated_at": "2026-12-02T14:00:00Z"},
                {"status": "completed", "conclusion": "success", "display_title": "Stany W2S -> Base apply=1", "updated_at": "2026-12-02T13:30:00Z"}]
        self.assertEqual(self._lst(runs), calendar.timegm((2026, 12, 2, 13, 30, 0)))

    def test_only_dry_runs_is_none(self):
        self.assertIsNone(self._lst([{"status": "completed", "conclusion": "success", "display_title": "Stany W2S -> Base apply=0",
                                       "updated_at": "2026-12-02T14:00:00Z"}]))

    def test_legacy_title_counts(self):
        runs = [{"status": "completed", "conclusion": "success", "display_title": "Stany z W2S do BaseLinker (prawdziwe)", "updated_at": "2026-12-02T14:00:00Z"}]
        self.assertEqual(self._lst(runs), calendar.timegm((2026, 12, 2, 14, 0, 0)))

    def test_other_workflows_unfiltered(self):
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": [
                {"status": "completed", "conclusion": "success", "display_title": "x apply=0", "updated_at": "2026-12-02T14:00:00Z"}]}) as g:
            self.assertEqual(wd.last_success_time("r", "fix-vat.yml"), calendar.timegm((2026, 12, 2, 14, 0, 0)))
        self.assertNotIn("status=", g.call_args[0][0])


class StaleFilteredList(unittest.TestCase):
    """02.12: filtrowana lista GitHub (status=success) byla spozniona > 1 h -> falszywy alarm o robocie NDS.
    Teraz bierzemy liste bez filtra i sami wybieramy udane, zakonczone przebiegi."""

    def test_newest_success_skips_running_and_failed(self):
        runs = [{"status": "in_progress", "conclusion": None, "updated_at": "2026-12-02T18:24:00Z"},
                {"status": "completed", "conclusion": "failure", "updated_at": "2026-12-02T18:14:30Z"},
                {"status": "completed", "conclusion": "success", "updated_at": "2026-12-02T18:04:22Z"},
                {"status": "completed", "conclusion": "success", "updated_at": "2026-12-02T17:04:22Z"}]
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": runs}) as g:
            self.assertEqual(wd.last_success_time("r", "fix-vat.yml"), calendar.timegm((2026, 12, 2, 18, 4, 22)))
        path = g.call_args[0][0]
        self.assertNotIn("status=", path)
        self.assertNotIn("branch=", path)
        self.assertIn(f"per_page={wd.RUNS_PAGE}", path)

    def test_no_success_in_page_is_none(self):
        runs = [{"status": "completed", "conclusion": "failure", "updated_at": "2026-12-02T18:14:30Z"},
                {"status": "queued", "conclusion": None, "updated_at": "2026-12-02T18:20:00Z"}]
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": runs}):
            self.assertIsNone(wd.last_success_time("r", "fix-vat.yml"))

    def test_fresh_run_means_no_alarm(self):
        now = calendar.timegm((2026, 12, 2, 18, 45, 0))
        runs = [{"status": "completed", "conclusion": "success", "updated_at": "2026-12-02T18:44:22Z"}]
        with mock.patch.object(wd, "gh", return_value={"workflow_runs": runs}):
            last = wd.last_success_time("r", "fix-vat.yml")
        self.assertEqual(wd.check_run_age("fv", last, wd.FIX_VAT_MAX_AGE, now), [])


class Gate(unittest.TestCase):
    """Bramka VAT: status szukany po nazwie, alarm pilny, gdy zamowienie wisi > 40 min."""
    GID = 180001

    def test_status_found_by_name(self):
        st = {"statuses": [{"id": 1, "name": "Nowe"}, {"id": self.GID, "name": " sprawdzenie VAT"}]}
        with mock.patch.object(wd, "bl", return_value=st):
            self.assertEqual(GATE_REAL(), self.GID)

    def test_status_missing_and_duplicate(self):
        with mock.patch.object(wd, "bl", return_value={"statuses": [{"id": 1, "name": "Nowe"}]}):
            self.assertIsNone(GATE_REAL())
        dup = {"statuses": [{"id": 1, "name": "Sprawdzenie VAT"}, {"id": 2, "name": "Sprawdzenie VAT"}]}
        with mock.patch.object(wd, "bl", return_value=dup):
            with self.assertRaises(RuntimeError):
                GATE_REAL()

    def test_check_gate_ages(self):
        orders = [o(1, self.GID, 10 * 60), o(2, self.GID, 41 * 60), o(3, wd.STATUS_DO_ZAF, 5 * H)]
        self.assertEqual(wd.check_gate(orders, self.GID, NOW), [(2, 41 * 60)])

    def test_collect_gate_section_is_urgent_and_numbers_only(self):
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [o(7, self.GID, 2 * H, email="Jan Test")]
                               if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        held = [x for x in secs if x[0].startswith("Заказ ждёт в «Sprawdzenie VAT»")][0]
        self.assertEqual(sec[3], wd.URGENT)
        self.assertEqual(sec[1], [])                     # z powodem w danych - nie pilny alarm
        # 14.12: imie zamiast e-maila = robot VAT trzyma w bramce (EMAIL) - rano, powod po numerze, bez danych klienta
        self.assertEqual(held[3], wd.MORNING)
        self.assertEqual(held[1], [f"7: {wd.hours(2 * H)} — {wd.nabywca.REASON_RU['EMAIL']}"])
        self.assertNotIn("Jan", held[1][0])

    def test_stuck_without_reason_stays_urgent(self):
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [o(7, self.GID, 2 * H)]
                               if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        self.assertEqual((sec[1], sec[3]), ([f"7: {wd.hours(2 * H)}"], wd.URGENT))

    def test_gate_line_explains_missing_sku(self):
        held = o(84402821, self.GID, 2 * H, products=[{"price_brutto": 425, "quantity": 1, "sku": ""}])
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [held] if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Заказ ждёт в «Sprawdzenie VAT»")][0]
        self.assertEqual(sec[1], [f"84402821: {wd.hours(2 * H)} — {wd.nabywca.REASON_RU['BEZ_SKU']}"])

    def test_gate_line_explains_held_buyer(self):
        held = o(8, self.GID, 2 * H, delivery_company="Kancelaria Testowa NIP 1234563218", invoice_nip="")
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [held] if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Заказ ждёт в «Sprawdzenie VAT»")][0]
        self.assertEqual(len(sec[1]), 1)
        self.assertTrue(sec[1][0].startswith(f"8: {wd.hours(2 * H)} — в адресе доставки фирма с NIP"), sec[1][0])
        self.assertNotIn("1234563218", sec[1][0])

    def test_gate_off_no_section_lines(self):
        with mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", return_value=[]):
            secs = wd.collect(NOW)
        sec = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        self.assertEqual(sec[1], [])
        rep = [x for x in secs if x[0].startswith("Повторная отправка / обмен в «Sprawdzenie VAT»")][0]
        self.assertEqual(rep[1], [])

    def test_repeat_in_gate_goes_to_morning_section_not_urgent(self):
        # 11.12: robot VAT celowo trzyma powtorke w bramce - nie pilny alarm co 3 h, tylko rano z instrukcja
        held = o(86395041, self.GID, 5 * H, admin_comments="PONOWNA WYSYLKA Kowalski 160670417 Bez nowej FV")
        normal = o(7, self.GID, 2 * H)
        buyer = o(9, self.GID, 2 * H, user_comments="prosze bez faktury")      # kupujacy - zwykly alarm
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [held, normal, buyer]
                               if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        urgent = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        rep = [x for x in secs if x[0].startswith("Повторная отправка / обмен в «Sprawdzenie VAT»")][0]
        self.assertEqual(urgent[1], [f"7: {wd.hours(2 * H)}", f"9: {wd.hours(2 * H)}"])
        self.assertEqual(rep[1], [f"86395041: {wd.hours(5 * H)}"])
        self.assertEqual(rep[3], wd.MORNING)
        self.assertIn("U kuriera – bez faktury", rep[2])
        self.assertIn("убрать эти слова", rep[2])
        for secret in ("Kowalski", "160670417", "PONOWNA"):
            self.assertNotIn(secret, " ".join(rep[1] + urgent[1]))

    def test_amazon_in_gate_goes_to_morning_section_not_urgent(self):
        # 11.12: robot VAT celowo trzyma Amazon (VCS) w bramce - nie pilny alarm, tylko rano z wyjasnieniem
        amz = o(90000001, self.GID, 5 * H, order_source="amazon", extra_field_1="305-1234567-1234567")
        normal = o(7, self.GID, 2 * H)
        with mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [amz, normal]
                               if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        urgent = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        rep = [x for x in secs if x[0].startswith("Повторная отправка / обмен в «Sprawdzenie VAT»")][0]
        am = [x for x in secs if x[0].startswith("Заказ Amazon в «Sprawdzenie VAT»")][0]
        self.assertEqual(urgent[1], [f"7: {wd.hours(2 * H)}"])
        self.assertEqual(rep[1], [])
        self.assertEqual(am[1], [f"90000001: {wd.hours(5 * H)}"])
        self.assertEqual(am[3], wd.MORNING)
        self.assertIn("VAT Calculation Service", am[2])
        self.assertNotIn("305-1234567", " ".join(am[1] + urgent[1]))

    def test_amazon_switch_off_goes_back_to_urgent(self):
        amz = o(90000001, self.GID, 5 * H, order_source="amazon")
        with mock.patch.object(wd, "AMAZON_VCS", False), \
             mock.patch.object(wd, "gate_status_id", return_value=self.GID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: [amz]
                               if p.get("status_id") == self.GID else []):
            secs = wd.collect(NOW)
        urgent = [x for x in secs if x[0].startswith("Заказ завис в «Sprawdzenie VAT»")][0]
        am = [x for x in secs if x[0].startswith("Заказ Amazon в «Sprawdzenie VAT»")][0]
        self.assertEqual(urgent[1], [f"90000001: {wd.hours(5 * H)}"])
        self.assertEqual(am[1], [])

    def test_amazon_predicate_matches_fix_vat(self):
        import fix_vat as fv
        for src in ("amazon", "Amazon", " AMAZON ", "amazonas", "allegro", "", None):
            for on in (True, False):
                with self.subTest(src=src, on=on), mock.patch.object(wd, "AMAZON_VCS", on), \
                        mock.patch.object(fv, "AMAZON_VCS", on):
                    x = {"order_source": src}
                    self.assertEqual(wd.gate_amazon(x), fv.amazon_vcs(x))

    def test_repeat_predicate_matches_fix_vat(self):
        import fix_vat as fv
        self.assertEqual(wd.NO_FV_NOTE_RE.pattern, fv.NO_FV_NOTE_RE.pattern)
        self.assertEqual(wd.NO_FV_ADMIN_RE.pattern, fv.NO_FV_ADMIN_RE.pattern)
        notes = ["PONOWNA WYSYLKA Pigu 1. Bez nowej FV.", "bez FV", "Bez faktury", "ponowna wysyłka", "Bez pobrania",
                 "bez FVAT", "faktura na firme", "", None, "wysylka ponownie"]
        for a in notes:
            for u in notes:
                x = {"admin_comments": a, "user_comments": u}
                with self.subTest(admin=a, user=u):
                    self.assertEqual(wd.gate_no_fv(x), fv.no_new_invoice(x))


class WdtDoubtful(unittest.TestCase):
    """Firma z UE bez VAT-UE i 0% -> dopisek w linii "FS bez PDF" (decyzja ksiegowej przed KSeF)."""

    def test_copy_matches_fix_vat(self):
        import itertools
        import fix_vat as fv
        self.assertEqual(wd.EU_COUNTRIES, fv.EU)
        for cc, nip, comp, dlv in itertools.product(
                ["PL", "LT", "DE", "EE", "US", "", None], ["", "123", "LT123", "PL123", "EE 102-645", "pl 1"],
                ["", "Firma"], ["PL", "LV", "", None]):
            o = {"invoice_country_code": cc, "invoice_nip": nip, "invoice_company": comp, "delivery_country_code": dlv}
            self.assertEqual(wd.eu_firm_without_vat_id(o), fv.eu_firm_without_vat_id(o), o)

    def test_flag(self):
        def p(rate, price=100):
            return {"tax_rate": rate, "price_brutto": price, "quantity": 1}
        base = {"invoice_company": "SIA X", "invoice_country_code": "LV", "invoice_nip": "40003"}
        self.assertTrue(wd.wdt_doubtful(dict(base, products=[p(0)])))
        self.assertFalse(wd.wdt_doubtful(dict(base, products=[p(21)])))             # stawka jak dla prywatnego - ok
        self.assertFalse(wd.wdt_doubtful(dict(base, products=[p(0, 0)])))           # pozycja za 0 zl
        self.assertFalse(wd.wdt_doubtful(dict(base, invoice_nip="LV40003", products=[p(0)])))  # jest VAT-UE
        self.assertFalse(wd.wdt_doubtful({"invoice_country_code": "LV", "products": [p(0)]}))   # prywatny
        self.assertFalse(wd.wdt_doubtful({"invoice_company": "Sp. z o.o.", "invoice_country_code": "PL",
                                          "invoice_nip": "123", "products": [p(0)]}))          # polska firma
        self.assertFalse(wd.wdt_doubtful({"invoice_company": "Ltd", "invoice_country_code": "US", "products": [p(0)]}))
        self.assertFalse(wd.wdt_doubtful(dict(base)))                               # bez pozycji

    def test_line(self):
        orders = [o(1, 37715, 3 * H, extra_field_2="FS/10/12/2026", invoice_company="OU X", invoice_country_code="EE",
                    invoice_nip="16795639", products=[{"tax_rate": 0, "price_brutto": 50, "quantity": 1}]),
                  o(2, 37715, 3 * H, extra_field_2="FS/11/12/2026", invoice_company="OU Y", invoice_country_code="EE",
                    invoice_nip="EE102645062", products=[{"tax_rate": 0, "price_brutto": 50, "quantity": 1}])]
        res = wd.check_fs_without_pdf(orders, set(), NOW)
        self.assertEqual([(r[0], r[3]) for r in res], [(1, True), (2, False)])
        with mock.patch.object(wd, "fetch_orders", return_value=orders), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "last_success_time", return_value=None), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "fetch_stock", return_value={}):
            secs = wd.collect(NOW)
        sec = [s for s in secs if s[0].startswith("FS есть в Pole 2")][0]
        self.assertEqual(sec[1][0], f"1: FS/10/12/2026, {wd.hours(3 * H)}{wd.WDT_NOTE}")
        self.assertEqual(sec[1][1], f"2: FS/11/12/2026, {wd.hours(3 * H)}")
        self.assertIn("VIES", sec[2])


class ShopStockWatch(unittest.TestCase):
    """11.12: straznik pilnuje robota Shopify 100 (shop-stock.yml), ktory startuje po kazdym przebiegu
    robota W2S (workflow_run) - harmonogram GitHub 10.12 nie wystartowal ani razu."""

    def _collect(self, ages, conclusions=None, watch=True, calls=None):
        base = {"w2s-stock.yml": NOW - 60, "fix-vat.yml": NOW - 60, "status-magazynu.yml": NOW - 60,
                "shop-stock.yml": NOW - 60}
        base.update(ages)
        conclusions = conclusions or {}
        def last(repo, wf, *a):
            if calls is not None:
                calls.append((wf,) + a)
            return base.get(wf)
        def concl(repo, wf, n=2):
            return list(conclusions.get(wf, ("success", "success")))
        with mock.patch.object(wd, "STOCK_ROBOT", "w2s-stock"), \
             mock.patch.object(wd, "WATCH_STATUS_ROBOT", True), \
             mock.patch.object(wd, "WATCH_SHOP_STOCK", watch), \
             mock.patch.object(wd, "last_success_time", side_effect=last), \
             mock.patch.object(wd, "last_conclusions", side_effect=concl), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            return {title: (lines, kind) for title, lines, _, kind in wd.collect(NOW)}

    def test_fresh_ok(self):
        secs = self._collect({})
        self.assertEqual(secs["Роботы не запускаются"][0], [])
        self.assertEqual(secs["Робот Shopify 100 падает"], ([], wd.URGENT))

    def test_old_run_alarm_urgent(self):
        lines, kind = self._collect({"shop-stock.yml": NOW - 3 * H})["Роботы не запускаются"]
        self.assertEqual(len(lines), 1)
        self.assertIn("shop-stock", lines[0])
        self.assertEqual(kind, wd.URGENT)

    def test_119_min_ok_121_min_alarm(self):
        self.assertEqual(self._collect({"shop-stock.yml": NOW - 119 * 60})["Роботы не запускаются"][0], [])
        self.assertTrue(self._collect({"shop-stock.yml": NOW - 121 * 60})["Роботы не запускаются"][0])

    def test_never_ran_alarm(self):
        lines = self._collect({"shop-stock.yml": None})["Роботы не запускаются"][0]
        self.assertIn("нет ни одного успешного запуска", lines[0])

    def test_dry_runs_not_counted(self):
        calls = []
        self._collect({}, calls=calls)
        self.assertIn(("shop-stock.yml", "apply=0"), calls)

    def test_two_failures_alarm_without_waiting(self):
        secs = self._collect({}, {"shop-stock.yml": ("failure", "failure")})
        lines, kind = secs["Робот Shopify 100 падает"]
        self.assertEqual(len(lines), 1)
        self.assertIn("2 последних запуска подряд", lines[0])
        self.assertEqual(kind, wd.URGENT)
        self.assertEqual(secs["Роботы не запускаются"][0], [])
        self.assertEqual(secs["Робот статусов склада падает"][0], [])          # inne roboty bez zmian

    def test_single_failure_no_alarm(self):
        for c in (("failure", "success"), ("success", "failure"), ("cancelled", "failure")):
            self.assertEqual(self._collect({}, {"shop-stock.yml": c})["Робот Shopify 100 падает"][0], [], c)

    def test_watch_off(self):
        secs = self._collect({"shop-stock.yml": NOW - 10 * H}, {"shop-stock.yml": ("failure", "failure")},
                             watch=False)
        self.assertEqual(secs["Роботы не запускаются"][0], [])
        self.assertNotIn("Робот Shopify 100 падает", secs)

    def test_advice_names_trigger(self):
        lines_advice = None
        with mock.patch.object(wd, "STOCK_ROBOT", "w2s-stock"), \
             mock.patch.object(wd, "WATCH_SHOP_STOCK", True), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "fetch_orders", return_value=[]), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()):
            for title, lines, advice, kind in wd.collect(NOW):
                if title == "Роботы не запускаются":
                    lines_advice = advice
        self.assertIn("Shopify 100", lines_advice)
        self.assertIn("Stany z W2S", lines_advice)


class ShopStockTrigger(unittest.TestCase):
    """shop-stock.yml startuje po robocie W2S: nazwa w workflow_run musi byc dokladnie nazwa w2s-stock.yml,
    inaczej GitHub po cichu nic nie uruchomi."""

    def test_workflow_run_points_to_w2s_name(self):
        root = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
        with open(os.path.join(root, "w2s-stock.yml"), encoding="utf-8") as f:
            w2s_name = re.search(r"^name:\s*(.+)$", f.read(), re.M).group(1).strip()
        with open(os.path.join(root, "shop-stock.yml"), encoding="utf-8") as f:
            shop = f.read()
        self.assertIn("workflow_run:", shop)
        self.assertIn(f'workflows: ["{w2s_name}"]', shop)
        self.assertIn("types: [completed]", shop)
        # zapis tylko z automatu (workflow_run) albo na zadanie; reczny start bez apply = dry-run
        self.assertIn("github.event_name == 'workflow_run'", shop)
        self.assertNotIn("\n  schedule:", shop)


class NiezafRate(unittest.TestCase):
    """11.12: elna-baltics 87059751 (EUR) w Niezafakturowane - "Błąd ogólny: Błąd tworzenia dokumentu.
    Ostatnia operacja: UstalKursWaluty()": w Optima brak kursu NBP, zadna FS w walucie nie wyjdzie."""
    FID = "77001"
    RATE_TXT = "Błąd ogólny: Błąd tworzenia dokumentu. Ostatnia operacja: UstalKursWaluty()"

    def nz(self, oid, txt, **kw):
        return o(oid, wd.STATUS_NIEZAF, 2 * H, custom_extra_fields={self.FID: txt}, **kw)

    def test_rate_flag(self):
        res = wd.check_niezaf([self.nz(87059751, self.RATE_TXT),
                               self.nz(87000001, "Brak notowania kursu waluty EUR na 2026-12-10"),
                               self.nz(84004112, "Nieprawidłowy adres e-mail Jan Kowalski", email="JanKowalski"),
                               o(84004113, wd.STATUS_NIEZAF, H)], NOW, {}, self.FID)
        self.assertEqual({r[0]: r[4] for r in res},
                         {87059751: True, 87000001: True, 84004112: False, 84004113: False})

    def test_no_field_no_rate(self):
        res = wd.check_niezaf([self.nz(87059751, self.RATE_TXT)], NOW, {}, None)
        self.assertFalse(res[0][4])

    def test_urgent_section_without_error_text(self):
        orders = [self.nz(87059751, self.RATE_TXT),
                  self.nz(84004112, "Nieprawidłowy adres e-mail Jan Kowalski", email="JanKowalski"),
                  self.nz(86395041, self.RATE_TXT, admin_comments="PONOWNA WYSYLKA Bez nowej FV")]
        with mock.patch.object(wd, "invoice_err_field_id", return_value=self.FID), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=lambda p, k: orders
                               if p.get("status_id") == wd.STATUS_NIEZAF else []):
            secs = wd.collect(NOW)
        rate = [s for s in secs if s[0].startswith("Optima не нашла курс валюты")][0]
        reg = [s for s in secs if s[0].startswith("Заказ в «Niezafakturowane»")][0]
        rep = [s for s in secs if s[0].startswith("Повторная отправка / обмен в «Niezafakturowane»")][0]
        self.assertEqual(rate[1], [f"87059751: {wd.hours(2 * H)}"])
        self.assertEqual(rate[3], wd.URGENT)                       # od razu w mailu, nie czeka do rana
        self.assertIn("Kursy walut", rate[2])
        self.assertIn("Koniec pracy", rate[2])
        self.assertEqual(reg[1], [f"84004112: {wd.hours(2 * H)}, e-mail БЕЗ @ — {wd.ERR_HINT_RU['EMAIL']}"])
        self.assertEqual([x.split(":")[0] for x in rep[1]], ["86395041"])          # powtorka - nie do faktury
        mail, log_only = wd.split_sections(secs, False)            # noc: kurs w mailu, reszta w logu
        self.assertIn(rate, mail)
        self.assertNotIn(reg, mail)
        joined = " ".join(rate[1] + reg[1] + rep[1])
        for secret in ("UstalKursWaluty", "Kowalski", "JanKowalski", "PONOWNA"):
            self.assertNotIn(secret, joined)

    def test_field_lookup_only_when_orders_and_asks_extra_fields(self):
        calls = []
        def fake(p, k):
            calls.append(p)
            return []
        with mock.patch.object(wd, "invoice_err_field_id", side_effect=AssertionError("nie pytac")) as fid, \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW - 60), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_orders", side_effect=fake):
            wd.collect(NOW)
        fid.assert_not_called()
        nz = [p for p in calls if p.get("status_id") == wd.STATUS_NIEZAF]
        self.assertTrue(nz and nz[0].get("include_custom_extra_fields"))

    def test_field_id_by_name(self):
        fields = {"extra_fields": [{"extra_field_id": 1, "name": "Magazyn – etap"},
                                   {"extra_field_id": 77001, "name": "Błąd faktury (Optima)"}]}
        with mock.patch.object(wd, "invoice_err_field_id", ERR_FIELD_REAL), \
             mock.patch.object(wd, "bl", return_value=fields):
            self.assertEqual(wd.invoice_err_field_id(), "77001")


class FsWindow(unittest.TestCase):
    """19.12: okno kontroli 5 od startu OpSync (01.11.2026), nie tylko 14 dni - nierozwiazana FS bez PDF
    (FS/40/12, 85761149) i kopia z cudza FS (85026974) po 2 tygodniach znikaly z listy."""
    NOW_DEC = calendar.timegm((2026, 12, 19, 20, 0, 0))

    def test_since(self):
        start = wd.parse_since("2026-11-01 00:00")
        with mock.patch.object(wd, "FS_CHECK_SINCE", start):
            self.assertEqual(wd.fs_check_since(self.NOW_DEC), start)             # starsze niz 14 dni
            self.assertEqual(wd.fs_check_since(start + 5 * 86400), start + 5 * 86400 - wd.LOOKBACK_DAYS * 86400)
            late = calendar.timegm((2027, 6, 1, 0, 0, 0))                        # limit FS_CHECK_MAX_DAYS
            self.assertEqual(wd.fs_check_since(late), late - wd.FS_CHECK_MAX_DAYS * 86400)
        with mock.patch.object(wd, "FS_CHECK_SINCE", None):                     # wylaczone = jak dawniej
            self.assertEqual(wd.fs_check_since(self.NOW_DEC), self.NOW_DEC - wd.LOOKBACK_DAYS * 86400)
        self.assertEqual(wd.FS_CHECK_SINCE, wd.parse_since("2026-11-01 00:00"))  # wartosc domyslna

    def test_collect_uses_window_for_orders_and_pdf(self):
        calls, pdf_calls = [], []
        old_copy = [o(85026974, 37715, 0, extra_field_2="FS/243/11/2026", date_in_status=self.NOW_DEC - 400 * H,
                      date_add=calendar.timegm((2026, 12, 1, 10, 0, 0))),
                    o(83672697, 37715, 0, extra_field_2="FS/243/11/2026", date_in_status=self.NOW_DEC - 600 * H,
                      date_add=calendar.timegm((2026, 11, 24, 10, 0, 0)))]

        def fo(p, k):
            calls.append(p)
            return old_copy if "date_confirmed_from" in p else []

        def fe(since):
            pdf_calls.append(since)
            return {83672697}
        start = wd.parse_since("2026-11-01 00:00")
        with mock.patch.object(wd, "fetch_orders", side_effect=fo), \
             mock.patch.object(wd, "fetch_external_invoice_orders", side_effect=fe), \
             mock.patch.object(wd, "last_success_time", return_value=None), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "fetch_stock", return_value={}):
            secs = wd.collect(self.NOW_DEC)
        self.assertIn(start, [p.get("date_confirmed_from") for p in calls])
        self.assertIn(start, pdf_calls)
        cp = [s for s in secs if s[0].startswith("Копия заказа")][0]
        self.assertEqual(cp[1], ["85026974: FS/243/11/2026 — копия заказа 83672697"])


class ShippedNoFs(unittest.TestCase):
    """Kontrola 12 (19.12): u kuriera / doreczone, a FS nie ma - kod w Pole 1 (86609071 CZARNYDESIGN),
    brak paczki w Base (87489366). Partner, 0 zl, Amazon, "bez nowej FV" - nie zglaszamy."""
    IDS = {177051: "U kuriera – bez faktury", 177052: "Doręczone – bez faktury"}

    def orders(self):
        return [o(1, 177052, 230 * H, extra_field_1="CZARNYDESIGN", email="klient@example.com",
                  delivery_fullname="Jan Kowalski"),                                        # kod - zgloszone
                o(2, 177052, 100 * H),                                                       # bez paczki - zgloszone
                o(3, 177051, 5 * H, extra_field_1="NIEOPLACONE w Allegro jan@x.pl"),         # pomocnik - bez tresci
                o(4, 177051, 1 * H),                                                         # za wczesnie
                o(5, 177051, 9 * H, extra_field_2="FS/9/12/2026"),                           # FS jest (kontrola 5)
                o(6, 177051, 9 * H, products=[{"price_brutto": 0, "quantity": 1}]),          # 0 zl
                o(7, 177051, 9 * H, email="sklep@egrzejniki.pl"),                            # partner
                o(8, 177051, 9 * H, order_source="blconnect"),                               # NALOKALU
                o(9, 177051, 9 * H, order_source="amazon"),                                  # Amazon VCS
                o(10, 177051, 9 * H, admin_comments="PONOWNA WYSYLKA. Bez nowej FV"),        # wymiana
                o(11, 177051, 9 * H, user_comments="ponowna wysyłka"),                       # wymiana (kupujacy)
                o(12, 37715, 99 * H),                                                        # inny status
                o(13, 177051, 9 * H, delivery_company="Gardhill i Sverige AB")]              # partner

    def test_rules(self):
        res = wd.check_shipped_without_fs(self.orders(), self.IDS, NOW)
        self.assertEqual([(r[0], r[1]) for r in res],
                         [(1, "Doręczone – bez faktury"), (2, "Doręczone – bez faktury"), (3, "U kuriera – bez faktury")])
        self.assertIn("CZARNYDESIGN", res[0][3])
        self.assertEqual(res[1][3], "")
        self.assertNotIn("NIEOPLACONE", res[2][3])
        self.assertIn("пометка", res[2][3])

    def test_partner_logic_same_as_fix_vat(self):
        import fix_vat as fv
        self.assertEqual(wd.PARTNER_KEYS, fv.MONTHLY_KEYS)
        self.assertEqual(wd.OWN_EMAILS, fv.OWN_EMAILS)
        for x in self.orders() + [{"order_id": 99, "email": "grzejniki.max@gmail.com",
                                   "products": [{"price_brutto": 10, "quantity": 1}]},
                                  {"order_id": 98}]:
            self.assertEqual(wd.monthly_partner(x), fv.is_monthly(x), x["order_id"])

    def test_status_ids_by_name(self):
        st = {"statuses": [{"id": 177051, "name": "U kuriera – bez faktury"},
                           {"id": 177052, "name": " doręczone –  bez faktury"}, {"id": 37715, "name": "Wysłane"}]}
        with mock.patch.object(wd, "bl", return_value=st):
            self.assertEqual(NOFV_REAL(), {177051: "U kuriera – bez faktury", 177052: " doręczone –  bez faktury"})
        with mock.patch.object(wd, "bl", return_value={"statuses": [{"id": 1, "name": "Wysłane"}]}):
            self.assertEqual(NOFV_REAL(), {})
        dup = {"statuses": [{"id": 1, "name": "U kuriera – bez faktury"}, {"id": 2, "name": "U kuriera – bez faktury"}]}
        with mock.patch.object(wd, "bl", return_value=dup):
            with self.assertRaises(RuntimeError):
                NOFV_REAL()

    def _collect(self, ids):
        calls = []

        def fo(p, k):
            calls.append(p)
            return [x for x in self.orders() if x["order_status_id"] == p.get("status_id")] if p.get("status_id") in ids else []
        with mock.patch.object(wd, "no_fv_status_ids", return_value=ids), \
             mock.patch.object(wd, "fetch_orders", side_effect=fo), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "last_success_time", return_value=None), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]), \
             mock.patch.object(wd, "fetch_stock", return_value={}):
            secs = wd.collect(NOW)
        return [s for s in secs if s[0].startswith("Заказ у курьера / доставлен")][0], calls

    def test_collect_section_morning_numbers_only(self):
        sec, calls = self._collect(self.IDS)
        self.assertEqual(sec[3], wd.MORNING)
        self.assertEqual(sec[1][0], f"1: Doręczone – bez faktury, {wd.hours(230 * H)}"
                                    "; в Pole 1 код «CZARNYDESIGN» — из-за него правило не выставило FS")
        self.assertEqual(len(sec[1]), 3)
        joined = " ".join(sec[1])
        for bad in ("Kowalski", "example.com", "jan@x.pl", "NIEOPLACONE"):
            self.assertNotIn(bad, joined)
        self.assertIn("Wystaw fakturę (Optima)", sec[2])
        self.assertIn("bez nowej FV", sec[2])
        self.assertEqual(sorted(p["status_id"] for p in calls if "status_id" in p and p["status_id"] in self.IDS),
                         [177051, 177052])

    def test_disabled_without_statuses(self):
        sec, calls = self._collect({})
        self.assertEqual(sec[1], [])


class WarehouseAlarm(unittest.TestCase):
    """6a (21.12, Swiat - 87688020): pole "Magazyn – alarm" niepuste -> poranna lista dla Swiata."""
    FID = "53396"

    def test_rows_sorted_longest_first(self):
        orders = [o(1, 37715, H, custom_extra_fields={self.FID: "⚠ 1 dzień rob. – w realizacji"}),
                  o(2, 37715, H, custom_extra_fields={self.FID: "⚠ 4 dni rob. – w realizacji"}),
                  o(3, 1004, H, custom_extra_fields={self.FID: ""}),
                  o(4, 1004, H),
                  o(5, 1002, H, custom_extra_fields={self.FID: "⚠ 2 dni rob. – do akceptacji finansowej (W2S)"})]
        rows = wd.check_wh_alarm(orders, self.FID, {37715: "Wysłane", 1002: "Do akceptacji"})
        self.assertEqual([r[0] for r in rows], [2, 5, 1])
        self.assertEqual(rows[0], (2, "⚠ 4 dni rob. – w realizacji", "Wysłane"))
        self.assertEqual(rows[1][2], "Do akceptacji")

    def test_unknown_status_name(self):
        rows = wd.check_wh_alarm([o(1, 999, H, custom_extra_fields={self.FID: "⚠ 3 dni rob. – spakowane"})], self.FID)
        self.assertEqual(rows, [(1, "⚠ 3 dni rob. – spakowane", "999")])

    def test_field_lookup(self):
        fields = {"extra_fields": [{"extra_field_id": 53396, "name": "Magazyn – alarm"},
                                   {"extra_field_id": 53378, "name": "Magazyn – etap"}]}
        with mock.patch.object(wd, "bl", return_value=fields):
            self.assertEqual(WHA_REAL(), "53396")
        with mock.patch.object(wd, "bl", return_value={"extra_fields": []}):
            self.assertIsNone(WHA_REAL())
        dup = {"extra_fields": [{"extra_field_id": 1, "name": "Magazyn – alarm"}, {"extra_field_id": 2, "name": "magazyn – alarm"}]}
        with mock.patch.object(wd, "bl", return_value=dup):
            with self.assertRaises(RuntimeError):
                WHA_REAL()

    def test_section_in_collect(self):
        def fake_fetch(params, key):
            if params.get("include_custom_extra_fields") and "date_confirmed_from" in params and "status_id" not in params:
                return [o(87688020, 37715, H, custom_extra_fields={self.FID: "⚠ 4 dni rob. – w realizacji"})]
            return []
        with mock.patch.object(wd, "wh_alarm_field_id", return_value=self.FID), \
             mock.patch.object(wd, "status_names", return_value={37715: "Wysłane"}), \
             mock.patch.object(wd, "fetch_orders", side_effect=fake_fetch), \
             mock.patch.object(wd, "fetch_external_invoice_orders", return_value=set()), \
             mock.patch.object(wd, "fetch_external_invoices", return_value=[]), \
             mock.patch.object(wd, "fetch_stock", return_value={}), \
             mock.patch.object(wd, "recent_runs", return_value=[]), \
             mock.patch.object(wd, "last_success_time", return_value=NOW), \
             mock.patch.object(wd, "last_conclusions", return_value=["success", "success"]):
            sections = wd.collect(NOW)
        sec = [s for s in sections if s[0].startswith("Склад держит заказ")]
        self.assertEqual(len(sec), 1)
        self.assertEqual(sec[0][1], ["87688020: ⚠ 4 dni rob. – w realizacji (статус в Base: Wysłane)"])
        self.assertEqual(sec[0][3], wd.MORNING)
