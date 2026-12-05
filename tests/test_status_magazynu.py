"""Robot "status magazynu": status zamowienia w Base = etap zlecenia W2S. Bez sieci.
python3 -m unittest discover -s tests -v"""
import io, json, os, sys, unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import status_magazynu as m

TZ = ZoneInfo("Europe/Warsaw")
NOW = datetime(2026, 12, 5, 18, 30, tzinfo=TZ)
FID = "53378"
# statusy jak w Base (nowe id wymyslone)
IDS = {"Do sprawdzenia": 1001, "Do akceptacji": 1002, "Do realizacji": 1003, "W realizacji": 1004,
       "Zarejestrowane": 1005, "Oczekuje na kuriera": 1006, "U kuriera": 1007, "Doręczone": 1008,
       "Zwrot do nadawcy": 1009, "Zrealizowane": 177004}


DEC1 = int(datetime(2026, 12, 1, 12, 0, tzinfo=TZ).timestamp())     # zamowienie po STATUS_FROM
OCT20 = int(datetime(2026, 10, 20, 12, 0, tzinfo=TZ).timestamp())    # zamowienie sprzed automatu FS


def order(oid, status, pd1="", pd2="", field="", date_add=DEC1, **kw):
    o = {"order_id": oid, "order_status_id": status, "extra_field_1": pd1, "extra_field_2": pd2, "date_add": date_add,
         "products": [{"price_brutto": 100, "quantity": 1}], "custom_extra_fields": {FID: field} if field else {}}
    o.update(kw)
    return o


class Pick(unittest.TestCase):
    def test_newest_zlecenie_wins(self):
        best, ties = m.pick([(m.REALIZED, 1, "2026-11-20 10:00:00", "Zrealizowane", "2026-11-22 10:00:00"),
                             (m.IN_ACHIEVE, 1, "2026-12-04 10:00:00", "W realizacji", "")])
        self.assertEqual(best[1][0], m.IN_ACHIEVE)
        self.assertEqual(ties, set())

    def test_tocheck_wins_same_moment(self):
        # W2S pokazuje "do sprawdzenia" tez na liscie "do realizacji" (dry-run 05.12)
        for rows in ([(m.TO_ACHIVE, 2, "2026-12-04 10:00:00", "Do realizacji", ""),
                      (m.TOCHECK, 2, "2026-12-04 10:00:00", "Do sprawdzenia", "")],
                     [(m.TOCHECK, 2, "2026-12-04 10:00:00", "Do sprawdzenia", ""),
                      (m.TO_ACHIVE, 2, "2026-12-04 10:00:00", "Do realizacji", "")]):
            best, ties = m.pick(rows)
            self.assertEqual(best[2][0], m.TOCHECK)
            self.assertEqual(ties, set())

    def test_other_tie_skipped(self):
        best, ties = m.pick([(m.IN_ACHIEVE, 3, "2026-12-04 10:00:00", "W realizacji", ""),
                             (m.IN_COURIER, 3, "2026-12-04 10:00:00", "U kuriera", "")])
        self.assertNotIn(3, best)
        self.assertEqual(ties, {3})

    def test_lists_cover_etap_magazynu(self):
        self.assertEqual(set(m.STATUS_BY_LIST) | {m.CANCEL}, {t for t, _ in m.em.LISTS})
        self.assertNotIn(m.CANCEL, m.STATUS_BY_LIST)          # anulowanie - nigdy


class Statuses(unittest.TestCase):
    def test_resolve_exact_names(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items()] + [{"id": 37715, "name": "Wysłane"}]
        ids, missing, dup = m.resolve_status_ids(sts)
        self.assertEqual(ids, IDS)
        self.assertEqual((missing, dup), ([], []))

    def test_missing_and_duplicate(self):
        sts = [{"id": 1, "name": "U kuriera"}, {"id": 2, "name": "u  kuriera "}, {"id": 177004, "name": "Zrealizowane"}]
        ids, missing, dup = m.resolve_status_ids(sts)
        self.assertEqual(dup, ["U kuriera"])
        self.assertIn("Doręczone", missing)
        self.assertNotIn("U kuriera", ids)


