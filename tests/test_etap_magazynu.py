"""Robot "etap magazynu": W2S Zlecenia -> pole Base "Magazyn – etap". Bez sieci.
python3 -m unittest discover -s tests -v"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import etap_magazynu as m

LOGIN_HTML = open(os.path.join(HERE, "fixtures", "w2s_login.html"), encoding="utf-8").read()
FID = "5512"


def row(nr, oid, date, status, source="BASELINKER", realiz="&nbsp;"):
    """Wiersz siatki W2S jak w prawdziwej stronie (zamowienie i zrodlo w zagniezdzonej tabeli), dane wymyslone."""
    return (f"<tr><td><div>{nr}<img></div></td><td><div><table><tbody><tr><td><div>{oid}</div></td>"
            f"<td><div><input type='checkbox' disabled checked></div></td><td><div><input type='checkbox' disabled></div></td>"
            f"<td><div>{source}</div></td></tr></tbody></table></div></td><td><div>{date}</div></td><td><div>{realiz}</div></td>"
            f"<td><div>{status}</div></td><td><div>MAX SP. Z O. O.</div></td><td><div>X</div></td><td><div>X</div></td></tr>")


def page(rows, pages=1):
    pager = "".join(f"<a href=\"javascript:__doPostBack('ctl00$ContentPlaceHolder1$Simple1$myGrid2','page${p}')\">{p}</a>"
                    for p in range(2, pages + 1))
    return ("<html><form><input type='hidden' name='__VIEWSTATE' value='v'>"
            "<table id='ctl00_ContentPlaceHolder1_Simple1_myGrid2'><tr><th>Nr zlecenia</th><th>Zamówienie</th></tr>"
            + "".join(rows) + f"</table>{pager}</form></html>")


class Parse(unittest.TestCase):
    def test_rows_only_baselinker(self):
        html = page([row("MAX/Z/03680/2026", "85644494", "2026-12-04 11:40:00", "U kuriera"),
                     row("MAX/Z/03681/2026", "1234567", "2026-12-04 11:41:00", "U kuriera", source="Ręczny")])
        got, total = m.parse_rows(html)
        self.assertEqual(total, 2)
        self.assertEqual(got, [(85644494, "2026-12-04 11:40:00", "U kuriera", "MAX/Z/03680/2026", "")])

    def test_realization_date_read(self):
        html = page([row("MAX/Z/03669/2026", "85470296", "2026-12-03 12:31:43", "Zrealizowane", realiz="2026-12-04 12:48:00")])
        got, _ = m.parse_rows(html)
        self.assertEqual(got[0][4], "2026-12-04 12:48:00")

    def test_cancelled_without_base_number_skipped(self):
        # W2S czysci numer zamowienia przy anulowaniu (widziane 05.12) - wiersz liczony, ale nie przypisany
        html = page([row("MAX/Z/03608/2026", "", "2026-11-29 19:12:09", "Anulowane", source="")])
        got, total = m.parse_rows(html)
        self.assertEqual((got, total), ([], 1))

    def test_value_and_stage(self):
        self.assertEqual(m.value_for("u kuriera", "2026-12-04 11:40:00"), "u kuriera · 04.12.2026 11:40")
        # zrealizowane: data realizacji (= doreczenie DPD), nie data utworzenia zlecenia
        self.assertEqual(m.value_for("zrealizowane", "2026-12-03 12:31:43", "2026-12-04 12:48:00"),
                         "zrealizowane · 04.12.2026 12:48")
        self.assertEqual(m.stage_of_value("u kuriera · 04.12.2026 11:40"), "u kuriera")
        self.assertEqual(m.stage_of_value(""), "")

    def test_lists_mapping_as_agreed(self):
        d = dict(m.LISTS)
        self.assertEqual({d["W2S_Orders_TOCHECK"], d["W2S_Orders_NEW"], d["W2S_Orders_TO_ACHIVE"]}, {"przyjęte"})
        self.assertEqual(d["W2S_Orders_IN_ACHIEVE"], "w realizacji")
        self.assertEqual({d["W2S_Orders_REGISTERED"], d["W2S_Orders_ORDERED"]}, {"spakowane"})
        self.assertEqual(d["W2S_Orders_IN_COURIER"], "u kuriera")
        self.assertEqual(d["W2S_Orders_REALIZED"], "zrealizowane")
        self.assertEqual(d["W2S_Orders_RETURNED_TO_SENDER"], "zwrot")
        self.assertEqual(d["W2S_Orders_CANCEL"], "anulowane")


class Paging(unittest.TestCase):
    def test_stops_at_cutoff_and_pages(self):
        p1 = page([row("MAX/Z/2/2026", "80000002", "2026-12-04 10:00:00", "U kuriera")], pages=3)
        p2 = page([row("MAX/Z/1/2026", "80000001", "2026-11-01 10:00:00", "U kuriera")], pages=3)
        c = m.W2SOrders("a", "b")
        with mock.patch.object(c, "open_list", return_value=("u", p1)), \
                mock.patch.object(c, "post", return_value=p2) as post:
            rows = c.list_rows("W2S_Orders_IN_COURIER", "2026-11-20 00:00:00")
        self.assertEqual([r[0] for r in rows], [80000002])      # starsze niz cutoff - odrzucone
        self.assertEqual(post.call_count, 1)                     # strona 3 juz nie potrzebna
        pairs = dict(post.call_args[0][1])
        self.assertEqual(pairs["__EVENTARGUMENT"], "page$2")
        self.assertTrue(pairs["__EVENTTARGET"].endswith("myGrid2"))

    def test_logged_out_on_page_stops(self):
        p1 = page([row("MAX/Z/2/2026", "80000002", "2026-12-04 10:00:00", "U kuriera")], pages=2)
        c = m.W2SOrders("a", "b")
        with mock.patch.object(c, "open_list", return_value=("u", p1)), \
                mock.patch.object(c, "post", return_value=LOGIN_HTML):
            with self.assertRaises(SystemExit) as e:
                c.list_rows("W2S_Orders_IN_COURIER", "2026-11-20 00:00:00")
        self.assertIn("wylogowal", str(e.exception))


class Collect(unittest.TestCase):
    def test_newest_wins_and_ties_skipped(self):
        data = {
            "W2S_Orders_IN_COURIER": [(1, "2026-12-01 10:00:00", "U kuriera", "z1", ""), (3, "2026-12-02 10:00:00", "U kuriera", "z3", "")],
            "W2S_Orders_REALIZED": [(1, "2026-12-03 10:00:00", "Zrealizowane", "z1b", "2026-12-04 09:00:00")],
            "W2S_Orders_CANCEL": [(3, "2026-12-02 10:00:00", "Anulowane", "z3b", "")],
        }
        c = mock.Mock()
        c.list_rows.side_effect = lambda tgr, cutoff: data.get(tgr, [])
        best, ties, _ = m.collect(c, "2026-11-01 00:00:00")
        self.assertEqual(best[1][0], "zrealizowane")
        self.assertEqual(best[1][3], "2026-12-04 09:00:00")
        self.assertNotIn(3, best)
        self.assertEqual(ties, {3})


class Plan(unittest.TestCase):
    def test_only_changed_stage_written(self):
        best = {1: ("u kuriera", "2026-12-04 11:40:00", "U kuriera", ""),
                2: ("zrealizowane", "2026-12-04 11:40:00", "Zrealizowane", "2026-12-05 09:15:00"),
                3: ("spakowane", "2026-12-04 11:40:00", "Zarejestrowane", ""),
                4: ("przyjęte", "2026-12-04 11:40:00", "Do realizacji", "")}
        orders = {1: {"custom_extra_fields": {FID: "u kuriera · 03.12.2026 09:00"}},   # ten sam etap -> nie piszemy
                  2: {"custom_extra_fields": {FID: "u kuriera · 03.12.2026 09:00"}},
                  3: {"custom_extra_fields": {}}}
        writes, missing = m.plan(best, orders, FID)
        self.assertEqual([w[0] for w in writes], [2, 3])
        self.assertEqual(writes[0][2], "zrealizowane · 05.12.2026 09:15")
        self.assertEqual(missing, [4])

    def test_field_id_by_name(self):
        f = [{"extra_field_id": 5512, "name": "Magazyn – etap"}, {"extra_field_id": 1, "name": "Inne"}]
        self.assertEqual(m.field_id(f), "5512")
        self.assertEqual(m.field_id([{"extra_field_id": 7, "name": "magazyn - etap "}]), "7")
        with self.assertRaises(SystemExit):
            m.field_id([{"extra_field_id": 1, "name": "Inne"}])
        with self.assertRaises(SystemExit):
            m.field_id([{"extra_field_id": 1, "name": "Magazyn – etap"}, {"extra_field_id": 2, "name": "Magazyn - etap"}])


class WriteGuard(unittest.TestCase):
    def test_status_change_blocked(self):
        for method, params in (("setOrderStatus", {"order_id": 1, "status_id": 177004}),
                               ("setOrderFields", {"order_id": 1, "admin_comments": "x"}),
                               ("setOrderFields", {"order_id": 1, "custom_extra_fields": {"1": "a", "2": "b"}}),
                               ("setOrderFields", {"order_id": 1, "order_status_id": 5, "custom_extra_fields": {"1": "a"}}),
                               ("deleteOrders", {"order_ids": [1]})):
            with self.assertRaises(RuntimeError, msg=method):
                m.bl(method, params)

    def run_main(self, best, orders, apply="1", after=None):
        env = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": apply}
        calls = []

        def fake_bl(method, params):
            calls.append((method, params))
            if method == "getOrderExtraFields":
                return {"extra_fields": [{"extra_field_id": int(FID), "name": "Magazyn – etap"}]}
            if method == "setOrderFields":
                return {}
            if method == "getOrders" and "order_id" in params:
                oid = params["order_id"]
                val = after(oid) if after else params and None
                return {"orders": [{"order_id": oid, "custom_extra_fields": {FID: val}}]}
            return {"orders": list(orders.values())}
        with mock.patch.dict(os.environ, env), mock.patch.object(m.W2SOrders, "do_login"), \
                mock.patch.object(m, "collect", return_value=(best, set(), {"x": len(best)})), \
                mock.patch.object(m, "bl", side_effect=fake_bl), mock.patch.object(m.time, "sleep"):
            m.main()
        return calls

    def test_dry_run_writes_nothing(self):
        best = {1: ("u kuriera", "2026-12-04 11:40:00", "U kuriera", "")}
        calls = self.run_main(best, {1: {"order_id": 1, "date_add": 1, "custom_extra_fields": {}}}, apply="0")
        self.assertFalse([c for c in calls if not c[0].startswith("get")])

    def test_apply_writes_only_field_and_verifies(self):
        best = {1: ("u kuriera", "2026-12-04 11:40:00", "U kuriera", "")}
        calls = self.run_main(best, {1: {"order_id": 1, "date_add": 1, "custom_extra_fields": {}}},
                              after=lambda oid: "u kuriera · 04.12.2026 11:40")
        writes = [c for c in calls if not c[0].startswith("get")]
        self.assertEqual(writes, [("setOrderFields", {"order_id": 1, "custom_extra_fields": {FID: "u kuriera · 04.12.2026 11:40"}})])

    def test_mismatch_after_write_stops(self):
        best = {1: ("u kuriera", "2026-12-04 11:40:00", "U kuriera", ""), 2: ("zwrot", "2026-12-04 11:40:00", "Zwrot", "")}
        orders = {1: {"order_id": 1, "date_add": 1}, 2: {"order_id": 2, "date_add": 1}}
        with self.assertRaises(SystemExit) as e:
            self.run_main(best, orders, after=lambda oid: "cos innego")
        self.assertIn("po zapisie", str(e.exception))

    def test_empty_w2s_writes_nothing(self):
        with self.assertRaises(SystemExit) as e:
            self.run_main({}, {})
        self.assertIn("puste", str(e.exception))

    def test_login_failure_never_touches_base(self):
        env = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl") as bl, \
                mock.patch.object(m.W2SOrders, "do_login", side_effect=SystemExit("STOP: logowanie do W2S nieudane")):
            with self.assertRaises(SystemExit):
                m.main()
        bl.assert_not_called()

    def test_list_failure_never_touches_base(self):
        env = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(m, "bl") as bl, \
                mock.patch.object(m.W2SOrders, "do_login"), \
                mock.patch.object(m.W2SOrders, "final_url", return_value=(m.ws.W2S + "/Login.aspx", LOGIN_HTML)):
            with self.assertRaises(SystemExit):
                m.main()
        bl.assert_not_called()


if __name__ == "__main__":
    unittest.main()
