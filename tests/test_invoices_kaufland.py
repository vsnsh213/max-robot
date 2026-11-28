"""Robot faktur Kaufland (bez sieci). python3 -m unittest discover -s tests -v"""
import os, sys, io, json, base64, unittest, contextlib
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import invoices_kaufland as ik

PDF = b"%PDF-1.4 test"


def order(oid=1, src="kauflandcz", ext="MABC123", **kw):
    o = {"order_id": oid, "order_source": src, "external_order_id": ext, "date_confirmed": oid,
         "extra_field_2": "fulfilled_by_merchant"}
    o.update(kw)
    return o


class Fake:
    def __init__(self, orders, pdfs, kinv=(), post_ok=True):
        self.orders, self.pdfs, self.kinv, self.post_ok = orders, pdfs, list(kinv), post_ok
        self.posts, self.kl_calls = [], []

    def bl(self, method, params):
        if method == "getOrders":
            return {"orders": self.orders}
        if method == "getInvoices":
            return {"invoices": [{"invoice_id": params["order_id"], "date_add": 1}]} if params["order_id"] in self.pdfs else {"invoices": []}
        if method == "getInvoiceFile":
            num, data = self.pdfs[params["invoice_id"]]
            return {"invoice": base64.b64encode(data).decode(), "invoice_number": num}
        raise AssertionError(method)

    def kl(self, path, method="GET", payload=None, query=None):
        self.kl_calls.append((method, path))
        if method == "POST":
            self.posts.append((path, payload))
            ext = path.rsplit("/", 1)[1]
            return (201, {"data": {"id_invoice": 9, "id_order": ext}}) if self.post_ok else (400, "bad")
        if path == "/order-invoices":
            return 200, {"data": [{"id_order": e, "id_invoice": 1, "original_name": "x.pdf"} for e in self.kinv],
                         "pagination": {"total": len(self.kinv)}}
        ext = path.split("/")[2]
        return 200, {"data": {"id_order": ext, "id_invoice": 9}}


def run(fake, apply=False, keys=True, **env):
    out = io.StringIO()
    patches = [mock.patch.object(ik, "bl", fake.bl), mock.patch.object(ik, "kl", fake.kl),
               mock.patch.object(ik, "APPLY", apply),
               mock.patch.object(ik, "CLIENT_KEY", "k" if keys else ""),
               mock.patch.object(ik, "SECRET_KEY", "s" if keys else "")]
    for k, v in env.items():
        patches.append(mock.patch.object(ik, k, v))
    with contextlib.ExitStack() as st:
        for p in patches:
            st.enter_context(p)
        st.enter_context(contextlib.redirect_stdout(out))
        rc = ik.main()
    return rc, out.getvalue()


class Signature(unittest.TestCase):
    def test_doc_vector(self):
        # przyklad z https://sellerapi.kaufland.com/?page=rest-api
        s = ik.sign("POST", "https://sellerapi.kaufland.com/v2/units/", "", 1411055926,
                    "a7d0cb1da1ddbc86c96ee5fedd341b7d8ebfbb2f5c83cfe0909f4e57f05dd403")
        self.assertEqual(s, "da0b65f51c0716c1d3fa658b7eaf710583630a762a98c9af8e9b392bd9df2e2a")

    def test_query_is_signed(self):
        seen = {}
        def fake_open(req, timeout):
            seen["url"], seen["h"] = req.full_url, dict(req.header_items())
            raise ik.urllib.error.HTTPError(req.full_url, 401, "x", {}, io.BytesIO(b"no"))
        with mock.patch.object(ik, "SECRET_KEY", "s"), mock.patch.object(ik.urllib.request, "urlopen", fake_open), \
                mock.patch.object(ik.time, "time", return_value=100):
            ik.kl("/order-invoices", query={"limit": 100, "offset": 0})
        self.assertEqual(seen["url"], "https://sellerapi.kaufland.com/v2/order-invoices?limit=100&offset=0")
        self.assertEqual(seen["h"]["Shop-signature"], ik.sign("GET", seen["url"], "", 100, "s"))
        self.assertEqual(seen["h"]["User-agent"], "Inhouse_development")


