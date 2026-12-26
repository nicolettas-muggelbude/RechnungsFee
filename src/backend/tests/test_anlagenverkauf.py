"""
Verkauf eines Anlageguts (Rückfrage per Mail, Dezember 2026): RechnungsFee kannte die EÜR-Zeilen
19 (Veräußerung von Anlagevermögen, Kz 102) und 38 (Restbuchwerte der ausgeschiedenen
Anlagegüter, Kz 135) nicht. Jetzt: Kategorie „Erlöse aus Anlagenverkauf“ (Zeile 19), Restbuchwert
automatisch aus dem Verkaufsdatum im Anlagenverzeichnis (Zeile 38, Vordruck 2026: 39), auch im
Cockpit. Der Restbuchwert wird nicht gebucht (kein Geldfluss).
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.anlageverzeichnis import restbuchwert_bei_verkauf
from api.cockpit import RESTBUCHWERT_KATEGORIE, get_cockpit
from api.euer import _berechne_euer, euer_berechnen, euer_zeilen_auswahl
from api.kategorien import _pruefe_euer_zeile
from database.connection import Base
from database.models import Anlagegut, Journaleintrag, Kategorie, Unternehmen
from database.seed import ANLAGENVERKAUF_KATEGORIE, STANDARD_KATEGORIEN


def _gut(**kw) -> Anlagegut:
    daten = dict(bezeichnung="Canon R8", typ="sonstig", kaufdatum=date(2024, 1, 10),
                 kaufpreis_netto=Decimal("3600"), nutzungsdauer_jahre=3, afa_methode="linear",
                 privat_anteil_prozent=Decimal("0"), afa_sofort=False, verkauft_am=None, aktiv=True)
    daten.update(kw)
    return Anlagegut(**daten)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Testfirma", strasse="Str.", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    s.add(Kategorie(**ANLAGENVERKAUF_KATEGORIE))
    s.commit()
    yield s
    s.close()


# --- Restbuchwert ----------------------------------------------------------------------------

def test_restbuchwert_im_verkaufsjahr():
    g = _gut(verkauft_am=date(2026, 5, 3))
    # 2024: 1200, 2025: 1200, 2026: Januar–Mai = 500 → Rest 700
    assert restbuchwert_bei_verkauf(g, 2026) == Decimal("700.00")
    assert restbuchwert_bei_verkauf(g, 2025) == Decimal("0")
    assert restbuchwert_bei_verkauf(_gut(), 2026) == Decimal("0")


def test_restbuchwert_voll_trotz_privatanteil():
    g = _gut(privat_anteil_prozent=Decimal("30"), verkauft_am=date(2026, 5, 3))
    assert restbuchwert_bei_verkauf(g, 2026) == Decimal("700.00")


def test_restbuchwert_nach_nutzungsdauer_null():
    g = _gut(verkauft_am=date(2028, 3, 1))
    assert restbuchwert_bei_verkauf(g, 2028) == Decimal("0.00")


def test_restbuchwert_sofortabzug_null():
    g = _gut(typ="edv", nutzungsdauer_jahre=1, afa_sofort=True, kaufdatum=date(2026, 2, 1),
             verkauft_am=date(2026, 9, 1))
    assert restbuchwert_bei_verkauf(g, 2026) == Decimal("0.00")


# --- EÜR -------------------------------------------------------------------------------------

def test_euer_zeile_19_und_38(db):
    db.add(_gut(verkauft_am=date(2026, 5, 3)))
    kat = db.query(Kategorie).one()
    db.add(Journaleintrag(datum=date(2026, 5, 3), belegnr="260001", beschreibung="Verkauf Canon R8",
                          kategorie_id=kat.id, zahlungsart="Bank", art="Einnahme",
                          netto_betrag=Decimal("1000.00"), ust_satz=Decimal("19"),
                          ust_betrag=Decimal("190.00"), brutto_betrag=Decimal("1190.00")))
    db.commit()
    daten = _berechne_euer(2026, db)
    assert daten["zeilen"][19] == Decimal("1000.00")
    assert daten["zeilen"][17] == Decimal("190.00")
    assert daten["zeilen"][38] == Decimal("700.00")
    assert daten["zeilen"][33] == Decimal("500.00")
    assert daten["aveur_restbuchwert"] == Decimal("700.00")
    # Einnahmen 1000 + 190, Ausgaben 500 AfA + 700 Restbuchwert
    assert daten["gewinn_verlust"] == Decimal("-10.00")
    # Vordruck 2026: Zeile 38 → 39, Einnahmen unverändert
    erg = euer_berechnen(jahr=2026, db=db)
    nummern = {z.zeile for z in erg.zeilen}
    assert {19, 39} <= nummern and erg.zeile_restbuchwert == 39


def test_inaktives_gut_zaehlt_nicht(db):
    db.add(_gut(verkauft_am=date(2026, 5, 3), aktiv=False))
    db.commit()
    assert 38 not in _berechne_euer(2026, db)["zeilen"]


def test_zeile_38_nicht_als_kategorie_waehlbar():
    zeilen = {z["zeile"] for z in euer_zeilen_auswahl()}
    assert 19 in zeilen and 38 not in zeilen
    _pruefe_euer_zeile(19)
    with pytest.raises(HTTPException):
        _pruefe_euer_zeile(38)


# --- Cockpit ---------------------------------------------------------------------------------

def test_cockpit_restbuchwert_im_verkaufsmonat(db):
    db.add(_gut(verkauft_am=date(2026, 5, 3)))
    db.commit()
    mai = get_cockpit(zeitraum="monat", wert="2026-05", db=db)
    assert mai["kpis"]["ausgaben"] == 800.0   # 100 AfA + 700 Restbuchwert
    namen = {k["name"] for k in mai["ausgaben_kategorien"]}
    assert RESTBUCHWERT_KATEGORIE in namen
    assert get_cockpit(zeitraum="monat", wert="2026-06", db=db)["kpis"]["ausgaben"] == 0


# --- Kategorie -------------------------------------------------------------------------------

def test_kategorie_in_seed():
    namen = {k["name"] for k in STANDARD_KATEGORIEN}
    assert ANLAGENVERKAUF_KATEGORIE["name"] in namen
    assert ANLAGENVERKAUF_KATEGORIE["euer_zeile"] == 19
