"""
Artikel-Verlauf (Variante A): Bestandsbewegungen eines Artikels mit laufendem Bestand.

Grundlage sind die Lagerbewegungen. Der Anfangsbestand wird aus bestand_aktuell
zurückgerechnet, damit der letzte Eintrag exakt auf den geführten Bestand läuft.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api.artikel import get_artikel_verlauf
from database.connection import Base
from database.models import (
    Artikel, Lagerbewegung, Lieferant, Rechnung, Unternehmen,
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


def _bewegung(db, menge, art="abgang", tage_zurueck=0, **kwargs):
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


def _rechnung(db, nummer="RE-260001") -> Rechnung:
    rechnung = Rechnung(typ="ausgang", rechnungsnummer=nummer, datum=HEUTE,
                        netto_gesamt=Decimal("10"), ust_gesamt=Decimal("1.9"),
                        brutto_gesamt=Decimal("11.9"))
    db.add(rechnung)
    db.commit()
    return rechnung


def test_leerer_verlauf(db):
    _artikel(db).bestand_aktuell = Decimal("5")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege == []
    assert verlauf.anfangsbestand == Decimal("5")
    assert verlauf.endbestand == Decimal("5")
    assert verlauf.abgang == Decimal("0")


def test_laufender_bestand(db):
    _bewegung(db, "-4", "abgang", tage_zurueck=3)
    _bewegung(db, "4", "storno", tage_zurueck=2)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=1, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("8")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert [e.bestand_danach for e in verlauf.eintraege] == [
        Decimal("6"), Decimal("10"), Decimal("8"),
    ]
    assert verlauf.anfangsbestand == Decimal("10")
    assert verlauf.abgang == Decimal("-6")
    assert verlauf.storno_abgang == Decimal("4")
    assert verlauf.endbestand == Decimal("8")


def test_zeitraumfilter_setzt_anfangsbestand(db):
    _bewegung(db, "-10", "abgang", tage_zurueck=10)
    _bewegung(db, "-3", "abgang", tage_zurueck=5)
    _bewegung(db, "-2", "abgang", tage_zurueck=1)
    _artikel(db).bestand_aktuell = Decimal("-15")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, von=HEUTE - timedelta(days=6), db=db)

    # Die Bewegung von vor 5 Tagen liegt noch im Zeitraum, nur die von vor 10 Tagen davor.
    assert verlauf.anfangsbestand == Decimal("-10")
    assert len(verlauf.eintraege) == 2
    assert verlauf.endbestand == Decimal("-15")
    assert verlauf.abgang == Decimal("-5")


def test_bis_filter(db):
    _bewegung(db, "-10", "abgang", tage_zurueck=10)
    _bewegung(db, "-3", "abgang", tage_zurueck=1)
    _artikel(db).bestand_aktuell = Decimal("-13")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, bis=HEUTE - timedelta(days=5), db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.endbestand == Decimal("-10")


def test_art_filter(db):
    _bewegung(db, "-10", "abgang", tage_zurueck=3)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=2, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("-12")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, art="abzug_manuell", db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.eintraege[0].art_label == "Manueller Abzug"
    assert verlauf.eintraege[0].kommentar == "Bruch"


@pytest.mark.parametrize("art", ["quatsch", "zugang", "zugang_storno"])
def test_unbekannte_art_422(db, art):
    with pytest.raises(HTTPException) as fehler:
        get_artikel_verlauf(_artikel(db).id, art=art, db=db)
    assert fehler.value.status_code == 422


def test_unbekannter_artikel_404(db):
    with pytest.raises(HTTPException) as fehler:
        get_artikel_verlauf(999, db=db)
    assert fehler.value.status_code == 404


def test_herkunft_rechnung(db):
    rechnung = _rechnung(db)
    _bewegung(db, "-1", "abgang", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("-1")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege[0].herkunft == "Rechnung RE-260001"
    assert verlauf.eintraege[0].herkunft_id == rechnung.id


def test_art_filter_laufender_bestand_zaehlt_alle_bewegungen(db):
    _bewegung(db, "-10", "abgang", tage_zurueck=3)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=2, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("8")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, art="abzug_manuell", db=db)

    assert verlauf.anfangsbestand == Decimal("20")
    assert verlauf.eintraege[0].bestand_danach == Decimal("8")
    assert verlauf.endbestand == Decimal("8")


def test_herkunft_lieferschein(db):
    lieferschein = _rechnung(db, "LS-260001")
    lieferschein.dokument_typ = "Lieferschein"
    db.commit()
    _bewegung(db, "-1", "abgang", tage_zurueck=1, rechnung_id=lieferschein.id)
    _artikel(db).bestand_aktuell = Decimal("-1")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.eintraege[0].herkunft == "Lieferschein LS-260001"


def test_manuelle_bestandskorrektur_wird_zurueckgerechnet(db):
    """bestand_aktuell kann ohne Bewegung geändert werden – der Verlauf muss trotzdem
    exakt auf den geführten Bestand laufen."""
    _bewegung(db, "-10", "abgang", tage_zurueck=2)
    _artikel(db).bestand_aktuell = Decimal("7")  # Korrektur ohne Bewegung
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.anfangsbestand == Decimal("17")
    assert verlauf.endbestand == Decimal("7")
    assert verlauf.endbestand == verlauf.bestand_aktuell


# ---------------------------------------------------------------------------
# Stornierungen: stornierte Bewegungen blähen den Abgang nicht auf
# ---------------------------------------------------------------------------

def test_stornierter_abgang_zaehlt_nicht_als_abgang(db):
    rechnung = _rechnung(db, "RE-260009")
    _bewegung(db, "-2", "abgang", tage_zurueck=2, rechnung_id=rechnung.id)
    _bewegung(db, "2", "storno", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.abgang == Decimal("0")
    assert verlauf.storno_abgang == Decimal("2")
    assert verlauf.endbestand == Decimal("0")
    abgang = next(e for e in verlauf.eintraege if e.art == "abgang")
    assert abgang.storniert is True


def test_storno_ausserhalb_des_zeitraums_markiert_trotzdem(db):
    """Der Storno liegt nach dem Filterende – der Abgang muss trotzdem als storniert
    erkennbar sein, sonst wirkt er im Zeitraum wirksam."""
    rechnung = _rechnung(db, "RE-260010")
    _bewegung(db, "-2", "abgang", tage_zurueck=10, rechnung_id=rechnung.id)
    _bewegung(db, "2", "storno", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, bis=HEUTE - timedelta(days=5), db=db)

    assert len(verlauf.eintraege) == 1
    assert verlauf.eintraege[0].storniert is True
    assert verlauf.storno_abgang == Decimal("0")  # Storno liegt ausserhalb des Zeitraums


def test_storno_filter_zeigt_nur_stornos(db):
    rechnung = _rechnung(db, "RE-260011")
    _bewegung(db, "-2", "abgang", tage_zurueck=2, rechnung_id=rechnung.id)
    _bewegung(db, "2", "storno", tage_zurueck=1, rechnung_id=rechnung.id)
    _artikel(db).bestand_aktuell = Decimal("0")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, art="storno", db=db)

    assert [e.art for e in verlauf.eintraege] == ["storno"]
    assert verlauf.storno_abgang == Decimal("2")


def test_manueller_abzug_zaehlt_als_abgang(db):
    _bewegung(db, "-10", "abgang", tage_zurueck=3)
    _bewegung(db, "-2", "abzug_manuell", tage_zurueck=2, kommentar="Bruch")
    _artikel(db).bestand_aktuell = Decimal("-12")
    db.commit()

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)

    assert verlauf.abgang == Decimal("-12")
    assert verlauf.endbestand == Decimal("-12")


# ---------------------------------------------------------------------------
# Migration 223: Kommentar ergänzen, rechnung_id nullable machen
# ---------------------------------------------------------------------------

def _alte_lagerbewegungen(conn) -> None:
    conn.execute(text("""
        CREATE TABLE lagerbewegungen (
            id INTEGER NOT NULL PRIMARY KEY,
            artikel_id INTEGER NOT NULL,
            rechnung_id INTEGER NOT NULL,
            menge NUMERIC(10, 3) NOT NULL,
            art VARCHAR(20) NOT NULL,
            erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """))
    conn.execute(text(
        "INSERT INTO lagerbewegungen (id, artikel_id, rechnung_id, menge, art) "
        "VALUES (1, 7, 3, -2, 'abgang')"
    ))


def test_migration_223_macht_rechnung_id_nullable():
    from main import _migration_223

    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        _alte_lagerbewegungen(conn)
        _migration_223(conn)
        _migration_223(conn)  # zweiter Lauf ändert nichts

        spalten = {r[1]: r for r in conn.execute(text("PRAGMA table_info(lagerbewegungen)"))}
        assert "kommentar" in spalten
        assert spalten["rechnung_id"][3] == 0  # notnull = 0
        zeile = conn.execute(text(
            "SELECT artikel_id, rechnung_id, menge, art FROM lagerbewegungen"
        )).one()
        assert tuple(zeile) == (7, 3, -2, "abgang")


# ---------------------------------------------------------------------------
# Bestandszähler: die Korrektur ist eine Bewegung mit Kommentar
# ---------------------------------------------------------------------------

def test_bestandskorrektur_erscheint_im_verlauf(db):
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    _bewegung(db, "-4", "abgang", tage_zurueck=3)
    _artikel(db).bestand_aktuell = Decimal("6")
    db.commit()

    update_artikel(_artikel(db).id, ArtikelUpdate(bestand_aktuell=Decimal("9")), db=db)

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)
    korrektur = next(e for e in verlauf.eintraege if e.art == "korrektur")

    assert korrektur.art_label == "Bestandskorrektur"
    assert korrektur.menge == Decimal("3")
    assert korrektur.bestand_danach == Decimal("9")
    assert korrektur.kommentar == "Bestand von 6 auf 9 Stk. gesetzt"
    assert verlauf.korrektur == Decimal("3")
    assert verlauf.endbestand == Decimal("9")
    assert verlauf.endbestand == verlauf.bestand_aktuell


def test_bestandskorrektur_mit_eigenem_kommentar(db):
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    _artikel(db).bestand_aktuell = Decimal("6")
    db.commit()

    update_artikel(
        _artikel(db).id,
        ArtikelUpdate(bestand_aktuell=Decimal("4"), bestand_kommentar="  Inventur  "),
        db=db,
    )

    verlauf = get_artikel_verlauf(_artikel(db).id, db=db)
    korrektur = next(e for e in verlauf.eintraege if e.art == "korrektur")

    assert korrektur.kommentar == "Inventur"
    assert korrektur.menge == Decimal("-2")
    assert verlauf.korrektur == Decimal("-2")


def test_unveraenderter_bestand_erzeugt_keine_bewegung(db):
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    _artikel(db).bestand_aktuell = Decimal("6")
    db.commit()

    update_artikel(_artikel(db).id, ArtikelUpdate(bestand_aktuell=Decimal("6")), db=db)

    assert db.query(Lagerbewegung).count() == 0


def test_korrektur_ohne_lagerfuehrung_erzeugt_keine_bewegung(db):
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    artikel = _artikel(db)
    artikel.lager_aktiv = False
    artikel.bestand_aktuell = Decimal("6")
    db.commit()

    update_artikel(artikel.id, ArtikelUpdate(bestand_aktuell=Decimal("9")), db=db)

    assert db.query(Lagerbewegung).count() == 0


# ---------------------------------------------------------------------------
# Lagerführung im Unternehmen abschalten: bestehende Artikel bleiben bearbeitbar
# ---------------------------------------------------------------------------

def test_bestehender_lagerartikel_bleibt_bearbeitbar(db):
    """Das Formular sendet lager_aktiv unverändert mit – das darf kein 409 auslösen,
    wenn die Lagerführung im Unternehmen abgeschaltet wurde."""
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    db.query(Unternehmen).one().lagerführung_aktiv = False
    db.commit()
    assert _artikel(db).lager_aktiv is True

    geaendert = update_artikel(
        _artikel(db).id,
        ArtikelUpdate(bezeichnung="Schraube M8", lager_aktiv=True),
        db=db,
    )

    assert geaendert.bezeichnung == "Schraube M8"
    assert geaendert.lager_aktiv is True


def test_lagerfuehrung_einschalten_bleibt_gesperrt(db):
    from api.artikel import update_artikel
    from api.schemas_artikel import ArtikelUpdate

    db.query(Unternehmen).one().lagerführung_aktiv = False
    artikel = _artikel(db)
    artikel.lager_aktiv = False
    db.commit()

    with pytest.raises(HTTPException) as fehler:
        update_artikel(artikel.id, ArtikelUpdate(lager_aktiv=True), db=db)
    assert fehler.value.status_code == 409