class Invoice(unittest.TestCase):
    def test_states(self):
        pdf = {10}
        self.assertEqual(m.invoice_state(order(10, 37715, pd2="FS/36/12/2026"), pdf), "gotowa")
        self.assertEqual(m.invoice_state(order(11, 37715, pd2="FS/37/12/2026"), pdf), "w toku")
        self.assertEqual(m.invoice_state(order(12, 37715, pd1="[ZAIMPORTOWANE]"), pdf), "w toku")
        self.assertEqual(m.invoice_state(order(13, 37715, pd2="FV 12/2026 fakturaxl"), set()), "niejasna")  # inny tekst
        self.assertEqual(m.invoice_state(order(13, 37715, pd2="FS/9/12/2026 korekta"), set()), "niejasna")
        self.assertEqual(m.invoice_state(order(13, 37715, pd2="MFN"), set()), "brak")              # Amazon MFN
        self.assertEqual(m.invoice_state(order(13, 37715, pd2="FS/1/12/2026 MFN"), set()), "niejasna")
        self.assertEqual(m.invoice_state(order(14, 37715, pd2="MFN-1"), {14}), "niejasna")        # MFN + PDF
        self.assertEqual(m.invoice_state(order(14, 37715), {14}), "niejasna")                      # PDF bez FS
        self.assertEqual(m.invoice_state(order(15, 37715, pd2="  "), set()), "brak")
        self.assertEqual(m.invoice_state(order(16, 37715, pd1="Allegro e8f3 (recznie)"), set()), "brak")
        self.assertEqual(m.invoice_state(order(13, 37715), pdf), "brak")
        self.assertEqual(m.invoice_state(order(14, 37715, pd2="MFN-123"), pdf), "brak")   # Amazon MFN - to nie FS


