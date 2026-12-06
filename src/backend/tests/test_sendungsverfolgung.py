"""
Sendungsverfolgung (Migration 226): Nummer und Anbieter am Beleg, Link lokal gebaut.

Der Link entsteht ohne Netzwerkzugriff aus einem festen Muster. Die Migration läuft
zustandsbasiert vor dem Fast-Path, weil die produktive DB eine höhere user_version
tragen kann als dieser Branch.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.rechnungen import create_rechnung, rechnung_als_pdf, update_rechnung
from api.schemas_rechnungen import (
    RechnungCreate, RechnungResponse, RechnungspositionCreate, RechnungUpdate,
)
from database.connection import Base
from database.models import Kunde, Nummernkreis, Rechnung, Unternehmen
from utils.sendungsverfolgung import ANBIETER, anbieter_normalisieren, link_fuer


# ---------------------------------------------------------------------------
# Linkmuster
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("anbieter,erwartet", [
    ("DHL", "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode=00340434161094000000"),
    ("HERMES", "https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation/#00340434161094000000"),
    ("DPD", "https://tracking.dpd.de/status/de_DE/parcel/00340434161094000000"),
    ("GLS", "https://gls-group.com/DE/de/sendungsverfolgung?match=00340434161094000000"),
    ("UPS", "https://www.ups.com/track?tracknum=00340434161094000000"),
    ("FEDEX", "https://www.fedex.com/fedextrack/?trknbr=00340434161094000000"),
])
def test_link_je_anbieter(anbieter, erwartet):
    assert link_fuer(anbieter, "00340434161094000000") == erwartet


def test_link_kleinschreibung_und_leerzeichen():
    assert link_fuer("dhl", " 123 ") == "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode=123"


def test_link_ohne_nummer_oder_anbieter():
    assert link_fuer("DHL", None) is None
    assert link_fuer("DHL", "   ") is None
    assert link_fuer(None, "123") is None
    assert link_fuer("UNBEKANNT", "123") is None


def test_link_sonstige_nur_mit_override():
    assert link_fuer("SONSTIGE", "123") is None
    assert link_fuer("SONSTIGE", "123", "https://example.org/track/123") == "https://example.org/track/123"


def test_override_gewinnt():
    assert link_fuer("DHL", "123", "https://eigener.link/x") == "https://eigener.link/x"


def test_nummer_wird_url_kodiert():
    assert link_fuer("DHL", "A B/C").endswith("piececode=A%20B%2FC")


def test_anbieter_normalisieren():
    assert anbieter_normalisieren(" dhl ") == "DHL"
    assert anbieter_normalisieren("Quatsch") is None
    assert anbieter_normalisieren(None) is None
    assert set(ANBIETER) == {"DHL", "HERMES", "DPD", "GLS", "UPS", "FEDEX", "SONSTIGE"}


# ---------------------------------------------------------------------------
# Migration 226
# ---------------------------------------------------------------------------

def _engine(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'm226.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    return eng


def test_migration_226_idempotent(tmp_path):
    eng = _engine(tmp_path)
    with eng.connect() as con:
        # Ausgangslage ohne die neuen Spalten nachstellen
        for spalte in ("sendungsnummer", "versanddienstleister", "sendungsverfolgung_url",
                       "sendung_im_pdf", "sendung_in_mail"):
            con.execute(text(f"ALTER TABLE rechnungen DROP COLUMN {spalte}"))
        con.commit()

        assert main._migration_226_sendungsverfolgung(con) is True
        con.commit()
        assert main._migration_226_sendungsverfolgung(con) is False  # zweiter Lauf ändert nichts
        con.commit()

        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
        assert {"sendungsnummer", "versanddienstleister", "sendungsverfolgung_url",
                "sendung_im_pdf", "sendung_in_mail"} <= spalten


def test_migration_227_idempotent(tmp_path):
    eng = _engine(tmp_path)
    with eng.connect() as con:
        for spalte in ("sendung_im_pdf_standard", "sendung_in_mail_standard",
                       "sendung_qr_im_pdf_standard"):
            con.execute(text(f"ALTER TABLE unternehmen DROP COLUMN {spalte}"))
        con.commit()

        assert main._migration_227_sendung_standards(con) is True
        con.commit()
        assert main._migration_227_sendung_standards(con) is False
        con.commit()

        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
        assert {"sendung_im_pdf_standard", "sendung_in_mail_standard",
                "sendung_qr_im_pdf_standard"} <= spalten


def test_migration_226_senkt_user_version_nicht(tmp_path):
    eng = _engine(tmp_path)
    with eng.connect() as con:
        con.execute(text("PRAGMA user_version = 300"))
        con.commit()
        main._migration_226_sendungsverfolgung(con)
        con.commit()
        assert con.execute(text("PRAGMA user_version")).scalar() == 300


# ---------------------------------------------------------------------------
# API: setzen, leeren, Geltungsbereich
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1",
                            plz="12345", ort="Testort"))
    session.add(Kunde(firmenname="Kunde AG", strasse="Weg", hausnummer="2", plz="54321", ort="Stadt"))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("lieferschein", "LS-YY####"),
                     ("auftrag", "AU-YY####"), ("angebot", "ANG-YY####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1,
                                 reset_jaehrlich=True, aktiv=True))
    session.commit()
    yield session
    session.close()


def _kunde(db) -> int:
    return db.query(Kunde).one().id


def _anlegen(db, dokument_typ="Lieferschein", **felder) -> Rechnung:
    antwort = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 6), kunde_id=_kunde(db), dokument_typ=dokument_typ,
        positionen=[RechnungspositionCreate(beschreibung="Ware", netto=Decimal("10"),
                                            ust_satz=Decimal("19"))],
        **felder,
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == antwort.id).one()


def test_anlegen_setzt_sendungsfelder(db):
    r = _anlegen(db, sendungsnummer=" 123456 ", versanddienstleister="dhl",
                 sendung_im_pdf=False, sendung_in_mail=True)
    assert r.sendungsnummer == "123456"
    assert r.versanddienstleister == "DHL"
    assert r.sendung_im_pdf is False
    assert r.sendung_in_mail is True


def test_update_setzt_und_leert(db):
    r = _anlegen(db)
    update_rechnung(r.id, RechnungUpdate(sendungsnummer="999", versanddienstleister="DPD"), db)
    db.refresh(r)
    assert (r.sendungsnummer, r.versanddienstleister) == ("999", "DPD")

    update_rechnung(r.id, RechnungUpdate(sendungsnummer=None, sendungsverfolgung_url=None), db)
    db.refresh(r)
    assert r.sendungsnummer is None


def test_update_ignoriert_auftrag(db):
    a = _anlegen(db, dokument_typ="Auftrag")
    update_rechnung(a.id, RechnungUpdate(sendungsnummer="999"), db)
    db.refresh(a)
    assert a.sendungsnummer is None


def test_eingangsrechnung_ignoriert_sendungsnummer(db):
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=date(2026, 12, 6), partner_freitext="Lieferant GmbH",
        sendungsnummer="999", versanddienstleister="DHL",
        positionen=[RechnungspositionCreate(beschreibung="Ware", netto=Decimal("10"),
                                            ust_satz=Decimal("19"))],
    ), db)
    modell = db.query(Rechnung).filter(Rechnung.id == r.id).one()
    assert modell.sendungsnummer is None
    assert modell.versanddienstleister is None


def test_response_liefert_link(db):
    r = _anlegen(db, sendungsnummer="123", versanddienstleister="DHL")
    data = RechnungResponse.from_orm_extended(r)
    assert data.sendungsverfolgung_link.endswith("piececode=123")


# ---------------------------------------------------------------------------
# Eigener Endpunkt: auch nach dem Finalisieren setzbar
# ---------------------------------------------------------------------------

def test_endpunkt_setzt_nummer_am_finalisierten_lieferschein(db):
    from api.rechnungen import finalisiere_rechnung, setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db)
    finalisiere_rechnung(r.id, db)
    db.refresh(r)
    assert r.ist_entwurf is False

    out = setze_sendungsverfolgung(
        r.id, SendungsverfolgungUpdate(sendungsnummer=" 00340434161094000000 ",
                                       versanddienstleister="dhl"), db)
    assert out.sendungsnummer == "00340434161094000000"
    assert out.versanddienstleister == "DHL"
    assert out.sendungsverfolgung_link.endswith("piececode=00340434161094000000")


def test_endpunkt_leert_nummer_wieder(db):
    from api.rechnungen import setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db, sendungsnummer="123", versanddienstleister="DHL")
    out = setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(sendungsnummer=""), db)
    assert out.sendungsnummer is None
    assert out.sendungsverfolgung_link is None


def test_endpunkt_lehnt_ausgegebenen_lieferschein_ab(db):
    """Nach dem ersten PDF-Abruf ist das Dokument archiviert - keine Änderung mehr."""
    from fastapi import HTTPException
    from api.rechnungen import finalisiere_rechnung, setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db, sendungsnummer="123", versanddienstleister="DHL")
    finalisiere_rechnung(r.id, db)
    r.ausgegeben = True
    db.commit()

    with pytest.raises(HTTPException) as fehler:
        setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(sendungsnummer="456"), db)
    assert fehler.value.status_code == 409
    assert "Ersatzlieferung" in fehler.value.detail
    db.refresh(r)
    assert r.sendungsnummer == "123"  # unverändert


def test_endpunkt_erlaubt_finalisierten_aber_nicht_ausgegebenen(db):
    from api.rechnungen import finalisiere_rechnung, setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db)
    finalisiere_rechnung(r.id, db)
    db.refresh(r)
    assert r.ist_entwurf is False and r.ausgegeben is False

    out = setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(sendungsnummer="789"), db)
    assert out.sendungsnummer == "789"


def test_als_standard_schreibt_unternehmen(db):
    """Migration 227: Häkchen „als Standard" merkt die Schalter am Unternehmen."""
    from api.rechnungen import setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db)
    setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(
        sendungsnummer="123", versanddienstleister="DHL",
        sendung_im_pdf=False, sendung_in_mail=False, sendung_qr_im_pdf=True,
        als_standard=True,
    ), db)
    u = db.query(Unternehmen).one()
    db.refresh(u)
    assert u.sendung_im_pdf_standard is False
    assert u.sendung_in_mail_standard is False
    assert u.sendung_qr_im_pdf_standard is True


