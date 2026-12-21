"""Robot "status magazynu": status zamowienia w Base = etap zlecenia W2S. Bez sieci.
python3 -m unittest discover -s tests -v"""
import copy, io, json, os, sys, unittest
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
       "Zarejestrowane": 1005, "Oczekuje na kuriera": 1006, m.U_KURIERA: 1007, m.DORECZONE: 1008,
       "Zwrot do nadawcy": 1009, "Zrealizowane": 177004}
AFID = "53999"     # pole "Magazyn – alarm" (id wymyslone)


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
        self.assertEqual(dup, [m.U_KURIERA])
        self.assertIn(m.DORECZONE, missing)
        self.assertNotIn(m.U_KURIERA, ids)

    def test_old_names_still_work(self):
        # przed zmiana nazwy w Base: "U kuriera" / "Doręczone" -> te same statusy
        sts = [{"id": i, "name": n} for n, i in IDS.items() if n not in (m.U_KURIERA, m.DORECZONE)] + \
              [{"id": 1007, "name": "U kuriera"}, {"id": 1008, "name": "Doręczone"}]
        ids, missing, dup = m.resolve_status_ids(sts)
        self.assertEqual(ids, IDS)
        self.assertEqual((missing, dup), ([], []))

    def test_new_names_with_hyphen_or_dash(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items() if n not in (m.U_KURIERA, m.DORECZONE)] + \
              [{"id": 1007, "name": "U kuriera - bez faktury"}, {"id": 1008, "name": "Doręczone – bez  faktury"}]
        ids, _, dup = m.resolve_status_ids(sts)
        self.assertEqual((ids[m.U_KURIERA], ids[m.DORECZONE], dup), (1007, 1008, []))

    def test_old_and_new_name_together_is_duplicate(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items()] + [{"id": 2007, "name": "U kuriera"}]
        _, _, dup = m.resolve_status_ids(sts)
        self.assertEqual(dup, [m.U_KURIERA])                                    # dwa statusy -> STOP w main()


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
        # partner z faktura zbiorcza / BL Connect (takze za 0 zl) - zadnego statusu, nawet etapu magazynu (tylko pole)
        zero = [{"price_brutto": 0, "quantity": 1}]
        for kw in ({"email": "sklep@egrzejniki.pl"}, {"delivery_company": "NALOKALU Sp. z o.o."},
                   {"order_source": "blconnect"}, {"email": "sklep@egrzejniki.pl", "products": zero},
                   {"order_source": "blconnect", "products": zero}):
            for tgr, inv in ((m.IN_COURIER, "brak"), (m.REALIZED, "brak"), (m.IN_ACHIEVE, "brak"),
                             (m.REALIZED, "gotowa"), (m.RETURNED, "brak")):
                new, why = m.status_decision(order(1, 37715, **kw), tgr, inv, IDS)
                self.assertIsNone(new, (kw, tgr))
                self.assertEqual(why, m.PARTNER_SKIP)

    def test_zero_own_mirrors_warehouse(self):
        # 21.12 (Swiat, 87688020): wlasna wymiana za 0 zl stala tydzien "w realizacji", a w Base "Wysłane"
        zero = [{"price_brutto": 0, "quantity": 1}]
        o = order(1, 37715, products=zero)
        self.assertEqual(m.status_decision(o, m.IN_ACHIEVE, "brak", IDS), (1004, None))
        self.assertEqual(m.status_decision(o, m.TOCHECK, "brak", IDS), (1001, None))
        self.assertEqual(m.status_decision(o, m.ORDERED, "brak", IDS), (1006, None))
        self.assertEqual(m.status_decision(o, m.RETURNED, "brak", IDS), (1009, None))
        # po kurierze - Zrealizowane, nigdy "bez faktury" (FS sie nie nalezy)
        for tgr in (m.IN_COURIER, m.REALIZED):
            for inv in ("brak", "w toku", "niejasna", "gotowa"):
                self.assertEqual(m.status_decision(o, tgr, inv, IDS), (177004, None), (tgr, inv))
        # juz w statusie magazynu - dalej jak magazyn; ten sam status - bez zmian
        self.assertEqual(m.status_decision(order(1, 1004, products=zero), m.IN_ACHIEVE, "brak", IDS), (None, None))
        self.assertEqual(m.status_decision(order(1, 1004, products=zero), m.REALIZED, "brak", IDS), (177004, None))
        self.assertEqual(m.status_decision(order(1, 1007, products=zero), m.REALIZED, "brak", IDS), (177004, None))
        # zamowienie za 0 zl z wlasnej skrzynki MAX - nadal wlasne
        self.assertEqual(m.status_decision(order(1, 37715, products=zero, email="grzejniki.max@gmail.com"),
                                           m.IN_ACHIEVE, "brak", IDS), (1004, None))
        # chronione statusy (zbiorcze, Nowe, Do zafakturowania...) - nigdy
        for st in (170391, 37713, 166441, 177134):
            new, why = m.status_decision(order(1, st, products=zero), m.IN_ACHIEVE, "brak", IDS)
            self.assertIsNone(new)
            self.assertEqual(why, f"status chroniony {st}")
        # Zrealizowane - tylko zwrot
        self.assertEqual(m.status_decision(order(1, 177004, products=zero), m.IN_ACHIEVE, "brak", IDS), (None, None))
        self.assertEqual(m.status_decision(order(1, 177004, products=zero), m.RETURNED, "brak", IDS), (1009, None))
        # anulowane w W2S - status zostaje
        self.assertIsNone(m.status_decision(o, m.CANCEL, "brak", IDS)[0])

    def test_is_zero_own(self):
        zero = [{"price_brutto": 0, "quantity": 2}]
        self.assertTrue(m.is_zero_own(order(1, 37715, products=zero)))
        self.assertFalse(m.is_zero_own(order(1, 37715)))
        self.assertFalse(m.is_zero_own(order(1, 37715, products=zero, email="sklep@egrzejniki.pl")))
        self.assertFalse(m.is_zero_own(order(1, 37715, products=zero, order_source="blconnect")))
        self.assertFalse(m.is_zero_own(order(1, 37715, products=zero, invoice_fullname="x z NALOKALU")))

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
        sts = [{"id": i, "name": n} for n, i in IDS.items() if n != m.DORECZONE] + [{"id": 166441, "name": "Doręczone"}]
        msg, _ = self.run_main(sts)
        self.assertIn("chronionych", msg)


