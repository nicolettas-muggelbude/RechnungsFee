"""
Issue #724 (pstirnberg): „Korrigierte Rechnung erfassen“ übernahm die Hauptkategorie der stornierten
Eingangsrechnung. Wurde im Formular eine andere Kategorie gewählt (nur die der Position), galten bei
der Zahlung und auf dem Erfassungsblatt weiter die alte Kategorie und damit kein § 13b.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import (
    create_rechnung, ersatzrechnung_erstellen, finalisiere_rechnung, storno_rechnung, update_rechnung,
    zahlung_bar_erstellen,
)
from api.schemas import StornoRequest
from api.schemas_rechnungen import (
    BarZahlungCreate, RechnungCreate, RechnungspositionCreate, RechnungUpdate,
)
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Rechnung, Unternehmen

TAG = date(2026, 8, 10)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    s.add(Kategorie(id=1, name="Wareneinkauf Drittland (ohne USt)", kontenart="Aufwand", konto_skr03="3200",
                    konto_skr04="5200", vorsteuer_prozent=0, ust_satz_standard=0))
    s.add(Kategorie(id=2, name="Drittland-Dienstleistungen (§13b Abs. 2)", kontenart="Aufwand",
                    konto_skr03="3125", konto_skr04="5925", vorsteuer_prozent=100, ust_satz_standard=19,
                    ust_sonderfall="13b_abs2"))
    s.add(Kategorie(id=3, name="Bürobedarf", kontenart="Aufwand", konto_skr03="4930", konto_skr04="6815",
                    vorsteuer_prozent=100, ust_satz_standard=19))
    s.commit()
    yield s
    s.close()


def _pos(kat, satz="19", netto="14.00"):
    return RechnungspositionCreate(beschreibung="Abo", menge=Decimal("1"), netto=Decimal(netto),
                                   ust_satz=Decimal(satz), kategorie_id=kat)


def _ersatz(db):
    """Bezahlte Rechnung auf Kategorie 1 (setzt die Hauptkategorie), storniert, korrigierte Rechnung."""
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=TAG, partner_freitext="Lieferant", externe_belegnr="A-1",
        eingabemodus="brutto", ist_entwurf=False, positionen=[_pos(1, "0")]), db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=TAG, zahlungsart="Bank", kategorie_id=1), db)
    storno_rechnung(r.id, StornoRequest(grund="falsche Kategorie"), db)
    e = ersatzrechnung_erstellen(r.id, db)
    assert e.kategorie_id == 1
    return e


def _speichern(db, e, positionen, ist_entwurf=False):
    # wie das Formular: Hauptkategorie unverändert mitgeschickt
    return update_rechnung(e.id, RechnungUpdate(
        kategorie_id=e.kategorie_id, externe_belegnr="A-2", ist_entwurf=ist_entwurf, positionen=positionen), db)


def test_neue_kategorie_gilt_fuer_rechnung_und_zahlung(db):
    e = _ersatz(db)
    neu = _speichern(db, e, [_pos(2)])
    assert neu.kategorie_id == 2 and neu.brutto_gesamt == Decimal("14.00")
    # ohne Angabe der Kategorie: es gilt die der Rechnung
    zahlung_bar_erstellen(e.id, BarZahlungCreate(datum=TAG, zahlungsart="Bank"), db)
    j = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == e.id).one()
    assert (j.kategorie_id, j.ust_sonderfall) == (2, "13b_abs2")
    assert (j.netto_betrag, j.ust_betrag, j.vorsteuer_betrag, j.brutto_betrag) == (
        Decimal("14.00"), Decimal("2.66"), Decimal("2.66"), Decimal("14.00"))


def test_verschiedene_kategorien_keine_hauptkategorie(db):
    assert _speichern(db, _ersatz(db), [_pos(2), _pos(3)]).kategorie_id is None


@pytest.mark.parametrize("positionen", [[_pos(1, "0"), _pos(3)], [_pos(None), _pos(3)]])
def test_hauptkategorie_bleibt_wenn_noch_gebraucht(db, positionen):
    """Kommt sie noch vor oder hat eine Position keine eigene, bleibt sie stehen."""
    assert _speichern(db, _ersatz(db), positionen, ist_entwurf=True).kategorie_id == 1


def test_entwurf_von_vor_dem_fix_beim_finalisieren(db):
    e = _ersatz(db)
    _speichern(db, e, [_pos(2)], ist_entwurf=True)
    r = db.get(Rechnung, e.id)
    r.kategorie_id = 1  # Stand, wie ihn ältere Versionen gespeichert haben
    db.commit()
    assert finalisiere_rechnung(e.id, db).kategorie_id == 2