class Decision(unittest.TestCase):
    def d(self, status, tgr, inv):
        return m.status_decision(order(1, status), tgr, inv, IDS)

    def test_mirror_from_wyslane(self):
        self.assertEqual(self.d(37715, m.TO_ACHIVE, "brak"), (1003, None))
        self.assertEqual(self.d(37715, m.IN_ACHIEVE, "brak"), (1004, None))
        self.assertEqual(self.d(37715, m.ORDERED, "gotowa"), (1006, None))   # FS przed kurierem - etap magazynu
        self.assertEqual(self.d(37715, m.RETURNED, "brak"), (1009, None))

    def test_courier_and_delivered(self):
        self.assertEqual(self.d(37715, m.IN_COURIER, "brak"), (1007, None))      # bez FS - kliknac Optima
        self.assertEqual(self.d(37715, m.IN_COURIER, "gotowa"), (177004, None))  # wszystko ok
        self.assertEqual(self.d(1007, m.REALIZED, "brak"), (1008, None))
        self.assertEqual(self.d(1008, m.REALIZED, "gotowa"), (177004, None))

    def test_between_warehouse_statuses(self):
        self.assertEqual(self.d(1003, m.IN_ACHIEVE, "brak"), (1004, None))
        self.assertEqual(self.d(1004, m.IN_ACHIEVE, "brak"), (None, None))       # bez zmian

    def test_invoice_in_progress_untouched(self):
        new, why = self.d(37715, m.IN_COURIER, "w toku")
        self.assertIsNone(new)
        self.assertIn("faktura w toku", why)

    def test_protected_never(self):
        for st in (37713, 37714, 37716, 166441, 170391, 176116, 177001, 177002, 177003):
            new, why = self.d(st, m.IN_COURIER, "gotowa")
            self.assertIsNone(new, st)
            self.assertTrue(why.startswith("status chroniony"), st)

    def test_zrealizowane_only_to_zwrot(self):
        self.assertEqual(self.d(177004, m.RETURNED, "gotowa"), (1009, None))
        self.assertEqual(self.d(177004, m.REALIZED, "gotowa"), (None, None))
        self.assertEqual(self.d(177004, m.IN_ACHIEVE, "brak"), (None, None))

    def test_cancel_never(self):
        new, why = self.d(37715, m.CANCEL, "brak")
        self.assertIsNone(new)
        self.assertIn("anulowane", why)

    def test_old_order_without_fs_untouched(self):
        # sprzed 01.11.2026 faktura mogla byc poza OpSync - nie zapraszamy do klikniecia (druga FS)
        for tgr in (m.IN_COURIER, m.REALIZED):
            new, why = m.status_decision(order(1, 37715, date_add=OCT20), tgr, "brak", IDS)
            self.assertIsNone(new)
            self.assertIn("sprzed", why)

    def test_old_order_with_fs_and_pdf_closed(self):
        self.assertEqual(m.status_decision(order(1, 37715, date_add=OCT20), m.REALIZED, "gotowa", IDS), (177004, None))

    def test_old_order_open_stages_mirrored(self):
        # stare zamowienie, ktore wisi w magazynie - to wlasnie trzeba widziec
        self.assertEqual(m.status_decision(order(1, 37715, date_add=OCT20), m.IN_ACHIEVE, "brak", IDS), (1004, None))
        self.assertEqual(m.status_decision(order(1, 37715, date_add=OCT20), m.RETURNED, "brak", IDS), (1009, None))

    def test_default_status_from(self):
        # domyslnie 26.11.2026 (FS po paczce) - 24.11 bez FS: status bez zmian, 27.11 bez FS: "U kuriera"
        nov24 = int(datetime(2026, 11, 24, 12, 0, tzinfo=TZ).timestamp())
        nov27 = int(datetime(2026, 11, 27, 12, 0, tzinfo=TZ).timestamp())
        self.assertEqual(m.STATUS_FROM, "2026-11-26")
        self.assertIsNone(m.status_decision(order(1, 37715, date_add=nov24), m.REALIZED, "brak", IDS)[0])
        self.assertEqual(m.status_decision(order(1, 37715, date_add=nov27), m.IN_COURIER, "brak", IDS), (1007, None))
        # z FS i PDF - zamyka sie zawsze, niezaleznie od daty
        self.assertEqual(m.status_decision(order(1, 37715, date_add=nov24), m.REALIZED, "gotowa", IDS), (177004, None))

    def test_status_from_boundary(self):
        ts = m.status_from_ts()                                    # domyslna data (STATUS_FROM)
        self.assertEqual(m.status_decision(order(1, 37715, date_add=ts), m.IN_COURIER, "brak", IDS), (1007, None))
        self.assertIsNone(m.status_decision(order(1, 37715, date_add=ts - 1), m.IN_COURIER, "brak", IDS)[0])
        ts = m.status_from_ts("2026-11-01")                        # inna data przez parametr
        new, _ = m.status_decision(order(1, 37715, date_add=ts - 1), m.IN_COURIER, "brak", IDS, ts)
        self.assertIsNone(new)

    def test_unclear_invoice_no_click_invitation(self):
        # PDF bez FS albo inny tekst w Pole 2: nie zapraszamy do klikniecia (druga faktura), etapy przed kurierem - tak
        for tgr in (m.IN_COURIER, m.REALIZED):
            new, why = m.status_decision(order(1, 37715), tgr, "niejasna", IDS)
            self.assertIsNone(new)
            self.assertIn("sprawdzic recznie", why)
        self.assertEqual(m.status_decision(order(1, 37715), m.IN_ACHIEVE, "niejasna", IDS), (1004, None))
        self.assertEqual(m.status_decision(order(1, 37715), m.RETURNED, "niejasna", IDS), (1009, None))

    def test_partner_never_touched(self):
        # partner z faktura zbiorcza / BL Connect / 0 zl - zadnego statusu, nawet etapu magazynu (tylko pole)
        for kw in ({"email": "sklep@egrzejniki.pl"}, {"delivery_company": "NALOKALU Sp. z o.o."},
                   {"order_source": "blconnect"}, {"products": [{"price_brutto": 0, "quantity": 1}]}):
            for tgr, inv in ((m.IN_COURIER, "brak"), (m.REALIZED, "brak"), (m.IN_ACHIEVE, "brak"),
                             (m.REALIZED, "gotowa"), (m.RETURNED, "brak")):
                new, why = m.status_decision(order(1, 37715, **kw), tgr, inv, IDS)
                self.assertIsNone(new, (kw, tgr))
                self.assertEqual(why, m.PARTNER_SKIP)

    def test_partner_protected_status_reason_first(self):
        new, why = m.status_decision(order(1, 170391, email="x@egrzejniki.pl"), m.REALIZED, "brak", IDS)
        self.assertIsNone(new)
        self.assertEqual(why, "status chroniony 170391")

    def test_dry_run_without_statuses(self):
        new, why = m.status_decision(order(1, 37715), m.IN_ACHIEVE, "brak", {"Zrealizowane": 177004})
        self.assertEqual((new, why), (-1, None))


