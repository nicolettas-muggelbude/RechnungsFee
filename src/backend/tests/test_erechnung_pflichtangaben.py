"""
Issue #663 Stufe 1: Beim Import einer E-Rechnung die Pflichtangaben für den Vorsteuerabzug
(§ 14 Abs. 4 UStG) prüfen und Rechenfehler melden. Vollständige E-Rechnung → kein Hinweis.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from lxml import etree
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_rechnung, finalisiere_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.erechnung_pflichtangaben import empfaenger_passt
from utils.rechnungs_parser import analysiere_datei
from utils.zugferd import generate_zugferd_xml

UNT = {
    "firmenname": "Lieferant GmbH", "strasse": "Weg", "hausnummer": "1", "plz": "12345", "ort": "Ort",
    "land": "DE", "ust_idnr": "DE123456789", "steuernummer": "1/2/3", "email": "info@lieferant.example",
    "telefon": "0123 456789", "iban": "DE89370400440532013000", "ist_kleinunternehmer": False,
}
CII_NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
}


def _xml(netto="500", ust_satz="19", unt=None) -> bytes:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(Unternehmen(firmenname="Lieferant GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                       ist_kleinunternehmer=False))
    k = Kunde(firmenname="Kunde GmbH", kundennummer="K-1", strasse="Hauptstr.", hausnummer="5",
              plz="54321", ort="Stadt", land="DE")
    db.add(k)
    db.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), leistung_von=date(2026, 11, 30), kunde_id=k.id,
        positionen=[RechnungspositionCreate(beschreibung="Beratung", menge=Decimal("1"), netto=Decimal(netto),
                                            ust_satz=Decimal(ust_satz))]), db)
    finalisiere_rechnung(r.id, db)
    return generate_zugferd_xml(db.get(Rechnung, r.id), unt or UNT)


def _ohne(xml: bytes, *xpaths: str) -> bytes:
    root = etree.fromstring(xml)
    for xp in xpaths:
        for el in root.xpath(xp, namespaces=CII_NS):
            el.getparent().remove(el)
    return etree.tostring(root)


def _setze(xml: bytes, xpath: str, wert: str) -> bytes:
    root = etree.fromstring(xml)
    for el in root.xpath(xpath, namespaces=CII_NS):
        el.text = wert
    return etree.tostring(root)


def _hinweise(xml: bytes) -> list[str]:
    return [w for w in analysiere_datei("re.xml", xml).warnungen
            if "Pflichtangaben" in w or "passen nicht zusammen" in w]


def test_vollstaendige_e_rechnung_ohne_hinweis():
    assert _hinweise(_xml()) == []


def test_fehlende_pflichtangaben_gesammelt():
    xml = _ohne(_xml(),
                "//ram:BuyerTradeParty/ram:PostalTradeAddress",
                "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration",
                "//ram:ApplicableHeaderTradeDelivery/ram:ActualDeliverySupplyChainEvent",
                "//ram:BillingSpecifiedPeriod")
    (hinweis,) = _hinweise(xml)
    assert "deine Anschrift als Empfänger" in hinweis
    assert "Steuernummer oder USt-IdNr. des Lieferanten" in hinweis
    assert "Leistungsdatum oder Leistungszeitraum" in hinweis
    assert "Name des Lieferanten" not in hinweis


def test_rechenfehler_steuer():
    xml = _setze(_xml(), "//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax/ram:CalculatedAmount", "90.00")
    (hinweis,) = _hinweise(xml)
    assert "passen nicht zusammen" in hinweis
    assert "19 % auf 500,00 € ergibt 95,00 €, ausgewiesen sind 90,00 €" in hinweis


def test_kleinbetrag_braucht_weniger_angaben():
    xml = _ohne(_xml(netto="100"),
                "//ram:BuyerTradeParty",
                "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration",
                "//ram:ApplicableHeaderTradeDelivery/ram:ActualDeliverySupplyChainEvent",
                "//ram:BillingSpecifiedPeriod")
    assert _hinweise(xml) == []


def test_ohne_steuer_keine_pruefung():
    xml = _ohne(_xml(ust_satz="0"), "//ram:BuyerTradeParty", "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration")
    assert _hinweise(xml) == []


def test_ubl_unvollstaendig():
    ubl = b"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>R-7</cbc:ID>
  <cbc:IssueDate>2026-12-01</cbc:IssueDate>
  <cac:AccountingSupplierParty><cac:Party><cac:PartyName><cbc:Name>Lieferant GmbH</cbc:Name></cac:PartyName>
    <cac:PostalAddress><cbc:StreetName>Weg 1</cbc:StreetName><cbc:CityName>Ort</cbc:CityName></cac:PostalAddress></cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party><cac:PartyName><cbc:Name>Kunde GmbH</cbc:Name></cac:PartyName>
    <cac:PostalAddress><cbc:StreetName>Hauptstr. 5</cbc:StreetName><cbc:CityName>Stadt</cbc:CityName></cac:PostalAddress></cac:Party></cac:AccountingCustomerParty>
  <cac:Delivery><cbc:ActualDeliveryDate>2026-11-30</cbc:ActualDeliveryDate></cac:Delivery>
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">95.00</cbc:TaxAmount>
    <cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">500.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">95.00</cbc:TaxAmount>
      <cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
  <cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="EUR">500.00</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">500.00</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="EUR">595.00</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="EUR">595.00</cbc:PayableAmount></cac:LegalMonetaryTotal>
  <cac:InvoiceLine><cbc:ID>1</cbc:ID><cbc:InvoicedQuantity unitCode="C62">1</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">500.00</cbc:LineExtensionAmount>
    <cac:Item><cbc:Name>Beratung</cbc:Name><cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
  </cac:InvoiceLine>
</Invoice>"""
    (hinweis,) = _hinweise(ubl)
    assert hinweis.endswith("Pflichtangaben (§ 14 Abs. 4 UStG): Steuernummer oder USt-IdNr. des Lieferanten. "
                            "Bitte den Lieferanten um eine berichtigte Rechnung.")
    assert analysiere_datei("re.xml", ubl).empfaenger_name == "Kunde GmbH"


