"""
Import einer E-Rechnung, die eine Gutschrift ist: CII mit Art 381 wurde als normale
Eingangsrechnung mit positivem Betrag übernommen (also als zu zahlende Rechnung), eine
UBL-Gutschrift (Root CreditNote) gar nicht erkannt. Jetzt erkennt der Import beide, meldet sie
als Gutschrift mit Hinweis und bietet keine Übernahme als Rechnung an.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_gutschrift, create_rechnung, finalisiere_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.rechnungs_parser import analysiere_datei
from utils.zugferd import generate_zugferd_xml

UNT = {
    "firmenname": "Lieferant GmbH", "strasse": "Weg", "hausnummer": "1", "plz": "12345", "ort": "Ort",
    "land": "DE", "ust_idnr": "DE123456789", "steuernummer": "1/2/3", "email": "info@lieferant.example",
    "telefon": "0123 456789", "iban": "DE89370400440532013000", "ist_kleinunternehmer": False,
}

UBL_CREDITNOTE = b"""<?xml version="1.0" encoding="UTF-8"?>
<CreditNote xmlns="urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>CN-1</cbc:ID>
  <cbc:IssueDate>2026-12-01</cbc:IssueDate>
  <cbc:CreditNoteTypeCode>381</cbc:CreditNoteTypeCode>
  <cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>RE-42</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>
  <cac:AccountingSupplierParty><cac:Party><cac:PartyName><cbc:Name>Lieferant GmbH</cbc:Name></cac:PartyName></cac:Party></cac:AccountingSupplierParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">1.90</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:TaxExclusiveAmount currencyID="EUR">10.00</cbc:TaxExclusiveAmount>
    <cbc:PayableAmount currencyID="EUR">11.90</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:CreditNoteLine>
    <cbc:ID>1</cbc:ID>
    <cbc:CreditedQuantity unitCode="C62">2</cbc:CreditedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">10.00</cbc:LineExtensionAmount>
    <cac:Item><cbc:Name>Retoure</cbc:Name><cac:ClassifiedTaxCategory><cbc:Percent>19</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
  </cac:CreditNoteLine>
</CreditNote>"""


def _eigene_xml(gutschrift: bool) -> bytes:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(Unternehmen(firmenname="Lieferant GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                       ist_kleinunternehmer=False))
    k = Kunde(firmenname="Kunde GmbH", kundennummer="K-1")
    db.add(k)
    db.commit()
    r = create_rechnung(RechnungCreate(typ="ausgang", datum=date(2026, 12, 1), kunde_id=k.id, positionen=[
        RechnungspositionCreate(beschreibung="Ware", menge=Decimal("2"), netto=Decimal("5"), ust_satz=Decimal("19"))]), db)
    finalisiere_rechnung(r.id, db)
    ziel = r.id
    if gutschrift:
        gs = create_gutschrift(r.id, db)
        finalisiere_rechnung(gs.id, db)
        ziel = gs.id
    return generate_zugferd_xml(db.get(Rechnung, ziel), UNT), db.get(Rechnung, r.id).rechnungsnummer


def test_cii_gutschrift_erkannt():
    xml, original_nr = _eigene_xml(gutschrift=True)
    e = analysiere_datei("gs.xml", xml)
    assert e.ist_gutschrift
    assert f"Gutschrift zu Rechnung {original_nr}" in e.warnungen[0]


def test_cii_rechnung_unveraendert():
    xml, _ = _eigene_xml(gutschrift=False)
    e = analysiere_datei("re.xml", xml)
    assert not e.ist_gutschrift
    assert not any("Gutschrift" in w for w in e.warnungen)


def test_ubl_creditnote_erkannt_und_gelesen():
    e = analysiere_datei("cn.xml", UBL_CREDITNOTE)
    assert e.format == "xrechnung"  # vorher: „Unbekanntes XML-Root-Element“
    assert e.ist_gutschrift
    assert "Gutschrift zu Rechnung RE-42" in e.warnungen[0]
    assert e.felder["externe_belegnr"] == "CN-1"
    assert e.felder["gesamt_brutto"] == "11.90"
    assert len(e.positionen) == 1 and e.positionen[0].netto == "10.00"
    assert e.positionen[0].beschreibung.startswith("2 ")  # Menge aus CreditedQuantity
