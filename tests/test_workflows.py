"""Pliki workflow: kto i kiedy moze zapisywac stany w Base (bez sieci)."""
import os, re, unittest

WF = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")


def triggers(name):
    """Klucze z sekcji on: (najwyzszy poziom wciecia 2 spacje)."""
    txt = open(os.path.join(WF, name), encoding="utf-8").read()
    block = re.search(r"^on:\n((?:[ \t]+.*\n|\n)*)", txt, re.M).group(1)
    return set(re.findall(r"^  ([a-z_]+):", block, re.M))


class StockWorkflows(unittest.TestCase):
    def test_keep_stock_manual_only(self):
        self.assertEqual(triggers("keep-stock.yml"), {"workflow_dispatch"})

    def test_w2s_stock_manual_only(self):
        self.assertEqual(triggers("w2s-stock.yml"), {"workflow_dispatch"})   # start tylko z cron-job.org

    def test_trigger_parser_sees_schedule(self):
        # kontrola samego testu: plik z harmonogramem musi byc wykryty
        self.assertIn("schedule", triggers("fix-vat.yml"))


class StatusVars(unittest.TestCase):
    """05.12: statusy z vars repozytorium, domyslnie jak dotad (37715 i pusto) - zachowanie bez zmian."""

    def env_line(self, name, key):
        txt = open(os.path.join(WF, name), encoding="utf-8").read()
        m = re.search(rf"^\s+{key}: (.+)$", txt, re.M)
        self.assertIsNotNone(m, f"{name}: brak {key}")
        return m.group(1).strip()

    def test_invoices_status_ids_from_vars(self):
        for wf in ("invoices-mirakl.yml", "invoices-kaufland.yml"):
            self.assertEqual(self.env_line(wf, "STATUS_IDS"), "${{ vars.STATUS_IDS || '37715' }}")

    def test_batch_allowed_from_vars(self):
        self.assertEqual(self.env_line("invoice-batch.yml", "ALLOWED_STATUS_IDS"), "${{ vars.ALLOWED_STATUS_IDS || '' }}")

    def test_defaults_match_code(self):
        import importlib, sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        os.environ.pop("STATUS_IDS", None)
        os.environ.pop("ALLOWED_STATUS_IDS", None)
        for mod in ("invoices_mirakl", "invoices_kaufland"):
            m = importlib.reload(importlib.import_module(mod))
            self.assertEqual(m.STATUS_IDS, [37715])
        import batch_invoice
        self.assertEqual(batch_invoice.allowed_statuses(), {37715})


if __name__ == "__main__":
    unittest.main()
