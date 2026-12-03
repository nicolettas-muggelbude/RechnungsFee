"""
Konto löschen: Import-Protokolle (bank_imports) hängen mit NOT NULL am Konto. Ohne Konto sind sie
wertlos, dürfen das Löschen aber nicht mit einem IntegrityError blockieren.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.konten import delete_konto
from database.connection import Base
from database.models import BankImport, BankTemplate, BankTransaktion, Konto


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(BankTemplate(id="t", name="Test", bank="Test", format="Standard", column_mapping="{}"))
    session.commit()
    yield session
    session.close()


def _konto_mit_import(db, mit_transaktion: bool) -> tuple[Konto, BankImport]:
    konto = Konto(name="Alt", anbieter="Bank", kontoart="bank", iban="DE89370400440532013000")
    db.add(konto)
    db.commit()
    imp = BankImport(konto_id=konto.id, template_id="t", dateiname="alt.csv")
    db.add(imp)
    db.commit()
    if mit_transaktion:
        db.add(BankTransaktion(
            konto_id=konto.id, import_id=imp.id, datum=date(2026, 1, 2),
            betrag=Decimal("-1.00"), waehrung="EUR", dedupe_hash="h1",
        ))
        db.commit()
    return konto, imp


def test_konto_mit_import_protokoll_laesst_sich_loeschen(db):
    konto, imp = _konto_mit_import(db, mit_transaktion=False)
    konto_id, import_id = konto.id, imp.id

    delete_konto(konto_id, db)

    assert db.query(Konto).filter(Konto.id == konto_id).first() is None
    assert db.query(BankImport).filter(BankImport.id == import_id).first() is None


def test_konto_mit_transaktionen_bleibt_geschuetzt(db):
    konto, _ = _konto_mit_import(db, mit_transaktion=True)

    with pytest.raises(HTTPException) as fehler:
        delete_konto(konto.id, db)

    assert fehler.value.status_code == 409
    assert db.query(Konto).filter(Konto.id == konto.id).first() is not None
