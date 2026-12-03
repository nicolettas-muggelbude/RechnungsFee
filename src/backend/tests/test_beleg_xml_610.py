"""
Issue #610 (Folgemeldung Markus): Nach dem Import einer XRechnung als XML-Datei hing kein Beleg an
der Eingangsrechnung - der Beleg-Upload nahm nur PDF/Bilder an, der Fehler ging im Frontend unter.
Jetzt wird eine als E-Rechnung erkannte XML-Datei unverändert als Original angehängt.
"""
import asyncio
import io
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import Headers

import api.rechnungen as ar
from database.connection import Base
from database.models import Beleg, Rechnung

XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100">
</rsm:CrossIndustryInvoice>"""


class _KeinThread:
    gestartet = 0

    def __init__(self, *a, **k):
        pass

    def start(self):
        _KeinThread.gestartet += 1


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(ar, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(ar, "BELEG_DIR", tmp_path / "uploads" / "belege")
    monkeypatch.setattr("threading.Thread", _KeinThread)
    _KeinThread.gestartet = 0
    (tmp_path / "uploads").mkdir()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    r = Rechnung(typ="eingang", rechnungsnummer="ER-1", datum=date(2026, 12, 1), partner_freitext="Lieferant",
                 netto_gesamt=Decimal("10"), ust_gesamt=Decimal("0"), brutto_gesamt=Decimal("10"), ist_entwurf=True)
    s.add(r)
    s.commit()
    yield s
    s.close()


def _hochladen(db, inhalt, name, mime):
    datei = UploadFile(file=io.BytesIO(inhalt), filename=name, headers=Headers({"content-type": mime}))
    return asyncio.run(ar.upload_beleg(1, datei, db))


@pytest.mark.parametrize("mime", ["application/xml", "text/xml", "", "application/octet-stream"])
def test_xrechnung_als_beleg(db, tmp_path, mime):
    _hochladen(db, XML, "rechnung.xml", mime)
    beleg = db.query(Beleg).one()
    assert beleg.mime_type == "application/xml"
    assert beleg.original_name == "rechnung.xml"
    assert beleg.beleg_pdfa_pfad is None
    assert (tmp_path / "uploads" / beleg.dateiname).read_bytes() == XML  # unverändert das Original
    assert _KeinThread.gestartet == 0  # keine PDF/A-Umwandlung
    assert db.get(Rechnung, 1).beleg_id == beleg.id


def test_andere_xml_abgewiesen(db):
    with pytest.raises(HTTPException) as e:
        _hochladen(db, b"<?xml version='1.0'?><kram/>", "liste.xml", "application/xml")
    assert e.value.status_code == 422
    assert db.query(Beleg).count() == 0


def test_xml_ohne_endung_mit_unbekanntem_typ_abgewiesen(db):
    with pytest.raises(HTTPException) as e:
        _hochladen(db, XML, "rechnung.txt", "text/plain")
    assert e.value.status_code == 422
