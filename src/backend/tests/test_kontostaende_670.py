"""
Issue #670 (Migration 226): Kontostände und Kontoblätter der Zahlungskonten. Anfangsbestand je Konto,
Buchungen ohne konto_id werden nur in der Auswertung über die Zahlungsart zugeordnet.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.konten import create_konto, get_kontoblatt, get_kontostaende, update_konto
from api.schemas import KontoCreate, KontoUpdate
from database.connection import Base
from database.models import Journaleintrag, Konto


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _buchung(db, datum, art, betrag, zahlungsart="Bank", konto_id=None, nr="J"):
    b = Decimal(betrag)
    db.add(Journaleintrag(
        datum=datum, belegnr=nr, beschreibung=nr, zahlungsart=zahlungsart, art=art,
        netto_betrag=b, ust_satz=Decimal("0"), ust_betrag=Decimal("0"), brutto_betrag=b,
        vorsteuerabzug=False, immutable=True, konto_id=konto_id,
    ))
    db.commit()


def _bank(db, name, iban, standard=False, **kw):
    return create_konto(KontoCreate(name=name, anbieter="Bank", kontoart="bank", iban=iban,
                                    ist_standard=standard, **kw), db)


def test_saldo_ab_stichtag_mit_standard_zuordnung(db):
    giro = _bank(db, "Giro", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("1000.00"), anfangsbestand_datum=date(2026, 1, 1))
    tages = _bank(db, "Tagesgeld", "DE02120300000000202051")
    _buchung(db, date(2025, 12, 31), "Einnahme", "500", nr="vor-stichtag")      # zählt nicht
    _buchung(db, date(2026, 1, 1), "Einnahme", "200", nr="am-stichtag")         # zählt
    _buchung(db, date(2026, 2, 1), "Ausgabe", "50", zahlungsart="Karte", nr="karte")
    _buchung(db, date(2026, 3, 1), "Einnahme", "300", konto_id=tages.id, nr="tagesgeld")
    _buchung(db, date(2026, 3, 2), "Ausgabe", "20", zahlungsart="Bar", nr="bar")  # Barkasse, nicht dabei

    staende = {k["name"]: k for k in get_kontostaende(db)["konten"]}
    assert staende["Giro"]["saldo"] == "1150.00"
    assert staende["Tagesgeld"]["saldo"] is None          # Anfangsbestand fehlt

    blatt = get_kontoblatt(giro.id, None, None, "json", db)
    assert [z["belegnr"] for z in blatt["zeilen"]] == ["am-stichtag", "karte"]
    assert blatt["anfangsstand"] == "1000.00" and blatt["endstand"] == "1150.00"
    assert {z["zugeordnet"] for z in blatt["zeilen"]} == {"standard"}

    # Zeitraum ab Februar: Vortrag aus Januar
    blatt = get_kontoblatt(giro.id, date(2026, 2, 1), None, "json", db)
    assert blatt["anfangsstand"] == "1200.00" and [z["saldo"] for z in blatt["zeilen"]] == ["1150.00"]

    blatt = get_kontoblatt(tages.id, None, None, "json", db)
    assert blatt["anfangsbestand_fehlt"] and blatt["zeilen"][0]["zugeordnet"] == "buchung"
    assert blatt["zeilen"][0]["saldo"] is None


def test_mehrdeutig_wird_nicht_zugeordnet(db):
    for i, k in enumerate(("a@x.de", "b@x.de")):
        create_konto(KontoCreate(name=f"PayPal {i}", anbieter="PayPal", kontoart="zahlungsdienstleister",
                                 kennung=k), db)
    _buchung(db, date(2026, 1, 5), "Einnahme", "10", zahlungsart="PayPal")
    assert get_kontostaende(db)["nicht_zugeordnet"] == 1


def test_anfangsbestand_nur_gemeinsam_und_entfernbar(db):
    giro = _bank(db, "Giro", "DE89370400440532013000")
    with pytest.raises(HTTPException):
        update_konto(giro.id, KontoUpdate(anfangsbestand=Decimal("5")), db)
    db.rollback()
    k = update_konto(giro.id, KontoUpdate(anfangsbestand=Decimal("5"), anfangsbestand_datum=date(2026, 1, 1)), db)
    assert k.anfangsbestand == Decimal("5.00")
    k = update_konto(giro.id, KontoUpdate(name="Giro neu"), db)          # ohne Feld: bleibt
    assert k.anfangsbestand == Decimal("5.00")
    k = update_konto(giro.id, KontoUpdate(anfangsbestand=None, anfangsbestand_datum=None), db)
    assert k.anfangsbestand is None and k.anfangsbestand_datum is None


def test_csv(db):
    giro = _bank(db, "Giro (Haupt)", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("10.00"), anfangsbestand_datum=date(2026, 1, 1))
    _buchung(db, date(2026, 1, 2), "Ausgabe", "2.5")
    r = get_kontoblatt(giro.id, None, None, "csv", db)
    inhalt = r.body.decode("utf-8-sig")
    assert "Anfangsbestand" in inhalt and "7,50" in inhalt
    assert 'Kontoblatt_Giro_Haupt.csv' in r.headers["content-disposition"]


def test_migration_226(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE konten (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO unternehmen (id) VALUES (1)"))
        conn.execute(text("PRAGMA user_version = 225"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    with engine.connect() as conn:
        spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)"))}
        assert {"anfangsbestand", "anfangsbestand_datum"} <= spalten
        assert conn.execute(text("SELECT kontostaende_aktiv FROM unternehmen")).scalar() == 0
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Konto beim Buchen (Journal, Split, Zahlung erfassen)
# ---------------------------------------------------------------------------

def _setup_buchen(db):
    from database.models import Kategorie, Lieferant, Unternehmen
    from database.seed import STANDARD_KATEGORIEN
    db.add(Unternehmen(firmenname="Test GmbH", strasse="S", hausnummer="1", plz="12345", ort="O",
                       kontenrahmen="SKR03", ist_kleinunternehmer=False))
    for k in STANDARD_KATEGORIEN:
        db.add(Kategorie(**k))
    db.add(Lieferant(firmenname="Lieferant GmbH"))
    db.commit()
    giro = _bank(db, "Giro", "DE89370400440532013000", standard=True)
    tages = _bank(db, "Tagesgeld", "DE02120300000000202051")
    paypal = create_konto(KontoCreate(name="PayPal", anbieter="PayPal", kontoart="zahlungsdienstleister",
                                      kennung="a@x.de"), db)
    return giro, tages, paypal


def test_journal_und_split_speichern_konto(db):
    from api.journal import create_eintrag, create_split_buchung, update_eintrag
    from api.schemas import JournalEintragCreate, SplitBuchungCreate, SplitPosition
    giro, tages, paypal = _setup_buchen(db)
    basis = dict(datum=date(2026, 1, 2), beschreibung="X", art="Einnahme", brutto_betrag=Decimal("10"))

    e = create_eintrag(JournalEintragCreate(**basis, zahlungsart="Bank", konto_id=tages.id), db)
    assert e.konto_id == tages.id
    # Bearbeiten ohne Kontoangabe lässt das Konto stehen
    e = update_eintrag(e.id, JournalEintragCreate(**{**basis, "beschreibung": "Y"}, zahlungsart="Bank"), db)
    assert e.konto_id == tages.id
    # Konto passt nicht zur Zahlungsart → 422
    with pytest.raises(HTTPException) as ex:
        create_eintrag(JournalEintragCreate(**basis, zahlungsart="Bank", konto_id=paypal.id), db)
    assert ex.value.status_code == 422
    db.rollback()
    # Bar hat kein Konto, ein mitgeschicktes wird ignoriert
    e = create_eintrag(JournalEintragCreate(**basis, zahlungsart="Bar", konto_id=tages.id), db)
    assert e.konto_id is None

    split = create_split_buchung(SplitBuchungCreate(
        datum=date(2026, 1, 3), art="Einnahme", zahlungsart="Karte", konto_id=tages.id,
        positionen=[SplitPosition(beschreibung="a", brutto_betrag=Decimal("1")),
                    SplitPosition(beschreibung="b", brutto_betrag=Decimal("2"))],
    ), db)
    assert {s.konto_id for s in split} == {tages.id}


def test_zahlung_erfassen_speichert_konto(db):
    from api.rechnungen import create_rechnung, zahlung_bar_erstellen
    from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
    from database.models import Kategorie, Lieferant
    giro, tages, paypal = _setup_buchen(db)
    kat = db.query(Kategorie).filter(Kategorie.name == "Büromaterial").first() \
        or db.query(Kategorie).filter(Kategorie.kontenart == "Aufwand").first()
    r = create_rechnung(RechnungCreate(
        typ="eingang", dokument_typ="Rechnung", datum=date(2026, 1, 5), ist_entwurf=False,
        lieferant_id=db.query(Lieferant).first().id, kategorie_id=kat.id, externe_belegnr="R-1",
        positionen=[RechnungspositionCreate(beschreibung="P", menge=Decimal("1"), netto=Decimal("10"),
                                            ust_satz=Decimal("19"), kategorie_id=kat.id)],
    ), db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=date(2026, 1, 6), zahlungsart="Bank",
                                                 konto_id=tages.id, kategorie_id=kat.id), db)
    eintraege = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).all()
    assert eintraege and {e.konto_id for e in eintraege} == {tages.id}


def test_storno_bleibt_auf_dem_konto(db):
    """Storno übernimmt das Konto der aufgehobenen Buchung; alte Stornos ohne Konto folgen ihr in
    der Auswertung (sonst landete die Gegenbuchung auf dem Standardkonto)."""
    from api.journal import create_eintrag, storno_eintrag
    from api.schemas import JournalEintragCreate, StornoRequest
    giro, tages, _ = _setup_buchen(db)
    for k, ab in ((giro, "1000.00"), (tages, "0.00")):
        update_konto(k.id, KontoUpdate(anfangsbestand=Decimal(ab), anfangsbestand_datum=date(2026, 1, 1)), db)
    e = create_eintrag(JournalEintragCreate(datum=date(2026, 3, 12), beschreibung="X", art="Einnahme",
                                            brutto_betrag=Decimal("300"), zahlungsart="Bank",
                                            konto_id=tages.id), db)
    storno_eintrag(e.id, StornoRequest(grund="falsch"), db)
    storno = db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like("STORNO %")).one()
    assert storno.konto_id == tages.id

    # Altbestand: Storno ohne Konto (vor dem Fix angelegt)
    db.execute(text("UPDATE journal SET konto_id = NULL WHERE id = :i"), {"i": storno.id})
    db.commit()
    db.expire_all()
    staende = {k["name"]: k["saldo"] for k in get_kontostaende(db)["konten"]}
    assert staende == {"Giro": "1000.00", "Tagesgeld": "0.00", "PayPal": None}
    assert len(get_kontoblatt(tages.id, None, None, "json", db)["zeilen"]) == 2


def test_pdf(db):
    from database.models import Unternehmen
    db.add(Unternehmen(firmenname="Täst GmbH", strasse="S", hausnummer="1", plz="12345", ort="O"))
    giro = _bank(db, "Giro (Haupt)", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("10.00"), anfangsbestand_datum=date(2026, 1, 1))
    for i in range(60):                                    # mehrere Seiten
        _buchung(db, date(2026, 1, 2), "Ausgabe" if i % 2 else "Einnahme", "2.5", nr=f"J{i}")
    r = get_kontoblatt(giro.id, None, None, "pdf", db)
    assert r.body.startswith(b"%PDF") and r.media_type == "application/pdf"
    assert r.headers["content-disposition"].startswith('inline; filename="Kontoblatt_Giro_Haupt.pdf"')
    # Konto ohne Anfangsbestand und ohne Bewegungen
    leer = _bank(db, "Leer", "DE02120300000000202051")
    assert get_kontoblatt(leer.id, None, None, "pdf", db).body.startswith(b"%PDF")


# ---------------------------------------------------------------------------
# Stufe 2: Abgleich mit dem Kontostand aus dem Bank-Import
# ---------------------------------------------------------------------------

def _bank_tx(db, konto, datum, betrag, saldo):
    from database.models import BankImport, BankTemplate
    tpl = db.query(BankTemplate).first()
    if tpl is None:
        tpl = BankTemplate(id="T", name="T", bank="T", format="Standard", column_mapping="{}")
        db.add(tpl)
        db.flush()
    imp = db.query(BankImport).first()
    if imp is None:
        imp = BankImport(konto_id=konto.id, template_id=tpl.id, dateiname="x.csv")
        db.add(imp)
        db.flush()
    from database.models import BankTransaktion
    db.add(BankTransaktion(konto_id=konto.id, import_id=imp.id, datum=datum, betrag=Decimal(betrag),
                           saldo=Decimal(saldo) if saldo is not None else None))
    db.commit()


def test_bank_abgleich(db):
    giro = _bank(db, "Giro", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("1000.00"), anfangsbestand_datum=date(2026, 1, 1))
    _buchung(db, date(2026, 3, 1), "Einnahme", "200", nr="a")
    _buchung(db, date(2026, 3, 5), "Ausgabe", "50", nr="b")       # nach dem letzten Bank-Tag
    # zwei Zeilen am selben Tag, in der Datei absteigend sortiert: der Endstand ist 1.200
    _bank_tx(db, giro, date(2026, 3, 1), "-30", "1200.00")
    _bank_tx(db, giro, date(2026, 3, 1), "230", "1230.00")
    k = get_kontostaende(db)["konten"][0]
    assert k["bank_saldo"] == "1200.00" and k["bank_saldo_datum"] == "2026-03-01"
    assert k["saldo_am_bank_datum"] == "1200.00"        # stimmt überein, b zählt erst später
    assert k["saldo"] == "1150.00"


def test_bank_abgleich_ohne_saldo_oder_mehrdeutig(db):
    from utils.kontostaende import bank_saldo
    giro = _bank(db, "Giro", "DE89370400440532013000", standard=True)
    _bank_tx(db, giro, date(2026, 3, 1), "10", None)
    assert bank_saldo(db, giro.id) is None
    _bank_tx(db, giro, date(2026, 3, 2), "10", "100.00")
    _bank_tx(db, giro, date(2026, 3, 2), "10", "200.00")    # keine Kette → nicht eindeutig
    assert bank_saldo(db, giro.id) is None
    k = get_kontostaende(db)["konten"][0]
    assert k["bank_saldo"] is None and k["saldo_am_bank_datum"] is None
