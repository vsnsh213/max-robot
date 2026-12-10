"""Robot witryny Shopify (shop_stock.py): bez sieci. python3 -m unittest discover -s tests -v"""
import os, sys, io, contextlib, unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import shop_stock as m


def fake_api(products, methods=None, paging=True, ignore_writes=False, dict_form=False,
             timeout_over=None, timeout_always=False):
    """products: {pid: {"sku":..., "q":..., "variants": {vid: (sku, q)}}} - stan sklepu shop_1."""
    st = {"p": {k: {"sku": v["sku"], "q": v["q"], "variants": dict(v.get("variants") or {})}
                for k, v in products.items()}, "calls": []}
    meths = methods if methods is not None else ["getExternalStorageProductsQuantity",
                                                 "getExternalStorageProductsData",
                                                 "updateExternalStorageProductsQuantity"]

    def api(method, params):
        st["calls"].append((method, params))
        if method == "getExternalStoragesList":
            return {"status": "SUCCESS", "storages": [
                {"storage_id": "shop_1", "name": "sklep PL", "methods": meths, "read": True, "write": True},
                {"storage_id": "warehouse_9", "name": "hurtownia", "methods": [], "read": True, "write": False}]}
        if method == "getExternalStorageProductsQuantity":
            page = params.get("page", 1)
            if paging and page > 1:
                return {"status": "SUCCESS", "products": []}
            rows = [{"product_id": pid, "quantity": d["q"],
                     "variants": [{"variant_id": vid, "quantity": q} for vid, (_, q) in d["variants"].items()]}
                    for pid, d in st["p"].items()]
            return {"status": "SUCCESS", "products": rows}
        if method == "getExternalStorageProductsData":
            rows = {str(pid): {"product_id": str(pid), "sku": st["p"][str(pid)]["sku"],
                               "variants": [{"variant_id": vid, "sku": s, "quantity": q}
                                            for vid, (s, q) in st["p"][str(pid)]["variants"].items()]}
                    for pid in params["products"]}
            return {"status": "SUCCESS", "products": rows if dict_form else list(rows.values())}
        if method == "updateExternalStorageProductsQuantity":
            if timeout_always or (timeout_over is not None and len(params["products"]) > timeout_over):
                raise m.ApiError(method, "ERROR_STORAGE_TIMEOUT", "Storage timeout")
            if not ignore_writes:
                for pid, vid, q in params["products"]:
                    d = st["p"][str(pid)]
                    if vid:
                        s, _ = d["variants"][str(vid)]
                        d["variants"][str(vid)] = (s, q)
                    else:
                        d["q"] = q
            return {"status": "SUCCESS", "counter": len(params["products"]), "warnings": {}}
        raise AssertionError(method)
    return api, st


def conf(**kw):
    c = {"token": "t", "apply": False, "target": 100, "storages": ["shop_1"], "skip": ["SATIN"],
         "only": set(), "max_writes": 3000, "recheck_wait": 0, "batch": 10, "passes": 3, "timeout_wait": 0}
    c.update(kw)
    return c


SHOP = {
    "11": {"sku": "CE21010", "q": 0},                                   # zero -> 100
    "12": {"sku": "GE20604", "q": 7},                                   # 7 -> 100
    "13": {"sku": "BE20603", "q": 150},                                 # zostaje 150
    "14": {"sku": "GE20604SATIN", "q": 0},                              # satyna - nie ruszamy
    "15": {"sku": "WE21908", "q": 3, "variants": {"151": ("WE21908T", 2), "152": ("WE21908B", 120)}},
}


def updates(st):
    return [p for mth, p in st["calls"] if mth == "updateExternalStorageProductsQuantity"]


