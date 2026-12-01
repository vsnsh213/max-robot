#!/usr/bin/env python3
"""Robot MAX: faktury PDF z Base -> Kaufland (Seller API v2). Wzor: invoices_mirakl.py.

Dla zamowien z Base ze zrodel Kaufland (kauflandde/cz/pl/sk), status STATUS_IDS (domyslnie Wyslane), DAYS dni:
  1. bierze PDF Optimy z Base (getInvoices + getInvoiceFile get_external=true); numer musi byc FS/nr/mm/rrrr,
  2. po external_order_id (id_order w Kaufland) sprawdza, czy w Kaufland jest juz faktura (GET /order-invoices),
  3. tylko przy APPLY=1 wysyla PDF (POST /order-invoices/{id_order}) i sprawdza, czy Kaufland go widzi.
Domyslnie dry-run (APPLY=0): nic nie wysyla, tylko raport.
Bezpieczniki: ONLY_ORDERS (lista ID z Base), SKIP_ORDERS, MAX_UPLOADS (domyslnie 1).
Podpis: HMAC-SHA256(secret, METHOD\\nURI\\nBODY\\nTIMESTAMP), hex; naglowki Shop-Client-Key/Timestamp/Signature.
"""
import os, re, sys, json, time, hmac, base64, hashlib, urllib.request, urllib.parse, urllib.error

BLT = os.environ.get("BLT", "")
APPLY = os.environ.get("APPLY") == "1"
MAX_UPLOADS = int(os.environ.get("MAX_UPLOADS", "1") or "1")
ONLY = {x.strip() for x in os.environ.get("ONLY_ORDERS", "").split(",") if x.strip()}
SKIP = {x.strip() for x in os.environ.get("SKIP_ORDERS", "").split(",") if x.strip()}
DAYS = int(os.environ.get("DAYS", "40") or "40")
STATUS_IDS = [int(x) for x in os.environ.get("STATUS_IDS", "37715").split(",") if x.strip()]
CLIENT_KEY = os.environ.get("KAUFLAND_CLIENT_KEY", "").strip()
SECRET_KEY = os.environ.get("KAUFLAND_SECRET_KEY", "").strip()
KL_BASE = "https://sellerapi.kaufland.com/v2"
USER_AGENT = "Inhouse_development"
SOURCES = ("kauflandde", "kauflandcz", "kauflandpl", "kauflandsk")
FS_RE = re.compile(r"^FS/\d+/\d{2}/\d{4}$")


def bl(method, params):
    data = urllib.parse.urlencode({"method": method, "parameters": json.dumps(params)}).encode()
    req = urllib.request.Request("https://api.baselinker.com/connector.php", data=data, headers={"X-BLToken": BLT})
    r = json.load(urllib.request.urlopen(req, timeout=90))
    if r.get("status") != "SUCCESS":
        raise RuntimeError(f"{method}: {r.get('error_code')} {r.get('error_message')}")
    return r


