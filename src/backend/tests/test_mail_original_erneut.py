"""
Erneuter Mailversand einer bereits ausgegebenen Rechnung: Standard bleibt die Kopie mit
KOPIE-Stempel, wahlweise geht das archivierte Original unverändert erneut raus (Nutzer-Feedback
per Mail: Kunde bekam die Rechnung per Post und bittet später um das PDF per Mail).
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import api.mail as mail_modul
from api.mail import MailSendenRequest, mail_senden
from database.connection import Base
from database.models import Kunde, Rechnung, Rechnungsposition, Unternehmen


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    monkeypatch.setattr(mail_modul, "APP_DATA_DIR", tmp_path)
    s.add(Unternehmen(firmenname="Test GmbH", strasse="S", hausnummer="1", plz="12345", ort="O",
                      smtp_aktiv=True, smtp_host="smtp.example.com", smtp_port=587,
                      smtp_user="test@example.com", smtp_passwort="geheim"))
    s.add(Kunde(firmenname="Kunde AG", strasse="W", hausnummer="2", plz="54321", ort="X", email="k@example.com"))
    s.commit()
    yield s
    s.close()


def _rechnung(db):
    k = db.query(Kunde).one()
    r = Rechnung(typ="ausgang", rechnungsnummer="RE-1", datum=date(2026, 11, 1), kunde_id=k.id,
                 netto_gesamt=Decimal("100"), ust_gesamt=Decimal("19"), brutto_gesamt=Decimal("119"),
                 ist_entwurf=False, dokument_typ="Rechnung")
    db.add(r)
    db.flush()
    db.add(Rechnungsposition(rechnung_id=r.id, position_nr=1, beschreibung="B", menge=Decimal("1"),
                             einheit="Stk.", netto=Decimal("100"), ust_satz=Decimal("19"),
                             ust_betrag=Decimal("19"), brutto=Decimal("119")))
    db.commit()
    return r


def _sende(db, r, **kw):
    """Sendet per (gemocktem) SMTP und liefert den PDF-Anhang als (dateiname, bytes)."""
    with patch.object(mail_modul, "_sende", return_value=None), \
         patch.object(mail_modul, "_build_message", wraps=mail_modul._build_message) as bau:
        mail_senden(MailSendenRequest(an="k@example.com", betreff="Rechnung RE-1", text="Anbei",
                                      rechnung_id=r.id, **kw), db=db)
    anhaenge = bau.call_args.args[5]
    (pdf_bytes, name), = [a for a in anhaenge if a[1].endswith(".pdf")]
    return name, pdf_bytes


def test_standard_bleibt_kopie(db, tmp_path):
    r = _rechnung(db)
    name1, original = _sende(db, r)
    name2, kopie = _sende(db, r)
    assert name1 == "Rechnung_RE-1.pdf"
    assert name2 == "Rechnung_RE-1_Kopie.pdf"
    assert kopie != original
    db.refresh(r)
    assert [e.kopie for e in r.verlauf] == [False, True]


def test_original_erneut_unveraendert(db, tmp_path):
    r = _rechnung(db)
    _, original = _sende(db, r)
    name, erneut = _sende(db, r, als_kopie=False)
    assert name == "Rechnung_RE-1.pdf"
    db.refresh(r)
    # Byte für Byte das archivierte Original
    assert erneut == (tmp_path / r.original_pdf_pfad).read_bytes() == original
    # Verlauf vermerkt keine Kopie, weil keine verschickt wurde
    assert [e.kopie for e in r.verlauf] == [False, False]


def test_als_kopie_false_beim_ersten_versand_aendert_nichts(db, tmp_path):
    r = _rechnung(db)
    name, _ = _sende(db, r, als_kopie=False)
    db.refresh(r)
    assert name == "Rechnung_RE-1.pdf"
    assert r.ausgegeben and r.original_pdf_pfad
    assert [e.kopie for e in r.verlauf] == [False]


def test_fehlendes_archiv_faellt_auf_neuerzeugung_zurueck(db, tmp_path):
    r = _rechnung(db)
    _sende(db, r)
    db.refresh(r)
    (tmp_path / r.original_pdf_pfad).unlink()
    name, pdf = _sende(db, r, als_kopie=False)
    assert name == "Rechnung_RE-1.pdf" and pdf.startswith(b"%PDF")
