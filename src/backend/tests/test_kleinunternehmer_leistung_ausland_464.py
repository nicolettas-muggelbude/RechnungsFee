"""
Folge Issue #464: Kleinunternehmer (§ 19 UStG) erbringen Dienstleistungen an Unternehmer im
Ausland (§ 3a Abs. 2 UStG) - Reverse Charge EU oder Drittland-Dienstleistung.

- PDF: Hinweis des Sonderfalls statt des § 19-Satzes (§ 14a Abs. 1 UStG)
- EÜR: Zeile 12 und nachrichtlich Zeile 13 (nicht steuerbar), nicht im Gesamtumsatz (§ 19 Abs. 2)
- E-Rechnung: Kategorie AE bzw. O statt E mit § 19-Grund
- ZM bleibt gesperrt (§ 18a Abs. 4 UStG)
"""
import json
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.euer import _berechne_euer, kleinunternehmer_gesamtumsatz
from api.rechnungen import _absender_snapshot, create_rechnung, finalisiere_rechnung, zahlung_bar_erstellen
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from api.zm import zm_pruefen
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Kunde, Nummernkreis, Rechnung, Unternehmen
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1
from utils.zugferd import generate_zugferd_xml


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Grafik Muster", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                            ist_kleinunternehmer=True, ust_idnr="DE123456789", steuernummer="12/345/67890"))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("journal", "YY####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1, reset_jaehrlich=True, aktiv=True))
    session.add_all([
        Kategorie(name="Betriebseinnahmen (0%)", kontenart="Erlös", euer_zeile=16, konto_skr03="8100",
                  konto_skr04="4100", ust_satz_standard=0),
        Kategorie(name="Betriebseinnahmen (Kleinunternehmer)", kontenart="Erlös", euer_zeile=12,
                  konto_skr03="8192", konto_skr04="4184", ust_satz_standard=0),
        Kunde(firmenname="Studio Wien GmbH", strasse="Gasse", hausnummer="2", plz="1010", ort="Wien",
              land="AT", ust_idnr="ATU12345678", kundennummer="K-1"),
        Kunde(firmenname="Atelier Zürich AG", strasse="Strasse", hausnummer="3", plz="8001", ort="Zürich",
              land="CH", steuernummer_ausland="CHE-123.456.789", kundennummer="K-2"),
        Kunde(firmenname="Laden Hamburg", strasse="Str", hausnummer="4", plz="20095", ort="Hamburg",
              land="DE", kundennummer="K-3"),
    ])
    session.commit()
    yield session
    session.close()


def _rechnung(db, kundennummer: str, **flags) -> Rechnung:
    kunde = db.query(Kunde).filter(Kunde.kundennummer == kundennummer).one()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 3, 10), kunde_id=kunde.id,
        positionen=[RechnungspositionCreate(beschreibung="Logo-Entwurf", netto=Decimal("500"), ust_satz=Decimal("0"))],
        **flags,
    ), db)
    finalisiere_rechnung(r.id, db)
    return db.query(Rechnung).filter(Rechnung.id == r.id).one()


def _bezahlen(db, r: Rechnung) -> None:
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=date(2026, 3, 20), zahlungsart="Bank"), db)


def _pdf_text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)


@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_pdf_reverse_charge_statt_paragraf_19(db, erzeuge):
    r = _rechnung(db, "K-1", ist_reverse_charge=True)
    text = _pdf_text(erzeuge(r, json.loads(_absender_snapshot(db))))
    assert "Steuerschuldnerschaft des Leistungsempfängers" in text
    assert "ATU12345678" in text
    assert "§ 19 UStG" not in text


@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_pdf_drittland_statt_paragraf_19(db, erzeuge):
    r = _rechnung(db, "K-2", ist_drittland_leistung=True)
    text = _pdf_text(erzeuge(r, json.loads(_absender_snapshot(db))))
    assert "Nicht steuerbar in Deutschland" in text
    assert "§ 19 UStG" not in text


@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_pdf_inland_behaelt_paragraf_19(db, erzeuge):
    r = _rechnung(db, "K-3")
    assert "§ 19 UStG" in _pdf_text(erzeuge(r, json.loads(_absender_snapshot(db))))


def test_euer_zeile_13_und_nicht_im_gesamtumsatz(db):
    _bezahlen(db, _rechnung(db, "K-1", ist_reverse_charge=True))
    _bezahlen(db, _rechnung(db, "K-2", ist_drittland_leistung=True))
    _bezahlen(db, _rechnung(db, "K-3"))
    e = db.query(Journaleintrag).first()
    assert e.steuerbefreiung_grund == "§19 UStG"

    euer = _berechne_euer(2026, db)
    assert euer["zeilen"].get(12) == Decimal("1500.00")
    assert euer["zeilen"].get(13) == Decimal("1000.00")
    assert kleinunternehmer_gesamtumsatz(2026, db) == Decimal("500.00")


def test_e_rechnung_kategorie_ae_ohne_paragraf_19(db):
    r = _rechnung(db, "K-1", ist_reverse_charge=True)
    xml = generate_zugferd_xml(r, json.loads(_absender_snapshot(db))).decode()
    assert "<ram:CategoryCode>AE</ram:CategoryCode>" in xml
    assert "§19" not in xml


def test_zm_bleibt_gesperrt(db):
    _bezahlen(db, _rechnung(db, "K-1", ist_reverse_charge=True))
    assert zm_pruefen(db).grund == "kleinunternehmer"