class WorkDays(unittest.TestCase):
    def test_easter(self):
        self.assertEqual(m.easter(2026), datetime(2026, 4, 5).date())
        self.assertEqual(m.easter(2027), datetime(2027, 3, 28).date())

    def test_holidays(self):
        h = m.pl_holidays(2026)
        for d in ((12, 24), (12, 25), (12, 26), (11, 11), (1, 6), (4, 6), (6, 4)):   # 6.04 Pon. Wielk., 4.06 Boze Cialo
            self.assertIn(datetime(2026, *d).date(), h)
        self.assertNotIn(datetime(2026, 12, 23).date(), h)

    def test_weekend_not_counted(self):
        fri = datetime(2026, 12, 4, 18, 0, tzinfo=TZ)
        mon = datetime(2026, 12, 7, 10, 0, tzinfo=TZ)
        self.assertAlmostEqual(m.workdays_between(fri, mon), 16 / 24)            # pt 6 h + pon 10 h

    def test_christmas_not_counted(self):
        wed = datetime(2026, 12, 23, 12, 0, tzinfo=TZ)
        mon = datetime(2026, 12, 28, 12, 0, tzinfo=TZ)
        self.assertAlmostEqual(m.workdays_between(wed, mon), 1.0)                # 24-27.12 wolne

    def test_reverse_is_zero(self):
        self.assertEqual(m.workdays_between(NOW, NOW.replace(day=1)), 0.0)


