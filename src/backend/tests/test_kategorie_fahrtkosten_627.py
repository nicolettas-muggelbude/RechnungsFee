"""Issue #627 (Isabel): Die Kategorie hieß „Fahrtkosten Privat-PKW (0,10 €/km)“, gerechnet wird in der
EÜR aber mit 0,30 €/km - die 0,10 €/km gelten nur für die EKS. Neuer Name ohne Betrag, Beschreibung
nennt beide Sätze."""
from sqlalchemy import create_engine, text

from database.seed import (
    FAHRTKOSTEN_PKW_ALTBESCHREIBUNG, FAHRTKOSTEN_PKW_BESCHREIBUNG, FAHRTKOSTEN_PKW_NAME,
    STANDARD_KATEGORIEN,
)
from main import _benenne_fahrtkosten_pkw_627

ALT = "Fahrtkosten Privat-PKW (0,10 €/km)"


def _db(*zeilen):
    eng = create_engine("sqlite:///:memory:")
    conn = eng.connect()
    conn.execute(text("CREATE TABLE kategorien (id INTEGER PRIMARY KEY, name TEXT, beschreibung TEXT)"))
    for name, beschr in zeilen:
        conn.execute(text("INSERT INTO kategorien (name, beschreibung) VALUES (:n, :b)"), {"n": name, "b": beschr})
    return conn


def _alle(conn):
    return conn.execute(text("SELECT name, beschreibung FROM kategorien ORDER BY id")).fetchall()


def test_neuinstallation():
    kat = {k["name"]: k for k in STANDARD_KATEGORIEN}
    assert ALT not in kat
    assert kat[FAHRTKOSTEN_PKW_NAME]["beschreibung"] == FAHRTKOSTEN_PKW_BESCHREIBUNG
    assert "0,30 €/km" in FAHRTKOSTEN_PKW_BESCHREIBUNG and "0,10 €/km" in FAHRTKOSTEN_PKW_BESCHREIBUNG


def test_bestand_mit_standardtext():
    conn = _db((ALT, FAHRTKOSTEN_PKW_ALTBESCHREIBUNG))
    _benenne_fahrtkosten_pkw_627(conn)
    assert _alle(conn) == [(FAHRTKOSTEN_PKW_NAME, FAHRTKOSTEN_PKW_BESCHREIBUNG)]
    _benenne_fahrtkosten_pkw_627(conn)  # zweiter Lauf ändert nichts
    assert _alle(conn) == [(FAHRTKOSTEN_PKW_NAME, FAHRTKOSTEN_PKW_BESCHREIBUNG)]


def test_bestand_ohne_beschreibung():
    conn = _db((ALT, None))
    _benenne_fahrtkosten_pkw_627(conn)
    assert _alle(conn) == [(FAHRTKOSTEN_PKW_NAME, FAHRTKOSTEN_PKW_BESCHREIBUNG)]


def test_ganz_alter_name():
    conn = _db(("Fahrtkosten (km-Pauschale)", None))
    _benenne_fahrtkosten_pkw_627(conn)
    assert _alle(conn)[0][0] == FAHRTKOSTEN_PKW_NAME


def test_eigene_beschreibung_bleibt():
    conn = _db((ALT, "Meine Fahrten zum Kunden"))
    _benenne_fahrtkosten_pkw_627(conn)
    assert _alle(conn) == [(FAHRTKOSTEN_PKW_NAME, "Meine Fahrten zum Kunden")]


def test_selbst_umbenannt_bleibt():
    conn = _db(("Kilometergeld", FAHRTKOSTEN_PKW_ALTBESCHREIBUNG))
    _benenne_fahrtkosten_pkw_627(conn)
    assert _alle(conn) == [("Kilometergeld", FAHRTKOSTEN_PKW_ALTBESCHREIBUNG)]
