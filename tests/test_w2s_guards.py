"""Robot W2S -> Base: sesja W2S zerwana przy liscie towarow i XML nie do odczytania -> STOP, Base nietkniete.
Bez sieci. python3 -m unittest discover -s tests -v"""
import os, sys, unittest
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import w2s_stock as m

LOGIN_HTML = open(os.path.join(HERE, "fixtures", "w2s_login.html"), encoding="utf-8").read()
ENV = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1", "MIN_ROWS": "1",
       "ALLOW_EMPTY_DAMAGED": "1", "VERBOSE": ""}


class SessionDroppedOnList(unittest.TestCase):
    def test_list_page_back_to_login_stops(self):
        c = m.W2SClient("a", "b")
        with mock.patch.object(c, "final_url", return_value=(m.W2S + "/Login.aspx?ReturnUrl=x", LOGIN_HTML)):
            with self.assertRaises(SystemExit) as e:
                c.list_page()
        self.assertIn("wylogowal", str(e.exception))

    def test_main_session_dropped_never_touches_base(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(m, "bl") as bl, \
                mock.patch.object(m.W2SClient, "do_login"), \
                mock.patch.object(m.W2SClient, "final_url", return_value=(m.W2S + "/Login.aspx", LOGIN_HTML)), \
                mock.patch.object(m.W2SClient, "post") as post:
            with self.assertRaises(SystemExit) as e:
                m.main()
        self.assertIn("wylogowal", str(e.exception))
        bl.assert_not_called()                          # do Base ani odczytu, ani zapisu
        post.assert_not_called()                        # nie klika "Generuj XML" bez sesji


class BrokenXml(unittest.TestCase):
    def run_main(self, raw):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(m, "bl") as bl, \
                mock.patch.object(m.W2SClient, "do_login"), \
                mock.patch.object(m.W2SClient, "stock_xml", return_value=raw), \
                mock.patch.object(m.W2SClient, "damaged", return_value={}):
            with self.assertRaises(SystemExit) as e:
                m.main()
        bl.assert_not_called()
        return str(e.exception)

    def test_truncated_xml_stops(self):
        self.assertIn("XML z W2S nieczytelny",
                      self.run_main(b"<products><product><sku>BE20406</sku><quantity>95</quantity></product><prod"))

    def test_garbage_and_empty_stop(self):
        for raw in (b"\x00\xff garbage", b"", b"   "):
            self.assertIn("XML z W2S nieczytelny", self.run_main(raw), raw)

    def test_html_error_page_instead_of_xml_stops(self):
        msg = self.run_main(LOGIN_HTML.encode())           # strona logowania zamiast pliku
        self.assertIn("STOP", msg)

    def test_valid_xml_without_products_stops(self):
        self.assertIn("SKU (<", self.run_main(b"<?xml version='1.0'?><products></products>"))


if __name__ == "__main__":
    unittest.main()