class Alarm(unittest.TestCase):
    NORMS = {"przyjęte": 1.0, "w realizacji": 1.0, "spakowane": 1.0}

    def test_stuck_in_realization(self):
        # od czw 03.12 09:00 do sob 05.12 18:30: czw 15 h + pt 24 h = 1,6 dnia rob.
        self.assertEqual(m.alarm_value(m.IN_ACHIEVE, "w realizacji · 03.12.2026 09:00", NOW, self.NORMS),
                         "⚠ 1 dzień rob. – w realizacji")

    def test_plural(self):
        # sr 25.11 10:00 -> sob 05.12 18:30: 14 h + 2 x 24 h + 5 x 24 h = 182 h = 7,6 dnia rob.
        self.assertEqual(m.alarm_value(m.TO_ACHIVE, "przyjęte · 25.11.2026 10:00", NOW, self.NORMS),
                         "⚠ 7 dni rob. – przyjęte")

    def test_within_norm(self):
        self.assertEqual(m.alarm_value(m.ORDERED, "spakowane · 04.12.2026 12:00", NOW, self.NORMS), "")   # 12 h

    def test_weekend_order_no_alarm(self):
        self.assertEqual(m.alarm_value(m.NEW, "przyjęte · 05.12.2026 09:00", NOW, self.NORMS), "")

    def test_courier_and_done_never(self):
        for tgr, val in ((m.IN_COURIER, "u kuriera · 01.11.2026 10:00"), (m.REALIZED, "zrealizowane · 01.11.2026 10:00"),
                         (m.RETURNED, "zwrot · 01.11.2026 10:00"), (m.CANCEL, "anulowane · 01.11.2026 10:00")):
            self.assertEqual(m.alarm_value(tgr, val, NOW, self.NORMS), "", tgr)

    def test_bad_or_other_stage_value(self):
        self.assertEqual(m.alarm_value(m.IN_ACHIEVE, "", NOW, self.NORMS), "")
        self.assertEqual(m.alarm_value(m.IN_ACHIEVE, "w realizacji", NOW, self.NORMS), "")
        self.assertEqual(m.alarm_value(m.IN_ACHIEVE, "przyjęte · 01.12.2026 10:00", NOW, self.NORMS), "")

    def test_custom_norm(self):
        norms = m.parse_norms("przyjete=3, w realizacji=0.5")
        self.assertEqual(norms, {"przyjęte": 3.0, "w realizacji": 0.5, "spakowane": 1.0, "akceptacja": 0.25})
        self.assertEqual(m.parse_norms("spakowane=0")["spakowane"], 0.25)          # nie mniej niz 6 h
        self.assertEqual(m.alarm_value(m.TOCHECK, "przyjęte · 03.12.2026 09:00", NOW, norms), "")
        self.assertEqual(m.parse_norms("bzdura"), {"przyjęte": 1.0, "w realizacji": 1.0, "spakowane": 1.0,
                                                    "akceptacja": 0.25})
        self.assertEqual(m.parse_norms("akceptacja=2")["akceptacja"], 2.0)

    def test_etap_format_unchanged_for_mail_agent(self):
        # agent poczty czyta date z calej reszty po "·" - pole "Magazyn – etap" bez dopiskow
        val = m.field_value(m.IN_ACHIEVE, "2026-12-01 09:00:00", "", "przyjęte · 01.12.2026 08:00", NOW)
        head, _, tail = val.partition("·")
        self.assertEqual(datetime.strptime(tail.strip(), "%d.%m.%Y %H:%M").year, 2026)
        self.assertNotIn("⚠", val)


class AlarmPlan(unittest.TestCase):
    def test_set_clear_and_keep(self):
        best = {1: (m.IN_ACHIEVE, "2026-12-01 09:00:00", "W realizacji", ""),          # stoi -> alarm
                2: (m.IN_COURIER, "2026-12-01 09:00:00", "U kuriera", ""),             # ruszyl -> alarm znika
                3: (m.IN_ACHIEVE, "2026-12-01 09:00:00", "W realizacji", "")}          # alarm juz jest
        stuck = "w realizacji · 01.12.2026 09:00"
        a3 = m.alarm_value(m.IN_ACHIEVE, stuck, NOW)
        orders = {1: order(1, 1004, field=stuck),
                  2: order(2, 37715, pd2="FS/1/12/2026", custom_extra_fields={FID: "w realizacji · 01.12.2026 09:00",
                                                                              AFID: "⚠ 3 dni rob. – w realizacji"}),
                  3: order(3, 1004, custom_extra_fields={FID: stuck, AFID: a3})}
        changes, _, _ = m.plan(best, orders, {2}, IDS, FID, NOW, alarm_fid=AFID)
        got = {c[0]: c for c in changes}
        self.assertTrue(got[1][7].startswith("⚠ 3 dni rob."))
        self.assertIsNone(got[1][4])                                               # etap bez zmian
        self.assertEqual(got[2][7], "")                                            # alarm do wyczyszczenia
        self.assertEqual(got[2][2], 177004)                                        # u kuriera + FS + PDF
        self.assertNotIn(3, got)                                                   # nic do zmiany

    def test_without_alarm_field_same_as_before(self):
        best = {1: (m.IN_ACHIEVE, "2026-12-01 09:00:00", "W realizacji", "")}
        orders = {1: order(1, 1004, field="w realizacji · 01.12.2026 09:00")}
        changes, _, _ = m.plan(best, orders, set(), IDS, FID, NOW)
        self.assertEqual(changes, [])

    def test_alarm_uses_new_etap_date(self):
        # etap wlasnie sie zmienil (data = teraz) -> bez alarmu, mimo ze zlecenie jest stare
        best = {1: (m.IN_ACHIEVE, "2026-11-20 09:00:00", "W realizacji", "")}
        orders = {1: order(1, 1003, field="przyjęte · 20.11.2026 09:00")}
        changes, _, _ = m.plan(best, orders, set(), IDS, FID, NOW, alarm_fid=AFID)
        self.assertEqual(len(changes), 1)
        self.assertIsNone(changes[0][7])                                           # alarmu nie bylo i nie ma


