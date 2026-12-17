"""
Issue #701: Erinnerung an Angebote vor Ablauf – eigene Mailvorlage, Verlaufseintrag „Erinnerung“
statt erneutem Versand, Angebotsfrist verlängern.
"""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import api.mail as mail_modul
import main
from api.mail import MailSendenRequest, mail_senden
from api.rechnungen import AngebotGueltigBisUpdate, angebot_verlaengern
from api.schemas import UnternehmenUpdate
from api.verlauf import VerlaufMeldung, melde_rechnung
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.dokument_verlauf import letzter_versand


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    monkeypatch.setattr(mail_modul, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(mail_modul, "_pdf_bytes_fuer",
                        lambda rid, db, als_kopie=True: (b"%PDF", f"Angebot_{rid}.pdf", None))
    s.add(Unternehmen(firmenname="Test GmbH", strasse="S", hausnummer="1", plz="12345", ort="O",
                      smtp_aktiv=True, smtp_host="smtp.example.com", smtp_port=587,
                      smtp_user="test@example.com", smtp_passwort="geheim"))
    s.add(Kunde(firmenname="Kunde AG", strasse="W", hausnummer="2", plz="54321", ort="X", email="k@example.com"))
    s.commit()
    yield s
    s.close()


def _dok(db, typ="Angebot", status="offen", entwurf=False, gueltig=None):
    k = db.query(Kunde).one()
    r = Rechnung(typ="ausgang", rechnungsnummer=f"{typ[:3].upper()}-1", datum=date.today() - timedelta(days=20),
                 kunde_id=k.id, netto_gesamt=Decimal("100"), ust_gesamt=Decimal("19"),
                 brutto_gesamt=Decimal("119"), ist_entwurf=entwurf, dokument_typ=typ,
                 angebot_status=status if typ == "Angebot" else None,
                 gueltig_bis=gueltig or date.today() + timedelta(days=3))
    db.add(r)
    db.commit()
    return r


def _sende(db, **kw):
    with patch("smtplib.SMTP"):
        mail_senden(MailSendenRequest(an="k@example.com", betreff="Erinnerung", text="T", **kw), db=db)


def test_erinnerung_per_smtp_im_verlauf_nicht_als_versand(db):
    a = _dok(db)
    _sende(db, rechnung_id=a.id)
    _sende(db, rechnung_id=a.id, erinnerung=True)
    db.refresh(a)
    assert [(e.art, e.kanal) for e in a.verlauf] == [("mail_gesendet", "smtp"), ("erinnerung_gesendet", "smtp")]
    assert a.verlauf[1].kopie is False and a.verlauf[1].betreff == "Erinnerung"
    # Spalte „Versand“ zeigt weiter den Versand des Angebots
    assert letzter_versand(a).art == "mail_gesendet"


@pytest.mark.parametrize("typ,entwurf", [("Rechnung", False), ("Angebot", True)])
def test_erinnerung_nur_fuer_finalisierte_angebote(db, typ, entwurf):
    r = _dok(db, typ=typ, entwurf=entwurf)
    with pytest.raises(HTTPException) as exc:
        _sende(db, rechnung_id=r.id, erinnerung=True)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException):
        _sende(db, erinnerung=True)  # ohne Dokument


def test_erinnerung_uebergeben_vom_frontend(db):
    a = _dok(db)
    melde_rechnung(a.id, VerlaufMeldung(art="erinnerung_uebergeben", kanal="thunderbird"), db)
    db.refresh(a)
    assert a.verlauf[0].art == "erinnerung_uebergeben"
    r = _dok(db, typ="Rechnung")
    with pytest.raises(HTTPException) as exc:
        melde_rechnung(r.id, VerlaufMeldung(art="erinnerung_uebergeben", kanal="mailprogramm"), db)
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException):
        melde_rechnung(a.id, VerlaufMeldung(art="erinnerung_gesendet", kanal="smtp"), db)


def test_verlaengern(db):
    a = _dok(db, status="abgelaufen", gueltig=date.today() - timedelta(days=2))
    neu = date.today() + timedelta(days=14)
    resp = angebot_verlaengern(a.id, AngebotGueltigBisUpdate(gueltig_bis=neu), db=db)
    assert resp.gueltig_bis == neu and resp.angebot_status == "offen"


@pytest.mark.parametrize("status,tage,code", [
    ("akzeptiert", 14, 409), ("abgelehnt", 14, 409), ("offen", -1, 422),
])
def test_verlaengern_abgelehnt(db, status, tage, code):
    a = _dok(db, status=status)
    with pytest.raises(HTTPException) as exc:
        angebot_verlaengern(a.id, AngebotGueltigBisUpdate(gueltig_bis=date.today() + timedelta(days=tage)), db=db)
    assert exc.value.status_code == code


def test_verlaengern_nur_angebote(db):
    r = _dok(db, typ="Rechnung")
    with pytest.raises(HTTPException) as exc:
        angebot_verlaengern(r.id, AngebotGueltigBisUpdate(gueltig_bis=date.today()), db=db)
    assert exc.value.status_code == 404


def test_vorlauf_validiert():
    assert UnternehmenUpdate(angebot_erinnerung_tage=14).angebot_erinnerung_tage == 14
    for falsch in (0, 91):
        with pytest.raises(ValueError):
            UnternehmenUpdate(angebot_erinnerung_tage=falsch)


def test_frische_db_default(db):
    u = db.query(Unternehmen).one()
    assert u.angebot_erinnerung_tage == 7 and u.mail_text_angebot_erinnerung is None


def test_migration_233(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("INSERT INTO unternehmen (id, firmenname) VALUES (1, 'Alt')"))
        con.execute(text("PRAGMA user_version = 232"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"mail_betreff_angebot_erinnerung", "mail_text_angebot_erinnerung", "angebot_erinnerung_tage"} <= spalten
        assert con.execute(text("SELECT angebot_erinnerung_tage FROM unternehmen")).scalar() == 7
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
