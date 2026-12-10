"""
Migration 221: Reverse Charge im Inland (§ 13b Abs. 2 Nr. 4/8 u. a., Abs. 5 UStG).

Eigene Bauleistungen, Gebäudereinigung u. a. an Unternehmer, die die Steuer selbst schulden:
- Rechnung ohne USt, Pflichthinweis § 14a Abs. 5 UStG, E-Rechnung Kategorie AE
- Zahlung auf „Erlöse § 13b UStG“ (SKR03 8337 / SKR04 4337), EÜR Zeile 16, UStVA KZ 60
- nie bei Kleinunternehmern (§ 13b Abs. 5 letzter Satz UStG)
"""
import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from pydantic import ValidationError
from pypdf import PdfReader
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.euer import _berechne_euer
from api.kunden import update_kunde
from api.rechnungen import (
    _absender_snapshot, create_rechnung, ersatzrechnung_erstellen, finalisiere_rechnung, storno_rechnung,
    update_rechnung, zahlung_bar_erstellen,
)
from api.schemas import KundeUpdate, StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungUpdate, RechnungspositionCreate
from api.ustva import _berechne_kz
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Kunde, Nummernkreis, Rechnung, Unternehmen
from database.seed import RC_INLAND_KATEGORIE
from utils.elster import build_ustva_xml
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1
from utils.zugferd import generate_zugferd_xml


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Malerbetrieb Muster", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                            ist_kleinunternehmer=False, rc_inland_aktiv=True, steuernummer="12/345/67890",
                            ust_idnr="DE123456789"))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("journal", "YY####"), ("stornorechnung", "STORNO-YY####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1, reset_jaehrlich=True, aktiv=True))
    session.add_all([
        Kategorie(name="Betriebseinnahmen", kontenart="Erlös", euer_zeile=15, konto_skr03="8400",
                  konto_skr04="4400", ust_satz_standard=19),
        Kategorie(name="Betriebseinnahmen (0%)", kontenart="Erlös", euer_zeile=16, konto_skr03="8100",
                  konto_skr04="4100", ust_satz_standard=0),
        Kategorie(**{k: v for k, v in RC_INLAND_KATEGORIE.items()}),
        Kunde(firmenname="Bau GmbH", strasse="Str", hausnummer="2", plz="12345", ort="Ort", kundennummer="K-1",
              ust_idnr="DE987654321", rc_inland=True, rc_inland_gueltig_bis=date(2028, 12, 31)),
    ])
    session.commit()
    yield session
    session.close()


def _kunde(db) -> Kunde:
    return db.query(Kunde).one()


def _rechnung(db, rc=True, satz="19") -> Rechnung:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 3, 10), kunde_id=_kunde(db).id, ist_rc_inland=rc,
        positionen=[RechnungspositionCreate(beschreibung="Malerarbeiten Rohbau", netto=Decimal("1000"),
                                            ust_satz=Decimal(satz))],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == r.id).one()


def _bezahlt(db, r: Rechnung) -> Rechnung:
    finalisiere_rechnung(r.id, db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=date(2026, 3, 20), zahlungsart="Bank"), db)
    return db.query(Rechnung).filter(Rechnung.id == r.id).one()


def _pdf_text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)


# --- Rechnung ---------------------------------------------------------------------------------

def test_rechnung_ohne_ust(db):
    r = _rechnung(db)
    assert r.ist_rc_inland is True
    assert r.ust_gesamt == Decimal("0.00")
    assert r.brutto_gesamt == Decimal("1000.00")


def test_schliesst_andere_sonderfaelle_aus():
    with pytest.raises(ValidationError):
        RechnungCreate(typ="ausgang", datum=date(2026, 3, 10), ist_rc_inland=True, ist_reverse_charge=True,
                       positionen=[RechnungspositionCreate(beschreibung="x", netto=Decimal("1"), ust_satz=Decimal("0"))])


def test_nie_bei_kleinunternehmern(db):
    unt = db.query(Unternehmen).one()
    unt.ist_kleinunternehmer = True
    db.commit()
    r = _rechnung(db)
    assert r.ist_rc_inland is False
    update_rechnung(r.id, RechnungUpdate(ist_rc_inland=True), db)
    assert db.query(Rechnung).filter(Rechnung.id == r.id).one().ist_rc_inland is False


def test_nur_ausgang(db):
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=date(2026, 3, 10), ist_rc_inland=True, partner_freitext="Lieferant",
        positionen=[RechnungspositionCreate(beschreibung="x", netto=Decimal("10"), ust_satz=Decimal("19"))],
    ), db)
    assert db.query(Rechnung).filter(Rechnung.id == r.id).one().ist_rc_inland is False