def test_ohne_als_standard_bleibt_unternehmen_unveraendert(db):
    from api.rechnungen import setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db)
    setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(
        sendungsnummer="123", sendung_im_pdf=False, als_standard=False,
    ), db)
    u = db.query(Unternehmen).one()
    db.refresh(u)
    assert u.sendung_im_pdf_standard is True


def test_neuer_lieferschein_nimmt_standard(db):
    """Ohne ausdrückliche Angabe gelten die Unternehmens-Standards."""
    u = db.query(Unternehmen).one()
    u.sendung_im_pdf_standard = False
    u.sendung_in_mail_standard = False
    u.sendung_qr_im_pdf_standard = True
    db.commit()

    r = _anlegen(db)
    assert r.sendung_im_pdf is False
    assert r.sendung_in_mail is False
    assert r.sendung_qr_im_pdf is True


def test_neuer_lieferschein_achtet_ausdrueckliche_angabe(db):
    u = db.query(Unternehmen).one()
    u.sendung_im_pdf_standard = False
    db.commit()

    r = _anlegen(db, sendung_im_pdf=True)
    assert r.sendung_im_pdf is True


def test_suche_findet_sendungsnummer(db):
    """Die Listen-Suche findet einen Lieferschein über die Paketnummer."""
    from api.rechnungen import _rechnungen_gefiltert

    ls = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    _anlegen(db, sendungsnummer="99999999999999999999", versanddienstleister="DPD")

    treffer = _rechnungen_gefiltert(db, dokument_typ="Lieferschein", suche="00340434161094000000")
    assert [r.id for r in treffer] == [ls.id]

    teil = _rechnungen_gefiltert(db, dokument_typ="Lieferschein", suche="4043416")
    assert [r.id for r in teil] == [ls.id]

    assert _rechnungen_gefiltert(db, dokument_typ="Lieferschein", suche="gibtsnicht") == []