class Partner(unittest.TestCase):
    def test_like_fix_vat(self):
        self.assertTrue(m.is_partner(order(1, 37715, email="sklep@egrzejniki.pl")))
        self.assertTrue(m.is_partner(order(1, 37715, delivery_company="Gardhill Sp. z o.o.")))
        self.assertTrue(m.is_partner(order(1, 37715, order_source="blconnect")))
        self.assertTrue(m.is_partner(order(1, 37715, products=[{"price_brutto": 0, "quantity": 2}])))
        self.assertFalse(m.is_partner(order(1, 37715, email="grzejniki.max@gmail.com")))   # wlasna skrzynka MAX
        self.assertFalse(m.is_partner(order(1, 37715, email="jan@example.com")))

    def test_same_keys_as_fix_vat(self):
        with mock.patch.dict(os.environ, {"BLT": "x"}):
            import fix_vat
        self.assertEqual(m.MONTHLY_KEYS, fix_vat.MONTHLY_KEYS)
        self.assertEqual(m.OWN_EMAILS, fix_vat.OWN_EMAILS)

    def test_plan_partner_only_field(self):
        best = {1: (m.REALIZED, "2026-11-20 09:00:00", "Zrealizowane", "2026-11-22 10:00:00"),
                2: (m.REALIZED, "2026-11-20 09:00:00", "Zrealizowane", "2026-11-22 10:00:00")}
        orders = {1: order(1, 37715, email="x@egrzejniki.pl"), 2: order(2, 37715)}
        changes, skips, _ = m.plan(best, orders, set(), IDS, FID, NOW)
        got = {c[0]: (c[2], c[4]) for c in changes}
        self.assertEqual(got[1], (None, "zrealizowane · 22.11.2026 10:00"))      # partner - tylko pole
        self.assertEqual(got[2], (1008, "zrealizowane · 22.11.2026 10:00"))      # zwykle bez FS - Doreczone
        self.assertEqual(skips[m.PARTNER_SKIP], 1)
        _, oids = m.no_fs_report(changes, orders, IDS)
        self.assertEqual(oids, [2])

    def test_no_fs_report(self):
        orders = {1: order(1, 37715), 2: order(2, 37715, email="x@egrzejniki.pl"), 3: order(3, 37715)}
        changes = [(1, 37715, 1007, "", None, ""), (2, 37715, 1008, "", None, ""), (3, 37715, 1004, "", None, "")]
        by, oids = m.no_fs_report(changes, orders, IDS)
        self.assertEqual(oids, [1, 2])
        self.assertEqual(by[("2026-12", "zwykle")], 1)
        self.assertEqual(by[("2026-12", "partner/0 zl")], 1)


class Field(unittest.TestCase):
    def test_first_write_w2s_date(self):
        self.assertEqual(m.field_value(m.IN_COURIER, "2026-12-01 09:00:00", "", "", NOW), "u kuriera · 01.12.2026 09:00")

    def test_change_uses_now(self):
        self.assertEqual(m.field_value(m.IN_COURIER, "2026-12-01 09:00:00", "", "spakowane · 02.12.2026 10:00", NOW),
                         "u kuriera · 05.12.2026 18:30")

    def test_delivered_uses_delivery_date(self):
        self.assertEqual(m.field_value(m.REALIZED, "2026-12-01 09:00:00", "2026-12-04 12:48:00",
                                       "u kuriera · 02.12.2026 10:00", NOW), "zrealizowane · 04.12.2026 12:48")

    def test_same_stage_no_write(self):
        # do realizacji i do sprawdzenia to ten sam etap pola ("przyjęte") - pole bez zmian
        self.assertIsNone(m.field_value(m.TOCHECK, "2026-12-01 09:00:00", "", "przyjęte · 01.12.2026 09:00", NOW))