class AlarmGuardAndApply(unittest.TestCase):
    def setUp(self):
        m.ALLOWED_TARGETS.clear()
        m.ALLOWED_TARGETS.update(IDS.values())
        m.FIELD_ID, m.ALARM_FIELD_ID = FID, AFID

    def tearDown(self):
        m.ALLOWED_TARGETS.clear()
        m.FIELD_ID = m.ALARM_FIELD_ID = None

    def ok(self, *a, **k):
        return io.BytesIO(json.dumps({"status": "SUCCESS"}).encode())

    def test_guard(self):
        with mock.patch.dict(os.environ, {"BLT": "x"}), mock.patch("urllib.request.urlopen", side_effect=self.ok) as up:
            m.bl("setOrderFields", {"order_id": 1, "custom_extra_fields": {FID: "a", AFID: "⚠"}})
            m.bl("setOrderFields", {"order_id": 1, "custom_extra_fields": {AFID: ""}})
            for cf in ({AFID: "x", "11011": "FS/1"}, {"11010": "x"}, {}):
                with self.assertRaises(RuntimeError):
                    m.bl("setOrderFields", {"order_id": 1, "custom_extra_fields": cf})
            self.assertEqual(up.call_count, 2)
        m.ALARM_FIELD_ID = None
        with self.assertRaises(RuntimeError):
            m.bl("setOrderFields", {"order_id": 1, "custom_extra_fields": {AFID: "x"}})

    def test_alarm_field_lookup(self):
        fields = [{"extra_field_id": 53378, "name": "Magazyn – etap"}, {"extra_field_id": 53999, "name": "Magazyn - alarm"}]
        self.assertEqual(m.alarm_field_id(fields), "53999")
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertIsNone(m.alarm_field_id(fields[:1]))
            self.assertIsNone(m.alarm_field_id(fields + [{"extra_field_id": 1, "name": "Magazyn – alarm"}]))

    def test_apply_writes_both_fields_and_verifies(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items()] + [{"id": 37715, "name": "Wysłane"}]
        db = {1: order(1, 1004, field="w realizacji · 01.12.2026 09:00")}
        writes = []

        def fake_bl(method, params):
            if method == "getOrderStatusList":
                return {"statuses": sts}
            if method == "getOrderExtraFields":
                return {"extra_fields": [{"extra_field_id": int(FID), "name": "Magazyn – etap"},
                                         {"extra_field_id": int(AFID), "name": "Magazyn – alarm"}]}
            if method == "getOrders":
                return {"orders": [json.loads(json.dumps(db[params["order_id"]]))]}
            if method == "setOrderFields":
                writes.append(params)
                db[params["order_id"]]["custom_extra_fields"].update(params["custom_extra_fields"])
                return {"status": "SUCCESS"}
            raise AssertionError(method)
        best = {1: (m.IN_ACHIEVE, "2026-12-01 09:00:00", "W realizacji", "")}
        env = {"APPLY": "1", "W2S_LOGIN": "a", "W2S_PASSWORD": "b", "BLT": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m.em, "W2SOrders"), mock.patch.object(m, "collect", return_value=(best, set(), {})), \
                mock.patch.object(m.em, "fetch_orders", return_value={1: json.loads(json.dumps(db[1]))}), \
                mock.patch.object(m, "fetch_pdf_orders", return_value=set()), mock.patch.object(m, "PAUSE", 0), \
                mock.patch.object(m, "datetime", wraps=datetime) as dt, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            dt.now.return_value = NOW
            m.main()
        self.assertEqual(len(writes), 1)
        self.assertEqual(set(writes[0]["custom_extra_fields"]), {AFID})              # tylko alarm, etap bez zmian
        self.assertTrue(writes[0]["custom_extra_fields"][AFID].startswith("⚠"))
        self.assertIn("Zapisano i sprawdzono: 1", out.getvalue())
        self.assertIn("alarm: +1/-0", out.getvalue())


