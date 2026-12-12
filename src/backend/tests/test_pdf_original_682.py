"""
Issue #682: erneuter Versand über Thunderbird/Mailprogramm ohne KOPIE-Wasserzeichen. Der
PDF-Abruf liefert mit original=true das archivierte Original unverändert (wie der SMTP-Weg).
"""
from datetime import datetime, timedelta

from api.rechnungen import rechnung_als_pdf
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


def test_original_nur_mit_archiv(db):  # noqa: F811
    """Noch nie ausgegeben: original=true erzeugt wie bisher das Original (und archiviert es)."""
    r = _rechnung(db)
    erstes = rechnung_als_pdf(r.id, original=True, db=db)
    assert not _hat_kopie_stempel(erstes.body)
    db.refresh(r)
    assert r.original_pdf_pfad
