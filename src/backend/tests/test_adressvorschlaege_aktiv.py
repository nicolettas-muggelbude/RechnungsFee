"""
Adressvorschläge (OpenPLZ) als Einstellung statt Häkchen je Kundenformular.

Opt-in über unternehmen.adressvorschlaege_aktiv. Ist der Schalter aus, zeigt weder das Kunden-
noch das Lieferantenformular eine Checkbox oder Vorschlagsliste.
"""
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.schemas import UnternehmenUpdate
from api.unternehmen import update_unternehmen
from database.connection import Base
from database.models import Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(
        firmenname="Testfirma GmbH", strasse="Teststraße", hausnummer="1",
        plz="12345", ort="Teststadt", steuernummer="12/345/67890",
    ))
    session.commit()
    yield session
    session.close()


def test_standard_aus():
    assert Unternehmen().adressvorschlaege_aktiv in (None, False)


def test_put_speichert_flag(db):
    assert update_unternehmen(UnternehmenUpdate(adressvorschlaege_aktiv=True), db).adressvorschlaege_aktiv is True
    assert update_unternehmen(UnternehmenUpdate(adressvorschlaege_aktiv=False), db).adressvorschlaege_aktiv is False


def test_put_ohne_feld_laesst_flag_unveraendert(db):
    update_unternehmen(UnternehmenUpdate(adressvorschlaege_aktiv=True), db)
    assert update_unternehmen(UnternehmenUpdate(firmenname="Anders"), db).adressvorschlaege_aktiv is True


def test_migration_219_bestehende_db(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=eng)
    with eng.connect() as con:
        con.execute(text("ALTER TABLE unternehmen DROP COLUMN adressvorschlaege_aktiv"))
        con.execute(text("PRAGMA user_version = 218"))
        con.commit()

    main._run_migrations()

    with eng.connect() as con:
        u = {r[1] for r in con.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
        assert con.execute(text("PRAGMA user_version")).scalar() >= 219
    assert "adressvorschlaege_aktiv" in u