# --- lista W2S "Zamówienia do akceptacji finansowej" (06.12): naglowek w osobnej tabeli, dane syntetyczne ---
AKC_HDR = ("<table id='ctl00_ContentPlaceHolder1_Simple1_myGrid2_HeaderTable'><tr><th></th><th>Nr Zamówienia</th>"
           "<th>Nr zewnętrzny</th><th>Data Zamówienia</th><th>Data Realizacji</th><th>Status</th><th>Odbiorca</th>"
           "<th>Płatność</th><th>Kwota</th><th>Zaakceptowane finansowo</th><th>Źródło</th><th>Weryfikacja</th>"
           "<th>Utworzył</th><th>Dostawa</th><th>Numer klienta</th><th>Zapłacona kwota</th></tr></table>")


def akc_row(oid, date, src="BASELINKER", pay="Pobranie - COD"):
    return (f"<tr><td><input type='checkbox'/></td><td>{oid}</td><td></td><td>{date}</td><td></td>"
            f"<td>Do realizacji</td><td>Jan Testowy</td><td>{pay}</td><td>899,00</td>"
            f"<td><input type='checkbox' disabled/></td><td>{src}</td><td><input type='checkbox' checked disabled/></td>"
            f"<td>API</td><td>Kurier</td><td></td><td>0,00</td></tr>")


def akc_page(rows, total):
    filt = ("<table id='ctl00_ContentPlaceHolder1_Simple1_tabSelectRows'><tr><td>Rekordów</td>"
            "<td><input name='ctl00$ContentPlaceHolder1$Simple1$txtRowCount' value='10'/></td>"
            "<td><input type='button' value='Zaznacz'/></td></tr></table>")
    grid = "<table id='ctl00_ContentPlaceHolder1_Simple1_myGrid2'>" + "".join(rows) + "</table>"
    pager = f"<table id='ctl00_ContentPlaceHolder1_Simple1_myGrid2_pager'><tr><td>1</td><td>Rekordów {total}</td></tr></table>"
    return "<html><body><form>" + filt + AKC_HDR + grid + pager + "</form></body></html>"


AKC_HTML = akc_page([akc_row(85032298, "2026-12-01 12:23:24"),
                     akc_row(83353887, "2026-11-23 14:58:22", pay="Allegro Finance"),
                     akc_row(70000001, "2026-11-30 10:00:00", src="RĘCZNE")], 3)


class FakeAkcClient:
    def __init__(self, html, url="https://w2s.example/Tabs.aspx?FID=x&wn=V1", boom=None):
        self.html, self.url, self.boom = html, url, boom

    def final_url(self, url):
        if self.boom:
            raise self.boom
        return self.url, self.html

    def open_window(self, url, html):
        raise SystemExit("STOP: W2S pokazal strone 'Prosze czekac' bez adresu docelowego - strona sie zmienila")

    def post(self, url, pairs):
        raise AssertionError("nie powinno byc drugiej strony")


class AkcParse(unittest.TestCase):
    def test_columns_by_header_only_baselinker(self):
        got, rows = m.parse_akc(AKC_HTML)
        self.assertEqual(got, {85032298: "2026-12-01 12:23:24", 83353887: "2026-11-23 14:58:22"})
        self.assertEqual(rows, 3)                                                  # reczne liczy sie do sumy

    def test_no_header_is_none(self):
        self.assertIsNone(m.parse_akc("<html><table><tr><td>85032298</td></tr></table></html>"))

    def test_empty_list(self):
        self.assertEqual(m.parse_akc(akc_page([], 0)), ({}, 0))


