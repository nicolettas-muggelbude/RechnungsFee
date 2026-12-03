"""
Nebenfund Issue #502: Guthaben über ein Verrechnungskonto (Migration 206).

Entstehung: Überschuss vom Zahlungskonto auf „Verrechnungskonto Guthaben“ (Neutral, SKR03 1371 /
SKR04 1486). Auflösung: Verrechnung und Ausbuchen haben im DATEV-Export das Verrechnungskonto als
Gegenkonto, eine Rückerstattung bucht zurück aufs Bankkonto, die Überzahlung einer
Abschlagsrechnung wird beim Finalisieren der Schlussrechnung Einnahme (vorher fehlte sie in der
EÜR). Guthaben ohne Entstehungsbuchung (Altbestand) laufen unverändert auf dem alten Weg.
"""
import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.bank_import import BuchungsRequest, auto_buchen, buche_transaktion
from api.datev import datev_buchungsstapel
from api.euer import euer_berechnen
from api.forderungen import (
    AusbuchenRequest, ForderungCreate, VerrechnenRequest, create_forderung, forderung_ausbuchen,
    forderung_verrechnen,
)
from api.rechnungen import create_rechnung, storno_rechnung, zahlung_bar_erstellen
from api.schemas import StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import (
    BankImport, BankTemplate, BankTransaktion, Forderung, ForderungBuchung, Journaleintrag, Kategorie,
    Konto, Kunde, Lieferant, Rechnung, Rechnungsposition, Unternehmen,
)
from database.seed import STANDARD_KATEGORIEN, VERRECHNUNGSKONTO_NAME

HEUTE = date.today()
TX_DATUM = date(2026, 3, 5)


def _kategorien_seed(session, ohne_verrechnungskonto: bool = False):
    for k in STANDARD_KATEGORIEN:
        if ohne_verrechnungskonto and k["name"] == VERRECHNUNGSKONTO_NAME:
            continue
        session.add(Kategorie(**k))


def _db(ohne_verrechnungskonto: bool = False):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(
        firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort",
        kontenrahmen="SKR03", ist_kleinunternehmer=False,
    ))
    _kategorien_seed(session, ohne_verrechnungskonto)
    konto = Konto(name="Geschäftskonto", anbieter="Testbank", datev_kontonummer="1210")
    session.add(konto)
    session.add(BankTemplate(id="CAMT_XML", name="CAMT", bank="Test", format="CAMT", column_mapping="{}"))
    kunde = Kunde(firmenname="Kunde AG")
    lieferant = Lieferant(firmenname="Telekom")
    session.add_all([kunde, lieferant])
    session.flush()
    imp = BankImport(konto_id=konto.id, template_id="CAMT_XML", dateiname="test.xml")
    session.add(imp)
    session.commit()
    session.konto_id, session.import_id = konto.id, imp.id
    session.kunde_id, session.lieferant_id = kunde.id, lieferant.id
    return session


@pytest.fixture
def db():
    s = _db()
    yield s
    s.close()


@pytest.fixture
def db_alt():
    """Ohne Verrechnungskonto-Kategorie - verhält sich wie vor dem Umbau."""
    s = _db(ohne_verrechnungskonto=True)
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _tx(db, betrag, datum=TX_DATUM, partner="Telekom", zweck="Internet"):
    tx = BankTransaktion(
        konto_id=db.konto_id, import_id=db.import_id, datum=datum, betrag=Decimal(betrag),
        partner_name=partner, verwendungszweck=zweck, ist_geschaeftlich=True,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return tx


def _eingangsrechnung(db, brutto="8.99"):
    brutto_d = Decimal(brutto)
    netto = (brutto_d / Decimal("1.19")).quantize(Decimal("0.01"))
    kat = _kat(db, "Büromaterial")
    r = Rechnung(
        typ="eingang", rechnungsnummer=f"ER-{db.query(Rechnung).count() + 1}", datum=date(2026, 3, 1),
        brutto_gesamt=brutto_d, netto_gesamt=netto, ust_gesamt=brutto_d - netto, ist_entwurf=False,
        zahlungsstatus="offen", bezahlt_betrag=Decimal("0.00"), kategorie_id=kat.id, lieferant_id=db.lieferant_id,
    )
    db.add(r)
    db.flush()
    db.add(Rechnungsposition(
        rechnung_id=r.id, position_nr=1, beschreibung="Internet", menge=Decimal("1"), einheit="Stk.",
        netto=netto, ust_satz=Decimal("19"), ust_betrag=brutto_d - netto, brutto=brutto_d, kategorie_id=kat.id,
    ))
    db.commit()
    db.refresh(r)
    return r


def _ausgangsrechnung(db, netto="100.00", dokument_typ="Rechnung", datum=date(2026, 3, 1)):
    resp = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ=dokument_typ, datum=datum, ist_entwurf=False, kunde_id=db.kunde_id,
        positionen=[RechnungspositionCreate(beschreibung="Leistung", menge=Decimal("1"), netto=Decimal(netto), ust_satz=Decimal("19"))],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == resp.id).one()


