"""Issue #720: Adresszusatz und weitere Mailadressen beim Kunden, mehrere Empfänger und BCC."""
import json
import smtplib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import mail
from api.kunden import _leere_kundendaten, create_kunde, dsgvo_export, update_kunde
from api.schemas import KundeCreate, KundeUpdate
from api.schemas_rechnungen import RechnungResponse
from database.connection import Base
from database.models import DokumentVerlauf, Kunde, Lieferant, Rechnung, Rechnungsposition, Unternehmen
from utils.mailfelder import mail_adressen
from utils.pdf_rechnung_base import _adresszeilen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


class FakeSMTP:
    """Nimmt alles an außer Adressen in `abgelehnt`, wie smtplib.sendmail()."""
    gesendet: list = []
    abgelehnt: set = set()

    def __init__(self, *a, **k): ...
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def ehlo(self): ...
    def starttls(self, **k): ...
    def login(self, *a): ...

    def sendmail(self, von, an, nachricht):
        FakeSMTP.gesendet.append((list(an), nachricht))
        return {a: (550, b"unbekannt") for a in an if a in FakeSMTP.abgelehnt}


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.gesendet, FakeSMTP.abgelehnt = [], set()
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mail, "_smtp_passwort", lambda u: "geheim")
    monkeypatch.setattr(mail, "_smtp_login", lambda *a: None)
    return FakeSMTP


def _angebot(db) -> Rechnung:
    db.add(Unternehmen(firmenname="Meine Firma", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                       email="ich@firma.de", smtp_aktiv=True, smtp_host="smtp.firma.de", smtp_port=587,
                       smtp_ssl=False, smtp_user="ich@firma.de", smtp_passwort="x"))
    k = Kunde(firmenname="Musterstadt", adresszusatz="Museum x", strasse="Postfach 0815", plz="12345",
              ort="Musterhausen", land="DE", email="museum@stadt.de", email_cc="kasse@stadt.de")
    db.add(k)
    db.flush()
    r = Rechnung(typ="ausgang", dokument_typ="Angebot", rechnungsnummer="ANG-1", datum=date(2026, 12, 28),
                 kunde_id=k.id, netto_gesamt=Decimal("0"), ust_gesamt=Decimal("0"),
                 brutto_gesamt=Decimal("0"), ist_entwurf=False)
    db.add(r)
    db.commit()
    return r


# --- Adresszusatz ------------------------------------------------------------

def test_adresszusatz_unter_der_firma():
    k = Kunde(firmenname="Musterstadt - Rechnungswesen", adresszusatz="Museum x", vorname="Eva", nachname="Muster",
              strasse="Postfach 0815", plz="12345", ort="Musterhausen", land="DE")
    assert _adresszeilen(k) == ["Musterstadt - Rechnungswesen", "Museum x", "Eva Muster",
                                "Postfach 0815", "12345 Musterhausen"]


def test_adresszusatz_privatkunde_und_leer():
    k = Kunde(vorname="Eva", nachname="Muster", adresszusatz="Hinterhaus", land="DE")
    assert _adresszeilen(k) == ["Eva Muster", "Hinterhaus"]
    k.adresszusatz = None
    assert _adresszeilen(k) == ["Eva Muster"]


def test_e_rechnung_zweite_adresszeile(db):
    from utils.zugferd import generate_zugferd_xml
    r = _angebot(db)
    r.dokument_typ = "Rechnung"
    r.netto_gesamt, r.ust_gesamt, r.brutto_gesamt = Decimal("100"), Decimal("19"), Decimal("119")
    r.positionen.append(Rechnungsposition(position_nr=1, beschreibung="Führung", menge=Decimal("1"), einheit="Stück",
                                          netto=Decimal("100"), ust_satz=Decimal("19"),
                                          ust_betrag=Decimal("19"), brutto=Decimal("119")))
    db.commit()
    xml = generate_zugferd_xml(r, {"firmenname": "Meine Firma", "strasse": "Weg", "plz": "1", "ort": "Ort",
                                   "steuernummer": "12/345", "email": "ich@firma.de"})
    xml = xml.decode() if isinstance(xml, bytes) else xml
    kaeufer = xml[xml.index("BuyerTradeParty"):xml.index("</ram:BuyerTradeParty>")]
    assert "<ram:LineTwo>Museum x</ram:LineTwo>" in kaeufer


# --- Kundenstamm -------------------------------------------------------------

def test_kunde_speichern_leeren_dsgvo_anonymisieren(db):
    k = create_kunde(KundeCreate(firmenname="Amt", adresszusatz=" Museum x ", email_cc="a@x.de; b@y.de"), db=db)
    assert (k.adresszusatz, k.email_cc) == ("Museum x", "a@x.de, b@y.de")
    daten = json.loads(dsgvo_export(k.id, db=db).body)["kundendaten"]
    assert (daten["adresszusatz"], daten["email_cc"]) == ("Museum x", "a@x.de, b@y.de")
    # ohne die Felder im Request bleiben sie stehen, "" leert sie
    assert update_kunde(k.id, KundeUpdate(firmenname="Amt"), db=db).email_cc == "a@x.de, b@y.de"
    k = update_kunde(k.id, KundeUpdate(adresszusatz="", email_cc=""), db=db)
    assert (k.adresszusatz, k.email_cc) == (None, None)
    k.adresszusatz, k.email_cc = "Museum x", "a@x.de"
    _leere_kundendaten(k)
    assert (k.adresszusatz, k.email_cc) == (None, None)


