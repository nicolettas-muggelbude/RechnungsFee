"""
Issue #666: Offener Saldo im Kontokorrent, obwohl alle Rechnungen und Mahngebühren bezahlt sind.

Drei Ursachen:
- Skonto ist im Journal eine Ausgabe (Kunde) bzw. Einnahme (Lieferant) und fehlte im Filter.
- Kundengutschriften haben ein negatives brutto_gesamt und standen als Forderung (+) da.
- Eine Mahnung übernimmt offene Gebühren älterer Mahnungen in ihre eigenen Felder, die alte
  stand zusätzlich als Forderung da (doppelt gezählt).
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.kunden import _kontokorrent_bewegungen, kontokorrent_kunde
from api.lieferanten import kontokorrent_lieferant
from api.rechnungen import (GutschriftVerrechnenRequest, _naechste_belegnr_journal, create_gutschrift,
                            create_rechnung, finalisiere_rechnung, gutschrift_verrechnen, zahlung_bar_erstellen)
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kategorie, Kunde, Lieferant, Mahnung, Rechnung, Unternehmen
from database.seed import seed_kategorien
from utils.mahngebuehr_verrechnung import verrechne_mahngebuehren_kunde


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Firma", strasse="S", hausnummer="1", plz="12345", ort="O",
                      ist_kleinunternehmer=False))
    k = Kunde(firmenname="Kunde")
    l = Lieferant(firmenname="Lieferant")
    s.add_all([k, l])
    s.commit()
    seed_kategorien(s)
    yield s, k.id, l.id
    s.close()


def _rechnung(s, typ, partner_id, netto, tag=1) -> Rechnung:
    felder = {"kunde_id": partner_id} if typ == "ausgang" else {
        "lieferant_id": partner_id, "kategorie_id": s.query(Kategorie).filter_by(name="Wareneinkauf").one().id}
    r = create_rechnung(RechnungCreate(
        typ=typ, datum=date(2026, 11, tag), ist_entwurf=False, **felder,
        positionen=[RechnungspositionCreate(beschreibung="x", menge=Decimal("1"), netto=Decimal(netto),
                                            ust_satz=Decimal("19"))]), s)
    return s.get(Rechnung, r.id)


def _zahlen(s, r, betrag, skonto=None, tag=5):
    zahlung_bar_erstellen(r.id, BarZahlungCreate(
        datum=date(2026, 11, tag), zahlungsart="Bank", betrag=Decimal(betrag),
        skonto_betrag=Decimal(skonto) if skonto else None), s)


def test_skonto_kunde_gleicht_aus(db):
    s, k, _ = db
    r = _rechnung(s, "ausgang", k, "100")
    _zahlen(s, r, "115.43", skonto="3.57")
    assert s.get(Rechnung, r.id).zahlungsstatus == "bezahlt"
    bewegungen = kontokorrent_kunde(k, s)
    assert [b.typ for b in bewegungen] == ["rechnung", "zahlung", "skonto"]
    assert bewegungen[-1].saldo == 0.0
    pdf, _ = _kontokorrent_bewegungen(k, date(2026, 1, 1), date(2026, 12, 31), s)
    assert pdf[-1]["saldo"] == 0.0


def test_skonto_lieferant_gleicht_aus(db):
    s, _, l = db
    r = _rechnung(s, "eingang", l, "100")
    _zahlen(s, r, "115.43", skonto="3.57")
    bewegungen = kontokorrent_lieferant(l, s)
    assert "skonto" in [b.typ for b in bewegungen]
    assert bewegungen[-1].saldo == 0.0


def test_gutschrift_mindert_saldo(db):
    s, k, _ = db
    r = _rechnung(s, "ausgang", k, "100")
    gs = create_gutschrift(r.id, s)
    finalisiere_rechnung(gs.id, s)
    bewegungen = kontokorrent_kunde(k, s)
    gutschrift = next(b for b in bewegungen if b.typ == "gutschrift")
    assert gutschrift.betrag == -119.0
    assert bewegungen[-1].saldo == 0.0


def test_gutschrift_verrechnet(db):
    s, k, _ = db
    r = _rechnung(s, "ausgang", k, "100")
    gs = create_gutschrift(r.id, s)
    finalisiere_rechnung(gs.id, s)
    _rechnung(s, "ausgang", k, "200", tag=3)
    gutschrift_verrechnen(gs.id, GutschriftVerrechnenRequest(rechnung_id=r.id), s)
    assert kontokorrent_kunde(k, s)[-1].saldo == 238.0  # nur die zweite Rechnung offen


def test_gutschrift_ausgezahlt(db):
    s, k, _ = db
    r = _rechnung(s, "ausgang", k, "100")
    _zahlen(s, r, "119")
    gs = create_gutschrift(r.id, s)
    finalisiere_rechnung(gs.id, s)
    _zahlen(s, gs, "119", tag=6)
    assert kontokorrent_kunde(k, s)[-1].saldo == 0.0


def test_uebernommene_mahngebuehr_nur_einmal(db):
    s, k, _ = db
    alt = Mahnung(kunde_id=k, stufe=1, mahnnummer="MHN-1", status="versendet",
                  versendet_am=datetime(2026, 11, 10), mahngebuehr=Decimal("40.00"))
    s.add(alt)
    s.flush()
    neu = Mahnung(kunde_id=k, stufe=2, mahnnummer="MHN-2", status="versendet",
                  versendet_am=datetime(2026, 11, 20), mahngebuehr=Decimal("45.00"),
                  uebernommene_gebuehr_vorperioden=Decimal("40.00"))
    s.add(neu)
    s.flush()
    alt.uebertragen_in_mahnung_id = neu.id
    s.commit()

    gebuehren = [b for b in kontokorrent_kunde(k, s) if b.typ == "mahngebuehr"]
    assert [(g.belegnr, g.betrag) for g in gebuehren] == [("MHN-1", 40.0), ("MHN-2", 5.0)]
    assert "MHN-1" in gebuehren[1].beschreibung

    verrechne_mahngebuehren_kunde(s, k, Decimal("45.00"), date(2026, 11, 25), "Bank", _naechste_belegnr_journal)
    s.commit()
    assert kontokorrent_kunde(k, s)[-1].saldo == 0.0


def test_uebertragung_in_entwurf_zaehlt_alte_voll(db):
    s, k, _ = db
    alt = Mahnung(kunde_id=k, stufe=1, mahnnummer="MHN-1", status="versendet",
                  versendet_am=datetime(2026, 11, 10), mahngebuehr=Decimal("40.00"))
    entwurf = Mahnung(kunde_id=k, stufe=2, status="entwurf", mahngebuehr=Decimal("45.00"))
    s.add_all([alt, entwurf])
    s.flush()
    alt.uebertragen_in_mahnung_id = entwurf.id
    s.commit()
    assert kontokorrent_kunde(k, s)[-1].saldo == 40.0


def test_zahlung_zeigt_rechnungsnummer(db):
    s, k, l = db
    r = _rechnung(s, "ausgang", k, "100")
    _zahlen(s, r, "115.43", skonto="3.57")
    zahlung, skonto = [b for b in kontokorrent_kunde(k, s) if b.typ in ("zahlung", "skonto")]
    assert zahlung.belegnr == skonto.belegnr == r.rechnungsnummer
    assert zahlung.journal_nr and zahlung.journal_nr != skonto.journal_nr

    e = _rechnung(s, "eingang", l, "50")
    e.externe_belegnr = "LIEF-77"
    s.commit()
    _zahlen(s, e, "59.50")
    (zl,) = [b for b in kontokorrent_lieferant(l, s) if b.typ == "zahlung"]
    assert zl.belegnr == "LIEF-77" and zl.journal_nr
