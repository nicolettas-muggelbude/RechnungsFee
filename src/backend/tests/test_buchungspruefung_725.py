"""
Issue #725 (pstirnberg): Buchungsprüfung vor UStVA und DATEV-Export. Genauso wichtig wie die Treffer
sind die Fälle, in denen nichts gemeldet werden darf.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api.journal import create_eintrag, storno_eintrag
from api.rechnungen import create_rechnung, storno_rechnung, zahlung_bar_erstellen, zahlung_korrigieren, ZahlungKorrigieren
from api.schemas import JournalEintragCreate, StornoRequest
from api.schemas_rechnungen import (
    BarZahlungCreate, RechnungCreate, RechnungspositionCreate,
)
from api.ustva import GeprueftRequest, buchungen_pruefen, pruefung_geprueft
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Lieferant, Rechnung, Unternehmen, VorsteuerAnspruch
from database.seed import seed_kategorien, seed_nummernkreise
from utils.buchungspruefung import land_kategorie_hinweis, pruefe_buchungen

ALT = date(2026, 8, 10)    # vor dem Stichtag der Vorsteuer nach Rechnungsdatum
NEU = date(2026, 11, 10)   # danach
D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    seed_kategorien(s)
    seed_nummernkreise(s)
    # kommen in der App über _migrate_kategorien() dazu
    for name, skr03, skr04, sf in [
        ("EU-Dienstleistungen (§13b Abs. 1)", "3123", "5923", "13b_abs1"),
        ("Drittland-Dienstleistungen (§13b Abs. 2)", "3125", "5925", "13b_abs2"),
        ("Bauleistungen / §13b Abs. 2", "3120", "5920", "13b_abs2"),
    ]:
        s.add(Kategorie(name=name, kontenart="Aufwand", konto_skr03=skr03, konto_skr04=skr04,
                        vorsteuer_prozent=100, ust_satz_standard=19, ust_sonderfall=sf, euer_zeile=60))
    for i, (land, idnr) in enumerate([("DE", None), ("GB", None), ("IE", "IE1234567A"), ("LU", "DE814584193")], 1):
        s.add(Lieferant(id=i, firmenname=f"Lieferant {land}", land=land, ust_idnr=idnr))
    s.commit()
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter(Kategorie.name.startswith(name)).first()


def _rechnung(db, kat, satz="19", netto="100.00", tag=ALT, lieferant=1, **extra):
    kats = kat if isinstance(kat, list) else [kat]
    return create_rechnung(RechnungCreate(
        typ="eingang", datum=tag, lieferant_id=lieferant, externe_belegnr="A-1", ist_entwurf=False,
        positionen=[RechnungspositionCreate(
            beschreibung="Position", menge=D("1"), netto=D(netto), ust_satz=D(satz),
            kategorie_id=_kat(db, k).id if k else None) for k in kats], **extra), db)


def _zahlen(db, r, kat=None, tag=None, **extra):
    # wie das Zahlungsfenster: vorbelegt mit der Kategorie der ersten Position
    kat_id = _kat(db, kat).id if kat else r.positionen[0].kategorie_id
    zahlung_bar_erstellen(r.id, BarZahlungCreate(
        datum=tag or r.datum, zahlungsart="Bank", kategorie_id=kat_id, **extra), db)
    return db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).order_by(Journaleintrag.id.desc()).first()


def _buchung(db, art="Ausgabe", kat="Büromaterial", satz="19", brutto="119.00", **extra):
    return create_eintrag(JournalEintragCreate(
        datum=ALT, beschreibung="Test", kategorie_id=_kat(db, kat).id, zahlungsart="Bank", art=art,
        brutto_betrag=D(brutto), ust_satz=D(satz), vorsteuerabzug=art == "Ausgabe", **extra), db)


def _setze(db, eintrag_id, **werte):
    """Altbestand/Fehlbuchung nachstellen, die heute so nicht mehr entsteht."""
    db.query(Journaleintrag).filter(Journaleintrag.id == eintrag_id).update(werte)
    db.commit()
    db.expire_all()


def _regeln(db, von=date(2026, 1, 1), bis=date(2026, 12, 31)):
    return [t["regel"] for t in pruefe_buchungen(db, von, bis)]


# --- keine Fehlalarme -------------------------------------------------------

@pytest.mark.parametrize("tag", [ALT, NEU])
def test_normale_faelle_ohne_treffer(db, tag):
    _zahlen(db, _rechnung(db, "Büromaterial", tag=tag))
    _zahlen(db, _rechnung(db, "EU-Dienstleistungen", tag=tag, lieferant=3))
    _zahlen(db, _rechnung(db, "Drittland-Dienstleistungen", tag=tag, lieferant=2))
    _zahlen(db, _rechnung(db, "Wareneinkauf", tag=tag, lieferant=4))         # deutsche USt-IdNr.
    _zahlen(db, _rechnung(db, "Wareneinkauf", satz="0", tag=tag))            # Kleinunternehmer als Lieferant
    r = _rechnung(db, "Büromaterial", tag=tag)
    _zahlen(db, r, betrag=D("50.00"))                                        # Teilzahlungen
    _zahlen(db, r)
    r = _rechnung(db, "Büromaterial", tag=tag)
    _zahlen(db, r, betrag=D("116.62"), skonto_betrag=D("2.38"))              # Skonto
    _zahlen(db, _rechnung(db, ["Büromaterial", "Wareneinkauf"], tag=tag))      # zwei Kategorien
    _zahlen(db, _rechnung(db, "Bewirtungskosten", tag=tag, aufteilung_prozent=D("30"),
                          aufteilung_kategorie_id=_kat(db, "Bewirtungskosten (nicht").id))
    _zahlen(db, _rechnung(db, "EU-Dienstleistungen", tag=tag, lieferant=3, aufteilung_prozent=D("20")))
    _buchung(db)
    _buchung(db, "Einnahme", "Betriebseinnahmen")
    _buchung(db, "Einnahme", "Betriebseinnahmen", satz="7")
    _buchung(db, kat="Privatentnahme", satz="0")
    _buchung(db, brutto="0.02")                                              # Steuer rundet auf 0,00
    assert pruefe_buchungen(db, date(2026, 1, 1), date(2026, 12, 31)) == []


def test_kategorie_erst_beim_bezahlen_gewaehlt(db):
    r = _rechnung(db, None)
    _zahlen(db, r, "Büromaterial")
    assert _regeln(db) == []


def test_korrigierte_und_stornierte_buchungen(db):
    # Datum/Betrag einer richtigen Zahlung korrigiert
    r = _rechnung(db, "Büromaterial")
    e = _zahlen(db, r)
    zahlung_korrigieren(r.id, e.id, ZahlungKorrigieren(neues_datum=date(2026, 8, 12)), db)
    # fehlerhafte Buchung storniert
    b = _buchung(db)
    _setze(db, b.id, ust_betrag=D("0"), vorsteuer_betrag=D("0"), immutable=True)
    assert _regeln(db) == ["steuer_fehlt"]
    storno_eintrag(b.id, StornoRequest(grund="falsch"), db)
    # Rechnung mit falschem Land/Kategorie storniert
    r2 = _rechnung(db, "Wareneinkauf", lieferant=2)
    assert _regeln(db) == ["land_kategorie"]
    storno_rechnung(r2.id, StornoRequest(grund="falsch"), db)
    assert _regeln(db) == []


def test_nur_gewaehlter_zeitraum(db):
    _setze(db, _buchung(db).id, ust_betrag=D("0"))
    assert _regeln(db, date(2026, 9, 1), date(2026, 9, 30)) == []
    assert [t.regel for t in map(lambda t: type("T", (), t), buchungen_pruefen("2026-08", None, None, db))] == ["steuer_fehlt"]
    assert len(buchungen_pruefen(None, ALT, ALT, db)) == 1
    with pytest.raises(HTTPException):
        buchungen_pruefen(None, ALT, None, db)


@pytest.mark.parametrize("tag,gemeldet_in", [(date(2026, 5, 10), "2026-Q3"), (NEU, "2026-Q4")])
def test_rechnung_nur_in_einem_zeitraum(db, tag, gemeldet_in):
    """Issue #724: Rechnung und Zahlung in verschiedenen Quartalen - vorher in beiden gemeldet."""
    r = _rechnung(db, "Büromaterial", tag=tag, lieferant=2)
    zahltag = date(2026, 8, 5) if tag < NEU else date(2027, 1, 5)
    unbezahlt = {q for q in ("2026-Q2", "2026-Q3", "2026-Q4", "2027-Q1") if buchungen_pruefen(q, None, None, db)}
    assert unbezahlt == {"2026-Q2" if tag < NEU else "2026-Q4"}
    _zahlen(db, r, tag=zahltag)
    assert {q for q in ("2026-Q2", "2026-Q3", "2026-Q4", "2027-Q1")
            if buchungen_pruefen(q, None, None, db)} == {gemeldet_in}