def sign(method, uri, body, ts, secret):
    msg = "\n".join([method.upper(), uri, body, str(ts)])
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def kl(path, method="GET", payload=None, query=None):
    uri = KL_BASE + path + ("?" + urllib.parse.urlencode(query) if query else "")
    body = json.dumps(payload) if payload is not None else ""
    ts = int(time.time())
    headers = {"Accept": "application/json", "Shop-Client-Key": CLIENT_KEY, "Shop-Timestamp": str(ts),
               "Shop-Signature": sign(method, uri, body, ts, SECRET_KEY), "User-Agent": USER_AGENT}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(uri, data=body.encode() if body else None, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")[:300]


def kaufland_invoices():
    """{id_order: [original_name, ...]} - wszystkie faktury sprzedawcy (API nie filtruje po id_order)."""
    out, offset, limit = {}, 0, 100
    while True:
        st, js = kl("/order-invoices", query={"limit": limit, "offset": offset})
        if st != 200 or not isinstance(js, dict):
            raise RuntimeError(f"GET /order-invoices blad {st}: {str(js)[:200]}")
        data = js.get("data") or []
        for i in data:
            out.setdefault(str(i.get("id_order")), []).append(i.get("original_name") or str(i.get("id_invoice")))
        total = (js.get("pagination") or {}).get("total", 0)
        offset += len(data)
        if not data or offset >= total:
            return out


def orders_from_base():
    since = int(time.time()) - DAYS * 86400
    out = {}
    for sid in STATUS_IDS:
        frm = since
        while True:
            r = bl("getOrders", {"status_id": sid, "date_confirmed_from": frm, "get_unconfirmed_orders": False})
            batch = r.get("orders", [])
            new = [o for o in batch if o["order_id"] not in out]
            for o in batch:
                out[o["order_id"]] = o
            if len(batch) < 100:
                break
            nf = max(int(o["date_confirmed"]) for o in batch)
            frm = nf if new and nf > frm else nf + 1
    return list(out.values())


def is_kaufland(o):
    return str(o.get("order_source", "")).lower() in SOURCES


def invoice_number_problem(num, o):
    """Tylko FS Optimy. Pole 2 porownujemy tylko, gdy jest w nim FS (Kaufland wpisuje tam 'fulfilled_by_merchant')."""
    if not FS_RE.match(num or ""):
        return f"numer '{num}' to nie FS Optimy - nie wysylam"
    pole2 = (o.get("extra_field_2") or "").strip()
    if FS_RE.match(pole2) and pole2 != num:
        return f"numer PDF {num} != Pole dodatkowe 2 '{pole2}' - nie wysylam"
    return ""


def invoice_pdf(order_id):
    inv = bl("getInvoices", {"order_id": order_id, "get_external_invoices": True}).get("invoices", [])
    if not inv:
        return None, None, "brak faktury w Base"
    inv = sorted(inv, key=lambda i: i.get("date_add", 0))[-1]
    f = bl("getInvoiceFile", {"invoice_id": inv["invoice_id"], "get_external": True})
    b64 = f.get("invoice", "")
    if b64.startswith("data:"):
        b64 = b64[5:]
        if "," in b64[:100]:
            b64 = b64.split(",", 1)[1]
    pdf = base64.b64decode(b64) if b64 else b""
    num = f.get("invoice_number") or inv.get("external_invoice_number") or inv.get("number") or str(inv["invoice_id"])
    if not pdf.startswith(b"%PDF"):
        return None, num, "plik z Base to nie PDF (brak PDF Optimy)"
    return pdf, num, ""


def upload(ext, pdf, fname):
    payload = {"original_name": fname, "mime_type": "application/pdf", "data": base64.b64encode(pdf).decode()}
    return kl(f"/order-invoices/{urllib.parse.quote(ext)}", "POST", payload)


def main():
    print(f"Tryb: {'ZAPIS' if APPLY else 'DRY-RUN (nic nie wysylam)'}; MAX_UPLOADS={MAX_UPLOADS}; "
          f"ONLY={sorted(ONLY) or '-'}; SKIP={sorted(SKIP) or '-'}")
    have_keys = bool(CLIENT_KEY and SECRET_KEY)
    if not have_keys:
        if APPLY:
            print("STOP: brak KAUFLAND_CLIENT_KEY / KAUFLAND_SECRET_KEY"); return 1
        print("BRAK KLUCZY Kaufland - sprawdzam tylko strone Base, bez sprawdzenia faktur w Kaufland")
    kinv = None
    if have_keys:
        try:
            kinv = kaufland_invoices()
            print(f"Kaufland: polaczenie OK; zamowien z faktura w Kaufland: {len(kinv)}")
        except Exception as e:
            print(f"STOP: Kaufland {e}"); return 1
    orders = [o for o in orders_from_base() if is_kaufland(o)]
    print(f"Zamowien Kaufland w Base ({DAYS} dni, statusy {STATUS_IDS}): {len(orders)}")
    stats = {"juz_jest": 0, "do_wyslania": 0, "bez_pdf": 0, "zly_numer": 0, "nie_sprawdzono": 0, "wyslano": 0, "inne": 0}
    for o in sorted(orders, key=lambda x: x["date_confirmed"]):
        oid = str(o["order_id"])
        if ONLY and oid not in ONLY:
            continue
        src = o.get("order_source")
        ext = (o.get("external_order_id") or "").strip()
        tag = f"[{src}] Base {oid} / {ext or '?'}"  # bez nazwisk i adresow: logi repo sa publiczne
        if oid in SKIP:
            print(f"{tag}: na liscie SKIP_ORDERS - pomijam"); stats["inne"] += 1; continue
        if not ext:
            print(f"{tag}: brak numeru Kaufland - pomijam"); stats["inne"] += 1; continue
        if kinv is not None and ext in kinv:
            print(f"{tag}: faktura juz jest w Kaufland {kinv[ext]} - pomijam"); stats["juz_jest"] += 1; continue
        try:
            pdf, num, err = invoice_pdf(o["order_id"])
        except Exception as e:
            print(f"{tag}: blad pobrania faktury z Base: {e}"); stats["inne"] += 1; continue
        if not pdf:
            print(f"{tag}: {err} ({num or '-'})"); stats["bez_pdf"] += 1; continue
        bad = invoice_number_problem(num, o)
        if bad:
            print(f"{tag}: {bad}"); stats["zly_numer"] += 1; continue
        fname = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{num}.pdf")
        if kinv is None:
            print(f"{tag}: PDF {num} ({len(pdf)} B) jest; w Kaufland NIE SPRAWDZONO (brak kluczy)")
            stats["nie_sprawdzono"] += 1; continue
        if not APPLY:
            print(f"{tag}: DO WYSLANIA {num} ({len(pdf)} B)"); stats["do_wyslania"] += 1; continue
        if stats["wyslano"] >= MAX_UPLOADS:
            print(f"{tag}: limit MAX_UPLOADS - zostawiam na pozniej"); stats["do_wyslania"] += 1; continue
        st, js = upload(ext, pdf, fname)
        inv_id = (js.get("data") or {}).get("id_invoice") if isinstance(js, dict) else None
        ok = False
        if st in (200, 201) and inv_id:
            st2, js2 = kl(f"/order-invoices/{urllib.parse.quote(ext)}/{inv_id}")
            ok = st2 == 200 and str((js2.get("data") or {}).get("id_order")) == ext if isinstance(js2, dict) else False
        print(f"{tag}: WYSLANO {num} -> HTTP {st}; sprawdzenie: {'OK' if ok else 'BRAK'}"
              + ("" if ok else f" {str(js)[:200]}"))
        stats["wyslano"] += 1
        if not ok:
            print("STOP: wysylka niepotwierdzona"); return 1
    print("Podsumowanie: " + ", ".join(f"{k}={v}" for k, v in stats.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
