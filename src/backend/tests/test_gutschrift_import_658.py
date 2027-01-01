"""
Issue #658: Gutschrift eines Lieferanten als E-Rechnung importieren. Die in der XML genannte
Eingangsrechnung (BT-25) wird gefunden, der Gutschrift-Entwurf übernimmt Positionen, Beträge,
Datum und Nummer aus der Datei, Kategorie und Steuerkennzeichen vom Original.
"""
import asyncio
import io
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api.rechnungen as modul
from api.rechnungen import analysiere_rechnung, create_rechnung, finalisiere_rechnung, gutschrift_importieren
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kategorie, Lieferant, Rechnung, Unternehmen


def _xml(bezug="RE-42", nr="CN-1", zeilen=(("Retoure", "2", "10.00", "19"),), ust="1.90", brutto="11.90", netto="10.00"):
    ref = (f"<cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>{bezug}</cbc:ID>"
           "</cac:InvoiceDocumentReference></cac:BillingReference>") if bezug else ""
    pos = "".join(f"""<cac:CreditNoteLine><cbc:ID>{i}</cbc:ID>
      <cbc:CreditedQuantity unitCode="C62">{m}</cbc:CreditedQuantity>
      <cbc:LineExtensionAmount currencyID="EUR">{n}</cbc:LineExtensionAmount>
      <cac:Item><cbc:Name>{t}</cbc:Name><cac:ClassifiedTaxCategory><cbc:Percent>{s}</cbc:Percent></cac:ClassifiedTaxCategory></cac:Item>
    </cac:CreditNoteLine>""" for i, (t, m, n, s) in enumerate(zeilen, 1))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<CreditNote xmlns="urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ID>{nr}</cbc:ID><cbc:IssueDate>2026-12-01</cbc:IssueDate>
  <cbc:CreditNoteTypeCode>381</cbc:CreditNoteTypeCode>{ref}
  <cac:AccountingSupplierParty><cac:Party><cac:PartyName><cbc:Name>Lieferant GmbH</cbc:Name></cac:PartyName></cac:Party></cac:AccountingSupplierParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">{ust}</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal><cbc:TaxExclusiveAmount currencyID="EUR">{netto}</cbc:TaxExclusiveAmount>
    <cbc:PayableAmount currencyID="EUR">{brutto}</cbc:PayableAmount></cac:LegalMonetaryTotal>
  {pos}</CreditNote>""".encode()


def _datei(inhalt: bytes) -> UploadFile:
    return UploadFile(io.BytesIO(inhalt), filename="gs.xml")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(modul, "TEMP_DIR", tmp_path)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Ich", strasse="Weg", hausnummer="1", plz="12345", ort="Ort"))
    s.add(Lieferant(firmenname="Lieferant GmbH"))
    s.add(Lieferant(firmenname="Andere Firma AG"))
    for name, konto in (("Büro", "4930"), ("Ware", "3200")):
        s.add(Kategorie(name=name, kontenart="Aufwand", konto_skr03=konto, konto_skr04="6815",
                        vorsteuer_prozent=100, ust_satz_standard=19))
    s.add(Kategorie(name="EU-Dienst", kontenart="Aufwand", konto_skr03="3123", konto_skr04="5923",
                    vorsteuer_prozent=100, ust_satz_standard=19, ust_sonderfall="13b_abs1"))
    s.commit()
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter_by(name=name).one().id


def _eingang(db, nr="RE-42", lieferant="Lieferant GmbH", positionen=None, final=True):
    lief = db.query(Lieferant).filter_by(firmenname=lieferant).one()
    positionen = positionen or [("5 Stück × Retoure", "20", "19", "Büro"), ("Etwas anderes", "80", "19", "Ware")]
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=date(2026, 11, 1), lieferant_id=lief.id, externe_belegnr=nr,
        positionen=[RechnungspositionCreate(beschreibung=t, netto=Decimal(n), ust_satz=Decimal(s), kategorie_id=_kat(db, k))
                    for t, n, s, k in positionen]), db)
    if final:
        finalisiere_rechnung(r.id, db)
    return r.id


def _analyse(db, xml):
    return asyncio.run(analysiere_rechnung(_datei(xml), db))


def test_genannte_rechnung_wird_gefunden(db):
    rid = _eingang(db, "re 42")  # Schreibweise egal
    _eingang(db, "RE-43")
    _eingang(db, "RE-42", "Andere Firma AG")
    res = _analyse(db, _xml())
    assert [(z.id, z.treffer) for z in res.gutschrift_ziele] == [(rid, True)]
    assert res.gutschrift_ziele[0].restbetrag == Decimal("119.00")
    assert res.warnungen[0] == "Diese E-Rechnung ist eine Gutschrift zu Rechnung RE-42."


def test_fuehrende_nullen(db):
    rid = _eingang(db, "RE-2026-0042")
    _eingang(db, "RE-2026-421")
    assert [(z.id, z.treffer) for z in _analyse(db, _xml("RE-2026-42")).gutschrift_ziele] == [(rid, True)]
    # Genaue Nummer geht vor, mehrere ungefähre Treffer bleiben eine Auswahl
    genau = _eingang(db, "RE-2026-042")
    assert [z.id for z in _analyse(db, _xml("RE-2026-042")).gutschrift_ziele] == [genau]
    ziele = _analyse(db, _xml("RE-2026-42")).gutschrift_ziele
    assert len(ziele) == 3 and not any(z.treffer for z in ziele)


def test_ohne_treffer_auswahl_des_lieferanten(db):
    rid = _eingang(db, "RE-1")
    _eingang(db, "RE-2", "Andere Firma AG")
    res = _analyse(db, _xml())
    assert [(z.id, z.treffer) for z in res.gutschrift_ziele] == [(rid, False)]
    assert "nicht erfasst" in res.warnungen[0]
    assert "nicht erfasst" not in _analyse(db, _xml(bezug=None)).warnungen[0]


def test_ohne_rechnung_bleibt_der_hinweis(db):
    res = _analyse(db, _xml())
    assert res.gutschrift_ziele == []
    assert "↩ Gutschrift" in res.warnungen[0]


def test_genannte_rechnung_ist_entwurf(db):
    _eingang(db, final=False)
    _eingang(db, "RE-1")
    res = _analyse(db, _xml())
    assert res.gutschrift_ziele == []
    assert "noch ein Entwurf" in res.warnungen[0]


def test_teilgutschrift_mit_daten_aus_der_datei(db):
    rid = _eingang(db)
    gs = gutschrift_importieren(rid, _datei(_xml()), db)
    assert (gs.dokument_typ, gs.typ, gs.ist_entwurf) == ("Gutschrift", "eingang", True)
    assert (gs.externe_belegnr, gs.datum) == ("CN-1", date(2026, 12, 1))
    assert (gs.netto_gesamt, gs.ust_gesamt, gs.brutto_gesamt) == (Decimal("-10.00"), Decimal("-1.90"), Decimal("-11.90"))
    pos = db.get(Rechnung, gs.id).positionen
    assert len(pos) == 1
    assert (pos[0].menge, pos[0].netto, pos[0].ust_betrag, pos[0].brutto) == (
        Decimal("-1"), Decimal("10"), Decimal("-1.90"), Decimal("-11.90"))
    assert pos[0].kategorie_id == _kat(db, "Büro")  # gleicher Text vor höchstem Betrag

    finalisiere_rechnung(gs.id, db)
    assert _analyse(db, _xml(nr="CN-2")).gutschrift_ziele[0].restbetrag == Decimal("107.10")


def test_negative_betraege_und_abzugszeile(db):
    rid = _eingang(db)
    gs = gutschrift_importieren(rid, _datei(_xml(
        zeilen=(("A", "1", "-20.00", "19"), ("B", "1", "10.00", "19")), netto="-10.00", ust="-1.90", brutto="-11.90")), db)
    assert gs.brutto_gesamt == Decimal("-11.90")
    assert [(p.menge, p.netto, p.brutto) for p in db.get(Rechnung, gs.id).positionen] == [
        (Decimal("-1"), Decimal("20"), Decimal("-23.80")), (Decimal("1"), Decimal("10"), Decimal("11.90"))]


def test_cent_rundung_des_lieferanten(db):
    rid = _eingang(db)
    z = tuple((f"P{i}", "1", "0.33", "19") for i in range(3))  # je 0,06 € = 0,18 €, auf die Summe 0,19 €
    gs = gutschrift_importieren(rid, _datei(_xml(zeilen=z, netto="0.99", ust="0.19", brutto="1.18")), db)
    summe = (gs.netto_gesamt, gs.ust_gesamt, gs.brutto_gesamt)
    assert summe[0] + summe[1] == summe[2] and summe[2] in (Decimal("-1.18"), Decimal("-1.17"))


def test_13b_steuer_nach_kategorie_des_originals(db):
    rid = _eingang(db, positionen=[("Hosting", "100", "0", "EU-Dienst")])
    gs = gutschrift_importieren(rid, _datei(_xml(zeilen=(("Hosting", "1", "10.00", "0"),), ust="0.00", brutto="10.00")), db)
    assert (gs.netto_gesamt, gs.ust_gesamt, gs.brutto_gesamt) == (Decimal("-10.00"), Decimal("0.00"), Decimal("-10.00"))
    pos = db.get(Rechnung, gs.id).positionen[0]
    assert (pos.ust_satz, pos.ust_betrag) == (Decimal("19"), Decimal("-1.90"))


def test_dieselbe_gutschrift_nicht_zweimal(db):
    rid = _eingang(db)
    gutschrift_importieren(rid, _datei(_xml()), db)
    with pytest.raises(HTTPException) as e:
        gutschrift_importieren(rid, _datei(_xml()), db)
    assert e.value.status_code == 409 and "bereits erfasst" in e.value.detail


def test_zu_hohe_gutschrift_nicht_finalisierbar(db):
    rid = _eingang(db)
    gs = gutschrift_importieren(rid, _datei(_xml(zeilen=(("X", "1", "200.00", "19"),), netto="200.00", ust="38.00", brutto="238.00")), db)
    with pytest.raises(HTTPException) as e:
        finalisiere_rechnung(gs.id, db)
    assert e.value.status_code == 409


def test_keine_gutschrift_und_entwurf_abgelehnt(db):
    with pytest.raises(HTTPException) as e:
        gutschrift_importieren(_eingang(db), _datei(b"<x/>"), db)
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        gutschrift_importieren(_eingang(db, "RE-9", final=False), _datei(_xml()), db)
    assert e.value.status_code == 409
