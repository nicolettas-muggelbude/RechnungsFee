"""Buchungsvorlagen mit privater Kategorie (z. B. Krankenversicherung): ohne USt und Vorsteuer, wie im Journal."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.buchungsvorlagen import BuchenRequest, BuchungsvorlageCreate, buche_vorlage, erstelle_vorlage
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Unternehmen


@pytest.mark.parametrize("ku, grund", [(False, "Privatbuchung"), (True, "§19 UStG")])
def test_private_ausgabe_ohne_ust(ku, grund):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(Unternehmen(firmenname="Test", strasse="S", hausnummer="1", plz="12345", ort="O", ist_kleinunternehmer=ku))
    kat = Kategorie(name="Krankenversicherung (Pflicht)", kontenart="Privat", konto_skr03="1820",
                    konto_skr04="2200", euer_zeile=106, vorsteuer_prozent=0, ust_satz_standard=0)
    db.add(kat)
    db.commit()
    v = erstelle_vorlage(BuchungsvorlageCreate(
        bezeichnung="Krankenkasse", betrag=Decimal("450"), ust_satz=Decimal("19"), art="Ausgabe", modus="direkt",
        naechstes_datum=date(2027, 1, 15), kategorie_id=kat.id), db)
    buche_vorlage(v.id, data=BuchenRequest(), db=db)
    e = db.query(Journaleintrag).one()
    assert (e.brutto_betrag, e.netto_betrag, e.ust_satz, e.ust_betrag, e.vorsteuer_betrag) == (450, 450, 0, 0, 0)
    assert (e.vorsteuerabzug, e.konto_skr03, e.konto_ust_skr03) == (False, "1820", None)
    assert e.steuerbefreiung_grund == grund
    db.close()
