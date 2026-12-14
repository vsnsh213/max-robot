#!/usr/bin/env python3
"""Dry 14.12 (5): FS zamowienia 85824059 po zmianie odbiorcy - TYLKO ODCZYT (get*).
W logu bez danych osobowych: tylko numer FS, waluta, stawki, flagi tak/nie (czy w PDF jest notatka robota, adres magazynu Pigu, kraj LV, 21 %)."""
import base64, io, json, os, subprocess, sys, urllib.parse, urllib.request

TOKEN = os.environ["BLT"]
def call(method, params):
    if not method.startswith("get"):
        raise RuntimeError("zablokowano zapis: " + method)
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": TOKEN})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())

OID = 85824059
inv = call("getInvoices", {"order_id": OID, "get_external_invoices": True})
print("status:", inv.get("status"), "| faktur:", len(inv.get("invoices", [])))
for i in inv.get("invoices", []):
    rates = sorted({str(p.get("tax_rate")) for p in i.get("items", [])})
    print("faktura:", i.get("number"), "| typ:", i.get("type"), "| waluta:", i.get("currency"), "| stawki:", rates,
          "| zewn.:", i.get("external_invoice_number") or i.get("external_id") or "-",
          "| kraj nabywcy:", i.get("invoice_country_code") or i.get("invoice_country") or "?")
    f = call("getInvoiceFile", {"invoice_id": i["invoice_id"], "get_external": True})
    if f.get("status") != "SUCCESS":
        print("  plik:", f.get("status"), f.get("error_code"), f.get("error_message")); continue
    raw = f.get("invoice", "")
    if raw.startswith("data:"):
        raw = raw[5:]
        if "," in raw[:80]:
            raw = raw.split(",", 1)[1]
    pdf = base64.b64decode(raw)
    open("/tmp/fs.pdf", "wb").write(pdf)
    t = ""
    try:
        r = subprocess.run(["pdftotext", "-layout", "/tmp/fs.pdf", "-"], capture_output=True, text=True)
        t = r.stdout if r.returncode == 0 else ""
    except FileNotFoundError:
        t = ""
    if not t:
        pr = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "--user", "pypdf"], capture_output=True, text=True)
        print("  pip:", pr.returncode, (pr.stderr or "")[-200:].replace("\n", " "))
        import site, importlib; sys.path.append(site.getusersitepackages()); importlib.invalidate_caches()
        from pypdf import PdfReader
        t = "\n".join((p.extract_text() or "") for p in PdfReader("/tmp/fs.pdf").pages)
    low = t.lower()
    print("  PDF bajtow:", len(pdf), "| znakow tekstu:", len(t))
    print("  notatka robota w PDF (robot VAT / Paczka posz):", ("robot vat" in low) or ("paczka posz" in low))
    print("  adres magazynu Pigu w PDF (Duchnice / PIGU.LT / Żytnia):", any(x in low for x in ("duchnice", "pigu.lt", "żytnia", "zytnia")))
    print("  Łotwa / Latvia / LV-1079 / Rīga w PDF:", any(x in low for x in ("łotwa", "lotwa", "latvia", "rīga", "riga")))
    print("  21 % w PDF:", any(x in t for x in ("21%", "21 %", "21,00 %", "21,00%")))
    print("  OSS w PDF:", "oss" in low, "| 'procedura' w PDF:", "procedur" in low)
print("koniec")