def _entstehung(db, f) -> Journaleintrag:
    b = db.query(ForderungBuchung).filter(ForderungBuchung.forderung_id == f.id, ForderungBuchung.art == "entstehung").one()
    return db.query(Journaleintrag).filter(Journaleintrag.id == b.journal_id).one()


def _datev(db):
    response = datev_buchungsstapel(von=date(2026, 1, 1), bis=date(HEUTE.year + 1, 12, 31), mit_belegen=False, db=db)

    async def _lesen():
        return [t async for t in response.body_iterator]

    inhalt = b"".join(asyncio.run(_lesen())).decode("utf-8-sig")
    zeilen = [z.split(";") for z in inhalt.split("\r\n")[2:]]
    return response, zeilen


def _zeile(zeilen, belegnr):
    return next(z for z in zeilen if z[10] == belegnr)


# ---------------------------------------------------------------------------
# Entstehung
# ---------------------------------------------------------------------------

def test_lieferantenguthaben_aus_bank_bucht_ueberschuss_aufs_verrechnungskonto(db):
    r = _eingangsrechnung(db)
    buche_transaktion(_tx(db, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db)

    f = db.query(Forderung).one()
    assert f.betrag == Decimal("35.94")
    assert f.ueber_verrechnungskonto
    e = _entstehung(db, f)
    assert (e.art, e.zahlungsart, e.konto_id, e.datum) == ("Ausgabe", "Bank", db.konto_id, TX_DATUM)
    assert e.kategorie_id == _kat(db, VERRECHNUNGSKONTO_NAME).id
    assert (e.brutto_betrag, e.ust_betrag, e.vorsteuer_betrag) == (Decimal("35.94"), Decimal("0.00"), Decimal("0.00"))

    # DATEV: Verrechnungskonto an Bank - zusammen mit der Rechnungszahlung = Kontoauszug
    _, zeilen = _datev(db)
    z = _zeile(zeilen, e.belegnr)
    assert (z[0], z[1], z[6], z[7]) == ("35,94", "S", "1371", "1210")


def test_kundenguthaben_aus_bank_bucht_einnahme_aufs_verrechnungskonto(db):
    r = _ausgangsrechnung(db)   # 119,00
    buche_transaktion(_tx(db, "150.00", partner="Kunde AG").id, BuchungsRequest(rechnung_id=r.id), db)

    f = db.query(Forderung).one()
    assert (f.typ, f.betrag) == ("kundenguthaben", Decimal("31.00"))
    e = _entstehung(db, f)
    assert (e.art, e.zahlungsart, e.brutto_betrag) == ("Einnahme", "Bank", Decimal("31.00"))


def test_bar_ueberzahlung_bucht_ueber_die_kasse(db):
    r = _ausgangsrechnung(db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=TX_DATUM, zahlungsart="Bar", betrag=Decimal("120.00")), db)

    f = db.query(Forderung).one()
    e = _entstehung(db, f)
    assert (e.art, e.zahlungsart, e.konto_id, e.brutto_betrag) == ("Einnahme", "Bar", None, Decimal("1.00"))


def test_verrechnungskonto_zaehlt_nicht_in_der_euer(db):
    r = _ausgangsrechnung(db)
    buche_transaktion(_tx(db, "150.00", partner="Kunde AG").id, BuchungsRequest(rechnung_id=r.id), db)

    euer = euer_berechnen(jahr=2026, db=db)
    assert euer.summe_einnahmen == Decimal("119.00")   # 100 € netto + 19 € USt (Zeile 17), ohne die 31 € Überschuss


# ---------------------------------------------------------------------------
# Auflösung
# ---------------------------------------------------------------------------

