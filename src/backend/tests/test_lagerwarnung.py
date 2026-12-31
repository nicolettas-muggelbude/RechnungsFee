"""Lagerwarnung: festgelegter Mindestbestand erreicht oder Bestand unerlaubt im Minus."""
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


def test_warnung_nur_mit_mindestbestand_oder_unerlaubtem_minus(db):
    for i, (name, bestand, mindest, minus) in enumerate([
        ("ohne, leer", "0", "0", False), ("Lizenz im Minus", "-5", "0", True), ("ohne, vorhanden", "3", "0", False),
        ("erreicht", "2", "2", False), ("Minus nicht erlaubt", "-1", "0", False), ("genug", "3", "2", False),
        ("trotz Minus festgelegt", "0", "1", True),
    ]):
        db.add(Artikel(artikelnummer=f"ART-{i}", typ="artikel", bezeichnung=name, steuersatz=Decimal("19"),
                       vk_brutto=Decimal("5"), vk_netto=Decimal("4.2017"), lager_aktiv=True,
                       bestand_aktuell=Decimal(bestand), mindestbestand=Decimal(mindest), minusbestand_erlaubt=minus))
    db.commit()
    assert [a.bezeichnung for a in get_lagerwarnung(db=db)] == ["Minus nicht erlaubt", "erreicht", "trotz Minus festgelegt"]
