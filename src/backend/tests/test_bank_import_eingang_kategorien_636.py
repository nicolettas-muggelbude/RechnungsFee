"""Issue #636 (thomaskron): Eingangsrechnung mit Positionen auf verschiedenen Kategorien
(Wareneinkauf 20 € + Porto 10 €). Die manuelle Zahlung bucht je Kategorie, der Bank-Abgleich
buchte alles auf die Kategorie mit dem größten Anteil."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.bank_import import _buche_pfad_a
from database.connection import Base
from database.models import (
    BankImport, BankTemplate, BankTransaktion, Journaleintrag, Kategorie, Konto, Rechnung,
    Rechnungsposition, Unternehmen,
)

D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    konto = Konto(name="Testkonto", anbieter="Testbank")
    s.add(konto)
    s.flush()
    s.add(BankTemplate(id="t", name="Test", bank="Testbank", format="Standard", column_mapping="{}"))
    s.flush()
    imp = BankImport(konto_id=konto.id, template_id="t", dateiname="test.csv")
    s.add(imp)
    for name, k03, k04 in (("Wareneinkauf", "3200", "5200"), ("Porto", "4910", "6800")):
        s.add(Kategorie(name=name, kontenart="Aufwand", konto_skr03=k03, konto_skr04=k04,
                        vorsteuer_prozent=100, ust_satz_standard=19))
    s.commit()
    s.konto_id, s.import_id = konto.id, imp.id
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter(Kategorie.name == name).one().id


def _rechnung(db, porto_satz=D("19")) -> Rechnung:
    porto_ust = D("1.60") if porto_satz else D("0")
    porto_brutto = D("10.00")
    r = Rechnung(
        typ="eingang", rechnungsnummer="ER-260001", datum=date(2026, 3, 1),
        brutto_gesamt=D("30.00"), netto_gesamt=D("30.00") - D("3.19") - porto_ust, ust_gesamt=D("3.19") + porto_ust,
        ist_entwurf=False, zahlungsstatus="offen", bezahlt_betrag=D("0.00"),
    )
    db.add(r)
    db.flush()
    db.add(Rechnungsposition(rechnung_id=r.id, position_nr=1, beschreibung="Ware", menge=D("1"), netto=D("16.81"),
                             ust_satz=D("19"), ust_betrag=D("3.19"), brutto=D("20.00"),
                             kategorie_id=_kat(db, "Wareneinkauf")))
    db.add(Rechnungsposition(rechnung_id=r.id, position_nr=2, beschreibung="Porto", menge=D("1"),
                             netto=porto_brutto - porto_ust, ust_satz=porto_satz, ust_betrag=porto_ust,
                             brutto=porto_brutto, kategorie_id=_kat(db, "Porto")))
    db.commit()
    db.refresh(r)
    return r


def _tx(db, betrag="-30.00") -> BankTransaktion:
    tx = BankTransaktion(konto_id=db.konto_id, import_id=db.import_id, datum=date(2026, 3, 5),
                         betrag=D(betrag), verwendungszweck="ER-260001")
    db.add(tx)
    db.commit()
    return tx


def _buchungen(db, r):
    return {
        e.kategorie_id: e.brutto_betrag
        for e in db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id)
    }


def test_je_kategorie_gleicher_satz(db):
    r = _rechnung(db)
    _buche_pfad_a(db, _tx(db), r)
    assert _buchungen(db, r) == {_kat(db, "Wareneinkauf"): D("20.00"), _kat(db, "Porto"): D("10.00")}
    assert r.zahlungsstatus == "bezahlt"


def test_je_kategorie_verschiedene_saetze(db):
    r = _rechnung(db, porto_satz=D("0"))
    _buche_pfad_a(db, _tx(db), r)
    eintraege = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).all()
    porto = next(e for e in eintraege if e.kategorie_id == _kat(db, "Porto"))
    assert porto.brutto_betrag == D("10.00") and porto.ust_betrag == D("0.00")


def test_teilzahlung_anteilig(db):
    r = _rechnung(db)
    _buche_pfad_a(db, _tx(db, "-15.00"), r)
    assert _buchungen(db, r) == {_kat(db, "Wareneinkauf"): D("10.00"), _kat(db, "Porto"): D("5.00")}
