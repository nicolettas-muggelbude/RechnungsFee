"""
Konto bearbeiten: eine Kennung muss sich auch wieder leeren lassen.

Vorher sendete das Formular ein leeres Feld als `undefined`, das fiel beim JSON-Versand weg,
`model_dump(exclude_none=True)` übersprang es und der alte Wert blieb stehen.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.konten import update_konto
from api.schemas import KontoUpdate
from database.connection import Base
from database.models import Konto


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _bank_mit_kennung(db) -> Konto:
    konto = Konto(
        name="Giro", anbieter="Sparkasse", kontoart="bank",
        iban="DE89370400440532013000", kennung="3ea87ccf-9b5f",
    )
    db.add(konto)
    db.commit()
    return konto


def test_leere_kennung_wird_geleert(db):
    konto = _bank_mit_kennung(db)

    update_konto(konto.id, KontoUpdate(kennung=""), db)

    db.refresh(konto)
    assert konto.kennung is None


def test_kennung_bleibt_ohne_feld_unveraendert(db):
    konto = _bank_mit_kennung(db)

    update_konto(konto.id, KontoUpdate(name="Giro neu"), db)

    db.refresh(konto)
    assert konto.kennung == "3ea87ccf-9b5f"
    assert konto.name == "Giro neu"


def test_leere_bic_und_datev_nummer_werden_geleert(db):
    konto = _bank_mit_kennung(db)
    konto.bic = "BYLADEMMXXX"
    konto.datev_kontonummer = "1200"
    db.commit()

    update_konto(konto.id, KontoUpdate(bic="", datev_kontonummer=""), db)

    db.refresh(konto)
    assert konto.bic is None
    assert konto.datev_kontonummer is None
