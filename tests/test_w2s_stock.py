"""Testy robota W2S -> Base bez prawdziwej sieci: python3 -m unittest discover -s tests -v
W2S udaje lokalny serwer (127.0.0.1), Base API jest podmienione. Zadnych sekretow."""
import os, sys, json, threading, unittest, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

HERE = os.path.dirname(__file__)
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(HERE, ".."))

SPACELOG = "904FD118-F835-4B16-AF7D-F0391B8D11EB"
P = "ctl00$ContentPlaceHolder1$Simple1$"


def xml_fixture():
    rows = []
    for t in open(os.path.join(FIX, "xml.txt"), encoding="utf-8").read().split():
        p = t.split(":")
        r = f"<reserved_quantity>{p[2][1:]}</reserved_quantity>" if len(p) > 2 else ""
        rows.append(f"<product><sku>{p[0]}</sku><quantity>{p[1]}</quantity>{r}</product>")
    return "<products>" + "".join(rows) + "</products>"


LIST_PAGE = f"""<html><body><form method="post" action="Tabs.aspx">
<input type="hidden" name="__VIEWSTATE" value="VS123" />
<input type="hidden" name="__EVENTTARGET" value="" />
<input type="hidden" name="ctl00$VISION_SESSIONID" value="S-1" />
<select name="{P}dddFWarehouseID"><option selected="selected" value="">&lt; . . . &gt;</option>
<option value="C49D3AE2-94BC-4384-BBD3-7B197B7DBCA7">Ręczny</option>
<option value="{SPACELOG}">SPACELOG/W2SWMS</option></select>
<select name="{P}dddFCustomerID"><option value="">&lt; . . . &gt;</option></select>
<input type="text" name="{P}txtF_Index" value="" /><input type="text" name="{P}txtF_Location" value="" />
<input type="text" name="{P}txtF_CargoName" value="Elite 12" />
<input type="submit" name="{P}btcRefreshBTN" value="Odśwież" />
<input type="submit" name="{P}btcDownloadXML" value="Generuj XML" />
<input type="submit" name="{P}btnFakeTarget" value="" />
</form>__ROWS__</body></html>"""

DMG_ROWS = """<table>
<tr><td>Klient</td><td>Magazyn</td><td>ID</td><td>Nazwa</td><td>Index</td><td>Kod</td><td>Ilość</td><td>Lokalizacja</td></tr>
<tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>BE20604</td><td>Fluger 4 black</td><td>BE20604</td><td>5905930061600</td><td>35</td>
<td>W_USZKODZONE (5), W_01.04.09.02.03 (6)</td></tr>
<tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>BE20406</td><td>Vertical 6 black</td><td>BE20406</td><td>5905930061488|102206</td><td>95</td>
<td>W_USZKODZONE (2), W_01.04.10.02.03 (4)</td></tr>
</table><span>Rekordów 2</span>"""


class FakeW2S(BaseHTTPRequestHandler):
    calls = []
    login_ok = True
    extra_code = False
    js_redirect = False
    red = True            # jak prawdziwy W2S: nowe okno -> red.aspx ('Prosze czekac') -> lista z &wn=
    red_loop = False
    ua_needed = True      # prawdziwy W2S nie loguje klienta, ktory nie wyglada jak przegladarka
    xml = None
    dmg_pages = False

    def log_message(self, *a):
        pass

    def _send(self, body, ctype="text/html; charset=utf-8", cookie=None):
        b = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _logged(self):
        return "ASP.NET_SessionId=ok" in (self.headers.get("Cookie") or "")

    def do_GET(self):
        FakeW2S.calls.append(("GET", self.path))
        if self.path.startswith("/Login.aspx"):
            return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read())
        if not self._logged():
            return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read())
        if self.path.startswith("/red.aspx"):
            q = urllib.parse.quote(f"http://127.0.0.1:{self.server.server_port}/Tabs.aspx?MID=&TAB=&FID=X&R=1", safe="")
            return self._send(f'<form name="form1" method="post" action="red.aspx?q={q}&amp;c=&amp;wnq=V200724_">'
                              '<div id="waitBox">Proszę czekać ...</div></form>')
        if self.path.startswith("/Tabs.aspx"):
            ck = self.headers.get("Cookie") or ""
            ok = "wn=V200724_" in self.path and "*V200724_=V200724_" in ck and "**V200724_=NEW" in ck
            if FakeW2S.red and (FakeW2S.red_loop or not ok):
                self.send_response(302)
                self.send_header("Location", "/red.aspx?x=1")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(LIST_PAGE.replace("__ROWS__", ""))
        if self.path.startswith("/FileMan.aspx"):
            return self._send(FakeW2S.xml, "text/xml")
        self._send("?")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
        FakeW2S.calls.append(("POST", self.path, form))
        if self.path.startswith("/Login.aspx"):
            if FakeW2S.extra_code:
                return self._send('<form><input name="txtCodeID" value="1"/><input name="txtAddCode"/></form>')
            if FakeW2S.ua_needed and "Chrome/" not in (self.headers.get("User-Agent") or ""):
                return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read())
            if FakeW2S.login_ok and form.get("txtLogin") == "robot" and form.get("txtPassword") == "tajne":
                if FakeW2S.js_redirect:          # W2S moze oddac strone logowania + przekierowanie skryptem
                    return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read(),
                                      cookie="ASP.NET_SessionId=ok; Path=/")
                return self._send("<html>Startowa</html>", cookie="ASP.NET_SessionId=ok; Path=/")
            return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read())
        if not self._logged():
            return self._send(open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read())
        if form.get(P + "btcDownloadXML"):
            if form.get(P + "dddFWarehouseID") != SPACELOG:
                return self._send(LIST_PAGE.replace("__ROWS__", "Wybierz \"Magazyn\""))
            return self._send(LIST_PAGE.replace("__ROWS__",
                              '<a href="/FileMan.aspx?O=G&amp;ID=F7D199D3-5246-48BE-A7FF-B2E0DC6EEE29">Pobierz XML</a>'))
        if form.get(P + "btcRefreshBTN") and form.get(P + "txtF_Location") == "USZKODZ":
            assert form.get(P + "dddFWarehouseID") == SPACELOG
            rows = DMG_ROWS.replace("Rekordów 2", "Rekordów 30") if FakeW2S.dmg_pages else DMG_ROWS
            return self._send(LIST_PAGE.replace("__ROWS__", rows))
        return self._send(LIST_PAGE.replace("__ROWS__", ""))


