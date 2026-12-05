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


class EtapManualOnly(unittest.TestCase):
    """05.12: robot etap magazynu - tylko recznie, bez harmonogramu; domyslnie apply=0."""

    def test_manual_only(self):
        for wf in ("etap-magazynu.yml",):
            self.assertEqual(triggers(wf), {"workflow_dispatch"}, wf)

    def test_default_dry_run(self):
        for wf in ("etap-magazynu.yml",):
            txt = open(os.path.join(WF, wf), encoding="utf-8").read()
            self.assertIn("APPLY: ${{ inputs.apply || '0' }}", txt, wf)
            self.assertIn('default: "0"', txt, wf)


class StatusMagazynu(unittest.TestCase):
    """05.12: robot status magazynu - start recznie / z cron-job.org (bez schedule w GitHub); domyslnie apply=0."""

    def test_manual_only(self):
        self.assertEqual(triggers("status-magazynu.yml"), {"workflow_dispatch"})

    def test_default_dry_run_and_limits(self):
        txt = open(os.path.join(WF, "status-magazynu.yml"), encoding="utf-8").read()
        self.assertIn("APPLY: ${{ inputs.apply || '0' }}", txt)
        self.assertIn("PARTIAL: ${{ inputs.partial || '0' }}", txt)
        self.assertIn("run-name: \"Status magazynu apply=", txt)           # straznik rozroznia apply=0
        self.assertEqual(txt.count('default: "0"'), 2)                        # apply i partial
        self.assertIn("python3 status_magazynu.py", txt)


if __name__ == "__main__":
    unittest.main()
