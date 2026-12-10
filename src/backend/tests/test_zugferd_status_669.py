"""
Issue #669: „ZUGFeRD ✓“ in der Detailansicht hing nur am Schalter beim Kunden. Die PDF fiel aber
still auf eine normale PDF zurück, wenn Pflichtangaben im Unternehmen fehlten, und ein ohne XML
archiviertes Original wurde danach immer wieder ausgeliefert. `zugferd_status` meldet jetzt, ob
die XML tatsächlich drinsteckt, und sonst den Grund.
"""
import json
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api.rechnungen as rechnungen_mod
import utils.zugferd as zugferd_mod
from api.rechnungen import rechnung_als_pdf, zugferd_status
from database.connection import Base
from database.models import Kunde, Rechnung, Rechnungsposition, Unternehmen

UNT = dict(firmenname="Testfirma GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort",
           steuernummer="12/345/67890")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(rechnungen_mod, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(zugferd_mod, "APP_DATA_DIR", tmp_path)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(**UNT))
    session.commit()
    yield session
    session.close()


def _rechnung(db, *, zugferd_kunde=True, snapshot: dict | None = None) -> Rechnung:
    kunde = Kunde(firmenname="Musterkunde GmbH", strasse="Kundenweg", hausnummer="2", plz="54321",
                  ort="Kundenstadt", zugferd_aktiv=zugferd_kunde)
    db.add(kunde)
    db.commit()
    r = Rechnung(
        typ="ausgang", kunde_id=kunde.id, rechnungsnummer="RE-260001", datum=date(2026, 12, 1),
        dokument_typ="Rechnung", eingabemodus="netto", ist_entwurf=False,
        netto_gesamt=Decimal("100"), ust_gesamt=Decimal("19"), brutto_gesamt=Decimal("119"),
        absender_snapshot=json.dumps(snapshot) if snapshot is not None else None,
    )
    db.add(r)
    db.commit()
    db.add(Rechnungsposition(
        rechnung_id=r.id, position_nr=1, beschreibung="Leistung", menge=Decimal("1"), einheit="Stück",
        netto=Decimal("100"), ust_satz=Decimal("19"), ust_betrag=Decimal("19"), brutto=Decimal("119"),
    ))
    db.commit()
    db.refresh(r)
    return r


def _xml_im_pdf(db, r) -> bool:
    resp = rechnung_als_pdf(r.id, nur_ansehen=True, db=db)
    return "xrechnung.xml" in PdfReader(BytesIO(resp.body)).attachments


def test_vollstaendige_daten_ok_und_pdf_mit_xml(db):
    r = _rechnung(db)
    assert zugferd_status(r, db) == {"aktiv": True, "ok": True, "grund": None}
    assert _xml_im_pdf(db, r)


def test_kunde_ohne_zugferd_nicht_aktiv(db):
    assert zugferd_status(_rechnung(db, zugferd_kunde=False), db)["aktiv"] is False


def test_fehlende_steuernummer_im_snapshot_meldet_grund(db):
    r = _rechnung(db, snapshot={k: v for k, v in UNT.items() if k != "steuernummer"})
    status = zugferd_status(r, db)
    assert status["aktiv"] and not status["ok"]
    assert "Steuernummer oder USt-IdNr." in status["grund"]
    assert "festgeschrieben" in status["grund"]
    # genau der Fall, in dem die PDF bisher still ohne XML kam
    assert not _xml_im_pdf(db, r)


def test_original_ohne_xml_archiviert(db, tmp_path):
    r = _rechnung(db)
    from fpdf import FPDF
    pdf = FPDF(); pdf.add_page()
    (tmp_path / "uploads" / "rechnungen").mkdir(parents=True)
    (tmp_path / "uploads" / "rechnungen" / "RE-260001_1.pdf").write_bytes(bytes(pdf.output()))
    r.original_pdf_pfad = "uploads/rechnungen/RE-260001_1.pdf"
    db.commit()
    status = zugferd_status(r, db)
    assert not status["ok"] and "ohne E-Rechnung" in status["grund"]


def test_original_mit_xml_archiviert(db, tmp_path):
    r = _rechnung(db)
    resp = rechnung_als_pdf(r.id, nur_ansehen=False, db=db)  # archiviert das Original
    assert "xrechnung.xml" in PdfReader(BytesIO(resp.body)).attachments
    db.refresh(r)
    assert r.original_pdf_pfad
    assert zugferd_status(r, db)["ok"] is True