class AkcRead(unittest.TestCase):
    def read(self, client):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            return m.read_akc(client), out.getvalue()

    def test_reads_list(self):
        got, _ = self.read(FakeAkcClient(AKC_HTML))
        self.assertEqual(set(got), {85032298, 83353887})

    def test_empty_list(self):
        got, _ = self.read(FakeAkcClient(akc_page([], 0)))
        self.assertEqual(got, {})

    def test_count_mismatch_gives_up(self):
        got, out = self.read(FakeAkcClient(akc_page([akc_row(85032298, "2026-12-01 12:23:24")], 5)))
        self.assertIsNone(got)
        self.assertIn("przeczytano 1 z 5", out)

    def test_changed_page_gives_up(self):
        got, out = self.read(FakeAkcClient("<html><body>Inna strona</body></html>"))
        self.assertIsNone(got)
        self.assertIn("brak tabeli", out)

    def test_logged_out_gives_up(self):
        got, _ = self.read(FakeAkcClient("<input name='txtPassword'/>" + AKC_HTML))
        self.assertIsNone(got)

    def test_errors_never_stop_robot(self):
        for boom in (RuntimeError("siec"), SystemExit("STOP: cos")):
            got, out = self.read(FakeAkcClient(AKC_HTML, boom=boom))
            self.assertIsNone(got)
            self.assertIn("alarmy akceptacji bez zmian", out)
        got, out = self.read(FakeAkcClient(AKC_HTML, url="https://w2s.example/red.aspx?q=x"))   # open_window STOP
        self.assertIsNone(got)


class AkcAlarm(unittest.TestCase):
    NORMS = {"przyjęte": 1.0, "w realizacji": 1.0, "spakowane": 1.0, "akceptacja": 0.25}

    def test_stuck_since_tuesday(self):
        # wt 01.12 12:23 -> sob 05.12 18:30: 11,6 h + 3 x 24 h = 3,5 dnia rob.
        self.assertEqual(m.akc_alarm("2026-12-01 12:23:24", NOW, self.NORMS),
                         "⚠ 3 dni rob. – do akceptacji finansowej (W2S)")

    def test_within_norm_and_weekend(self):
        self.assertEqual(m.akc_alarm("2026-12-04 20:00:00", NOW, self.NORMS), "")   # pt 20:00 -> 4 h
        self.assertEqual(m.akc_alarm("2026-12-05 09:00:00", NOW, self.NORMS), "")   # sobota
        self.assertEqual(m.akc_alarm("2026-12-04 08:00:00", NOW, self.NORMS),
                         "⚠ 1 dzień rob. – do akceptacji finansowej (W2S)")         # 16 h > 6 h

    def test_bad_date(self):
        self.assertEqual(m.akc_alarm("", NOW, self.NORMS), "")
        self.assertEqual(m.akc_alarm("01.12.2026", NOW, self.NORMS), "")


