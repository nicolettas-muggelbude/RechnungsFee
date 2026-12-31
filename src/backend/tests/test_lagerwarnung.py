"""Lagerwarnung: Mindestbestand 0 = keiner festgelegt, dann keine Warnung."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import get_lagerwarnung
from database.models import Artikel, Base


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        yield s


def test_warnung_nur_mit_mindestbestand(db):
    for i, (name, bestand, mindest) in enumerate([
        ("ohne, leer", "0", "0"), ("Lizenz im Minus", "-5", "0"), ("ohne, vorhanden", "3", "0"),
        ("erreicht", "2", "2"), ("unterschritten", "-1", "1"), ("genug", "3", "2"),
    ]):
        db.add(Artikel(artikelnummer=f"ART-{i}", typ="artikel", bezeichnung=name, steuersatz=Decimal("19"),
                       vk_brutto=Decimal("5"), vk_netto=Decimal("4.2017"), lager_aktiv=True,
                       bestand_aktuell=Decimal(bestand), mindestbestand=Decimal(mindest)))
    db.commit()
    assert [a.bezeichnung for a in get_lagerwarnung(db=db)] == ["erreicht", "unterschritten"]
