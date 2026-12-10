"""
Issue #662: Eine gedruckte (archivierte), aber noch nicht bezahlte Ausgangsrechnung fehlte im
GoBD-Export, weil Belege nur über versiegelte Journalbuchungen gesucht wurden. Gleiches galt für
unbezahlte Eingangsrechnungen mit Beleg. Außerdem stand die Programmversion fest auf 0.1.
"""
import csv
import io
import zipfile
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import utils.gobd_export as gobd
from api.rechnungen import create_rechnung, finalisiere_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Beleg, Kunde, Rechnung, Unternehmen


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(gobd, "APP_DATA_DIR", tmp_path)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    s.add(Kunde(firmenname="Kunde GmbH", kundennummer="K-1"))
    s.commit()
    s.tmp_path = tmp_path
    yield s
    s.close()


def _rechnung(db, datum=date(2026, 3, 1), finalisieren=True):
    k = db.query(Kunde).first()
    r = create_rechnung(RechnungCreate(typ="ausgang", datum=datum, kunde_id=k.id, positionen=[
        RechnungspositionCreate(beschreibung="Ware", menge=Decimal("1"), netto=Decimal("10"),
                                ust_satz=Decimal("19"))]), db)
    if finalisieren:
        finalisiere_rechnung(r.id, db)
    return db.get(Rechnung, r.id)


def _archivieren(db, r):
    rel = f"uploads/rechnungen/{r.rechnungsnummer}_{r.id}.pdf"
    pfad = db.tmp_path / rel
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_bytes(b"%PDF-1.4 original")
    r.original_pdf_pfad = rel
    db.commit()


def _belege_csv(db, jahr=2026):
    daten, infos = gobd.export_belege_csv(db, jahr)
    zeilen = list(csv.reader(io.StringIO(daten.decode("utf-8-sig")), delimiter=";"))
    return zeilen[1:], infos


def test_unbezahlte_archivierte_ausgangsrechnung_im_export(db):
    r = _rechnung(db)
    _archivieren(db, r)

    zeilen, _ = _belege_csv(db)
    assert len(zeilen) == 1
    name = f"ausgangsrechnung_{r.id}_{r.rechnungsnummer}.pdf"
    assert zeilen[0][1] == name
    assert zeilen[0][6] == str(r.id)

    with zipfile.ZipFile(io.BytesIO(gobd.generate_gobd_zip(db, 2026))) as zf:
        assert zf.read(f"belege/{name}") == b"%PDF-1.4 original"


def test_nur_jahr_und_nur_finalisierte_rechnungen(db):
    _archivieren(db, _rechnung(db, datum=date(2025, 12, 31)))
    entwurf = _rechnung(db, finalisieren=False)
    entwurf.original_pdf_pfad = "uploads/rechnungen/x.pdf"
    db.commit()
    assert _belege_csv(db)[0] == []


def test_ohne_archiviertes_original_kein_eintrag(db):
    _rechnung(db)
    assert _belege_csv(db)[0] == []


def test_unbezahlte_eingangsrechnung_mit_beleg(db):
    beleg = Beleg(dateiname="belege/abc.pdf", original_name="Lieferant.pdf", mime_type="application/pdf",
                  dateigroesse=10, sha256="ab" * 32)
    db.add(beleg)
    db.flush()
    db.add(Rechnung(typ="eingang", dokument_typ="Rechnung", rechnungsnummer="ER-1", datum=date(2026, 5, 2),
                    netto_gesamt=Decimal("10"), ust_gesamt=Decimal("1.90"), brutto_gesamt=Decimal("11.90"),
                    ist_entwurf=False, beleg_id=beleg.id))
    db.commit()

    zeilen, infos = _belege_csv(db)
    assert [z[1] for z in zeilen] == ["Lieferant.pdf"]
    assert infos[0]["art"] == "beleg"


def test_version_im_index_und_ohne_builddatei_dev(db):
    with zipfile.ZipFile(io.BytesIO(gobd.generate_gobd_zip(db, 2026))) as zf:
        index = zf.read("index.xml").decode()
    assert "<Version>0.1</Version>" not in index
    assert "<Version>dev</Version>" in index