class AkcPlan(unittest.TestCase):
    AKC_OLD = "⚠ 2 dni rob. – do akceptacji finansowej (W2S)"

    def test_set_clear_skip(self):
        akc = {1: "2026-12-01 12:23:24", 2: "2026-12-05 09:00:00", 3: "2026-12-01 12:23:24"}
        best = {3: (m.IN_ACHIEVE, "2026-12-04 09:00:00", "W realizacji", "")}       # ma juz zlecenie -> plan()
        orders = {1: order(1, 37715),                                               # czeka -> alarm
                  2: order(2, 37715),                                               # sobota, w normie -> nic
                  3: order(3, 37715),
                  4: order(4, 37715, custom_extra_fields={AFID: self.AKC_OLD}),     # zniknal z listy -> wyczysc
                  5: order(5, 1004, custom_extra_fields={AFID: "⚠ 2 dni rob. – w realizacji"}),  # inny alarm - nie nasz
                  6: order(6, 37715, custom_extra_fields={AFID: "⚠ 3 dni rob. – do akceptacji finansowej (W2S)"})}
        akc[6] = "2026-12-01 12:23:24"                                              # ten sam tekst -> bez zapisu
        changes = m.plan_akc(akc, best, orders, NOW, FID, AFID)
        got = {c[0]: c for c in changes}
        self.assertEqual(set(got), {1, 4})
        self.assertEqual(got[1][7], "⚠ 3 dni rob. – do akceptacji finansowej (W2S)")
        self.assertEqual(got[1][2], None)                                           # statusu nie rusza
        self.assertEqual(got[1][4], None)                                           # etapu nie rusza
        self.assertEqual(got[1][5], m.AKC_W2S)
        self.assertEqual(got[4][7], "")
        self.assertEqual([c[0] for c in changes], [4, 1])                            # od najnowszych

    def test_list_not_read_or_no_alarm_field(self):
        orders = {4: order(4, 37715, custom_extra_fields={AFID: self.AKC_OLD})}
        self.assertEqual(m.plan_akc(None, {}, orders, NOW, FID, AFID), [])          # nie czyscimy na slepo
        self.assertEqual(m.plan_akc({4: "2026-12-01 12:23:24"}, {}, orders, NOW, FID, None), [])

    def test_only_orders_and_missing_in_base(self):
        akc = {1: "2026-12-01 12:23:24", 2: "2026-12-01 12:23:24", 9: "2026-12-01 12:23:24"}
        orders = {1: order(1, 37715), 2: order(2, 37715)}
        changes = m.plan_akc(akc, {}, orders, NOW, FID, AFID, only={2})
        self.assertEqual([c[0] for c in changes], [2])


class AkcApply(unittest.TestCase):
    """main() z APPLY=1: zlecenia jak zwykle + lista "do akceptacji finansowej" -> zapis tylko pola alarmu."""
    def test_apply(self):
        sts = [{"id": i, "name": n} for n, i in IDS.items()] + [{"id": 37715, "name": "Wysłane"}]
        db = {1: order(1, 1004, field="w realizacji · 05.12.2026 09:00"),
              85032298: order(85032298, 37715)}
        writes = []

        def fake_bl(method, params):
            if method == "getOrderStatusList":
                return {"statuses": sts}
            if method == "getOrderExtraFields":
                return {"extra_fields": [{"extra_field_id": int(FID), "name": "Magazyn – etap"},
                                         {"extra_field_id": int(AFID), "name": "Magazyn – alarm"}]}
            if method == "getOrders":
                return {"orders": [json.loads(json.dumps(db[params["order_id"]]))]}
            if method == "setOrderFields":
                writes.append(params)
                db[params["order_id"]]["custom_extra_fields"].update(params["custom_extra_fields"])
                return {"status": "SUCCESS"}
            raise AssertionError(method)
        best = {1: (m.IN_ACHIEVE, "2026-12-05 09:00:00", "W realizacji", "")}
        client = FakeAkcClient(AKC_HTML)
        env = {"APPLY": "1", "W2S_LOGIN": "a", "W2S_PASSWORD": "b", "BLT": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl", side_effect=fake_bl), \
                mock.patch.object(m.em, "W2SOrders", return_value=mock.Mock(
                    final_url=client.final_url, open_window=client.open_window, post=client.post)), \
                mock.patch.object(m, "collect", return_value=(best, set(), {})), \
                mock.patch.object(m.em, "fetch_orders", return_value=copy.deepcopy(db)), \
                mock.patch.object(m, "fetch_pdf_orders", return_value=set()), mock.patch.object(m, "PAUSE", 0), \
                mock.patch.object(m, "datetime", wraps=datetime) as dt, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            dt.now.return_value = NOW
            m.main()
        m.ALLOWED_TARGETS.clear()
        m.FIELD_ID = m.ALARM_FIELD_ID = None
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0]["order_id"], 85032298)
        self.assertEqual(writes[0]["custom_extra_fields"], {AFID: "⚠ 3 dni rob. – do akceptacji finansowej (W2S)"})
        log = out.getvalue()
        self.assertIn("W2S do akceptacji finansowej: 2 zamowien z Base -> [83353887, 85032298]", log)
        self.assertIn("85032298: W2S 'do akceptacji finansowej' | status bez zmian", log)
        self.assertIn("Zapisano i sprawdzono: 1", log)


if __name__ == "__main__":
    unittest.main()