def test_verrechnung_hat_verrechnungskonto_als_gegenkonto(db):
    r1 = _ausgangsrechnung(db)
    buche_transaktion(_tx(db, "150.00", partner="Kunde AG").id, BuchungsRequest(rechnung_id=r1.id), db)
    f = db.query(Forderung).one()
    r2 = _ausgangsrechnung(db, netto="200.00")

    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=r2.id), db)

    db.refresh(f)
    assert f.status == "ausgeglichen"
    v = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert v.zahlungsart == "Verrechnung"
    response, zeilen = _datev(db)
    z = _zeile(zeilen, v.belegnr)
    assert (z[0], z[1], z[6], z[7]) == ("31,00", "H", "8400", "1371")
    assert response.headers["X-Datev-Verrechnung"] == "0"


def test_teilverrechnung_verknuepft_jede_buchung(db):
    r1 = _ausgangsrechnung(db)
    buche_transaktion(_tx(db, "150.00", partner="Kunde AG").id, BuchungsRequest(rechnung_id=r1.id), db)
    f = db.query(Forderung).one()
    klein = _ausgangsrechnung(db, netto="10.00")   # 11,90

    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=klein.id), db)

    db.refresh(f)
    assert (f.status, f.betrag) == ("offen", Decimal("19.10"))
    aufl = db.query(ForderungBuchung).filter(ForderungBuchung.forderung_id == f.id, ForderungBuchung.art == "aufloesung").one()
    assert aufl.betrag == Decimal("11.90")


def test_ausbuchen_privat_vom_verrechnungskonto_ohne_zweite_bankbuchung(db):
    r = _eingangsrechnung(db)
    buche_transaktion(_tx(db, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db)
    f = db.query(Forderung).one()

    forderung_ausbuchen(f.id, AusbuchenRequest(kategorie_id=_kat(db, "Privatentnahme").id), db)

    db.refresh(f)
    e = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert (e.zahlungsart, e.konto_id, e.datum, e.brutto_betrag) == ("Verrechnung", None, HEUTE, Decimal("35.94"))
    _, zeilen = _datev(db)
    z = _zeile(zeilen, e.belegnr)
    assert (z[6], z[7]) == ("1800", "1371")
    # Bank wurde genau einmal belastet: Rechnungszahlung + Überschuss = 44,93
    bank = db.query(Journaleintrag).filter(Journaleintrag.zahlungsart == "Bank").all()
    assert sum(j.brutto_betrag for j in bank) == Decimal("44.93")


def test_ausbuchen_aufwand_vom_verrechnungskonto(db):
    r = _eingangsrechnung(db)
    buche_transaktion(_tx(db, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db)
    f = db.query(Forderung).one()

    forderung_ausbuchen(f.id, AusbuchenRequest(kategorie_id=_kat(db, "Forderungsausfall").id), db)

    db.refresh(f)
    e = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    _, zeilen = _datev(db)
    assert _zeile(zeilen, e.belegnr)[7] == "1371"


def test_rueckerstattung_im_bank_import_bucht_vom_verrechnungskonto_zurueck(db):
    r = _ausgangsrechnung(db)
    buche_transaktion(_tx(db, "150.00", partner="Kunde AG").id, BuchungsRequest(rechnung_id=r.id), db)
    f = db.query(Forderung).one()
    tx = _tx(db, "-31.00", datum=date(2026, 3, 20), partner="Kunde AG", zweck="Erstattung")

    auto_buchen(db.konto_id, db=db)

    db.refresh(f)
    db.refresh(tx)
    assert f.status == "ausgeglichen"
    assert tx.ist_rueckerstattung
    e = db.query(Journaleintrag).filter(Journaleintrag.id == tx.journal_id).one()
    assert f.ausgleich_journal_id == e.id
    assert (e.art, e.zahlungsart, e.konto_id, e.brutto_betrag) == ("Ausgabe", "Bank", db.konto_id, Decimal("31.00"))
    assert e.kategorie_id == _kat(db, VERRECHNUNGSKONTO_NAME).id


# ---------------------------------------------------------------------------
# Altbestand: Guthaben ohne Entstehungsbuchung laufen wie bisher
# ---------------------------------------------------------------------------

def test_altbestand_ohne_kategorie_bleibt_beim_offenen_posten(db_alt):
    r = _eingangsrechnung(db_alt)
    buche_transaktion(_tx(db_alt, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db_alt)
    f = db_alt.query(Forderung).one()
    assert not f.ueber_verrechnungskonto
    assert db_alt.query(ForderungBuchung).count() == 0


def test_altbestand_rueckerstattung_ohne_buchung(db):
    f = create_forderung(ForderungCreate(typ="kundenguthaben", betrag=Decimal("31.00"), partner_typ="kunde",
                                         partner_id=db.kunde_id), db)
    tx = _tx(db, "-31.00", partner="Kunde AG", zweck="Erstattung")

    auto_buchen(db.konto_id, db=db)

    db.refresh(f)
    db.refresh(tx)
    assert f.status == "ausgeglichen"
    assert tx.ist_rueckerstattung and tx.journal_id is None


def _altes_guthaben_aus_zahlung(db, betrag="31.00"):
    """Guthaben wie vor dem Umbau: Rechnungszahlung im Journal, Überschuss nur als offener Posten."""
    r = _ausgangsrechnung(db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=TX_DATUM, zahlungsart="Bank"), db)
    zahlung = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).one()
    f = create_forderung(ForderungCreate(typ="kundenguthaben", betrag=Decimal(betrag), partner_typ="kunde",
                                         partner_id=db.kunde_id, rechnung_id=r.id, journal_id=zahlung.id), db)
    return f, zahlung


def test_altbestand_verrechnung_ab_umbau_gegen_verrechnungskonto_mit_hinweis(db):
    f, zahlung = _altes_guthaben_aus_zahlung(db)
    r2 = _ausgangsrechnung(db, netto="200.00")
    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=r2.id), db)
    db.refresh(f)
    v = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()

    response, zeilen = _datev(db)
    assert (_zeile(zeilen, v.belegnr)[6], _zeile(zeilen, v.belegnr)[7]) == ("8400", "1371")
    assert response.headers["X-Datev-Verrechnung"] == "0"
    assert response.headers["X-Datev-Verrechnung-Nachbuchen"] == "1"
    from urllib.parse import unquote
    text = unquote(response.headers["X-Datev-Verrechnung-Nachbuchen-Belege"])
    assert text == f"31,00 € (Verrechnung {v.belegnr}, Überzahlung mit Zahlung {zahlung.belegnr} vom 05.03.2026)"
    assert not f.ueber_verrechnungskonto


