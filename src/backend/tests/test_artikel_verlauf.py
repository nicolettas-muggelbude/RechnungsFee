"""
Artikel-Verlauf (Variante A): Bestandsbewegungen eines Artikels mit laufendem Bestand.

Grundlage sind die Lagerbewegungen. Der Anfangsbestand wird aus bestand_aktuell
zurückgerechnet, damit der letzte Eintrag exakt auf den geführten Bestand läuft.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import get_artikel_verlauf
from database.connection import Base
from database.models import (
    Artikel, Lagerbewegung, Lieferant, Rechnung, Unternehmen,
)

# Wareneingang gehört zum Lieferschein-Zweig. Auf einem Stand ohne diese Modelle laufen die
# beiden Herkunftstests nicht – der Verlauf selbst bleibt importierbar und testbar.
try:
    from database.models import (
        WareneingangAnlieferung, WareneingangAnlieferungPosition, WareneingangLieferschein,
        WareneingangPosition,
    )
    HAT_WARENEINGANG = True
except ImportError:
    HAT_WARENEINGANG = False

ohne_wareneingang = pytest.mark.skipif(
    not HAT_WARENEINGANG, reason="Wareneingang-Modelle fehlen in diesem Stand"
)

HEUTE = date.today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
    session.add(Lieferant(firmenname="Schrauben Groß"))
    session.add(Artikel(artikelnummer="ART-1", bezeichnung="Schraube M6", typ="artikel",
                        einheit="Stk.", vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"),
                        steuersatz=Decimal("19"), lager_aktiv=True, bestand_aktuell=Decimal("0")))
    session.commit()
    yield session
    session.close()


def _artikel(db) -> Artikel:
    return db.query(Artikel).one()


def _bewegung(db, menge, art="zugang", tage_zurueck=0, **kwargs):
    b = Lagerbewegung(
        artikel_id=_artikel(db).id,
        menge=Decimal(menge),
        art=art,
        erstellt_am=datetime.combine(HEUTE - timedelta(days=tage_zurueck), datetime.min.time()),
        **kwargs,
    )
    db.add(b)
    db.commit()
    return b


def test_leerer_verlauf(db):
    _artikel(db).bestand_aktuell = Decimal("5")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege == []
    assert verlauf.anfangsbestand == Decimal("5")
    assert verlauf.endbestand == Decimal("5")
    assert verlauf.zugang == Decimal("0")
    assert verlauf.abgang == Decimal("0")


def test_laufender_bestand(db):
    _bewegung(db, "10", "zugang", tage_zurueck=3)
    _bewegung(db, "-4", "abgang", tage_zurueck=2)
    _bewegung(db, "2", "zugang", tage_zurueck=1)
    _artikel(db).bestand_aktuell = Decimal("8")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert [e.bestand_danach for e in verlauf.eintraege] == [
        Decimal("10"), Decimal("6"), Decimal("8"),
    ]
    assert verlauf.anfangsbestand == Decimal("0")
    assert verlauf.zugang == Decimal("12")
    assert verlauf.abgang == Decimal("-4")
    assert verlauf.endbestand == Decimal("8")


def test_zeitraumfilter_setzt_anfangsbestand(db):
    _bewegung(db, "10", "zugang", tage_zurueck=10)
    _bewegung(db, "-3", "abgang", tage_zurueck=5)
    _bewegung(db, "-2", "abgang", tage_zurueck=1)
    _artikel(db).bestand_aktuell = Decimal("5")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, von=HEUTE - timedelta(days=6), db=db)

    # Die Bewegung von vor 5 Tagen liegt noch im Zeitraum, nur die von vor 10 Tagen davor.
    assert verlauf.anfangsbestand == Decimal("10")
    assert len(verlauf.eintraege) == 2
    assert verlauf.endbestand == Decimal("5")
    assert verlauf.zugang == Decimal("0")
    assert verlauf.abgang == Decimal("-5")


def test_bis_filter(db):
    _bewegung(db, "10", "zugang", tage_zurueck=10)
    _bewegung(db, "-3", "abgang", tage_zurueck=1)
    _artikel(db).bestand_aktuell = Decimal("7")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, bis=HEUTE - timedelta(days=5), db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.endbestand == Decimal("10")


def test_art_filter(db):
    _bewegung(db, "10", "zugang", tage_zurueck=3)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=2, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("8")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, art="abzug_manuell", db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.eintraege[0].art_label == "Manueller Abzug"
    assert verlauf.eintraege[0].kommentar == "Bruch"


def test_unbekannte_art_422(db):
    with pytest.raises(HTTPException) as fehler:
        get_artikel_verlauf(_artikel(db).id, art="quatsch", db=db)
    assert fehler.value.status_code == 422


def test_unbekannter_artikel_404(db):
    with pytest.raises(HTTPException) as fehler:
        get_artikel_verlauf(999, db=db)
    assert fehler.value.status_code == 404


def test_herkunft_rechnung(db):
    rechnung = Rechnung(typ="ausgang", rechnungsnummer="RE-260001", datum=HEUTE,
                        netto_gesamt=Decimal("10"), ust_gesamt=Decimal("1.9"),
                        brutto_gesamt=Decimal("11.9"))
    db.add(rechnung)
    db.commit()
    _bewegung(db, "-1", "abgang", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("-1")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege[0].herkunft == "Rechnung RE-260001"
    assert verlauf.eintraege[0].herkunft_id == rechnung.id


@ohne_wareneingang
def test_herkunft_wareneingang(db):
    lieferschein = WareneingangLieferschein(
        lieferscheinnummer="LS-77", eigene_nummer="WE-260001",
        lieferant_id=db.query(Lieferant).one().id, datum=HEUTE, status="vollstaendig",
    )
    db.add(lieferschein)
    db.flush()
    position = WareneingangPosition(
        lieferschein_id=lieferschein.id, position_nr=1, artikel_id=_artikel(db).id,
        beschreibung="Schraube M6", menge_soll=Decimal("5"), einheit="Stk.",
    )
    db.add(position)
    db.flush()
    anlieferung = WareneingangAnlieferung(
        lieferschein_id=lieferschein.id, ankunftsdatum=HEUTE,
    )
    db.add(anlieferung)
    db.flush()
    anlieferung_position = WareneingangAnlieferungPosition(
        anlieferung_id=anlieferung.id, wareneingang_position_id=position.id, menge=Decimal("5"),
    )
    db.add(anlieferung_position)
    db.commit()

    _bewegung(db, "5", "zugang", tage_zurueck=1,
              wareneingang_anlieferung_position_id=anlieferung_position.id)
    _artikel(db).bestand_aktuell = Decimal("5")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege[0].herkunft == "Wareneingang WE-260001"
    assert verlauf.eintraege[0].herkunft_id == lieferschein.id


def test_manuelle_bestandskorrektur_wird_zurueckgerechnet(db):
    """bestand_aktuell kann ohne Bewegung geändert werden – der Verlauf muss trotzdem
    exakt auf den geführten Bestand laufen."""
    _bewegung(db, "10", "zugang", tage_zurueck=2)
    _artikel(db).bestand_aktuell = Decimal("7")  # Korrektur ohne Bewegung
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.anfangsbestand == Decimal("-3")
    assert verlauf.endbestand == Decimal("7")
    assert verlauf.endbestand == verlauf.bestand_aktuell


# ---------------------------------------------------------------------------
# Stornierungen: stornierte Bewegungen blähen Zugang/Abgang nicht auf
# ---------------------------------------------------------------------------

def _wareneingang_position(db, menge="5"):
    lieferschein = WareneingangLieferschein(
        lieferscheinnummer="LS-88", eigene_nummer="WE-260002",
        lieferant_id=db.query(Lieferant).one().id, datum=HEUTE, status="vollstaendig",
    )
    db.add(lieferschein)
    db.flush()
    position = WareneingangPosition(
        lieferschein_id=lieferschein.id, position_nr=1, artikel_id=_artikel(db).id,
        beschreibung="Schraube M6", menge_soll=Decimal(menge), einheit="Stk.",
    )
    db.add(position)
    db.flush()
    anlieferung = WareneingangAnlieferung(lieferschein_id=lieferschein.id, ankunftsdatum=HEUTE)
    db.add(anlieferung)
    db.flush()
    anlieferung_position = WareneingangAnlieferungPosition(
        anlieferung_id=anlieferung.id, wareneingang_position_id=position.id, menge=Decimal(menge),
    )
    db.add(anlieferung_position)
    db.commit()
    return anlieferung_position


@ohne_wareneingang
def test_stornierter_zugang_zaehlt_nicht_als_zugang(db):
    ap = _wareneingang_position(db, "5")
    _bewegung(db, "5", "zugang", tage_zurueck=2,
              wareneingang_anlieferung_position_id=ap.id)
    _bewegung(db, "-5", "zugang_storno", tage_zurueck=1,
              wareneingang_anlieferung_position_id=ap.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.zugang == Decimal("0")
    assert verlauf.abgang == Decimal("0")
    assert verlauf.storno_zugang == Decimal("5")
    assert verlauf.endbestand == Decimal("0")
    assert verlauf.endbestand == verlauf.bestand_aktuell


@ohne_wareneingang
def test_stornierter_zugang_ist_markiert(db):
    ap = _wareneingang_position(db, "5")
    _bewegung(db, "5", "zugang", tage_zurueck=2,
              wareneingang_anlieferung_position_id=ap.id)
    _bewegung(db, "-5", "zugang_storno", tage_zurueck=1,
              wareneingang_anlieferung_position_id=ap.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)
    zugang = next(e for e in verlauf.eintraege if e.art == "zugang")
    storno = next(e for e in verlauf.eintraege if e.art == "zugang_storno")

    assert zugang.storniert is True
    assert storno.storniert is False


@ohne_wareneingang
def test_wirksamer_zugang_bleibt_gezaehlt(db):
    ap = _wareneingang_position(db, "5")
    _bewegung(db, "5", "zugang", tage_zurueck=1,
              wareneingang_anlieferung_position_id=ap.id)
    _artikel(db).bestand_aktuell = Decimal("5")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.zugang == Decimal("5")
    assert verlauf.storno_zugang == Decimal("0")
    assert verlauf.eintraege[0].storniert is False


def test_stornierter_abgang_zaehlt_nicht_als_abgang(db):
    rechnung = Rechnung(typ="ausgang", rechnungsnummer="RE-260009", datum=HEUTE,
                        netto_gesamt=Decimal("10"), ust_gesamt=Decimal("1.9"),
                        brutto_gesamt=Decimal("11.9"))
    db.add(rechnung)
    db.commit()
    _bewegung(db, "-2", "abgang", tage_zurueck=2, rechnung_id=rechnung.id)
    _bewegung(db, "2", "storno", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.abgang == Decimal("0")
    assert verlauf.zugang == Decimal("0")
    assert verlauf.storno_abgang == Decimal("2")
    assert verlauf.endbestand == Decimal("0")
    abgang = next(e for e in verlauf.eintraege if e.art == "abgang")
    assert abgang.storniert is True


@ohne_wareneingang
def test_storno_ausserhalb_des_zeitraums_markiert_trotzdem(db):
    """Der Storno liegt nach dem Filterende – die Lieferung muss trotzdem als storniert
    erkennbar sein, sonst wirkt der Zugang im Zeitraum wirksam."""
    ap = _wareneingang_position(db, "5")
    _bewegung(db, "5", "zugang", tage_zurueck=10,
              wareneingang_anlieferung_position_id=ap.id)
    _bewegung(db, "-5", "zugang_storno", tage_zurueck=1,
              wareneingang_anlieferung_position_id=ap.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, bis=HEUTE - timedelta(days=5), db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.eintraege[0].storniert is True
    assert verlauf.storno_zugang == Decimal("0")  # Storno liegt ausserhalb des Zeitraums


@ohne_wareneingang
def test_storno_filter_zeigt_nur_stornos(db):
    ap = _wareneingang_position(db, "5")
    _bewegung(db, "5", "zugang", tage_zurueck=2,
              wareneingang_anlieferung_position_id=ap.id)
    _bewegung(db, "-5", "zugang_storno", tage_zurueck=1,
              wareneingang_anlieferung_position_id=ap.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, art="zugang_storno", db=db)

    assert [e.art for e in verlauf.eintraege] == ["zugang_storno"]
    assert verlauf.storno_zugang == Decimal("5")


def test_manueller_abzug_zaehlt_als_abgang(db):
    _bewegung(db, "10", "zugang", tage_zurueck=3)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=2, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("8")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.zugang == Decimal("10")
    assert verlauf.abgang == Decimal("-2")
    assert verlauf.endbestand == Decimal("8")