# --- Regel 1: Steuer fehlt --------------------------------------------------

def test_steuersatz_ohne_steuer(db):
    b = _buchung(db)
    _setze(db, b.id, ust_betrag=D("0"), vorsteuer_betrag=D("0"))
    t, = pruefe_buchungen(db, ALT, ALT)
    assert t["regel"] == "steuer_fehlt" and "19 %" in t["text"] and t["referenz"] == b.belegnr


def test_13b_mit_null_prozent(db):
    b = _buchung(db, kat="EU-Dienstleistungen", satz="0", brutto="100.00", ust_sonderfall="13b_abs1")
    _setze(db, b.id, ust_satz=D("0"), ust_betrag=D("0"), ust_sonderfall="13b_abs1")
    t, = pruefe_buchungen(db, ALT, ALT)
    assert t["regel"] == "steuer_fehlt" and "§13b" in t["text"]


def test_differenzbesteuerung_ohne_marge(db):
    b = _buchung(db, "Einnahme", "Betriebseinnahmen")
    _setze(db, b.id, ust_betrag=D("0"), marge_25a_brutto=D("0"))
    assert _regeln(db) == []


# --- Regel 2: Zahlung passt nicht zur Rechnung ------------------------------

@pytest.mark.parametrize("tag", [ALT, NEU])
def test_zahlung_ohne_13b_zur_13b_rechnung(db, tag):
    """Der Fall aus Issue #724."""
    r = _rechnung(db, "Drittland-Dienstleistungen", tag=tag, lieferant=2, netto="14.00")
    _zahlen(db, r, "Wareneinkauf Drittland (ohne USt)")
    t, = pruefe_buchungen(db, tag, tag)
    assert t["regel"] == "rechnung" and t["rechnungsnummer"] == r.rechnungsnummer
    assert "unterschiedlich behandelt" in t["text"]
    # Zahlung zurückgenommen und richtig neu gebucht: erledigt
    e = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).one()
    zahlung_korrigieren(r.id, e.id, ZahlungKorrigieren(neues_datum=tag, neuer_betrag=D("0")), db)
    _zahlen(db, r)
    assert _regeln(db) == []