def test_verrechnung_von_vor_dem_umbau_bleibt_uebersprungen(db):
    """Vor dem Umbau gebuchte Verrechnung (ohne Verknüpfung) - schon gemeldete Zeiträume bleiben stabil."""
    kat = _kat(db, "Betriebseinnahmen")
    e = Journaleintrag(
        datum=TX_DATUM, belegnr="J-ALT-1", beschreibung="Verrechnung Kundenguthaben: Kunde AG",
        kategorie_id=kat.id, konto_skr03="8400", konto_skr04="4400", zahlungsart="Verrechnung", art="Einnahme",
        netto_betrag=Decimal("26.05"), ust_satz=Decimal("19"), ust_betrag=Decimal("4.95"),
        brutto_betrag=Decimal("31.00"), vorsteuerabzug=False, vorsteuer_betrag=Decimal("0"), immutable=True,
    )
    db.add(e)
    db.commit()

    response, zeilen = _datev(db)
    assert response.headers["X-Datev-Verrechnung"] == "1"
    assert response.headers["X-Datev-Verrechnung-Nachbuchen"] == "0"
    assert not any(z[10] == "J-ALT-1" for z in zeilen if len(z) > 10)


def test_altbestand_ausbuchen_privat_wie_bisher_mit_bankdaten(db_alt):
    r = _eingangsrechnung(db_alt)
    buche_transaktion(_tx(db_alt, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db_alt)
    f = db_alt.query(Forderung).one()
    forderung_ausbuchen(f.id, AusbuchenRequest(kategorie_id=_kat(db_alt, "Privatentnahme").id), db_alt)
    db_alt.refresh(f)
    e = db_alt.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert (e.zahlungsart, e.konto_id, e.datum) == ("Bank", db_alt.konto_id, TX_DATUM)


# ---------------------------------------------------------------------------
# Abschlagsrechnung mit Überzahlung (vorher fehlte der Überschuss in der EÜR)
# ---------------------------------------------------------------------------

def _schlussrechnung(db, abschlag, abzug_netto, gesamt_netto="2000.00"):
    resp = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Rechnung", datum=date(2026, 2, 1), ist_entwurf=False, kunde_id=db.kunde_id,
        positionen=[
            RechnungspositionCreate(beschreibung="Gesamtleistung", menge=Decimal("1"), netto=Decimal(gesamt_netto), ust_satz=Decimal("19")),
            RechnungspositionCreate(beschreibung="Abzgl. Abschlag", menge=Decimal("-1"), netto=Decimal(abzug_netto),
                                    ust_satz=Decimal("19"), abschlag_rechnung_id=abschlag.id),
        ],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == resp.id).one()


