"""
EÜR Zeile 57: Vorsteuer auf erhaltenes Skonto wurde zur gezahlten Vorsteuer addiert - die Ausgaben
waren dadurch höher als der bezahlte Betrag.
"""
from datetime import date
from decimal import Decimal as D

import pytest

from api.euer import _berechne_euer, _berechne_euer_kategorien
from api.rechnungen import create_rechnung, storno_rechnung, zahlung_bar_erstellen
from api.schemas import StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from database.models import Kategorie, Unternehmen
from tests.test_ustva_skonto_eingang import ALT, NEU, _bezahlt, db  # noqa: F401


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_ausgaben_gleich_zahlbetrag(db, tag):  # noqa: F811
    db.query(Kategorie).filter(Kategorie.id == 1).update({"euer_zeile": 51})
    r = _bezahlt(db, [(1, "19")], tag=tag)
    eu = _berechne_euer(2026, db)
    assert (eu["zeilen"][51], eu["zeilen"][57], eu["ueberschuss"]) == (D("98.00"), D("18.62"), D("-116.62"))
    # Aufschlüsselung läuft über dieselbe Zuordnung
    assert sum(_berechne_euer_kategorien(2026, db)[57].values()) == D("18.62")
    storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    assert _berechne_euer(2026, db)["ueberschuss"] == D("0.00")


def test_kleinunternehmer(db):  # noqa: F811
    db.query(Unternehmen).update({"ist_kleinunternehmer": True})
    db.query(Kategorie).filter(Kategorie.id == 1).update({"euer_zeile": 51})
    _bezahlt(db, [(1, "19")])
    eu = _berechne_euer(2026, db)
    assert eu["ueberschuss"] == D("-116.62") and not eu["zeilen"].get(57)


def test_gewaehrtes_skonto_unveraendert(db):  # noqa: F811
    db.add(Kategorie(id=20, name="Betriebseinnahmen", kontenart="Erlös", konto_skr03="8400", euer_zeile=15,
                     vorsteuer_prozent=0, ust_satz_standard=19))
    db.add(Kategorie(id=21, name="Gewährte Skonti", kontenart="Erlös", konto_skr03="8736", vorsteuer_prozent=0,
                     ust_satz_standard=19))
    db.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=NEU, partner_freitext="Kunde", ist_entwurf=False,
        positionen=[RechnungspositionCreate(beschreibung="P", menge=D("1"), netto=D("100"), ust_satz=D("19"))]), db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(
        datum=date(2026, 11, 5), zahlungsart="Bank", betrag=D("116.62"), skonto_betrag=D("2.38")), db)
    assert _berechne_euer(2026, db)["ueberschuss"] == D("116.62")
