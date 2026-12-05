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


class NiezafakturowaneManualOnly(unittest.TestCase):
    """05.12: zapasowa droga - tylko recznie, bez harmonogramu; domyslnie apply=0."""

    def test_manual_only_dry_run(self):
        self.assertEqual(triggers("niezafakturowane.yml"), {"workflow_dispatch"})
        txt = open(os.path.join(WF, "niezafakturowane.yml"), encoding="utf-8").read()
        self.assertIn("APPLY: ${{ inputs.apply || '0' }}", txt)
        self.assertIn('default: "0"', txt)
        self.assertIn("NIE WLACZAC", txt)


if __name__ == "__main__":
    unittest.main()