def _abschlag_ueberzahlt(db):
    abschlag = _ausgangsrechnung(db, netto="1000.00", dokument_typ="Abschlagsrechnung", datum=date(2026, 1, 10))
    zahlung_bar_erstellen(abschlag.id, BarZahlungCreate(datum=date(2026, 1, 15), zahlungsart="Bank", betrag=Decimal("1200.00")), db)
    return abschlag, db.query(Forderung).filter(Forderung.rechnung_id == abschlag.id).one()


def test_abschlag_ueberzahlung_wird_beim_finalisieren_einnahme(db):
    abschlag, f = _abschlag_ueberzahlt(db)
    assert f.betrag == Decimal("10.00")

    _schlussrechnung(db, abschlag, abzug_netto="1008.40")   # 1200,00 brutto Abzug

    db.refresh(f)
    assert f.status == "ausgeglichen"
    e = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert (e.art, e.zahlungsart, e.rechnung_id) == ("Einnahme", "Verrechnung", None)
    assert (e.brutto_betrag, e.netto_betrag, e.ust_betrag, e.ust_satz) == (
        Decimal("10.00"), Decimal("8.40"), Decimal("1.60"), Decimal("19"))
    _, zeilen = _datev(db)
    z = _zeile(zeilen, e.belegnr)
    assert (z[6], z[7]) == ("8400", "1371")


def test_storno_der_schlussrechnung_bucht_abschlag_ueberschuss_zurueck(db):
    abschlag, f = _abschlag_ueberzahlt(db)
    schluss = _schlussrechnung(db, abschlag, abzug_netto="1008.40")
    db.refresh(f)
    einnahme_id = f.ausgleich_journal_id

    storno_rechnung(schluss.id, StornoRequest(grund="Fehler"), db)

    db.refresh(f)
    assert (f.status, f.ausgleich_journal_id) == ("offen", None)
    gb = db.query(Journaleintrag).filter(Journaleintrag.gruppe_id == einnahme_id, Journaleintrag.art == "Ausgabe").one()
    assert (gb.zahlungsart, gb.brutto_betrag, gb.ust_betrag) == ("Verrechnung", Decimal("10.00"), Decimal("1.60"))
    _, zeilen = _datev(db)
    assert _zeile(zeilen, gb.belegnr)[7] == "1371"

    # neue Schlussrechnung verrechnet erneut, Storno trifft nur die neue Einnahme
    schluss2 = _schlussrechnung(db, abschlag, abzug_netto="1008.40")
    db.refresh(f)
    assert f.status == "ausgeglichen" and f.ausgleich_journal_id not in (None, einnahme_id)
    storno_rechnung(schluss2.id, StornoRequest(grund="Nochmal"), db)
    stornos = db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like("STORNO %"),
                                              Journaleintrag.zahlungsart == "Verrechnung").count()
    assert stornos == 2


def test_abschlag_altbestand_bleibt_ohne_einnahme(db_alt):
    abschlag, f = _abschlag_ueberzahlt(db_alt)
    _schlussrechnung(db_alt, abschlag, abzug_netto="1008.40")
    db_alt.refresh(f)
    assert (f.status, f.ausgleich_journal_id) == ("ausgeglichen", None)


# ---------------------------------------------------------------------------
# Kategorie: Neuinstallation und bestehende Datenbank
# ---------------------------------------------------------------------------

def test_neuinstallation_legt_verrechnungskonto_an():
    from database.seed import seed_kategorien
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    seed_kategorien(s)
    s.commit()
    kat = s.query(Kategorie).filter(Kategorie.name == VERRECHNUNGSKONTO_NAME).one()
    assert (kat.kontenart, kat.konto_skr03, kat.konto_skr04, kat.euer_zeile) == ("Neutral", "1371", "1486", None)


def test_bestehende_db_bekommt_verrechnungskonto(tmp_path, monkeypatch):
    import main
    engine = create_engine(f"sqlite:///{tmp_path / 'alt.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    main._migrate_kategorien()
    main._migrate_kategorien()  # idempotent
    with sessionmaker(bind=engine)() as s:
        assert s.query(Kategorie).filter(Kategorie.name == VERRECHNUNGSKONTO_NAME).count() == 1


def test_skr04_nutzt_1486(db):
    db.query(Unternehmen).one().kontenrahmen = "SKR04"
    db.commit()
    r = _eingangsrechnung(db)
    buche_transaktion(_tx(db, "-44.93").id, BuchungsRequest(rechnung_id=r.id), db)
    e = _entstehung(db, db.query(Forderung).one())
    _, zeilen = _datev(db)
    assert _zeile(zeilen, e.belegnr)[6] == "1486"
