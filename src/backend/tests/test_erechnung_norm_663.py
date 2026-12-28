"""Issue #663 Stufe 2: E-Rechnung beim Import gegen EN 16931 und XRechnung (KoSIT) prüfen –
lokal per Schematron (saxonche), Befunde als Hinweis, der Import läuft immer weiter."""
from test_erechnung_pflichtangaben import _ohne, _setze, _xml

from utils import erechnung_norm
from utils.rechnungs_parser import analysiere_datei

EN = "urn:cen.eu:en16931:2017"
XR = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PROFIL = "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID"
STEUER = "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount"


def _regeln(xml: bytes) -> set[str]:
    return {b.regel for b in erechnung_norm.pruefen(xml)}


def test_eigene_en16931_rechnung_ist_konform():
    assert _regeln(_setze(_xml(), PROFIL, EN)) == set()


def test_rechenfehler_wird_nach_norm_gemeldet_mit_deutschem_text():
    xml = _setze(_setze(_xml(), PROFIL, EN), STEUER, "90.00")
    befunde = erechnung_norm.pruefen(xml)
    assert {"BR-CO-14", "BR-CO-15"} <= {b.regel for b in befunde}
    (text,) = [h for h in erechnung_norm.hinweise(befunde)]
    assert "[BR-CO-14] Gesamtsteuer (BT-110) ≠ Summe der Steuer je Steuersatz" in text
    # im Import-Dialog erscheint der Hinweis, die Rechnung bleibt übernehmbar
    assert any("entspricht nicht der Norm" in w for w in analysiere_datei("re.xml", xml).warnungen)


def test_xrechnung_regeln_nur_bei_xrechnung_kennung():
    ohne_mail = _ohne(_xml(), "//ram:BuyerTradeParty/ram:URIUniversalCommunication")
    assert "PEPPOL-EN16931-R010" in _regeln(_setze(ohne_mail, PROFIL, XR))     # KoSIT: Käufer-Adresse BT-49
    assert "PEPPOL-EN16931-R010" not in _regeln(_setze(ohne_mail, PROFIL, EN))


def test_minimum_und_unbekanntes_profil_werden_nicht_geprueft():
    for profil in ("urn:factur-x.eu:1p0:minimum", "urn:factur-x.eu:1p0:basicwl", "urn:ferd:invoice:1.0:basic"):
        assert erechnung_norm.pruefen(_setze(_setze(_xml(), PROFIL, profil), STEUER, "90.00")) == []


def test_ubl_wird_gegen_en16931_geprueft():
    ubl = b"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>urn:cen.eu:en16931:2017</cbc:CustomizationID>
  <cbc:ID>R-9</cbc:ID><cbc:IssueDate>2027-01-05</cbc:IssueDate><cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>
</Invoice>"""
    regeln = _regeln(ubl)
    assert {"BR-06", "BR-07", "BR-16"} <= regeln          # Verkäufer, Käufer, Positionen fehlen


def test_fehler_der_pruefung_bricht_nicht_ab(monkeypatch):
    def kaputt(*a, **k):
        raise RuntimeError("saxonche fehlt")
    monkeypatch.setattr(erechnung_norm, "_ausfuehrbar", kaputt)
    assert erechnung_norm.pruefen(_setze(_setze(_xml(), PROFIL, EN), STEUER, "90.00")) == []
    assert erechnung_norm.pruefen(b"<kein xml") == []
