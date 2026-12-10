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


SATINS = dict(SHOP, **{
    "16": {"sku": "GE20406SATIN", "q": 100},                            # Wertykal 6 Gold satyna: 100 -> 0
    "17": {"sku": "GE20404SATIN", "q": 3},                              # inna satyna - dalej 100
})


class GoldSatinZero(unittest.TestCase):
    """Swiat 10.12 20:00: GE20604SATIN i GE20406SATIN w Shopify = 0, zmienia recznie."""

    def run_robot(self, c, api):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = m.run(c, api)
        return rc, out.getvalue()

    def _cfg(self, **env):
        keys = ("SKIP_CONTAINS", "ZERO_SKUS")
        keep = {k: os.environ.get(k) for k in keys}
        try:
            for k in keys:
                os.environ.pop(k, None)
            os.environ.update(env)
            return m.cfg()
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_default_skips_both_gold_satins_only(self):
        c = self._cfg()
        self.assertEqual(c["skip"], ["GE20604SATIN", "GE20406SATIN"])
        self.assertEqual(c["zero"], set())
        for other in ("GE20404SATIN", "CE20406SATIN", "GE20604", "GE20406"):
            self.assertFalse(any(k in other for k in c["skip"]), other)

    def test_workflow_values(self):
        c = self._cfg(SKIP_CONTAINS="GE20604SATIN,GE20406SATIN", ZERO_SKUS="ge20604satin, GE20406SATIN")
        self.assertEqual(c["zero"], {"GE20604SATIN", "GE20406SATIN"})
        self.assertEqual(self._cfg(ZERO_SKUS="")["zero"], set())

    def test_zero_run_sets_satins_to_zero_and_rest_to_100(self):
        api, st = fake_api(SATINS)
        c = conf(apply=True, skip=["GE20604SATIN", "GE20406SATIN"], zero={"GE20604SATIN", "GE20406SATIN"})
        rc, log = self.run_robot(c, api)
        self.assertEqual(rc, 0, log)
        sent = sorted(tuple(x) for p in updates(st) for x in p["products"])
        self.assertIn(("16", 0, 0), sent)                       # Wertykal 6 Gold satyna -> 0
        self.assertNotIn("14", [x[0] for x in sent])            # Fluger satyna juz 0 - bez zapisu
        self.assertEqual(st["p"]["16"]["q"], 0)
        self.assertEqual(st["p"]["17"]["q"], 100)               # inna satyna dalej 100
        self.assertIn("ZERO: GE20406SATIN: 100 -> 0", log)
        self.assertIn("1 pozycji = 0 (ZERO_SKUS)", log)
        self.assertIn("KONTROLA po zapisie: OK", log)

    def test_scheduled_run_keeps_manual_value(self):
        shop = dict(SATINS, **{"16": {"sku": "GE20406SATIN", "q": 5}})  # Swiat ustawil recznie 5
        api, st = fake_api(shop)
        rc, log = self.run_robot(conf(apply=True, skip=["GE20604SATIN", "GE20406SATIN"]), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["16"]["q"], 5)
        self.assertEqual(st["p"]["14"]["q"], 0)
        self.assertNotIn("16", [x[0] for p in updates(st) for x in p["products"]])

    def test_zero_is_exact_sku(self):
        api, st = fake_api(SATINS)
        rc, log = self.run_robot(conf(apply=True, skip=[], zero={"GE20604"}), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["12"]["q"], 0)                 # dokladnie GE20604
        self.assertEqual(st["p"]["14"]["q"], 100)               # GE20604SATIN to inne SKU -> 100

    def test_zero_dry_run_writes_nothing(self):
        api, st = fake_api(SATINS)
        rc, log = self.run_robot(conf(skip=[], zero={"GE20406SATIN"}), api)
        self.assertEqual(rc, 0)
        self.assertEqual(updates(st), [])
        self.assertIn("ZERO: GE20406SATIN: 100 -> 0", log)

    def test_zero_guard(self):
        api, st = fake_api(SATINS)
        rc, log = self.run_robot(conf(apply=True, zero={f"X{i}" for i in range(11)}), api)
        self.assertEqual(rc, 1)
        self.assertIn("STOP: ZERO_SKUS", log)
        self.assertEqual(updates(st), [])

    def test_zero_control_fails_if_shop_ignores(self):
        api, st = fake_api(SATINS, ignore_writes=True)
        rc, log = self.run_robot(conf(apply=True, skip=[], zero={"GE20406SATIN"}, only={"GE20406SATIN"}), api)
        self.assertEqual(rc, 1)
        self.assertIn("KONTROLA: BLAD", log)


def with_base(shop_api, cards, variants=None, bundles=(), inventories=None):
    """Katalog Base: cards {pid: (sku, stan)}, variants {pid_rodzica: {vid: (sku, stan)}}."""
    inv = inventories if inventories is not None else [{"inventory_id": 6095, "warehouses": ["bl_18177"]}]
    variants = variants or {}

    def api(method, params):
        first = params.get("page", 1) == 1
        if method == "getInventories":
            return {"status": "SUCCESS", "inventories": inv}
        if method == "getInventoryProductsList":
            prods = {pid: {"id": pid, "sku": sku} for pid, (sku, _) in cards.items()}
            prods.update({pid: {"id": pid, "sku": "RODZIC" + pid} for pid in variants})
            return {"status": "SUCCESS", "products": prods if first else {}}
        if method == "getInventoryProductsStock":
            prods = {pid: {"product_id": pid, "stock": {"bl_18177": q}, "variants": []} for pid, (_, q) in cards.items()}
            prods.update({pid: {"product_id": pid, "stock": {"bl_18177": 0},
                                "variants": {vid: {"bl_18177": q} for vid, (_, q) in vs.items()}}
                          for pid, vs in variants.items()})
            return {"status": "SUCCESS", "products": prods if first else {}}
        if method == "getInventoryProductsData":
            out = {}
            for pid in params["products"]:
                pid = str(pid)
                out[pid] = {"is_bundle": pid in bundles,
                            "variants": {vid: {"sku": sku} for vid, (sku, _) in variants.get(pid, {}).items()}}
            return {"status": "SUCCESS", "products": out}
        return shop_api(method, params)
    return api


