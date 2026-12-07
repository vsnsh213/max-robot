"""Sprawdzenie nabywcy przed faktura FS (07.12.2026). Bez sieci; wynik bez danych osobowych (repo publiczne).

Po co: Optima wystawia FS z "Danych do faktury". Dwa bledy, ktore przechodzily dotad po cichu:
  NIP_W_DOSTAWIE  - firma z NIP wpisana tylko w adresie dostawy (albo w nazwisku), a w danych do faktury brak NIP
                    -> FS idzie na osobe prywatna; przy KSeF NIP-u nie da sie potem dopisac korekta danych,
                    trzeba korekty do zera i nowej FS.
  KURIER_JAKO_FIRMA - w danych do faktury jako firma wpisany kurier (np. "DPD" w recznym zamowieniu) -> FS na kuriera.
Takie zamowienie robot VAT zatrzymuje w bramce; po poprawieniu danych przepuszcza je sam przy nastepnym przebiegu.
"""
import re

NIP_RE = re.compile(r"\bNIP\b\s*[:.\-]?\s*(?:PL)?\s*((?:\d[\s\-]*){10})", re.I)
COURIERS = ("dpd", "inpost", "paczkomat", "dhl", "gls", "ups", "fedex", "poczta polska", "pocztex",
            "orlen paczka", "apaczka", "geis", "raben")
NAME_FIELDS = ("delivery_company", "invoice_company", "delivery_fullname", "invoice_fullname")

REASON_PL = {
    "NIP_W_DOSTAWIE": "firma z NIP tylko w adresie dostawy, w danych do faktury brak NIP",
    "KURIER_JAKO_FIRMA": "w danych do faktury jako firma wpisany kurier",
}
REASON_RU = {
    "NIP_W_DOSTAWIE": "в адресе доставки фирма с NIP, а в «Dane do faktury» NIP нет — перенести фирму и NIP "
                      "в «Dane do faktury» (если фактура нужна на частное лицо — убрать NIP из адреса)",
    "KURIER_JAKO_FIRMA": "в «Dane do faktury» вместо покупателя стоит курьер (DPD, InPost…) — исправить данные фактуры",
}


def nip_valid(digits):
    """Suma kontrolna polskiego NIP (10 cyfr)."""
    if len(digits) != 10 or not digits.isdigit():
        return False
    w = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    return sum(int(d) * k for d, k in zip(digits[:9], w)) % 11 == int(digits[9])


def nip_in_names(o):
    """Pierwszy poprawny NIP wpisany slowem 'NIP' w polach nazwy/firmy albo ''."""
    for f in NAME_FIELDS:
        for m in NIP_RE.finditer(str(o.get(f) or "")):
            d = re.sub(r"\D", "", m.group(1))
            if nip_valid(d):
                return d
    return ""


def _norm(s):
    return " ".join(re.sub(r"[^0-9a-ząćęłńóśźż]+", " ", str(s or "").lower()).split())


def doubt(o):
    """Kod powodu zatrzymania przed FS ('NIP_W_DOSTAWIE' / 'KURIER_JAKO_FIRMA') albo ''."""
    if not str(o.get("invoice_nip") or "").strip() and nip_in_names(o):
        return "NIP_W_DOSTAWIE"
    comp = _norm(o.get("invoice_company"))
    if comp and any(comp == c or comp.startswith(c + " ") for c in COURIERS):
        return "KURIER_JAKO_FIRMA"
    return ""
