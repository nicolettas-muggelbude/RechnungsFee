"""
Issue #621 (Markus): Mahnungen bekamen ihre Nummer schon als Entwurf - ein gelöschter Entwurf
hinterließ eine Lücke. Jetzt wie bei Rechnungen (#465/#551): Nummer erst, wenn die Mahnung das
Haus verlässt (PDF ohne nur_ansehen, Mail, Thunderbird/Mailprogramm über POST /nummer).
Dazu im PDF: „Zahlungseingänge bis zum … sind berücksichtigt.“
"""
import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api.mail as mail_api
from api.mahnwesen import (
    _get_or_create_einstellungen, erstellen, mahnung_loeschen, mahnung_pdf_bytes, nummer_vergeben,
)
from api.schemas import MahnungErstellenRequest
from database.connection import Base
from database.models import Kunde, Mahnstufe, Mahnung, Nummernkreis, Rechnung, Unternehmen

HEUTE = date.today()
JJ = str(HEUTE.year)[-2:]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
    session.add(Nummernkreis(bezeichnung="mahnung", typ="mahnung", format="MA-YY####", naechste_nr=1,
                             reset_jaehrlich=True, aktiv=True))
    session.add(Mahnstufe(stufe=1, bezeichnung="Zahlungserinnerung", mahngebuehr_aktiv=False))
    session.add(Kunde(firmenname="Kunde GmbH", email="kunde@example.org"))
    session.commit()
    _get_or_create_einstellungen(session)
    yield session
    session.close()


def _rechnung(db, nr="RE-1") -> Rechnung:
    r = Rechnung(
        typ="ausgang", kunde_id=db.query(Kunde).one().id, rechnungsnummer=nr, dokument_typ="Rechnung",
        datum=HEUTE - timedelta(days=30), faellig_am=HEUTE - timedelta(days=10),
        brutto_gesamt=Decimal("119.00"), netto_gesamt=Decimal("100.00"), ust_gesamt=Decimal("19.00"),
        ist_entwurf=False, zahlungsstatus="offen", bezahlt_betrag=Decimal("0.00"),
    )
    db.add(r)
    db.commit()
    return r


def _entwurf(db, rechnung) -> Mahnung:
    resp = erstellen(MahnungErstellenRequest(rechnung_ids=[rechnung.id], stufe=1), db)
    return db.query(Mahnung).filter(Mahnung.id == resp.id).one()


def _pdf_text(pdf_bytes: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)


def test_entwurf_hat_keine_nummer(db):
    m = _entwurf(db, _rechnung(db))
    assert m.mahnnummer is None
    assert m.status == "entwurf"


def test_mahnungsdatum_in_ortszeit(db, monkeypatch):
    import time
    from datetime import datetime
    if not hasattr(time, "tzset"):
        pytest.skip("Zeitzone nicht umstellbar")
    try:
        # weit weg von UTC, damit der Unterschied zu jeder Uhrzeit auffällt
        for zone in ("XXX-14", "XXX+12"):
            monkeypatch.setenv("TZ", zone)
            time.tzset()
            m = Mahnung(kunde_id=1, mahnstufe_id=1, stufe=1, bezeichnung="M", status="entwurf")
            db.add(m)
            db.commit()
            db.refresh(m)
            assert abs(datetime.now() - m.erstellt_am) < timedelta(minutes=1)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_vorschau_vergibt_keine_nummer(db):
    m = _entwurf(db, _rechnung(db))
    _, dateiname = mahnung_pdf_bytes(db, m, nur_ansehen=True)
    assert m.mahnnummer is None and m.status == "entwurf"
    assert dateiname == "Mahnung.pdf"


def test_versand_vergibt_nummer_und_steht_im_pdf(db):
    m = _entwurf(db, _rechnung(db))
    pdf, dateiname = mahnung_pdf_bytes(db, m)
    assert m.mahnnummer == f"MA-{JJ}0001"
    assert m.status == "versendet"
    assert dateiname == f"MA-{JJ}0001.pdf"
    assert f"MA-{JJ}0001" in _pdf_text(pdf)


def test_geloeschter_entwurf_hinterlaesst_keine_luecke(db):
    erster = _entwurf(db, _rechnung(db, "RE-1"))
    mahnung_loeschen(erster.id, db)
    # andere Rechnung: In-Memory-SQLite ohne foreign_keys räumt die Verknüpfung nicht per CASCADE ab
    zweiter = _entwurf(db, _rechnung(db, "RE-2"))
    mahnung_pdf_bytes(db, zweiter)
    assert zweiter.mahnnummer == f"MA-{JJ}0001"


def test_nummer_endpunkt_vergibt_einmal(db):
    m = _entwurf(db, _rechnung(db))
    assert nummer_vergeben(m.id, db) == {"mahnnummer": f"MA-{JJ}0001"}
    assert nummer_vergeben(m.id, db) == {"mahnnummer": f"MA-{JJ}0001"}
    mahnung_pdf_bytes(db, m)
    assert m.mahnnummer == f"MA-{JJ}0001"
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "mahnung").one()
    assert nk.naechste_nr == 2


def test_alter_entwurf_behaelt_seine_nummer(db):
    m = _entwurf(db, _rechnung(db))
    m.mahnnummer = "MA-ALT-7"
    db.commit()
    mahnung_pdf_bytes(db, m)
    assert m.mahnnummer == "MA-ALT-7"


def test_pdf_nennt_stand_der_zahlungen(db):
    m = _entwurf(db, _rechnung(db))
    pdf, _ = mahnung_pdf_bytes(db, m, nur_ansehen=True)
    datum = m.erstellt_am.date().strftime("%d.%m.%Y")
    assert f"Zahlungseingänge bis zum {datum} sind berücksichtigt." in _pdf_text(pdf)


def test_mail_ersetzt_platzhalter_nach_vergabe(db, monkeypatch):
    m = _entwurf(db, _rechnung(db))
    gesendet = {}

    def build(u, an, cc, betreff, text, attachments):
        gesendet.update(betreff=betreff, text=text, anhaenge=[a[1] for a in attachments])
        return object()

    monkeypatch.setattr(mail_api, "_smtp_einstellungen", lambda db: db.query(Unternehmen).first())
    monkeypatch.setattr(mail_api, "_build_message", build)
    monkeypatch.setattr(mail_api, "_sende", lambda u, msg, empf, db: None)

    mail_api.mail_senden(mail_api.MailSendenRequest(
        an="kunde@example.org", betreff="Mahnung {mahnnummer}", text="Nr. {mahnnummer}", mahnung_id=m.id,
    ), db)

    assert gesendet["betreff"] == f"Mahnung MA-{JJ}0001"
    assert gesendet["text"] == f"Nr. MA-{JJ}0001"
    assert f"MA-{JJ}0001.pdf" in gesendet["anhaenge"]