def test_empfaenger_abgleich():
    unt = SimpleNamespace(firmenname="Kunde GmbH", nachname="Muster")
    assert empfaenger_passt("Kunde GmbH", unt)
    assert empfaenger_passt("Kunde GmbH & Co. KG", unt)
    assert empfaenger_passt("Erika Muster", unt)
    assert not empfaenger_passt("Ganz Andere AG", unt)
    assert empfaenger_passt(None, unt)


# ── Hinweise aus dem Issue-Kommentar (zsqo): Profil, Gutschrift-Vorzeichen, UBL-Rechnungsnummer ──

def _alle(xml: bytes) -> list[str]:
    return analysiere_datei("re.xml", xml).warnungen


def test_profil_minimum_klar_benannt_statt_fehlender_positionen():
    xml = _ohne(_setze(_xml(), "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID",
                       "urn:factur-x.eu:1p0:minimum"), "//ram:IncludedSupplyChainTradeLineItem")
    w = _alle(xml)
    assert any("Profil MINIMUM" in x and "nicht als E-Rechnung" in x for x in w)
    assert not any("Pflichtangaben" in x for x in w)


def test_profil_basic_wl_auch_zugferd_kennung():
    xml = _setze(_xml(), "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", "urn:zugferd.de:2p0:basicwl")
    assert any("Profil BASIC WL" in x for x in _alle(xml))


def test_profil_minimum_bei_kleinbetrag_ohne_hinweis():
    xml = _setze(_xml(netto="100"), "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID",
                 "urn:factur-x.eu:1p0:minimum")
    assert not any("Profil MINIMUM" in x for x in _alle(xml))


def test_gutschrift_mit_negativen_betraegen():
    xml = _setze(_setze(_xml(), "//rsm:ExchangedDocument/ram:TypeCode", "381"),
                 "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:GrandTotalAmount", "-595.00")
    assert any("negative Beträge" in x for x in _alle(xml))
    positiv = _setze(_xml(), "//rsm:ExchangedDocument/ram:TypeCode", "381")
    assert not any("negative Beträge" in x for x in _alle(positiv))


def test_ubl_rechnungsnummer_nur_aus_dem_kopf():
    ubl = b"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cac:OrderReference><cbc:ID>BESTELLUNG-99</cbc:ID></cac:OrderReference>
  <cbc:ID>R-7</cbc:ID>
  <cbc:IssueDate>2026-12-01</cbc:IssueDate>
  <cac:LegalMonetaryTotal><cbc:PayableAmount currencyID="EUR">595.00</cbc:PayableAmount></cac:LegalMonetaryTotal>
</Invoice>"""
    assert analysiere_datei("re.xml", ubl).felder["externe_belegnr"] == "R-7"


# ── Leistungsdatum/-zeitraum aus der E-Rechnung übernehmen (Fund beim Test der Dateien von zsqo) ──

def _felder(xml: bytes) -> dict:
    return analysiere_datei("re.xml", xml).felder


def test_cii_lieferdatum_wird_uebernommen():
    xml = _ohne(_xml(), "//ram:BillingSpecifiedPeriod")      # Rechnung mit leistung_von 30.11.2026
    f = _felder(xml)
    assert f["leistung_von"] == "2026-11-30" and "leistung_bis" not in f


def test_cii_leistungszeitraum_hat_vorrang():
    xml = etree.fromstring(_ohne(_xml(), "//ram:BillingSpecifiedPeriod"))
    abr = xml.xpath("//ram:ApplicableHeaderTradeSettlement", namespaces=CII_NS)[0]
    ns = "{urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100}"
    udt = "{urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100}"
    periode = etree.SubElement(abr, ns + "BillingSpecifiedPeriod")
    for name, wert in (("StartDateTime", "20270101"), ("EndDateTime", "20270131")):
        d = etree.SubElement(etree.SubElement(periode, ns + name), udt + "DateTimeString", format="102")
        d.text = wert
    f = _felder(etree.tostring(xml))
    assert (f["leistung_von"], f["leistung_bis"]) == ("2027-01-01", "2027-01-31")


def test_ubl_leistungszeitraum_und_ohne_angabe():
    kopf = b"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>R-8</cbc:ID><cbc:IssueDate>2027-02-03</cbc:IssueDate>"""
    fuss = b"""<cac:LegalMonetaryTotal><cbc:PayableAmount currencyID="EUR">10.00</cbc:PayableAmount></cac:LegalMonetaryTotal></Invoice>"""
    mit = kopf + b"<cac:InvoicePeriod><cbc:StartDate>2027-01-01</cbc:StartDate><cbc:EndDate>2027-01-31</cbc:EndDate></cac:InvoicePeriod>" + fuss
    f = _felder(mit)
    assert (f["leistung_von"], f["leistung_bis"]) == ("2027-01-01", "2027-01-31")
    ohne = _felder(kopf + fuss)
    assert "leistung_von" not in ohne and "leistung_bis" not in ohne