# --- Buchung, EÜR, UStVA ----------------------------------------------------------------------

def test_zahlung_kategorie_euer_16_und_kz_60(db):
    r = _bezahlt(db, _rechnung(db))
    e = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).one()
    assert e.kategorie.name == RC_INLAND_KATEGORIE["name"]
    assert (e.konto_skr03, e.konto_skr04) == ("8337", "4337")
    assert e.ust_betrag == Decimal("0.00")

    euer = _berechne_euer(2026, db)
    assert euer["zeilen"].get(16) == Decimal("1000.00")
    assert 15 not in euer["zeilen"]

    kz, _ = _berechne_kz(date(2026, 3, 1), date(2026, 3, 31), db)
    assert kz["kz_60"] == Decimal("1000.00")
    assert kz["kz_81"] == Decimal("0")
    assert kz["zahllast"] == Decimal("0.00")


def test_storno_mindert_kz_60(db):
    r = _bezahlt(db, _rechnung(db))
    storno_rechnung(r.id, StornoRequest(grund="Fehler"), db)
    kz, _ = _berechne_kz(date(2026, 1, 1), date(2026, 12, 31), db)
    assert kz["kz_60"] == Decimal("0.00")


def test_normale_rechnung_nicht_in_kz_60(db):
    _bezahlt(db, _rechnung(db, rc=False))
    kz, _ = _berechne_kz(date(2026, 3, 1), date(2026, 3, 31), db)
    assert kz["kz_60"] == Decimal("0")
    assert kz["kz_81"] == Decimal("1000.00")


def test_elster_xml_enthaelt_kz_60():
    xml = build_ustva_xml(
        zeitraum="2026-03", steuernummer13="5133081508159",
        unternehmen=type("U", (), {"firmenname": "Maler", "vorname": None, "nachname": None, "strasse": "Weg",
                                   "hausnummer": "1", "plz": "12345", "ort": "Ort", "telefon": None, "email": None})(),
        kz_werte={"60": Decimal("1000.40")},
    ).decode("iso-8859-15")
    assert "<Kz60>1000</Kz60>" in xml


def test_ersatzrechnung_uebernimmt_kennzeichen(db):
    r = _bezahlt(db, _rechnung(db))
    storno_rechnung(r.id, StornoRequest(grund="Fehler"), db)
    ersatz = ersatzrechnung_erstellen(r.id, db)
    assert db.query(Rechnung).filter(Rechnung.id == ersatz.id).one().ist_rc_inland is True


# --- PDF und E-Rechnung -----------------------------------------------------------------------

@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_pdf_hinweis(db, erzeuge):
    r = _rechnung(db)
    finalisiere_rechnung(r.id, db)
    r = db.query(Rechnung).filter(Rechnung.id == r.id).one()
    text_ = _pdf_text(erzeuge(r, json.loads(_absender_snapshot(db))))
    assert "Steuerschuldnerschaft des Leistungsempfängers" in text_


def test_e_rechnung_kategorie_ae(db):
    r = _rechnung(db)
    xml = generate_zugferd_xml(r, json.loads(_absender_snapshot(db))).decode()
    assert "<ram:CategoryCode>AE</ram:CategoryCode>" in xml
    assert "VATEX-EU-AE" in xml


# --- Kunde ------------------------------------------------------------------------------------

def test_kunde_gueltig_bis_laesst_sich_leeren(db):
    k = _kunde(db)
    update_kunde(k.id, KundeUpdate(rc_inland=True, rc_inland_gueltig_bis=None), db)
    db.refresh(k)
    assert k.rc_inland is True
    assert k.rc_inland_gueltig_bis is None


# --- Migration --------------------------------------------------------------------------------

def test_migration_221_bestehende_db(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=eng)
    with eng.connect() as con:
        con.execute(text("ALTER TABLE unternehmen DROP COLUMN rc_inland_aktiv"))
        con.execute(text("ALTER TABLE kunden DROP COLUMN rc_inland"))
        con.execute(text("ALTER TABLE kunden DROP COLUMN rc_inland_gueltig_bis"))
        con.execute(text("ALTER TABLE rechnungen DROP COLUMN ist_rc_inland"))
        con.execute(text("PRAGMA user_version = 220"))
        con.commit()

    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts

    with eng.connect() as con:
        spalten = {
            t: {r[1] for r in con.execute(text(f"PRAGMA table_info({t})")).fetchall()}
            for t in ("unternehmen", "kunden", "rechnungen")
        }
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
    assert "rc_inland_aktiv" in spalten["unternehmen"]
    assert {"rc_inland", "rc_inland_gueltig_bis"} <= spalten["kunden"]
    assert "ist_rc_inland" in spalten["rechnungen"]