class Plan(unittest.TestCase):
    def test_plan(self):
        best = {101: (m.IN_COURIER, "2026-12-01 09:00:00", "U kuriera", ""),
                102: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", ""),
                103: (m.REALIZED, "2026-11-20 09:00:00", "Zrealizowane", "2026-11-22 10:00:00"),
                104: (m.IN_COURIER, "2026-12-02 09:00:00", "U kuriera", ""),
                105: (m.ORDERED, "2026-12-03 09:00:00", "Oczekuje na kuriera", ""),
                106: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", "")}
        orders = {101: order(101, 37715, pd2="FS/1/12/2026"),                  # FS + PDF -> Zrealizowane
                  102: order(102, 37715),                                     # -> W realizacji
                  103: order(103, 170391),                                    # zbiorcze - tylko pole
                  104: order(104, 37715, pd2="FS/2/12/2026"),                 # FS bez PDF - tylko pole
                  105: order(105, 1006, field="spakowane · 03.12.2026 09:00")}  # nic do zmiany
        skip_ids = {}
        changes, skips, missing = m.plan(best, orders, {101}, IDS, FID, NOW, skip_ids=skip_ids)
        got = {c[0]: (c[2], c[4]) for c in changes}
        self.assertEqual(got[101], (177004, "u kuriera · 01.12.2026 09:00"))
        self.assertEqual(got[102], (1004, "w realizacji · 04.12.2026 09:00"))
        self.assertEqual(got[103], (None, "zrealizowane · 22.11.2026 10:00"))
        self.assertEqual(got[104], (None, "u kuriera · 02.12.2026 09:00"))
        self.assertNotIn(105, got)
        self.assertEqual(missing, [106])
        self.assertEqual([c[0] for c in changes], sorted(got, reverse=True))      # od najnowszych
        self.assertEqual(skips["status chroniony 170391"], 1)
        self.assertEqual(skip_ids["status chroniony 170391"], [103])                 # numery do raportu
        self.assertEqual(skip_ids["faktura w toku (FS/import bez PDF) - czekam na OpSync"], [104])

    def test_only_orders(self):
        best = {1: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", ""),
                2: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", "")}
        orders = {1: order(1, 37715), 2: order(2, 37715)}
        changes, _, _ = m.plan(best, orders, set(), IDS, FID, NOW, only={2})
        self.assertEqual([c[0] for c in changes], [2])


class Recheck(unittest.TestCase):
    def test_same_state_writes(self):
        self.assertEqual(m.recheck(order(1, 37715), 37715, 1004, m.IN_ACHIEVE, set(), IDS), 1004)

    def test_status_changed_meanwhile(self):
        # regula 225874 dala "Do zafakturowania" po paczce - nie ruszamy
        self.assertIsNone(m.recheck(order(1, 166441), 37715, 1007, m.IN_COURIER, set(), IDS))

    def test_fs_appeared_meanwhile(self):
        # OpSync wpisal FS (PDF jeszcze nie) - "Doreczone" juz nieaktualne
        self.assertIsNone(m.recheck(order(1, 37715, pd2="FS/9/12/2026"), 37715, 1008, m.REALIZED, set(), IDS))

    def test_order_gone(self):
        self.assertIsNone(m.recheck(None, 37715, 1004, m.IN_ACHIEVE, set(), IDS))


class ApplyLoop(unittest.TestCase):
    """main() z APPLY=1 na falszywym Base/W2S: swiezy odczyt przed zapisem, potem odczyt i porownanie."""
    def run_apply(self, fresh_status):
        ids = dict(IDS)
        sts = [{"id": i, "name": n} for n, i in ids.items()] + [{"id": 37715, "name": "Wysłane"}]
        db = {1: order(1, 37715)}
        writes = []

        def fake_bl(method, params):
            if method == "getOrderStatusList":
                return {"statuses": sts}
            if method == "getOrderExtraFields":
                return {"extra_fields": [{"extra_field_id": int(FID), "name": "Magazyn – etap"}]}
            if method == "getOrders":
                o = dict(db[params["order_id"]])
                if fresh_status is not None and not writes:
                    o["order_status_id"] = fresh_status                   # ktos zmienil status w trakcie
                return {"orders": [o]}
            if method in ("setOrderStatus", "setOrderFields"):
                writes.append((method, params))
                if method == "setOrderStatus":
                    db[params["order_id"]]["order_status_id"] = params["status_id"]
                else:
                    db[params["order_id"]]["custom_extra_fields"] = {FID: params["custom_extra_fields"][FID]}
                return {"status": "SUCCESS"}
            raise AssertionError(method)
        best = {1: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", "")}
        env = {"APPLY": "1", "W2S_LOGIN": "a", "W2S_PASSWORD": "b", "BLT": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m.em, "W2SOrders"), mock.patch.object(m, "collect", return_value=(best, set(), {})), \
                mock.patch.object(m.em, "fetch_orders", return_value={1: order(1, 37715)}), \
                mock.patch.object(m.em, "field_id", return_value=FID), \
                mock.patch.object(m, "fetch_pdf_orders", return_value=set()), mock.patch.object(m, "PAUSE", 0), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            m.main()
        m.ALLOWED_TARGETS.clear()
        m.FIELD_ID = None
        return writes, out.getvalue()

    def test_writes_when_nothing_changed(self):
        writes, out = self.run_apply(None)
        self.assertEqual(writes[0], ("setOrderStatus", {"order_id": 1, "status_id": 1004}))
        self.assertEqual(writes[1][0], "setOrderFields")
        self.assertIn("Zapisano i sprawdzono: 1", out)

    def test_holds_status_when_changed_meanwhile(self):
        writes, out = self.run_apply(166441)
        self.assertNotIn("setOrderStatus", [w[0] for w in writes])                 # statusu nie ruszyl
        self.assertEqual([w[0] for w in writes], ["setOrderFields"])                # pole tak
        self.assertIn("zmienily sie w trakcie", out)


class WriteGuard(unittest.TestCase):
    def setUp(self):
        m.ALLOWED_TARGETS.clear()
        m.ALLOWED_TARGETS.update(IDS.values())
        m.FIELD_ID = FID

    def tearDown(self):
        m.ALLOWED_TARGETS.clear()
        m.FIELD_ID = None

    def ok_response(self):
        return io.BytesIO(json.dumps({"status": "SUCCESS"}).encode())

    def test_blocked_writes(self):
        with mock.patch.dict(os.environ, {"BLT": "x"}), \
                mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: self.ok_response()) as up:
            for method, params in (("setOrderStatus", {"order_id": 1, "status_id": 37716}),      # Anulowane
                                   ("setOrderStatus", {"order_id": 1, "status_id": 166441}),     # Do zafakturowania
                                   ("setOrderStatus", {"order_id": 1, "status_id": 37715}),      # nie na liscie
                                   ("setOrderStatus", {"order_id": 1, "status_id": 1004, "x": 1}),
                                   ("setOrderFields", {"order_id": 1, "custom_extra_fields": {"11011": "FS/1"}}),
                                   ("setOrderFields", {"order_id": 1, "extra_field_2": "x"}),
                                   ("setOrderFields", {"order_id": 1, "custom_extra_fields": {FID: "a", "11010": "b"}}),
                                   ("setOrderStatuses", {"order_ids": [1], "status_id": 1004}),
                                   ("addOrder", {}), ("deleteOrders", {"order_ids": [1]})):
                with self.assertRaises(RuntimeError, msg=method):
                    m.bl(method, params)
            self.assertEqual(up.call_count, 0)                                        # nic nie poszlo do Base

    def test_allowed_writes(self):
        with mock.patch.dict(os.environ, {"BLT": "x"}), \
                mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: self.ok_response()) as up:
            m.bl("setOrderStatus", {"order_id": 1, "status_id": 1007})
            m.bl("setOrderStatus", {"order_id": 1, "status_id": 177004})
            m.bl("setOrderFields", {"order_id": 1, "custom_extra_fields": {FID: "u kuriera · 05.12.2026 18:30"}})
            self.assertEqual(up.call_count, 3)

    def test_no_targets_before_resolve(self):
        m.ALLOWED_TARGETS.clear()
        with self.assertRaises(RuntimeError):
            m.bl("setOrderStatus", {"order_id": 1, "status_id": 1007})


class MainGuards(unittest.TestCase):
    def run_main(self, statuses, apply="1"):
        calls = []

        def fake_bl(method, params):
            calls.append(method)
            if method == "getOrderStatusList":
                return {"statuses": statuses}
            raise AssertionError(f"nie powinno dojsc do {method}")
        env = {"APPLY": apply, "W2S_LOGIN": "a", "W2S_PASSWORD": "b", "BLT": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m.em, "W2SOrders") as w2s:
            with self.assertRaises(SystemExit) as cm:
                m.main()
            w2s.assert_not_called()                                                  # do W2S nawet nie loguje
        return str(cm.exception), calls

    def test_apply_stops_when_statuses_missing(self):
        msg, calls = self.run_main([{"id": 177004, "name": "Zrealizowane"}])
        self.assertIn("brak statusow", msg)
        self.assertEqual(calls, ["getOrderStatusList"])

    def test_stops_on_duplicate_names(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items()] + [{"id": 2000, "name": "W realizacji"}]
        msg, _ = self.run_main(sts)
        self.assertIn("kilka statusow", msg)

    def test_stops_when_target_is_protected(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items() if n != "Doręczone"] + [{"id": 166441, "name": "Doręczone"}]
        msg, _ = self.run_main(sts)
        self.assertIn("chronionych", msg)


if __name__ == "__main__":
    unittest.main()