SATIN_NOW = dict(SATINS, **{"16": {"sku": "GE20406SATIN", "q": 0}})   # jak w sklepach 10.12 20:20
BOTH = {"GE20604SATIN", "GE20406SATIN"}


class GoldSatinMirror(unittest.TestCase):
    """Swiat 10.12: zlote satyny w Shopify = prawdziwy stan magazynu (Base), reszta 100."""

    def run_robot(self, c, api):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = m.run(c, api)
        return rc, out.getvalue()

    def test_mirror_sets_real_stock_and_keeps_sku_without_card(self):
        shop, st = fake_api(SATIN_NOW)
        api = with_base(shop, {"900": ("GE20604SATIN", 3)})       # GE20406SATIN bez karty w Base
        rc, log = self.run_robot(conf(apply=True, skip=[], mirror=BOTH), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["14"]["q"], 3)                  # Fluger satyna = magazyn
        self.assertEqual(st["p"]["16"]["q"], 0)                  # Wertykal satyna bez karty - bez zmian, NIE 100
        self.assertEqual(st["p"]["17"]["q"], 100)                # inna satyna dalej 100
        self.assertIn("MIRROR: GE20604SATIN: 0 -> 3", log)
        self.assertIn("GE20406SATIN: brak karty w katalogu Base", log)
        self.assertIn("1 pozycji = stan magazynu (MIRROR)", log)
        self.assertIn("KONTROLA po zapisie: OK", log)

    def test_mirror_lowers_100_to_real_stock(self):
        shop, st = fake_api(dict(SATIN_NOW, **{"14": {"sku": "GE20604SATIN", "q": 100}}))
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH), with_base(shop, {"900": ("GE20604SATIN", 2)}))
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["14"]["q"], 2)

    def test_mirror_equal_writes_nothing(self):
        shop, st = fake_api(SATIN_NOW)
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH, only={"GE20604SATIN"}),
                                 with_base(shop, {"900": ("GE20604SATIN", 0)}))
        self.assertEqual(rc, 0, log)
        self.assertEqual(updates(st), [])
        self.assertIn("juz zgodne z magazynem: 1", log)

    def test_mirror_variant_sku(self):
        shop, st = fake_api(SATIN_NOW)
        api = with_base(shop, {"900": ("GE20604SATIN", 0)}, variants={"800": {"801": ("GE20406SATIN", 4)}})
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH, only={"GE20406SATIN"}), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["16"]["q"], 4)

    def test_mirror_ambiguous_cards_not_touched(self):
        shop, st = fake_api(SATIN_NOW)
        api = with_base(shop, {"900": ("GE20604SATIN", 1), "901": ("GE20604SATIN", 5)})
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH, only={"GE20604SATIN"}), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(updates(st), [])
        self.assertIn("kilka kart z roznym stanem", log)

    def test_mirror_ignores_bundle_card(self):
        shop, st = fake_api(SATIN_NOW)
        api = with_base(shop, {"900": ("GE20604SATIN", 3), "901": ("GE20604SATIN", 9)}, bundles={"901"})
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH, only={"GE20604SATIN"}), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(st["p"]["14"]["q"], 3)

    def test_mirror_control_is_exact(self):
        shop, st = fake_api(SATIN_NOW, ignore_writes=True)
        rc, log = self.run_robot(conf(apply=True, mirror=BOTH, only={"GE20604SATIN"}),
                                 with_base(shop, {"900": ("GE20604SATIN", 3)}))
        self.assertEqual(rc, 1)
        self.assertIn("KONTROLA: BLAD", log)

    def test_mirror_needs_single_catalog(self):
        shop, st = fake_api(SATIN_NOW)
        api = with_base(shop, {"900": ("GE20604SATIN", 3)},
                        inventories=[{"inventory_id": 1, "warehouses": ["a"]}, {"inventory_id": 2, "warehouses": ["b"]}])
        rc, log = self.run_robot(conf(apply=True, skip=[], mirror=BOTH, only=BOTH), api)
        self.assertEqual(rc, 0, log)
        self.assertEqual(updates(st), [])                         # bez stanu z Base - nic, tez nie 100
        self.assertIn("oczekiwano 1 katalogu Base", log)

    def test_mirror_guard(self):
        shop, st = fake_api(SATIN_NOW)
        rc, log = self.run_robot(conf(apply=True, mirror={f"X{i}" for i in range(11)}), with_base(shop, {}))
        self.assertEqual(rc, 1)
        self.assertIn("STOP: MIRROR_SKUS", log)
        self.assertEqual(updates(st), [])

    def test_cfg_default_mirror_and_switch_off(self):
        keep = os.environ.pop("MIRROR_SKUS", None)
        try:
            self.assertEqual(m.cfg()["mirror"], BOTH)
            os.environ["MIRROR_SKUS"] = "-"
            self.assertEqual(m.cfg()["mirror"], {"-"})               # "-" = nic nie pasuje
        finally:
            os.environ.pop("MIRROR_SKUS", None)
            if keep is not None:
                os.environ["MIRROR_SKUS"] = keep


if __name__ == "__main__":
    unittest.main()