class ShopStock(unittest.TestCase):
    def run_robot(self, c, api):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = m.run(c, api)
        return rc, out.getvalue()

    def test_empty_storages_only_lists(self):
        api, st = fake_api(SHOP)
        rc, log = self.run_robot(conf(storages=[], apply=True), api)
        self.assertEqual(rc, 0)
        self.assertIn("shop_1", log)
        self.assertEqual([mth for mth, _ in st["calls"]], ["getExternalStoragesList"])

    def test_dry_run_writes_nothing(self):
        api, st = fake_api(SHOP)
        rc, log = self.run_robot(conf(), api)
        self.assertEqual(rc, 0)
        self.assertEqual(updates(st), [])
        self.assertIn("DRY-RUN", log)
        self.assertIn("CE21010: 0 -> 100", log)
        self.assertIn("POMINIETE: GE20604SATIN=0", log)

    def test_apply_sets_only_below_target_and_skips_satin(self):
        api, st = fake_api(SHOP)
        rc, log = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 0, log)
        sent = sorted(tuple(x) for x in updates(st)[0]["products"])
        self.assertEqual(sent, [("11", 0, 100), ("12", 0, 100), ("15", 151, 100)])
        self.assertEqual(st["p"]["13"]["q"], 150)               # >= 100 nietkniete
        self.assertEqual(st["p"]["14"]["q"], 0)                 # satyna nietknieta
        self.assertEqual(st["p"]["15"]["variants"]["152"], ("WE21908B", 120))
        self.assertIn("KONTROLA po zapisie: OK", log)

    def test_only_skus(self):
        api, st = fake_api(SHOP)
        rc, _ = self.run_robot(conf(apply=True, only={"CE21010"}), api)
        self.assertEqual(rc, 0)
        self.assertEqual([tuple(x) for x in updates(st)[0]["products"]], [("11", 0, 100)])
        self.assertEqual(st["p"]["12"]["q"], 7)

    def test_unknown_storage_stops_without_writes(self):
        api, st = fake_api(SHOP)
        rc, log = self.run_robot(conf(apply=True, storages=["shop_777"]), api)
        self.assertEqual(rc, 1)
        self.assertEqual(updates(st), [])

    def test_wholesaler_storage_refused(self):
        api, st = fake_api(SHOP)
        rc, _ = self.run_robot(conf(apply=True, storages=["warehouse_9"]), api)
        self.assertEqual(rc, 1)
        self.assertEqual(updates(st), [])

    def test_storage_without_stock_write_refused(self):
        api, st = fake_api(SHOP, methods=["getExternalStorageProductsQuantity"])
        rc, _ = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 1)
        self.assertEqual(updates(st), [])

    def test_max_writes_guard(self):
        api, st = fake_api(SHOP)
        rc, log = self.run_robot(conf(apply=True, max_writes=2), api)
        self.assertEqual(rc, 1)
        self.assertEqual(updates(st), [])
        self.assertIn("MAX_WRITES", log)

    def test_control_fails_when_shop_ignores_write(self):
        api, st = fake_api(SHOP, ignore_writes=True)
        rc, log = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 1)
        self.assertIn("KONTROLA: BLAD", log)

    def test_api_without_paging_does_not_loop(self):
        api, st = fake_api(SHOP, paging=False)               # strona 2 = ta sama co 1
        rc, _ = self.run_robot(conf(), api)
        self.assertEqual(rc, 0)
        pages = [p["page"] for mth, p in st["calls"] if mth == "getExternalStorageProductsQuantity"]
        self.assertEqual(pages, [1, 2])

    def test_products_as_dict_form(self):
        api, st = fake_api(SHOP, dict_form=True)
        rc, log = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["15"]["variants"]["151"], ("WE21908T", 100))

    def test_second_run_is_noop(self):
        api, st = fake_api(SHOP)
        self.run_robot(conf(apply=True), api)
        n = len(updates(st))
        rc, log = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 0)
        self.assertEqual(len(updates(st)), n)                  # nic nowego do zapisu
        self.assertIn("nic do zapisu", log)


    def test_timeout_on_big_batch_retried_in_smaller(self):
        api, st = fake_api(SHOP, timeout_over=1)               # sklep wytrzymuje tylko 1 pozycje naraz
        rc, log = self.run_robot(conf(apply=True, batch=4), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["11"]["q"], 100)
        self.assertEqual(st["p"]["12"]["q"], 100)
        self.assertEqual(st["p"]["15"]["variants"]["151"], ("WE21908T", 100))
        self.assertIn("ponowione", log)
        self.assertTrue(all(len(p["products"]) <= 4 for p in updates(st)))

    def test_persistent_timeout_fails_control(self):
        api, st = fake_api(SHOP, timeout_always=True)
        rc, log = self.run_robot(conf(apply=True), api)
        self.assertEqual(rc, 1)
        self.assertIn("KONTROLA: BLAD", log)
        self.assertEqual(st["p"]["11"]["q"], 0)

    def test_other_api_error_is_not_swallowed(self):
        api, _ = fake_api(SHOP)
        def broken(method, params):
            if method == "updateExternalStorageProductsQuantity":
                raise m.ApiError(method, "ERROR_BAD_TOKEN", "x")
            return api(method, params)
        with self.assertRaises(m.ApiError):
            self.run_robot(conf(apply=True), broken)

    def test_batches_respect_size(self):
        many = {str(100 + i): {"sku": f"SKU{i}", "q": 1} for i in range(23)}
        api, st = fake_api(many)
        rc, log = self.run_robot(conf(apply=True, batch=10), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual([len(p["products"]) for p in updates(st)], [10, 10, 3])


class SkipConfigTests(unittest.TestCase):
    """10.12 20:00 Swiat: Fluger 4 Gold SATIN tez 100 - domyslnie nic nie pomijamy."""

    def _cfg(self, **env):
        keep = {k: os.environ.get(k) for k in ("SKIP_CONTAINS",)}
        try:
            os.environ.pop("SKIP_CONTAINS", None)
            os.environ.update(env)
            return m.cfg()
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_default_skips_nothing(self):
        self.assertEqual(self._cfg()["skip"], [])

    def test_empty_value_from_workflow_skips_nothing(self):
        # workflow: SKIP_CONTAINS: ${{ vars.SHOP_STOCK_SKIP || '' }} -> pusty napis, NIE "pomin wszystko"
        self.assertEqual(self._cfg(SKIP_CONTAINS="")["skip"], [])
        self.assertEqual(self._cfg(SKIP_CONTAINS=" , ")["skip"], [])

    def test_explicit_skip_still_works(self):
        self.assertEqual(self._cfg(SKIP_CONTAINS="ge20604satin, X1")["skip"], ["GE20604SATIN", "X1"])

    def test_satin_gets_100_when_not_skipped(self):
        api, st = fake_api(SHOP)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = m.run(conf(apply=True, skip=[]), api)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(st["p"]["14"]["q"], 100)               # GE20604SATIN tez 100
        self.assertIn("KONTROLA po zapisie: OK", out.getvalue())


if __name__ == "__main__":
    unittest.main()