def test_kennzeichen_fehlt_bei_richtiger_kategorie(db):
    e = _zahlen(db, _rechnung(db, "EU-Dienstleistungen", lieferant=3))
    _setze(db, e.id, ust_sonderfall=None)
    t, = pruefe_buchungen(db, ALT, ALT)
    assert t["regel"] == "rechnung" and "Reverse Charge" in t["text"]


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_andere_kategorie_beim_bezahlen(db, tag):
    """Im Zahlungsfenster bewusst anders gewählt: nur melden, wenn sich die Umsatzsteuer ändert."""
    _zahlen(db, _rechnung(db, "Büromaterial", tag=tag), "Wareneinkauf")
    assert _regeln(db) == []
    _zahlen(db, _rechnung(db, "Büromaterial", tag=tag), "Bauleistungen")
    assert _regeln(db) == ["rechnung"]
    _zahlen(db, _rechnung(db, "Büromaterial", tag=tag), "Privatentnahme")
    assert _regeln(db) == ["rechnung", "rechnung"]


# --- Regel 3: keine Kennzahl ------------------------------------------------

def test_umsatzsteuer_ohne_kennzahl(db):
    b = _buchung(db, "Einnahme", "Betriebseinnahmen")
    _setze(db, b.id, konto_ust_skr03=None, konto_ust_skr04=None)
    t, = pruefe_buchungen(db, ALT, ALT)
    assert t["regel"] == "ohne_kennzahl" and t["text"].startswith("Umsatzsteuer")


