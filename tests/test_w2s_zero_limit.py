"""Limit nowych zer w 24 h (robot W2S -> Base): bez sieci. python3 -m unittest discover -s tests -v"""
import os, sys, io, json, tempfile, contextlib, unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import w2s_stock as m
from test_w2s_stock import fake_base

NOW = 1795900000


class ZeroLimit24h(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, ".w2s_state", "zeros.json")

    def tearDown(self):
        self.tmp.cleanup()

    def put_state(self, zeros, held_mail=()):
        os.makedirs(os.path.dirname(self.state), exist_ok=True)
        json.dump({"zeros": zeros, "held_mail": list(held_mail)}, open(self.state, "w"))

    def run_main(self, prods, w2s, env=None, mail_ok=True):
        bl, st = fake_base(prods)
        e = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1", "MIN_ROWS": "1",
             "ALLOW_EMPTY_DAMAGED": "1", "VERBOSE": "", "MAX_NEW_ZEROS": "10", "MAX_NEW_ZEROS_24H": "15",
             "STATE_FILE": self.state, "NOW_TS": str(NOW), "SMTP_USER": "u", "SMTP_PASS": "p"}
        e.update(env or {})
        xml = "<products>" + "".join(f"<product><sku>{k}</sku><quantity>{q}</quantity></product>"
                                     for k, q in w2s.items()) + "</products>"
        out, mails, rc = io.StringIO(), [], "ok"

        def fake_mail(subject, text):
            if not mail_ok:
                raise OSError("smtp down")
            mails.append((subject, text))
        with mock.patch.dict(os.environ, e), mock.patch.object(m, "bl", bl), \
                mock.patch.object(m.W2SClient, "do_login"), \
                mock.patch.object(m.W2SClient, "stock_xml", return_value=xml.encode()), \
                mock.patch.object(m.W2SClient, "damaged", return_value={}), \
                mock.patch.object(m, "send_mail", side_effect=fake_mail), contextlib.redirect_stdout(out):
            try:
                m.main()
            except SystemExit as ex:
                rc = str(ex)
        upd = {}
        for mth, p in st["calls"]:
            if mth == "updateInventoryProductsStock":
                upd.update({k: v["bl_1"] for k, v in p["products"].items()})
        return rc, upd, mails, out.getvalue()

    def saved(self):
        return json.load(open(self.state))

    def test_under_limit_zeros_written_and_remembered(self):
        rc, upd, mails, _ = self.run_main({"1": ["A", 5], "2": ["B", 5]}, {"A": 0, "B": 9})
        self.assertEqual((rc, upd, mails), ("ok", {"1": 0, "2": 9}, []))
        self.assertEqual(self.saved()["zeros"], {"A": NOW})

    def test_over_limit_holds_only_new_zeros_writes_rest_and_mails(self):
        self.put_state({f"Z{i}": NOW - 3600 for i in range(14)})          # 14 zer w ostatnich 24 h
        prods = {"1": ["A", 5], "2": ["B", 5], "3": ["C", 2], "4": ["D", 7]}
        rc, upd, mails, out = self.run_main(prods, {"A": 0, "B": 0, "C": 40, "D": 3})
        self.assertEqual(rc, "ok")                                          # przebieg NIE zatrzymany
        self.assertEqual(upd, {"3": 40, "4": 3})                            # wzrost i spadek zapisane
        self.assertNotIn("1", upd)
        self.assertNotIn("2", upd)                                          # nowe zera przytrzymane
        self.assertEqual(len(mails), 1)
        self.assertIn("A\nB", mails[0][1])
        self.assertIn("LIMIT ZER 24 h", out)
        st = self.saved()
        self.assertEqual(st["held_mail"], ["A", "B"])
        self.assertNotIn("A", st["zeros"])                                  # przytrzymane nie licza sie jako zapisane

    def test_same_held_list_no_second_mail_new_list_mails_again(self):
        self.put_state({f"Z{i}": NOW - 3600 for i in range(15)}, held_mail=["A"])
        rc, upd, mails, _ = self.run_main({"1": ["A", 5]}, {"A": 0})
        self.assertEqual((rc, upd, mails), ("ok", {}, []))                  # ta sama lista -> bez maila
        rc, upd, mails, _ = self.run_main({"1": ["A", 5], "2": ["B", 3]}, {"A": 0, "B": 0})
        self.assertEqual(len(mails), 1)                                     # lista sie zmienila -> mail

    def test_old_zeros_expire_after_24h(self):
        self.put_state({f"Z{i}": NOW - 25 * 3600 for i in range(20)})     # starsze niz 24 h
        rc, upd, mails, _ = self.run_main({"1": ["A", 5]}, {"A": 0})
        self.assertEqual((upd, mails), ({"1": 0}, []))
        self.assertEqual(self.saved()["zeros"], {"A": NOW})                 # stare wyczyszczone

    def test_limit_from_variable(self):
        self.put_state({"Z1": NOW - 60, "Z2": NOW - 60})
        rc, upd, mails, _ = self.run_main({"1": ["A", 5]}, {"A": 0}, {"MAX_NEW_ZEROS_24H": "2"})
        self.assertEqual((upd, len(mails)), ({}, 1))

    def test_mail_failure_still_writes_then_fails_run_and_retries_mail(self):
        self.put_state({f"Z{i}": NOW - 60 for i in range(15)})
        rc, upd, mails, out = self.run_main({"1": ["A", 5], "2": ["B", 1]}, {"A": 0, "B": 8}, mail_ok=False)
        self.assertEqual(upd, {"2": 8})                                      # zmiany zapisane
        self.assertIn("e-mail o przytrzymanych zerach nie wyslany", rc)     # przebieg czerwony
        self.assertEqual(self.saved()["held_mail"], [])                     # nastepny przebieg sprobuje znow

    def test_dry_run_reports_hold_but_no_mail_no_state_change(self):
        self.put_state({f"Z{i}": NOW - 60 for i in range(15)})
        before = open(self.state).read()
        rc, upd, mails, out = self.run_main({"1": ["A", 5]}, {"A": 0}, {"APPLY": "0"})
        self.assertEqual((upd, mails), ({}, []))
        self.assertIn("LIMIT ZER 24 h", out)
        self.assertEqual(open(self.state).read(), before)

    def test_missing_or_broken_state_counts_only_this_run(self):
        os.makedirs(os.path.dirname(self.state), exist_ok=True)
        open(self.state, "w").write("{zepsuty")
        rc, upd, mails, out = self.run_main({"1": ["A", 5]}, {"A": 0})
        self.assertEqual(upd, {"1": 0})
        self.assertIn("brak zapisanego stanu", out)

    def test_per_run_stop_still_works(self):
        prods = {str(i): [f"S{i}", 5] for i in range(11)}
        rc, upd, mails, _ = self.run_main(prods, {f"S{i}": 0 for i in range(11)})
        self.assertIn("STOP", rc)
        self.assertEqual(upd, {})

    def test_mail_has_no_quantities_or_secrets(self):
        self.put_state({f"Z{i}": NOW - 60 for i in range(15)})
        rc, upd, mails, _ = self.run_main({"1": ["A", 777]}, {"A": 0}, {"W2S_PASSWORD": "SEKRET"})
        self.assertNotIn("777", mails[0][1])
        self.assertNotIn("SEKRET", mails[0][1])


class Workflow(unittest.TestCase):
    def test_vars_defaults_and_cache_steps(self):
        wf = open(os.path.join(HERE, "..", ".github", "workflows", "w2s-stock.yml"), encoding="utf-8").read()
        for line in ("ALLOW_EMPTY_DAMAGED: ${{ vars.ALLOW_EMPTY_DAMAGED || '0' }}",
                     "MIN_ROWS: ${{ vars.MIN_ROWS || '90' }}",
                     "MAX_NEW_ZEROS_24H: ${{ vars.MAX_NEW_ZEROS_24H || '15' }}",
                     "uses: actions/cache/restore@v4", "uses: actions/cache/save@v4",
                     "MAIL_TO: \"biuro@elna-service.pl\""):
            self.assertIn(line, wf)
        self.assertNotIn("schedule", wf)


if __name__ == "__main__":
    unittest.main()