def test_kunde_ungueltige_cc_adresse():
    with pytest.raises(ValidationError, match="keine gültige E-Mail-Adresse"):
        KundeCreate(firmenname="Amt", email_cc="a@x.de, quatsch")


def test_rechnung_liefert_cc(db):
    assert RechnungResponse.from_orm_extended(_angebot(db)).kunde_email_cc == "kasse@stadt.de"


# --- Versand -----------------------------------------------------------------

@pytest.mark.parametrize("eingabe,erwartet", [
    ("a@x.de, b@y.de", ["a@x.de", "b@y.de"]),
    ("a@x.de;b@y.de;", ["a@x.de", "b@y.de"]),
    ("Eva Muster <a@x.de>", ["a@x.de"]),
    ("a@x.de, A@x.de", ["a@x.de"]),
    ("", []), (None, []),
])
def test_mail_adressen(eingabe, erwartet):
    assert mail_adressen(eingabe) == erwartet


@pytest.mark.parametrize("eingabe", ["a@x.de b@y.de", "a@x", "ax.de", "a@x.de, @y.de"])
def test_mail_adressen_ungueltig(eingabe):
    with pytest.raises(ValueError):
        mail_adressen(eingabe)


def test_mehrere_empfaenger_und_bcc(db, smtp):
    r = _angebot(db)
    antwort = mail.mail_senden(mail.MailSendenRequest(
        an="a@x.de; b@y.de", cc="c@z.de, a@x.de", bcc="geheim@w.de", betreff="B", text="T", rechnung_id=r.id), db=db)
    assert antwort == {"ok": True, "hinweis": None}
    (an, nachricht), = smtp.gesendet
    assert an == ["a@x.de", "b@y.de", "c@z.de", "geheim@w.de"]  # jede Adresse einzeln und nur einmal
    assert "To: a@x.de, b@y.de" in nachricht
    assert "geheim@w.de" not in nachricht and "Bcc" not in nachricht
    assert db.query(DokumentVerlauf).one().empfaenger == "a@x.de, b@y.de, c@z.de, a@x.de (BCC: geheim@w.de)"


def test_abgelehnter_empfaenger_wird_gemeldet(db, smtp):
    r = _angebot(db)
    smtp.abgelehnt = {"weg@y.de"}
    antwort = mail.mail_senden(mail.MailSendenRequest(
        an="a@x.de, weg@y.de", betreff="B", text="T", rechnung_id=r.id), db=db)
    assert "weg@y.de" in antwort["hinweis"]
    assert db.query(DokumentVerlauf).one().empfaenger == "a@x.de"


@pytest.mark.parametrize("felder", [{"an": "quatsch"}, {"an": " "}, {"an": "a@x.de", "bcc": "quatsch"}])
def test_ungueltige_adresse_sendet_nichts(db, smtp, felder):
    r = _angebot(db)
    with pytest.raises(HTTPException) as e:
        mail.mail_senden(mail.MailSendenRequest(betreff="B", text="T", rechnung_id=r.id, **felder), db=db)
    assert e.value.status_code == 400
    assert smtp.gesendet == []


def test_kontokorrent_mail_mehrere_empfaenger(db, smtp):
    from api.kunden import KontokorrentMailRequest, kontokorrent_mail
    from api.lieferanten import KontokorrentMailRequestLieferant, kontokorrent_mail_lieferant
    r = _angebot(db)
    l = Lieferant(firmenname="Papier GmbH", land="DE")
    db.add(l)
    db.commit()
    felder = dict(an="a@x.de, b@y.de", cc="c@z.de", bcc="d@w.de", betreff="B", text="T")
    kontokorrent_mail(r.kunde_id, KontokorrentMailRequest(**felder), db=db)
    kontokorrent_mail_lieferant(l.id, KontokorrentMailRequestLieferant(**felder), db=db)
    assert [an for an, _ in smtp.gesendet] == [["a@x.de", "b@y.de", "c@z.de", "d@w.de"]] * 2
    assert all("d@w.de" not in nachricht for _, nachricht in smtp.gesendet)


# --- Migration ---------------------------------------------------------------

def test_migration_245(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE kunden (id INTEGER PRIMARY KEY, firmenname TEXT, email TEXT)"))
        con.execute(text("INSERT INTO kunden VALUES (1, 'Amt', 'a@x.de')"))
        con.execute(text("PRAGMA user_version = 244"))
        con.commit()
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with eng.connect() as con:
        assert con.execute(text("SELECT firmenname, adresszusatz, email_cc FROM kunden")).one() == ("Amt", None, None)
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