def test_kleinunternehmer_ohne_kennzahl_pruefung(db):
    db.query(Unternehmen).update({"ist_kleinunternehmer": True})
    db.commit()
    _zahlen(db, _rechnung(db, "Büromaterial"))
    _zahlen(db, _rechnung(db, "Büromaterial", tag=NEU))
    _buchung(db, "Einnahme", "Betriebseinnahmen", satz="0")
    assert _regeln(db) == []


def test_eingangsrechnung_ohne_vorsteuer_zeile(db):
    """Vorsteuer nach Rechnungsdatum, aber beim Finalisieren nicht erfasst - auch unbezahlt."""
    r = _rechnung(db, "Büromaterial", tag=NEU)
    assert _regeln(db) == []
    db.query(VorsteuerAnspruch).filter(VorsteuerAnspruch.rechnung_id == r.id).delete()
    db.commit()
    t, = pruefe_buchungen(db, NEU, NEU)
    assert (t["regel"], t["quelle"], t["quelle_id"]) == ("ohne_kennzahl", "rechnung", r.id)


# --- Regel 4: Land ↔ Kategorie ----------------------------------------------

@pytest.mark.parametrize("land,kat,satz,idnr,erwartet", [
    ("GB", "EU-Dienstleistungen", 19, None, "widerspruch"),
    ("DE", "EU-Dienstleistungen", 19, None, "widerspruch"),
    ("DE", "Drittland-Dienstleistungen", 19, None, "widerspruch"),
    ("IE", "Drittland-Dienstleistungen", 19, None, "widerspruch"),
    ("DE", "Bauleistungen", 19, None, None),
    ("AT", "Bauleistungen", 19, None, None),
    ("GB", "Wareneinkauf", 19, None, "allgemein"),
    ("LU", "Wareneinkauf", 19, "DE814584193", None),
    ("LU", "Wareneinkauf", 0, "DE814584193", "allgemein"),
    ("IE", "Software", 19, "IE1234567A", "allgemein"),
    ("IE", "Software", 19, "DE814584193", None),
    ("AT", "Reisekosten – Übernachtung", 0, None, None),
    ("DE", "Wareneinkauf", 19, None, None),
])
def test_land_und_kategorie(db, land, kat, satz, idnr, erwartet):
    assert land_kategorie_hinweis(land, _kat(db, kat), D(satz), idnr) == erwartet


def test_land_bei_rechnung_und_direkter_buchung(db):
    r = _rechnung(db, "EU-Dienstleistungen", lieferant=2)
    _zahlen(db, r, tag=date(2026, 9, 5))
    # vor dem Stichtag nur im Zahlungsmonat (Issue #724)
    assert _regeln(db, ALT, ALT) == []
    assert _regeln(db, date(2026, 9, 1), date(2026, 9, 30)) == ["land_kategorie"]
    assert _regeln(db) == ["land_kategorie"]
    b = _buchung(db, kat="Drittland-Dienstleistungen", ust_sonderfall="13b_abs2", lieferant_id=1)
    t = [t for t in pruefe_buchungen(db, ALT, ALT) if t["quelle"] == "journal"]
    assert [x["quelle_id"] for x in t] == [b.id] and "in Deutschland" in t[0]["text"]


def test_entwurf_wird_nicht_geprueft(db):
    r = _rechnung(db, "EU-Dienstleistungen", lieferant=2)
    db.query(Rechnung).filter(Rechnung.id == r.id).update({"ist_entwurf": True})
    db.commit()
    assert _regeln(db) == []


# --- Issue #724: Vorsteuer verpasst, Satz passt nicht zur Kategorie ----------