def test_suche_ohne_begriff_filtert_nicht(db):
    from api.rechnungen import _rechnungen_gefiltert

    _anlegen(db, sendungsnummer="123")
    _anlegen(db, sendungsnummer="456")
    assert len(_rechnungen_gefiltert(db, dokument_typ="Lieferschein", suche="   ")) == 2


def test_endpunkt_lehnt_auftrag_ab(db):
    from fastapi import HTTPException
    from api.rechnungen import setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    a = _anlegen(db, dokument_typ="Auftrag")
    with pytest.raises(HTTPException) as fehler:
        setze_sendungsverfolgung(a.id, SendungsverfolgungUpdate(sendungsnummer="123"), db)
    assert fehler.value.status_code == 409


def test_endpunkt_lehnt_rechnung_ab(db):
    """Die Nummer gehört zum Lieferschein - die Rechnung zeigt sie nur lesend."""
    from fastapi import HTTPException
    from api.rechnungen import setze_sendungsverfolgung
    from api.schemas_rechnungen import SendungsverfolgungUpdate

    r = _anlegen(db, dokument_typ="Rechnung")
    with pytest.raises(HTTPException) as fehler:
        setze_sendungsverfolgung(r.id, SendungsverfolgungUpdate(sendungsnummer="123"), db)
    assert fehler.value.status_code == 409


def test_rechnung_speichert_keine_eigene_nummer(db):
    r = _anlegen(db, dokument_typ="Rechnung", sendungsnummer="999", versanddienstleister="DHL")
    assert r.sendungsnummer is None
    assert r.versanddienstleister is None


