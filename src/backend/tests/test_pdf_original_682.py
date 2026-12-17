"""
Issue #682: erneuter Versand über Thunderbird/Mailprogramm ohne KOPIE-Wasserzeichen. Der
PDF-Abruf liefert mit original=true das archivierte Original unverändert (wie der SMTP-Weg).
"""
from datetime import datetime, timedelta

from api.rechnungen import kopien_kennzeichnen, rechnung_als_pdf
from database.models import Unternehmen
from tests.test_pdf_kopie_grace_period import _hat_kopie_stempel, _rechnung, db  # noqa: F401


def test_original_statt_kopie(db):  # noqa: F811
    r = _rechnung(db)
    erster = rechnung_als_pdf(r.id, db=db)                    # archiviert das Original
    r.ausgegeben_am = datetime.now() - timedelta(minutes=5)   # nach der Gnadenfrist (#394)
    db.commit()

    kopie = rechnung_als_pdf(r.id, download=True, db=db)
    assert _hat_kopie_stempel(kopie.body)

    original = rechnung_als_pdf(r.id, download=True, original=True, db=db)
    assert original.body == erster.body                       # Byte für Byte das Original
    assert original.headers["content-disposition"] == 'attachment; filename="Rechnung_RE-2026-42.pdf"'


def _ausgegeben(db, r):  # noqa: F811
    erster = rechnung_als_pdf(r.id, db=db)
    r.ausgegeben_am = datetime.now() - timedelta(minutes=5)
    db.commit()
    return erster


def test_schalter_aus_gibt_immer_das_original(db):  # noqa: F811
    """Einstellung „Erneute Ausgabe als KOPIE kennzeichnen“ aus: Druck/PDF ohne Wasserzeichen,
    kopie=true erzwingt den Stempel weiterhin."""
    r = _rechnung(db)
    erster = _ausgegeben(db, r)
    db.query(Unternehmen).one().kopien_kennzeichnen = False
    db.commit()
    assert rechnung_als_pdf(r.id, db=db).body == erster.body
    assert _hat_kopie_stempel(rechnung_als_pdf(r.id, kopie=True, db=db).body)


def test_standard_ist_an(db):  # noqa: F811
    assert kopien_kennzeichnen(db.query(Unternehmen).one()) is True
    assert kopien_kennzeichnen(None) is True


def test_mail_ohne_angabe_folgt_dem_schalter(db):  # noqa: F811
    """Mail-Anfrage ohne als_kopie: Einstellung entscheidet (SMTP-Weg in mail.py)."""
    from api.mail import MailSendenRequest, _pdf_bytes_fuer
    assert MailSendenRequest(an="a@b.de", betreff="x", text="y").als_kopie is None
    r = _rechnung(db)
    _ausgegeben(db, r)
    u = db.query(Unternehmen).one()
    _, name_an, _ = _pdf_bytes_fuer(r.id, db, als_kopie=kopien_kennzeichnen(u))
    assert name_an.endswith("_Kopie.pdf")
    u.kopien_kennzeichnen = False
    db.commit()
    _, name_aus, _ = _pdf_bytes_fuer(r.id, db, als_kopie=kopien_kennzeichnen(u))
    assert not name_aus.endswith("_Kopie.pdf")


def test_migration_232(tmp_path, monkeypatch):
    import main
    from sqlalchemy import create_engine, text
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("INSERT INTO unternehmen (id, firmenname) VALUES (1, 'A')"))
        con.execute(text("PRAGMA user_version = 231"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        assert con.execute(text("SELECT kopien_kennzeichnen FROM unternehmen")).scalar() == 1
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION


def test_original_nur_mit_archiv(db):  # noqa: F811
    """Noch nie ausgegeben: original=true erzeugt wie bisher das Original (und archiviert es)."""
    r = _rechnung(db)
    erstes = rechnung_als_pdf(r.id, original=True, db=db)
    assert not _hat_kopie_stempel(erstes.body)
    db.refresh(r)
    assert r.original_pdf_pfad