def _vorsteuer_prozent(db, kat, prozent):
    _kat(db, kat).vorsteuer_prozent = prozent
    db.commit()


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_kategorie_erlaubt_abzug_erst_spaeter(db, tag):
    """„Reisekosten – ÖPNV“ stand bis Migration 178 auf 0 % Vorsteuer."""
    _vorsteuer_prozent(db, "Reisekosten – ÖPNV", 0)
    r = _rechnung(db, "Reisekosten – ÖPNV", satz="7", netto="115.79", tag=tag)
    e = _zahlen(db, r)
    assert e.ust_betrag > 0 and e.vorsteuer_betrag == 0
    assert _regeln(db) == []                       # Kategorie ohne Abzug ist in Ordnung
    _vorsteuer_prozent(db, "Reisekosten – ÖPNV", 100)
    treffer = pruefe_buchungen(db, date(2026, 1, 1), date(2026, 12, 31))
    assert [(t["regel"], t["quelle"]) for t in treffer] == [
        ("vorsteuer_fehlt", "journal" if tag == ALT else "rechnung")]


def test_abzug_bewusst_abgewaehlt_oder_kleinunternehmer(db):
    e = _buchung(db)
    _setze(db, e.id, vorsteuer_betrag=0, vorsteuerabzug=False)
    assert _regeln(db) == []
    _setze(db, e.id, vorsteuerabzug=True)
    assert _regeln(db) == ["vorsteuer_fehlt"]
    db.query(Unternehmen).one().ist_kleinunternehmer = True
    db.commit()
    assert _regeln(db) == []


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_kleinunternehmer_wechselt_zur_regelbesteuerung(db, tag):
    """Zahlungen und Rechnungen aus der §19-Zeit haben zu Recht keine Vorsteuer."""
    unt = db.query(Unternehmen).one()
    unt.ist_kleinunternehmer = True
    db.commit()
    _zahlen(db, _rechnung(db, "Büromaterial", tag=tag))
    unt.ist_kleinunternehmer = False
    db.commit()
    assert "vorsteuer_fehlt" not in _regeln(db)


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_satz_auf_kategorie_ohne_ust(db, tag):
    kat = "Wareneinkauf Drittland (ohne USt)"
    _zahlen(db, _rechnung(db, kat, satz="0", tag=tag, lieferant=2))
    assert _regeln(db) == []
    _zahlen(db, _rechnung(db, kat, netto="21.84", tag=tag, lieferant=2))
    treffer = pruefe_buchungen(db, date(2026, 1, 1), date(2026, 12, 31))
    assert [(t["regel"], t["quelle"]) for t in treffer] == [("satz_kategorie", "rechnung")]


def test_satz_auf_kategorie_ohne_ust_direkt_gebucht(db):
    _buchung(db, kat="Wareneinkauf Drittland (ohne USt)")
    assert _regeln(db) == ["satz_kategorie"]


# --- als geprüft markieren (Issue #724) -------------------------------------

def test_land_hinweis_als_geprueft_markieren(db):
    r = _rechnung(db, "Büromaterial", lieferant=2)
    andere = _rechnung(db, "Büromaterial", lieferant=2)
    t = GeprueftRequest(quelle="rechnung", quelle_id=r.id, regel="land_kategorie")
    pruefung_geprueft(t, db)
    pruefung_geprueft(t, db)  # doppelt ist unschädlich
    assert [x["quelle_id"] for x in pruefe_buchungen(db, ALT, ALT)] == [andere.id]
    pruefung_geprueft(t.model_copy(update={"geprueft": False}), db)
    assert len(pruefe_buchungen(db, ALT, ALT)) == 2


def test_andere_hinweise_nicht_abhakbar(db):
    b = _buchung(db)
    with pytest.raises(HTTPException) as e:
        pruefung_geprueft(GeprueftRequest(quelle="journal", quelle_id=b.id, regel="steuer_fehlt"), db)
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        pruefung_geprueft(GeprueftRequest(quelle="journal", quelle_id=9999, regel="land_kategorie"), db)
    assert e.value.status_code == 404


def test_migration_246(tmp_path, monkeypatch):
    import main
    engine = create_engine(f"sqlite:///{tmp_path / 'alt.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE buchungspruefung_geprueft"))
        conn.execute(text("PRAGMA user_version = 245"))
    monkeypatch.setattr(main, "engine", engine)
    main._run_migrations()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO buchungspruefung_geprueft (quelle, quelle_id, regel) VALUES ('rechnung', 1, 'x')"))
        conn.execute(text("PRAGMA user_version = 245"))
    main._run_migrations()  # zweiter Lauf ändert nichts
    with engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM buchungspruefung_geprueft")).scalar() == 1
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
