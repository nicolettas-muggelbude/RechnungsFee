"""
Issue #694 (pstirnberg): Ein langer Firmenname des Kunden lief im Adressfeld in die Datumsspalte
(Kundennr., Rechnungsnummer, Datum). Jetzt wird die Zeile erst leicht verkleinert und dann an
Leerzeichen umgebrochen. Kurze Anschriften bleiben unverändert (9,5 pt, eine Zeile je Angabe).
"""
from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.pdf_mahnung import erstelle_mahnung_pdf
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1

MM = 72 / 25.4
UNT = dict(firmenname="Muster GmbH", vorname="Max", nachname="Muster", strasse="Weg", hausnummer="1",
           plz="12345", ort="Ort", iban="DE02 1203 0000 0000 2020 51")
LANG = "Stirnberg Haustechnik Sanitär Heizung Klima und Elektroinstallationen GmbH & Co. KG"


def _rechnung(firmenname):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(**UNT))
    k = Kunde(firmenname=firmenname, strasse="Hauptstraße", hausnummer="7", plz="12345", ort="Ort")
    s.add(k)
    s.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), ist_entwurf=False, kunde_id=k.id,
        positionen=[RechnungspositionCreate(beschreibung="Pos", menge=Decimal("1"), netto=Decimal("10"),
                                            ust_satz=Decimal("19"))]), s)
    rechnung = s.get(Rechnung, r.id)
    _SITZUNGEN.append(s)  # Session am Leben halten (lazy load im PDF)
    return rechnung


_SITZUNGEN = []


def _spans(pdf: bytes):
    seite = pymupdf.open(stream=pdf, filetype="pdf")[0]
    return [sp for b in seite.get_text("dict")["blocks"] for l in b.get("lines", [])
            for sp in l["spans"] if sp["text"].strip()]


def _pruefe_adressfeld(pdf: bytes):
    spans = _spans(pdf)
    # Adressfeld: links, zwischen 45 und 100 mm von oben – darf die Spalte ab 115 mm nicht erreichen
    adresse = [sp for sp in spans if sp["bbox"][0] < 25 * MM and 50 * MM < sp["bbox"][1] < 100 * MM]
    for sp in adresse:
        assert sp["bbox"][2] <= (20 + 90) * MM + 0.5, f"läuft in die Datumsspalte: {sp['text']!r}"
    text = " ".join(sp["text"] for sp in adresse)
    assert "Stirnberg" in text and "KG" in text and "Hauptstraße 7" in text
    return adresse


@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_langer_kundenname_bricht_um(erzeuge):
    r = _rechnung(LANG)
    adresse = _pruefe_adressfeld(erzeuge(r, UNT))
    fett = [sp for sp in adresse if "Bold" in sp["font"]]
    assert len(fett) >= 2  # Firmenname über zwei Zeilen, beide fett


def test_mahnung_langer_kundenname_bricht_um():
    class _Kunde:
        firmenname = LANG; vorname = nachname = z_hd = None
        strasse = "Hauptstraße"; hausnummer = "7"; plz = "12345"; ort = "Ort"; land = "DE"

    pdf = erstelle_mahnung_pdf(
        unternehmen=UNT, kunde=_Kunde(), mahnnummer="MA-1", bezeichnung="Zahlungserinnerung",
        datum="2026-12-01", mahntext="Text", positionen=[], offener_betrag_gesamt=0, mahngebuehr=0,
        verzugszinsen=0,
    )
    _pruefe_adressfeld(pdf)


def test_kurzer_kundenname_unveraendert():
    spans = _spans(generate_rechnung_pdf(_rechnung("Kunde GmbH"), UNT))
    groessen = {sp["text"]: round(sp["size"], 2) for sp in spans}
    assert groessen["Kunde GmbH"] == 9.5
    assert groessen["Hauptstraße 7"] == 9.5