class Robot(unittest.TestCase):
    def test_dry_run_counts_and_no_post(self):
        f = Fake([order(1, ext="A1"), order(2, ext="A2"), order(3, ext="A3"), order(4, src="allegro", ext="X")],
                 {1: ("FS/1/11/2026", PDF), 2: ("FS/2/11/2026", PDF)}, kinv=["A1"])
        rc, out = run(f)
        self.assertEqual(rc, 0)
        self.assertEqual(f.posts, [])
        self.assertIn("juz_jest=1, do_wyslania=1, bez_pdf=1", out)
        self.assertIn("Zamowien Kaufland w Base (40 dni, statusy [37715]): 3", out)

    def test_apply_uploads_one_with_limit(self):
        f = Fake([order(1, ext="A1"), order(2, ext="A2")], {1: ("FS/1/11/2026", PDF), 2: ("FS/2/11/2026", PDF)})
        rc, out = run(f, apply=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(f.posts), 1)
        path, payload = f.posts[0]
        self.assertEqual(path, "/order-invoices/A1")
        self.assertEqual(payload["mime_type"], "application/pdf")
        self.assertEqual(payload["original_name"], "FS_1_11_2026.pdf")
        self.assertEqual(base64.b64decode(payload["data"]), PDF)
        self.assertIn("limit MAX_UPLOADS", out)

    def test_already_in_kaufland_not_uploaded(self):
        f = Fake([order(1, ext="A1")], {1: ("FS/1/11/2026", PDF)}, kinv=["A1"])
        run(f, apply=True)
        self.assertEqual(f.posts, [])

    def test_not_optima_number_not_uploaded(self):
        f = Fake([order(1), order(2, ext="B")], {1: ("332/10/2026", PDF), 2: ("FS/9/11/2026", b"<html>")})
        rc, out = run(f, apply=True)
        self.assertEqual(f.posts, [])
        self.assertIn("zly_numer=1", out)
        self.assertIn("bez_pdf=1", out)

    def test_pole2_fs_mismatch_blocks(self):
        f = Fake([order(1, extra_field_2="FS/5/11/2026")], {1: ("FS/6/11/2026", PDF)})
        run(f, apply=True)
        self.assertEqual(f.posts, [])

    def test_only_and_skip(self):
        f = Fake([order(1, ext="A1"), order(2, ext="A2"), order(3, ext="A3")],
                 {i: (f"FS/{i}/11/2026", PDF) for i in (1, 2, 3)})
        run(f, apply=True, ONLY={"2", "3"}, SKIP={"2"}, MAX_UPLOADS=5)
        self.assertEqual([p for p, _ in f.posts], ["/order-invoices/A3"])

    def test_no_keys_dry_run_reports_base_side(self):
        f = Fake([order(1)], {1: ("FS/1/11/2026", PDF)})
        rc, out = run(f, keys=False)
        self.assertEqual(rc, 0)
        self.assertEqual(f.kl_calls, [])
        self.assertIn("nie_sprawdzono=1", out)

    def test_no_keys_apply_stops(self):
        f = Fake([order(1)], {1: ("FS/1/11/2026", PDF)})
        rc, _ = run(f, apply=True, keys=False)
        self.assertEqual(rc, 1)
        self.assertEqual(f.posts, [])

    def test_failed_upload_stops(self):
        f = Fake([order(1, ext="A1"), order(2, ext="A2")], {1: ("FS/1/11/2026", PDF), 2: ("FS/2/11/2026", PDF)}, post_ok=False)
        rc, out = run(f, apply=True, MAX_UPLOADS=5)
        self.assertEqual(rc, 1)
        self.assertEqual(len(f.posts), 1)
        self.assertIn("STOP", out)


if __name__ == "__main__":
    unittest.main()
