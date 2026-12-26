"""Issue #635 (Markus): Konsolidierung „nie zusammenfassen“ (konsolidiert_ab_stufe = 0) - jede
Rechnung läuft ihre Mahnstufen einzeln; die Mahnung weist auf weitere angemahnte, offene Rechnungen
des Kunden hin."""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.mahnwesen import _get_or_create_einstellungen, erstellen, kunden_uebersicht, mahnung_pdf_bytes
from api.schemas import MahnungErstellenRequest
from database.connection import Base
from database.models import Kunde, Mahnstufe, Mahnung, Nummernkreis, Rechnung, Unternehmen

HEUTE = date.today()
D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
    s.add(Nummernkreis(bezeichnung="mahnung", typ="mahnung", format="MA-YY####", naechste_nr=1,
                       reset_jaehrlich=True, aktiv=True))
    s.add_all([
        Mahnstufe(stufe=1, bezeichnung="Zahlungserinnerung", mahngebuehr_aktiv=False,
                  tage_nach_faelligkeit=1, tage_nach_vorheriger=1),
        Mahnstufe(stufe=2, bezeichnung="1. Mahnung", mahngebuehr_aktiv=True, mahngebuehr_privat=D("5.00"),
                  mahngebuehr_gewerblich=D("5.00"), tage_nach_faelligkeit=1, tage_nach_vorheriger=1),
        Mahnstufe(stufe=3, bezeichnung="2. Mahnung", mahngebuehr_aktiv=False,
                  tage_nach_faelligkeit=1, tage_nach_vorheriger=1),
    ])
    s.add(Kunde(firmenname="Kunde GmbH"))
    s.commit()
    einst = _get_or_create_einstellungen(s)
    einst.konsolidiert_ab_stufe = 0
    s.commit()
    yield s
    s.close()


def _rechnung(db, nr, faellig_am) -> Rechnung:
    r = Rechnung(
        typ="ausgang", kunde_id=db.query(Kunde).one().id, rechnungsnummer=nr, dokument_typ="Rechnung",
        datum=faellig_am - timedelta(days=14), faellig_am=faellig_am,
        brutto_gesamt=D("119.00"), netto_gesamt=D("100.00"), ust_gesamt=D("19.00"),
        ist_entwurf=False, zahlungsstatus="offen", bezahlt_betrag=D("0.00"),
    )
    db.add(r)
    db.commit()
    return r


def _versenden(db, mahnung_id, tage_her=2):
    m = db.get(Mahnung, mahnung_id)
    m.status = "versendet"
    m.versendet_am = datetime.now() - timedelta(days=tage_her)
    db.commit()
    return m


def test_naechste_stufe_nur_fuer_die_eigene_rechnung(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    re2 = _rechnung(db, "RE-2", HEUTE - timedelta(days=2))
    _versenden(db, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=1), db).id)

    m = erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=2), db)

    assert m.rechnung_ids == [re1.id]
    db.refresh(re2)
    assert re2.mahnstufe_aktuell == 0


def test_uebersicht_je_rechnung_eigene_stufe(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    re2 = _rechnung(db, "RE-2", HEUTE - timedelta(days=2))
    _versenden(db, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=1), db).id)

    kunde = kunden_uebersicht(db)[0]
    stufen = {rm.rechnung_id: (rm.zahlungserinnerung_faellig, rm.faellige_stufe) for rm in kunde.rechnungen}
    assert stufen == {re1.id: (True, 2), re2.id: (True, 1)}
    assert kunde.aktionsfaellig is False


def test_gebuehr_bleibt_bei_ihrer_rechnung(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    re2 = _rechnung(db, "RE-2", HEUTE - timedelta(days=2))
    _versenden(db, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=2), db).id)

    m2 = erstellen(MahnungErstellenRequest(rechnung_ids=[re2.id], stufe=1), db)
    assert m2.mahngebuehr == D("0.00")

    m1 = erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=3), db)
    assert m1.uebernommene_gebuehr_vorperioden == D("5.00")


def test_hinweis_auf_weitere_angemahnte_rechnungen(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    re2 = _rechnung(db, "RE-2", HEUTE - timedelta(days=2))
    re3 = _rechnung(db, "RE-3", HEUTE - timedelta(days=1))  # nie gemahnt → mit Fälligkeit (#714)
    re4 = _rechnung(db, "RE-4", HEUTE + timedelta(days=3))  # noch nicht fällig → kein Hinweis
    _versenden(db, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=2), db).id)

    m2 = db.get(Mahnung, erstellen(MahnungErstellenRequest(rechnung_ids=[re2.id], stufe=1), db).id)

    weitere = json.loads(m2.weitere_offene)
    assert [w["rechnungsnummer"] for w in weitere] == ["RE-1", "RE-3"]
    assert weitere[0]["bezeichnung"] == "1. Mahnung" and weitere[0]["offener_betrag"] == "119.00"
    assert weitere[1]["gemahnt_am"] is None and weitere[1]["faellig_am"] == re3.faellig_am.isoformat()
    assert re4.rechnungsnummer not in m2.weitere_offene
    pdf, _ = mahnung_pdf_bytes(db, m2, nur_ansehen=True)
    assert pdf.startswith(b"%PDF")


def test_zwei_abschlaege_verweisen_aufeinander_714(db):
    a1 = _rechnung(db, "AB-1", HEUTE - timedelta(days=4))
    a2 = _rechnung(db, "AB-2", HEUTE - timedelta(days=3))
    a1.dokument_typ = a2.dokument_typ = "Abschlagsrechnung"
    db.commit()

    m1 = db.get(Mahnung, erstellen(MahnungErstellenRequest(rechnung_ids=[a1.id], stufe=1), db).id)
    m2 = db.get(Mahnung, erstellen(MahnungErstellenRequest(rechnung_ids=[a2.id], stufe=1), db).id)

    assert [w["rechnungsnummer"] for w in json.loads(m1.weitere_offene)] == ["AB-2"]
    assert [w["rechnungsnummer"] for w in json.loads(m2.weitere_offene)] == ["AB-1"]


def test_alter_hinweis_ohne_faelligkeit_rendert_714(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    m = db.get(Mahnung, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=1), db).id)
    m.weitere_offene = json.dumps([{"rechnungsnummer": "RE-9", "offener_betrag": "10.00",
                                    "bezeichnung": "1. Mahnung", "gemahnt_am": "2026-11-01"}])
    db.commit()
    pdf, _ = mahnung_pdf_bytes(db, m, nur_ansehen=True)
    assert pdf.startswith(b"%PDF")


def test_ohne_weitere_kein_hinweis(db):
    re1 = _rechnung(db, "RE-1", HEUTE - timedelta(days=5))
    m = db.get(Mahnung, erstellen(MahnungErstellenRequest(rechnung_ids=[re1.id], stufe=1), db).id)
    assert m.weitere_offene is None