class W2SFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), FakeW2S)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["W2S_URL"] = f"http://127.0.0.1:{cls.srv.server_port}"
        import importlib, w2s_stock
        cls.m = importlib.reload(w2s_stock)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        FakeW2S.calls, FakeW2S.login_ok, FakeW2S.extra_code, FakeW2S.xml = [], True, False, xml_fixture()
        FakeW2S.js_redirect = False
        FakeW2S.red, FakeW2S.red_loop, FakeW2S.ua_needed = True, False, True
        FakeW2S.dmg_pages = False

    def test_login_xml_damaged(self):
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()
        login_post = [x for x in FakeW2S.calls if x[0] == "POST" and x[1].startswith("/Login")][0][2]
        self.assertEqual(login_post["__EVENTTARGET"], "btnLogin")
        self.assertEqual(login_post["htxPasswordEncrypted"], "false")
        self.assertIn("__VIEWSTATE", login_post)
        xml, prob = self.m.parse_xml(c.stock_xml())
        self.assertEqual(len(xml), 109)
        self.assertEqual(xml["BE20406"], {"qty": 95, "reserved": 0})
        self.assertEqual(xml["CE20406SATIN"], {"qty": -2, "reserved": 4})
        self.assertIn("CE21908SATIN", xml)               # cyrylica "С" -> lacinskie C
        gen = [x for x in FakeW2S.calls if x[0] == "POST" and P + "btcDownloadXML" in x[2]][0][2]
        self.assertEqual(gen[P + "dddFWarehouseID"], SPACELOG)
        self.assertNotIn(P + "btcRefreshBTN", gen)        # klikniety tylko jeden przycisk
        self.assertEqual(gen["__VIEWSTATE"], "VS123")
        self.assertEqual(c.damaged(), {"BE20604": 5, "BE20406": 2})

    def test_damaged_more_pages_stops(self):
        FakeW2S.dmg_pages = True
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()
        with self.assertRaises(SystemExit) as e:
            c.damaged()
        self.assertIn("niepelna", str(e.exception))

    def test_wrong_password_stops(self):
        with self.assertRaises(SystemExit) as e:
            self.m.W2SClient("robot", "zle").do_login()
        self.assertIn("logowanie do W2S nieudane", str(e.exception))

    def test_login_page_back_but_session_ok_continues(self):
        FakeW2S.js_redirect = True
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()                                     # bez STOP
        self.assertIn(("GET", "/default.aspx"), FakeW2S.calls)
        xml, _ = self.m.parse_xml(c.stock_xml())
        self.assertEqual(len(xml), 109)

    def test_wrong_password_checks_session_then_stops(self):
        with self.assertRaises(SystemExit) as e:
            self.m.W2SClient("robot", "zle").do_login()
        self.assertIn(("GET", "/default.aspx"), FakeW2S.calls)
        self.assertIn("nieudane", str(e.exception))
        self.assertNotIn("zle", str(e.exception).replace("nieudane", ""))

    def test_red_window_opened_and_posts_go_to_window_url(self):
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()
        xml, _ = self.m.parse_xml(c.stock_xml())
        self.assertEqual(len(xml), 109)
        self.assertTrue(any(x[0] == "GET" and x[1].startswith("/red.aspx") for x in FakeW2S.calls))
        posts = [x[1] for x in FakeW2S.calls if x[0] == "POST" and x[1].startswith("/Tabs.aspx")]
        self.assertTrue(posts and all("wn=V200724_" in u for u in posts))
        self.assertEqual(c.damaged(), {"BE20604": 5, "BE20406": 2})

    def test_red_loop_stops(self):
        FakeW2S.red_loop = True
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()
        with self.assertRaises(SystemExit) as e:
            c.stock_xml()
        self.assertIn("Prosze czekac", str(e.exception))

    def test_robot_looks_like_browser(self):
        self.assertIn("Chrome/", self.m.BROWSER_UA)
        self.assertNotIn("robot", self.m.BROWSER_UA.lower())
        c = self.m.W2SClient("robot", "tajne")
        c.do_login()                                     # FakeW2S odrzuca klienta bez 'Chrome/'

    def test_extra_code_stops(self):
        FakeW2S.extra_code = True
        with self.assertRaises(SystemExit) as e:
            self.m.W2SClient("robot", "tajne").do_login()
        self.assertIn("dodatkowy kod", str(e.exception))

    def test_short_xml_stops_before_base(self):
        FakeW2S.xml = "<products><product><sku>BE20406</sku><quantity>5</quantity></product></products>"
        env = {"W2S_LOGIN": "robot", "W2S_PASSWORD": "tajne", "BLT": "x", "APPLY": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(self.m, "bl") as bl:
            with self.assertRaises(SystemExit) as e:
                self.m.main()
            bl.assert_not_called()                         # do Base nic nie poszlo
        self.assertIn("< 90", str(e.exception))


class Plan(unittest.TestCase):
    def setUp(self):
        import w2s_stock
        self.m = w2s_stock
        self.w2s, _ = self.m.parse_xml(xml_fixture())
        self.items = []
        for line in open(os.path.join(FIX, "base.txt")):
            i, s = line.split()
            if s != "PARENT":
                self.items.append((i, s, 100))
        self.dmg = {"BE20604": 5, "BE20406": 2}

    def test_rules(self):
        writes, same, base_only, w2s_only, rows = self.m.plan(self.w2s, self.dmg, self.items)
        self.assertEqual(writes["34655296"], 93)             # BE20406: 95 - 2 brak
        self.assertEqual(writes["34655240"], 27)             # BE20604: 32 wolne - 5 brak
        for cid in ("34655250", "202093756", "202093848"):   # CE50002 x3 karty -> ten sam stan
            self.assertEqual(writes[cid], 6)
        only = {b.split("=")[0] for b in base_only}
        self.assertEqual(only, {"BE17PERS", "BE21106T", "BE21108T", "GE21912", "GE60001", "PEMIX9",
                                "PESLIM9", "WE21106T"})       # tych nie ruszamy
        for b in only:
            self.assertFalse(any(r[0] == b for r in rows))
        self.assertIn("CE21908SATIN", w2s_only)
        self.assertTrue(all(t >= 0 for t in writes.values()))

    def test_negative_to_zero_and_only(self):
        items = [("1", "GE20604SATIN", 100), ("2", "BE20406", 100)]
        writes, *_ = self.m.plan(self.w2s, {}, items, only={"GE20604SATIN"})
        self.assertEqual(writes, {"1": 0})

    def test_sku_map(self):
        items = [("9", "BE21106T", 100)]
        writes, *_ = self.m.plan(self.w2s, {}, items, sku_map={"BE11106T": "BE21106T"})
        self.assertEqual(writes, {"9": 11})



class ReviewFixes(unittest.TestCase):
    """Przypadki z niezaleznego review 29.11 (kazdy wczesniej psul wynik)."""

    def setUp(self):
        import w2s_stock
        self.m = w2s_stock

    def test_empty_quantity_skipped_not_zero(self):
        w, prob = self.m.parse_xml("<products><product><sku>A1</sku><quantity/></product>"
                                   "<product><sku>B1</sku></product><product><sku>C1</sku>"
                                   "<quantity>4</quantity></product></products>")
        self.assertEqual(w, {"C1": {"qty": 4, "reserved": 0}})
        self.assertEqual(prob["bad_qty"], ["A1", "B1"])

    def test_duplicates_summed_incl_cyrillic(self):
        w, prob = self.m.parse_xml("<products><product><sku>CE21908SATIN</sku><quantity>7</quantity></product>"
                                   "<product><sku>СE21908SATIN</sku><quantity>1</quantity></product></products>")
        self.assertEqual(w["CE21908SATIN"]["qty"], 8)
        self.assertEqual(prob["dup"], ["CE21908SATIN"])

    def test_number_formats(self):
        n = self.m.num
        self.assertEqual([n("5"), n("5.0"), n("5,000"), n("1,000"), n("1 234"), n("1\xa0234"), n("2,5"),
                          n(" "), n("x"), n("-2"), n("inf"), n("1e400")],
                         [5, 5, 5, 1, 1234, 1234, None, None, None, -2, None, None])

    def test_xml_encodings_from_bytes(self):
        x = '<?xml version="1.0" encoding="windows-1250"?><products><product><sku>Ł1</sku>' \
            '<quantity>3</quantity></product><product><sku>A</sku><quantity>1</quantity></product></products>'
        w, prob = self.m.parse_xml(x.encode("cp1250"))
        self.assertEqual(w, {"A": {"qty": 1, "reserved": 0}})
        self.assertEqual(prob["non_ascii"], ["Ł1"])             # nie-ASCII SKU pominiete, nie smiec
        w, _ = self.m.parse_xml(b"\xef\xbb\xbf<products><product><sku>A</sku><quantity>2</quantity>"
                                b"</product></products>")
        self.assertEqual(w["A"]["qty"], 2)

    def test_records_count(self):
        rc = self.m.records_count
        self.assertEqual(rc("<td>Rekordów 14</td>"), 14)
        self.assertEqual(rc("Rekord&#243;w: 30"), 30)
        self.assertEqual(rc("Rekordów 1 234 <a>1</a>"), 1234)
        self.assertEqual(rc("Rekordów 14\n 2 3"), 14)
        self.assertIsNone(rc("brak"))
        self.assertIsNone(rc("Rekordów 3 ... Rekordów 4"))      # niejednoznaczne -> None (STOP)

    def test_damaged_by_header_extra_column_dedupe_and_filter_row(self):
        html = """<table><tr><td>Magazyn</td><td><select><option>SPACELOG/W2SWMS</option></select></td></tr></table>
        <table><tr><th>Klient</th><th>Magazyn</th><th>ID</th><th>Nazwa</th><th>Partia</th><th>Index</th>
        <th>Kod</th><th>Ilość</th><th>Lokalizacja</th></tr>
        <tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>1</td><td>x</td><td>P1</td><td>BE20604</td><td>5</td><td>35</td>
        <td>W_USZKODZONE (5), W_01.04 (6)</td></tr>
        <tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>1</td><td>x</td><td>P1</td><td>BE20604</td><td>5</td><td>35</td>
        <td>W_USZKODZONE (5), W_01.04 (6)</td></tr>
        <tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>2</td><td>y</td><td>P1</td><td>WE1</td><td>5</td><td>3</td>
        <td>W_USZKODZONE (2,000)</td></tr>
        <tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>2</td><td>y</td><td>P2</td><td>WE1</td><td>5</td><td>3</td>
        <td>W_USZKODZONE (2,000)</td></tr>
        <tr><td>MAX</td><td>SPACELOG/W2SWMS</td><td>3</td><td>z</td><td>P1</td><td>GE1</td><td>5</td><td>9</td>
        <td>W_USZKODZONE (5), W_USZKODZONE_2 (3)</td></tr></table>"""
        dmg, rows, problems = self.m.parse_damaged(html)
        # BE20604: identyczny wiersz 2x -> 5; WE1: dwie partie -> 2+2; GE1: obie lokalizacje uszkodzone
        self.assertEqual(dmg, {"BE20604": 5, "WE1": 4, "GE1": 8})
        self.assertEqual(rows, 5)
        self.assertEqual(problems, [])

    def test_damaged_unreadable_is_problem(self):
        html = ("<table><tr><th>Index</th><th>Lokalizacja</th></tr>"
                "<tr><td>A1</td><td>W_USZKODZONE (2,5)</td></tr></table>")
        dmg, rows, problems = self.m.parse_damaged(html)
        self.assertEqual(dmg, {})
        self.assertTrue(problems)                               # ulamek -> problem, nie po cichu

    def test_damaged_empty_list_ok(self):
        import w2s_stock as m
        c = m.W2SClient("a", "b")
        page = LIST_PAGE.replace("__ROWS__", "<div>Brak danych</div> Rekordów 0")
        with mock.patch.object(c, "list_page", return_value=LIST_PAGE.replace("__ROWS__", "")), \
                mock.patch.object(c, "post", return_value=page):
            self.assertEqual(c.damaged(), {})

    def test_form_clear_filters_keeps_warehouse(self):
        pairs, _ = self.m.form_data(LIST_PAGE.replace("__ROWS__", ""), click=P + "btcDownloadXML",
                                    clear_filters=True, overrides={P + "dddFWarehouseID": SPACELOG})
        d = dict(pairs)
        self.assertEqual(d[P + "txtF_CargoName"], "")             # "Elite 12" wyczyszczone
        self.assertEqual(d[P + "dddFWarehouseID"], SPACELOG)
        self.assertEqual(d["__VIEWSTATE"], "VS123")

    def test_plan_sku_map_does_not_override_real_stock(self):
        w = {"A": {"qty": 5, "reserved": 0}, "B": {"qty": 9, "reserved": 0}}
        writes, *_ = self.m.plan(w, {}, [("1", "B", 100), ("2", "C", 100)], sku_map={"A": "B", "B": "C"})
        self.assertEqual(writes, {"1": 9, "2": 9})


class OldLinkOnPage(unittest.TestCase):
    def test_only_new_fileman_link(self):
        import w2s_stock as m
        c = m.W2SClient("a", "b")
        old = '<a href="/FileMan.aspx?O=G&amp;ID=11111111-1111-1111-1111-111111111111">stary</a>'
        page = LIST_PAGE.replace("__ROWS__", old)
        with mock.patch.object(c, "list_page", return_value=page), \
                mock.patch.object(c, "post", return_value=page), \
                mock.patch.object(c, "get_bytes") as gb:
            with self.assertRaises(SystemExit) as e:
                c.stock_xml()
            gb.assert_not_called()                               # starego pliku nie pobiera
        self.assertIn("NOWEGO", str(e.exception))


def fake_base(products, variants_sku=None, after=None, bundles=()):
    """Podmiana bl(): products {pid: (sku, stan) albo {vid: stan}}."""
    state = {"stock": json.loads(json.dumps(products)), "calls": []}

    def bl(token, method, params):
        state["calls"].append((method, params))
        if method == "getInventories":
            return {"inventories": [{"inventory_id": 7, "name": "x", "warehouses": ["bl_1"]}]}
        if method == "getInventoryProductsList":
            return {"products": {pid: {"sku": (v[0] if isinstance(v, list) else "PARENT" + pid), "name": "n"}
                                 for pid, v in state["stock"].items()}}
        if method == "getInventoryProductsStock":
            out = {}
            for pid, v in state["stock"].items():
                if isinstance(v, list):
                    out[pid] = {"stock": {"bl_1": v[1]}, "variants": [], "reservations": []}
                else:
                    out[pid] = {"stock": {"bl_1": 0}, "variants": {vid: {"bl_1": q} for vid, q in v.items()}}
            return {"products": out}
        if method == "getInventoryProductsData":
            out = {}
            for pid in params["products"]:
                v = state["stock"][str(pid)]
                d = {"is_bundle": str(pid) in bundles, "variants": {}}
                if isinstance(v, dict):
                    d["variants"] = {vid: {"sku": (variants_sku or {}).get(vid, "")} for vid in v}
                out[str(pid)] = d
            return {"products": out}
        if method == "updateInventoryProductsStock":
            for iid, wq in params["products"].items():
                for pid, v in state["stock"].items():
                    if pid == iid and isinstance(v, list):
                        v[1] = wq["bl_1"] if after is None else after
                    elif isinstance(v, dict) and iid in v:
                        v[iid] = wq["bl_1"]
            return {"counter": len(params["products"]), "warnings": {}}
        raise AssertionError(method)
    return bl, state


class BaseAndMain(unittest.TestCase):
    def setUp(self):
        import w2s_stock
        self.m = w2s_stock

    def test_base_items_variants_bundle_nosku(self):
        bl, st = fake_base({"1": ["BE20406", 100], "2": {"21": 100, "22": 100}, "3": ["ZEST", 5], "4": ["", 1]},
                           variants_sku={"21": "GE20406SATIN"}, bundles=("3",))
        with mock.patch.object(self.m, "bl", bl):
            inv, wh, items, info = self.m.base_items("t")
        self.assertEqual(sorted(items), [("1", "BE20406", 100), ("21", "GE20406SATIN", 100), ("22", "", 100),
                                         ("4", "", 1)])
        self.assertEqual(info["bundles"], ["ZEST"])
        self.assertEqual(len(info["no_sku"]), 2)                 # wariant 22 i produkt 4 w raporcie

    def _run_main(self, bl, w2s, dmg, env_extra=None):
        env = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1", "MIN_ROWS": "1",
               "ALLOW_EMPTY_DAMAGED": "1", "VERBOSE": "", "SUBTRACT_DAMAGED": "1"}   # stare testy: stare liczenie
        env.update(env_extra or {})
        xml = "<products>" + "".join(f"<product><sku>{k}</sku><quantity>{q}</quantity></product>"
                                     for k, q in w2s.items()) + "</products>"
        with mock.patch.dict(os.environ, env), mock.patch.object(self.m, "bl", bl), \
                mock.patch.object(self.m.W2SClient, "do_login"), \
                mock.patch.object(self.m.W2SClient, "stock_xml", return_value=xml.encode()), \
                mock.patch.object(self.m.W2SClient, "damaged", return_value=dmg):
            self.m.main()

    def test_main_apply_writes_and_verifies(self):
        bl, st = fake_base({"1": ["BE20406", 100], "2": {"21": 100}, "9": ["PEMIX9", 100]},
                           variants_sku={"21": "GE20406SATIN"})
        self._run_main(bl, {"BE20406": 95, "GE20406SATIN": 1}, {"BE20406": 2})
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"]
        self.assertEqual(upd[0]["products"], {"1": {"bl_1": 93}, "21": {"bl_1": 1}})
        self.assertEqual(st["stock"]["9"][1], 100)                # tylko w Base -> nietkniete

    def test_main_dry_run_never_writes(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        self._run_main(bl, {"BE20406": 5}, {}, {"APPLY": "0"})
        self.assertFalse(any(mth == "updateInventoryProductsStock" for mth, _ in st["calls"]))
        bl, st = fake_base({"1": ["BE20406", 100]})
        self._run_main(bl, {"BE20406": 5}, {}, {"APPLY": "1 "})   # spacja != zapis? -> strip => zapis
        self.assertTrue(any(mth == "updateInventoryProductsStock" for mth, _ in st["calls"]))

    def test_main_new_zero_limit_stops(self):
        prods = {str(i): [f"S{i}", 10] for i in range(12)}
        bl, st = fake_base(prods)
        with self.assertRaises(SystemExit) as e:
            self._run_main(bl, {f"S{i}": 0 for i in range(12)}, {})
        self.assertIn("z >0 na 0", str(e.exception))
        self.assertFalse(any(mth == "updateInventoryProductsStock" for mth, _ in st["calls"]))

    def test_main_damaged_unknown_sku_stops(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        with self.assertRaises(SystemExit) as e:
            self._run_main(bl, {"BE20406": 5}, {"XX1": 1})
        self.assertIn("spoza XML", str(e.exception))
        self.assertEqual(st["calls"], [])                        # do Base nawet nie zagladal

    def test_main_verify_after_write_fails_loud(self):
        bl, st = fake_base({"1": ["BE20406", 100]}, after=100)  # Base "nie przyjal" zapisu (100 zamiast 5)
        with self.assertRaises(SystemExit) as e:
            self._run_main(bl, {"BE20406": 5}, {})
        self.assertIn("KONTROLA", str(e.exception))

    def test_secrets_not_printed(self):
        import io, contextlib
        bl, st = fake_base({"1": ["BE20406", 100]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._run_main(bl, {"BE20406": 5}, {}, {"W2S_PASSWORD": "SEKRET-HASLO", "BLT": "SEKRET-TOKEN"})
        self.assertNotIn("SEKRET", buf.getvalue())


class SecondReviewFixes(unittest.TestCase):
    def setUp(self):
        import w2s_stock
        self.m = w2s_stock

    def test_checked_filter_checkbox_cleared(self):
        page = LIST_PAGE.replace("__ROWS__", "").replace(
            "</form>", f'<input type="checkbox" name="{P}chkF_OnlyStock" checked="checked" value="on" /></form>')
        pairs, _ = self.m.form_data(page, click=P + "btcDownloadXML", clear_filters=True,
                                    overrides={P + "dddFWarehouseID": SPACELOG})
        self.assertNotIn(P + "chkF_OnlyStock", dict(pairs))

    def test_login_markers_variants(self):
        c = self.m.W2SClient("a", "b")
        login = open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read()
        for resp in ('<input name="ctl00$txtAddCode">', "<input name=txtAddCode>"):
            with mock.patch.object(c, "get", return_value=login), mock.patch.object(c, "post", return_value=resp):
                with self.assertRaises(SystemExit) as e:
                    c.do_login()
                self.assertIn("dodatkowy kod", str(e.exception))
        with mock.patch.object(c, "get", return_value=login), mock.patch.object(c, "session_ok", return_value=False), \
                mock.patch.object(c, "post", return_value="<input name=txtPassword type=password>"):
            with self.assertRaises(SystemExit) as e:
                c.do_login()
            self.assertIn("nieudane", str(e.exception))

    def test_bundle_from_products_data_and_parent_reported(self):
        import io, contextlib
        bl, st = fake_base({"1": ["BE20406", 100], "3": ["ZEST", 5], "2": {"21": 100}},
                           variants_sku={"21": "V1"}, bundles=("3",))
        env = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1", "MIN_ROWS": "1",
               "ALLOW_EMPTY_DAMAGED": "1"}
        xml = (b"<products><product><sku>BE20406</sku><quantity>5</quantity></product>"
               b"<product><sku>ZEST</sku><quantity>1</quantity></product>"
               b"<product><sku>PARENT2</sku><quantity>1</quantity></product></products>")
        buf = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(self.m, "bl", bl), \
                mock.patch.object(self.m.W2SClient, "do_login"), \
                mock.patch.object(self.m.W2SClient, "stock_xml", return_value=xml), \
                mock.patch.object(self.m.W2SClient, "damaged", return_value={}), contextlib.redirect_stdout(buf):
            self.m.main()
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"][0]["products"]
        self.assertEqual(upd, {"1": {"bl_1": 5}})                 # zestaw ZEST nie zapisany
        self.assertIn("RODZIC z wariantami (stan rodzica nie jest zapisywany): PARENT2", buf.getvalue())


class ClaudeCodeReviewFixes(unittest.TestCase):
    """Uwagi z review Claude Code 29.11 (b2c7433)."""

    def setUp(self):
        import w2s_stock
        self.m = w2s_stock
        self.h = BaseAndMain()
        self.h.m = w2s_stock

    def test_empty_damaged_stops_only_when_writing(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        with self.assertRaises(SystemExit) as e:
            self.h._run_main(bl, {"BE20406": 5}, {}, {"ALLOW_EMPTY_DAMAGED": ""})
        self.assertIn("pusta lista uszkodzonych", str(e.exception))
        self.assertFalse(any(m == "updateInventoryProductsStock" for m, _ in st["calls"]))
        bl, st = fake_base({"1": ["BE20406", 100]})
        self.h._run_main(bl, {"BE20406": 5}, {}, {"ALLOW_EMPTY_DAMAGED": "", "APPLY": "0"})   # raport: OK

    def test_missing_secret_clear_message(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        with self.assertRaises(SystemExit) as e:
            self.h._run_main(bl, {"BE20406": 5}, {}, {"W2S_PASSWORD": ""})
        self.assertIn("brak sekretow: W2S_PASSWORD", str(e.exception))

    def test_verify_tolerates_order_during_run(self):
        bl, st = fake_base({"1": ["BE20406", 100]}, after=4)    # zapis 5, w miedzyczasie zamowienie -> 4
        self.h._run_main(bl, {"BE20406": 5}, {})

    def test_new_zeros_counted_per_sku_not_card(self):
        prods = {str(i): [f"S{i // 2}", 10] for i in range(22)}  # 11 SKU, kazdy 2 karty = 22 karty
        bl, st = fake_base(prods)
        w = {f"S{i}": 0 for i in range(11)}
        with self.assertRaises(SystemExit) as e:
            self.h._run_main(bl, w, {})
        self.assertIn("11 SKU", str(e.exception))
        prods = {str(i): [f"S{i // 2}", 10] for i in range(12)}  # 6 SKU / 12 kart -> ponizej limitu 10
        bl, st = fake_base(prods)
        self.h._run_main(bl, {f"S{i}": 0 for i in range(6)}, {})

    def test_public_log_without_quantities_unless_verbose(self):
        import io, contextlib
        bl, st = fake_base({"1": ["BE20406", 100], "2": ["PEMIX9", 77]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.h._run_main(bl, {"BE20406": 5}, {"BE20406": 1}, {"APPLY": "0"})
        out = buf.getvalue()
        self.assertNotIn("PEMIX9=77", out)
        self.assertNotIn("{'BE20406': 1}", out)
        self.assertNotIn("Base teraz", out)
        buf = io.StringIO()
        bl, st = fake_base({"1": ["BE20406", 100], "2": ["PEMIX9", 77]})
        with contextlib.redirect_stdout(buf):
            self.h._run_main(bl, {"BE20406": 5}, {"BE20406": 1}, {"APPLY": "0", "VERBOSE": "1"})
        self.assertIn("PEMIX9=77", buf.getvalue())

    def test_retry_network_then_ok_and_then_stop(self):
        import urllib.error
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.URLError("timeout")
            return "ok"
        with mock.patch("time.sleep"):
            self.assertEqual(self.m.retry(flaky, "x"), "ok")
            with self.assertRaises(SystemExit) as e:
                self.m.retry(lambda: (_ for _ in ()).throw(urllib.error.URLError("x")), "Base getInventories")
        self.assertIn("po 3 probach", str(e.exception))


class RetryMessages(unittest.TestCase):
    def test_write_failure_says_may_have_gone_through_and_json_retried(self):
        import w2s_stock as m, urllib.error
        with mock.patch("time.sleep"):
            with self.assertRaises(SystemExit) as e:
                m.retry(lambda: (_ for _ in ()).throw(urllib.error.URLError("t")), "Base updateInventoryProductsStock")
            self.assertIn("ZAPIS MOGL PRZEJSC", str(e.exception))
            n = {"i": 0}

            def html_then_ok():
                n["i"] += 1
                if n["i"] == 1:
                    raise ValueError("Expecting value")     # json.load na stronie HTML
                return {"status": "SUCCESS"}
            self.assertEqual(m.retry(html_then_ok, "Base getInventories"), {"status": "SUCCESS"})


class LoginErrorText(unittest.TestCase):
    def test_w2s_error_text_shown_without_secrets(self):
        import w2s_stock as m
        c = m.W2SClient("tajny_login", " tajne_haslo")
        login = open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read()
        resp = ('<input name="txtPassword" type="password"/>'
                '<span id="lblError"><font color="Red">Błędny login lub hasło!</font></span>')
        with mock.patch.object(c, "get", return_value=login), mock.patch.object(c, "post", return_value=resp), \
                mock.patch.object(c, "session_ok", return_value=False):
            with self.assertRaises(SystemExit) as e:
                c.do_login()
        msg = str(e.exception)
        self.assertIn("Błędny login lub hasło!", msg)
        self.assertIn("Spacje na poczatku/koncu sekretow: True", msg)
        self.assertNotIn("znakow", msg)
        self.assertNotIn("tajny_login", msg)
        self.assertNotIn("tajne_haslo", msg)

    def test_w2s_echoing_login_or_password_is_masked(self):
        import w2s_stock as m
        login = open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read()
        for resp in ('<input name="txtPassword"/><span id="lblError">Użytkownik TAJNY_LOGIN zablokowany</span>',
                     "<input name='txtPassword'/><span id='lblError'>Hasło Tajne_Haslo wygasło</span>"):
            c = m.W2SClient("tajny_login", "Tajne_Haslo")
            with mock.patch.object(c, "get", return_value=login), mock.patch.object(c, "post", return_value=resp), \
                    mock.patch.object(c, "session_ok", return_value=False):
                with self.assertRaises(SystemExit) as e:
                    c.do_login()
            msg = str(e.exception)
            self.assertNotIn("tajny_login", msg.lower())
            self.assertNotIn("tajne_haslo", msg.lower())
            self.assertIn("***", msg)


    def test_diag_shows_alert_new_text_and_fields_masked(self):
        import w2s_stock as m
        login = open(os.path.join(FIX, "w2s_login.html"), encoding="utf-8").read()
        resp = login.replace("</form>", '<script>alert("Konto TAJNY_LOGIN zablokowane")</script>'
                             '<span>Haslo wygasło, zmien haslo</span><input name="txtNewPassword" type="password"/></form>')
        c = m.W2SClient("tajny_login", "Tajne_Haslo")
        with mock.patch.object(c, "get", return_value=login), mock.patch.object(c, "post", return_value=resp), \
                mock.patch.object(c, "session_ok", return_value=False):
            with self.assertRaises(SystemExit) as e:
                c.do_login()
        msg = str(e.exception)
        self.assertIn("alert=Konto *** zablokowane", msg)
        self.assertIn("wygasło", msg)
        self.assertIn("nowe pola=txtNewPassword", msg)
        self.assertNotIn("tajny_login", msg.lower())
        self.assertNotIn("tajne_haslo", msg.lower())

    def test_diag_no_partial_secret_on_cut_and_html_escaped_alert(self):
        import w2s_stock as m
        pw = "Tajne&Haslo#2026"
        c = m.W2SClient("robot_max", pw)
        before = '<form><input name="txtLogin"/><input name="txtPassword"/></form>'
        for after in ('<span id="lblError">' + "x" * 110 + f" Hasło {pw} wygasło</span>",   # haslo na granicy [:120]
                      "<script>alert('Hasło Tajne&amp;Haslo#2026 wygasło')</script>"):    # &amp; w alert()
            d = c.login_diag(before, after)
            self.assertNotIn("Taj", d)
            self.assertNotIn("Haslo#", d)


class RedPage(unittest.TestCase):
    def test_bad_red_target_stops(self):
        import w2s_stock as m
        c = m.W2SClient("a", "b")
        for html in ('<form action="red.aspx?q=https%3a%2f%2fevil.example%2fx&amp;wnq=V1_">',
                     '<form action="red.aspx?q=' + urllib.parse.quote(m.W2S + "/Tabs.aspx?a=1", safe="") + '&amp;wnq=V1_;x">',
                     '<div>Proszę czekać</div>'):
            with self.assertRaises(SystemExit) as e:
                c.open_window(m.W2S + "/red.aspx", html)
            self.assertIn("STOP", str(e.exception))

    def test_red_target_and_cookies(self):
        import w2s_stock as m
        c = m.W2SClient("a", "b")
        q = urllib.parse.quote(m.W2S + "/Tabs.aspx?MID=&FID=F1&R=1", safe="")
        url = c.open_window(m.W2S + "/red.aspx", f'<form name="form1" action="red.aspx?q={q}&amp;c=&amp;wnq=V200724_">')
        self.assertEqual(url, m.W2S + "/Tabs.aspx?MID=&FID=F1&R=1&wn=V200724_")
        self.assertEqual({ck.name: ck.value for ck in c.jar}, {"**V200724_": "NEW", "*V200724_": "V200724_"})

    def test_red_target_must_match_scheme_host_port_exactly(self):
        import w2s_stock as m
        u = urllib.parse.urlparse(m.W2S)
        other_scheme = ("http" if u.scheme == "https" else "https") + "://" + u.netloc
        for target in (other_scheme + "/Tabs.aspx?a=1",                      # zmiana schematu (np. http://)
                       f"{u.scheme}://{u.hostname}:1/Tabs.aspx?a=1",           # inny port
                       f"{u.scheme}://evil.example\\@{u.netloc}/Tabs.aspx?a=1",  # sztuczka z '\'
                       f"{u.scheme}://x@{u.netloc}/Tabs.aspx?a=1"):            # dane logowania w adresie
            c = m.W2SClient("a", "b")
            html = f'<form action="red.aspx?q={urllib.parse.quote(target, safe="")}&amp;wnq=V1_">'
            with self.assertRaises(SystemExit, msg=target):
                c.open_window(m.W2S + "/red.aspx", html)
            self.assertEqual(list(c.jar), [], target)                         # zadnych ciasteczek


if __name__ == "__main__":
    unittest.main()


class NoDoubleDamaged21_12(unittest.TestCase):
    """21.12: quantity w XML W2S jest juz bez braku (W_USZKODZONE) - domyslnie robot go NIE odejmuje."""

    def setUp(self):
        import w2s_stock
        self.m = w2s_stock
        self.h = BaseAndMain()
        self.h.m = w2s_stock

    def _run(self, bl, w2s, dmg, extra=None, damaged_exc=None):
        import io, contextlib
        env = {"SUBTRACT_DAMAGED": ""}
        env.update(extra or {})
        buf = io.StringIO()
        if damaged_exc is not None:
            with mock.patch.object(self.m.W2SClient, "damaged", side_effect=damaged_exc), \
                    contextlib.redirect_stdout(buf):
                xml = "<products>" + "".join(f"<product><sku>{k}</sku><quantity>{q}</quantity></product>"
                                             for k, q in w2s.items()) + "</products>"
                e2 = {"W2S_LOGIN": "l", "W2S_PASSWORD": "p", "BLT": "t", "APPLY": "1", "MIN_ROWS": "1",
                      "ALLOW_EMPTY_DAMAGED": "", "VERBOSE": ""}
                e2.update(env)
                with mock.patch.dict(os.environ, e2), mock.patch.object(self.m, "bl", bl), \
                        mock.patch.object(self.m.W2SClient, "do_login"), \
                        mock.patch.object(self.m.W2SClient, "stock_xml", return_value=xml.encode()):
                    self.m.main()
            return buf.getvalue()
        with contextlib.redirect_stdout(buf):
            self.h._run_main(bl, w2s, dmg, env)
        return buf.getvalue()

    def test_default_writes_xml_quantity_without_subtracting_damaged(self):
        bl, st = fake_base({"1": ["BE20604", 8], "2": ["BE21904", 0], "3": ["WE21908T", 0], "4": ["BE21908T", 0]})
        out = self._run(bl, {"BE20604": 13, "BE21904": 1, "WE21908T": 2, "BE21908T": -1},
                        {"BE20604": 5, "BE21904": 1, "WE21908T": 2, "BE21908T": 2})
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"][0]["products"]
        self.assertEqual(upd, {"1": {"bl_1": 13}, "2": {"bl_1": 1}, "3": {"bl_1": 2}})   # BE21908T: -1 -> 0 = bez zmian
        self.assertIn("NIE odejmowane", out)

    def test_default_empty_damaged_list_does_not_stop_writing(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        self._run(bl, {"BE20406": 5}, {}, {"ALLOW_EMPTY_DAMAGED": ""})
        self.assertTrue(any(m == "updateInventoryProductsStock" for m, _ in st["calls"]))

    def test_default_damaged_sku_outside_xml_does_not_stop(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        self._run(bl, {"BE20406": 5}, {"XX1": 1})
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"][0]["products"]
        self.assertEqual(upd, {"1": {"bl_1": 5}})

    def test_default_unreadable_damaged_list_only_warns(self):
        bl, st = fake_base({"1": ["BE20406", 100]})
        out = self._run(bl, {"BE20406": 5}, {}, damaged_exc=SystemExit("STOP: lista uszkodzonych niepelna"))
        self.assertIn("nieczytelna (tylko raport", out)
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"][0]["products"]
        self.assertEqual(upd, {"1": {"bl_1": 5}})

    def test_subtract_damaged_1_keeps_old_counting(self):
        bl, st = fake_base({"1": ["BE20604", 100]})
        self._run(bl, {"BE20604": 13}, {"BE20604": 5}, {"SUBTRACT_DAMAGED": "1"})
        upd = [p for mth, p in st["calls"] if mth == "updateInventoryProductsStock"][0]["products"]
        self.assertEqual(upd, {"1": {"bl_1": 8}})