def test_rechnung_zeigt_nummer_des_lieferscheins_lesend(db):
    ls = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    re_ = _anlegen(db, dokument_typ="Rechnung")
    re_.lieferschein_zu_rechnung_id = re_.id
    ls.lieferschein_zu_rechnung_id = re_.id
    db.commit()

    data = RechnungResponse.from_orm_extended(re_)
    assert data.sendungsnummer is None  # keine eigene Nummer
    assert data.sendungsnummer_lieferschein == "00340434161094000000"
    assert data.sendungsverfolgung_link_lieferschein.endswith("piececode=00340434161094000000")


def test_rechnung_pdf_zeigt_nummer_des_lieferscheins(db):
    ls = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    re_ = _anlegen(db, dokument_typ="Rechnung")
    ls.lieferschein_zu_rechnung_id = re_.id
    db.commit()

    text = _pdf_text(db, re_.id)
    assert "Sendungsnr." in text
    assert "00340434161094000000" in text
    assert "DHL" in text


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _pdf_text(db, rechnung_id: int) -> str:
    pdf = rechnung_als_pdf(rechnung_id, vorlage=0, nur_ansehen=True, db=db).body
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)


def test_pdf_zeigt_sendungsnummer(db):
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    text = _pdf_text(db, r.id)
    assert "Sendungsnr." in text
    assert "00340434161094000000" in text


def test_pdf_nennt_dienstleister_und_druckt_link(db):
    """Auf Papier muss der Dienstleister stehen und die URL abtippbar sein."""
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    text = _pdf_text(db, r.id)
    assert "Sendungsverfolgung" in text
    assert "DHL" in text
    assert "dhl.de" in text
    assert "piececode=00340434161094000000" in text


def test_pdf_link_ist_klickbar(db):
    from pypdf import PdfReader
    r = _anlegen(db, sendungsnummer="123", versanddienstleister="HERMES")
    pdf = rechnung_als_pdf(r.id, vorlage=0, nur_ansehen=True, db=db).body
    uris = []
    for seite in PdfReader(BytesIO(pdf)).pages:
        for a in (seite.get("/Annots") or []):
            o = a.get_object()
            if o.get("/Subtype") == "/Link":
                uris.append(o.get("/A", {}).get("/URI"))
    assert any("myhermes.de" in (u or "") for u in uris)


def test_qr_png_bytes():
    from utils.sendungsverfolgung import qr_png_bytes
    png = qr_png_bytes("https://www.dhl.de/x?piececode=123")
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert qr_png_bytes(None) is None
    assert qr_png_bytes("  ") is None


def test_pdf_mit_qr_code(db):
    """QR-Code nur mit Häkchen - und er landet wirklich als Bild im PDF."""
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL",
                 sendung_qr_im_pdf=True)
    pdf = rechnung_als_pdf(r.id, vorlage=0, nur_ansehen=True, db=db).body
    assert pdf.count(b"/Subtype /Image") == 1


def test_pdf_ohne_qr_haken_kein_bild(db):
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL",
                 sendung_qr_im_pdf=False)
    pdf = rechnung_als_pdf(r.id, vorlage=0, nur_ansehen=True, db=db).body
    assert pdf.count(b"/Subtype /Image") == 0


def test_link_anzeige_kuerzt_schema_und_www():
    from utils.sendungsverfolgung import link_anzeige
    assert link_anzeige("https://www.dhl.de/x?y=1") == "dhl.de/x?y=1"
    assert link_anzeige("http://example.org/pfad/") == "example.org/pfad"
    assert link_anzeige(None) == ""


def test_link_anzeige_zeilen_trennt_am_fragezeichen():
    from utils.sendungsverfolgung import link_anzeige_zeilen
    zeilen = link_anzeige_zeilen(
        "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode=00340434161094000000"
    )
    assert zeilen == [
        "dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?",
        "piececode=00340434161094000000",
    ]


def test_link_anzeige_zeilen_kurz_bleibt_eine_zeile():
    from utils.sendungsverfolgung import link_anzeige_zeilen
    assert link_anzeige_zeilen("https://www.ups.com/track?tracknum=1H123") == [
        "ups.com/track?tracknum=1H123"
    ]
    assert link_anzeige_zeilen(None) == []


def test_pdf_ohne_doppelpunkt_am_anbieter(db):
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL")
    text = _pdf_text(db, r.id)
    assert "Sendungsverfolgung DHL" in text
    assert "DHL:" not in text


def test_pdf_ohne_schalter_zeigt_nichts(db):
    r = _anlegen(db, sendungsnummer="00340434161094000000", versanddienstleister="DHL",
                 sendung_im_pdf=False)
    text = _pdf_text(db, r.id)
    assert "Sendungsnr." not in text
    assert "00340434161094000000" not in text
