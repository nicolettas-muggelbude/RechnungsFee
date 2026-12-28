"""
API-Endpunkte für Kundenverwaltung.
"""

import hashlib
import json as _json
import uuid
from datetime import date as _date, datetime as _datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Body, UploadFile
from .nummernkreise import naechste_nummer as _naechste_nummer
from fastapi.responses import FileResponse as _FileResponse, Response as _Response, StreamingResponse
from io import BytesIO
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db, APP_DATA_DIR
from database.models import Beleg, Forderung, Kunde, KundeBeleg, KundeLieferadresse, Journaleintrag, Mahnung, Rechnung, Nummernkreis, Unternehmen
from .schemas import KundeCreate, KundeUpdate, KundeResponse
from .schemas_rechnungen import BelegResponse
from utils.pdf_dsgvo import generate_dsgvo_pdf
from utils.zusatzfelder import lesbare_werte
from utils.pdf_kontokorrent import erstelle_kontokorrent_pdf
from utils.leitweg_id import leitweg_id_fehler, normalisiere_leitweg_id

_BELEG_DIR = APP_DATA_DIR / "uploads" / "belege"
_ERLAUBTE_MIME = {"application/pdf", "image/jpeg", "image/png", "image/tiff", "image/webp",
                  "application/msword",
                  "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


router = APIRouter(prefix="/api/kunden", tags=["Stammdaten"])


@router.get("", response_model=list[KundeResponse])
def list_kunden(nur_aktive: bool = True, db: Session = Depends(get_db)):
    q = db.query(Kunde)
    if nur_aktive:
        q = q.filter(Kunde.aktiv == True)
    return q.order_by(Kunde.firmenname, Kunde.nachname).all()


def zugferd_automatisch(firmenname: str | None, ust_idnr: str | None) -> bool:
    """ZUGFeRD-Automatik wie im Kundenformular (KundenPage.tsx zugferdAutoAktiv): Firmenname
    und USt-IdNr./Steuernummer vorhanden → E-Rechnung immer an. Ohne beides bleibt der
    Schalter frei wählbar (Issue #534: galt bisher nur im Frontend, nicht für CSV-Import)."""
    return bool((firmenname or "").strip() and (ust_idnr or "").strip())


def pruefe_oeffentlicher_auftraggeber(daten: dict) -> None:
    """Issue #530: Pflichtangaben für öffentliche Auftraggeber (XRechnung) – Leitweg-ID gültig,
    E-Mail vorhanden (BT-49 elektronische Adresse des Käufers). Normalisiert die Leitweg-ID und
    schaltet ZUGFeRD/E-Rechnung ein. Ohne Schalter bleibt alles wie bisher."""
    daten["leitweg_id"] = normalisiere_leitweg_id(daten.get("leitweg_id"))
    if not daten.get("oeffentlicher_auftraggeber"):
        return
    fehler = []
    lw = leitweg_id_fehler(daten.get("leitweg_id"))
    if lw:
        fehler.append(lw)
    if not (daten.get("email") or "").strip():
        fehler.append("Öffentliche Auftraggeber brauchen eine E-Mail-Adresse (Pflicht in der XRechnung).")
    if fehler:
        raise HTTPException(status_code=422, detail=" ".join(fehler))
    daten["zugferd_aktiv"] = True


@router.post("", response_model=KundeResponse, status_code=201)
def create_kunde(data: KundeCreate, db: Session = Depends(get_db)):
    kunde_data = data.model_dump()
    if zugferd_automatisch(kunde_data.get("firmenname"), kunde_data.get("ust_idnr")):
        kunde_data["zugferd_aktiv"] = True
    pruefe_oeffentlicher_auftraggeber(kunde_data)
    for key in ("anrede", "anrede_individuell"):
        kunde_data[key] = (kunde_data.get(key) or "").strip() or None
    if not kunde_data.get("kundennummer"):
        kunde_data["kundennummer"] = _naechste_nummer("kunde", db)
    nr = kunde_data.get("kundennummer")
    if nr and db.query(Kunde).filter(Kunde.kundennummer == nr).first():
        raise HTTPException(status_code=409, detail=f"Kundennummer '{nr}' ist bereits vergeben.")
    if not kunde_data.get("debitor_nr"):
        for _ in range(10):
            kandidat = _naechste_nummer("debitor", db)
            if not db.query(Kunde).filter(Kunde.debitor_nr == kandidat).first():
                kunde_data["debitor_nr"] = kandidat
                break
    from utils.zusatzfelder import bereinige_werte  # Migration 222
    kunde_data["zusatzfelder"] = bereinige_werte(db, "kunde", kunde_data.get("zusatzfelder"))
    kunde = Kunde(**kunde_data)
    db.add(kunde)
    db.commit()
    db.refresh(kunde)
    return kunde


@router.get("/naechste-debitor-nr")
def naechste_debitor_nr(db: Session = Depends(get_db)):
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "debitor").first()
    if not nk:
        return {"naechste_nr": None}
    from .journal import _belegnr_aus_format
    from datetime import date as _date
    heute = _date.today()
    kandidat_nr = nk.naechste_nr
    for _ in range(100):
        kandidat = _belegnr_aus_format(nk.format, heute, kandidat_nr)
        if not db.query(Kunde).filter(Kunde.debitor_nr == kandidat).first():
            return {"naechste_nr": kandidat}
        kandidat_nr += 1
    return {"naechste_nr": None}


@router.get("/{kunde_id}/dsgvo-export")
def dsgvo_export(kunde_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 15 (Auskunft) + Art. 20 (Datenportabilität):
    Alle gespeicherten Daten zu einem Kunden als JSON-Datei."""
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")

    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.kunde_id == kunde_id)
        .order_by(Journaleintrag.datum)
        .all()
    )
    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.kunde_id == kunde_id)
        .order_by(Rechnung.datum)
        .all()
    )

    name_teile = [kunde.firmenname, kunde.vorname, kunde.nachname]
    name = " ".join(t for t in name_teile if t) or f"Kunde-{kunde_id}"

    result = {
        "export_datum": str(_date.today()),
        "grundlage": "DSGVO Art. 15 (Auskunft) + Art. 20 (Datenportabilität)",
        "kundendaten": {
            "id": kunde.id,
            "kundennummer": kunde.kundennummer,
            "firmenname": kunde.firmenname,
            "adresszusatz": kunde.adresszusatz,
            "vorname": kunde.vorname,
            "nachname": kunde.nachname,
            "strasse": kunde.strasse,
            "hausnummer": kunde.hausnummer,
            "plz": kunde.plz,
            "ort": kunde.ort,
            "land": kunde.land,
            "email": kunde.email,
            "email_cc": kunde.email_cc,
            "telefon": kunde.telefon,
            "mobil": kunde.mobil,
            "webseite": kunde.webseite,
            "ust_idnr": kunde.ust_idnr,
            "ist_verein": kunde.ist_verein,
            "ist_gemeinnuetzig": kunde.ist_gemeinnuetzig,
            "notizen": kunde.notizen,
            "zusatzfelder": lesbare_werte(db, "kunde", kunde.zusatzfelder),  # Migration 222
        },
        "journal": [
            {
                "id": e.id,
                "datum": str(e.datum),
                "belegnr": e.belegnr,
                "beschreibung": e.beschreibung,
                "art": e.art,
                "brutto_betrag": str(e.brutto_betrag),
                "zahlungsart": e.zahlungsart,
                "immutable": e.immutable,
            }
            for e in eintraege
        ],
        "rechnungen": [
            {
                "id": r.id,
                "rechnungsnummer": r.rechnungsnummer,
                "datum": str(r.datum),
                "leistung_von": str(r.leistung_von) if r.leistung_von else None, "leistung_bis": str(r.leistung_bis) if r.leistung_bis else None,
                "brutto_gesamt": str(r.brutto_gesamt),
                "zahlungsstatus": r.zahlungsstatus,
                "storniert": r.storniert,
                "positionen": [
                    {
                        "beschreibung": p.beschreibung,
                        "menge": str(p.menge),
                        "einheit": p.einheit,
                        "netto": str(p.netto),
                        "ust_satz": str(p.ust_satz),
                        "brutto": str(p.brutto),
                    }
                    for p in r.positionen
                ],
            }
            for r in rechnungen
        ],
    }

    content = _json.dumps(result, ensure_ascii=False, indent=2)
    filename = f"dsgvo-{name.replace(' ', '-')}-{_date.today()}.json"
    return _Response(
        content=content.encode("utf-8"),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{kunde_id}/dsgvo-export-pdf")
def dsgvo_export_pdf(kunde_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 15: Datenauskunft als lesbare PDF-Datei."""
    pdf_bytes, filename = dsgvo_pdf_kunde(kunde_id, db)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


def dsgvo_pdf_kunde(kunde_id: int, db: Session) -> tuple[bytes, str]:
    """Datenauskunft-PDF + Dateiname – gemeinsam für Ansicht und Mailversand (Issue #526)."""
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")

    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.kunde_id == kunde_id)
        .order_by(Journaleintrag.datum)
        .all()
    )
    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.kunde_id == kunde_id)
        .order_by(Rechnung.datum)
        .all()
    )

    name_teile = [kunde.firmenname, kunde.vorname, kunde.nachname]
    name = " ".join(t for t in name_teile if t) or f"Kunde-{kunde_id}"

    stammdaten = {
        "id": kunde.id, "kundennummer": kunde.kundennummer,
        "firmenname": kunde.firmenname, "vorname": kunde.vorname,
        "nachname": kunde.nachname, "strasse": kunde.strasse,
        "hausnummer": kunde.hausnummer, "plz": kunde.plz,
        "ort": kunde.ort, "land": kunde.land, "email": kunde.email,
        "adresszusatz": kunde.adresszusatz, "email_cc": kunde.email_cc,  # Issue #720
        "telefon": kunde.telefon, "mobil": kunde.mobil, "webseite": kunde.webseite, "ust_idnr": kunde.ust_idnr,
        "notizen": kunde.notizen,
        "zusatzfelder": lesbare_werte(db, "kunde", kunde.zusatzfelder),  # Migration 222
    }
    rechnungen_dicts = [
        {
            "rechnungsnummer": r.rechnungsnummer, "datum": str(r.datum),
            "leistung_von": str(r.leistung_von) if r.leistung_von else None, "leistung_bis": str(r.leistung_bis) if r.leistung_bis else None,
            "brutto_gesamt": str(r.brutto_gesamt), "zahlungsstatus": r.zahlungsstatus,
            "storniert": r.storniert,
            "positionen": [
                {"beschreibung": p.beschreibung, "menge": str(p.menge),
                 "einheit": p.einheit, "netto": str(p.netto),
                 "ust_satz": str(p.ust_satz), "brutto": str(p.brutto)}
                for p in r.positionen
            ],
        }
        for r in rechnungen
    ]
    journal_dicts = [
        {"datum": str(e.datum), "belegnr": e.belegnr, "beschreibung": e.beschreibung,
         "art": e.art, "brutto_betrag": str(e.brutto_betrag), "zahlungsart": e.zahlungsart}
        for e in eintraege
    ]

    pdf_bytes = generate_dsgvo_pdf(stammdaten, rechnungen_dicts, journal_dicts, "Kunde")
    return pdf_bytes, f"dsgvo-{name.replace(' ', '-')}-{_date.today()}.pdf"


_PERSONENFELDER_KUNDE = (
    "anrede", "anrede_individuell", "vorname", "nachname", "strasse", "hausnummer", "plz", "ort",
    "ust_idnr", "ust_idnr_validierung_datum", "steuernummer_ausland", "email", "telefon", "mobil", "webseite",
    "bescheinigung_paragraph", "bescheinigung_nummer", "bescheinigung_behoerde",
    "bescheinigung_gueltig_bis", "z_hd", "notizen", "leitweg_id", "mahnsperre_bis", "mahnsperre_grund",
    "adresszusatz", "email_cc",  # Issue #720
    "zusatzfelder",  # Migration 222: frei definierte Felder können Personendaten enthalten
)


def _leere_kundendaten(kunde: Kunde) -> None:
    """Personenbezogene Felder entfernen, Datensatz deaktivieren (Anonymisierung ohne Löschen).
    Lieferadressen werden geleert statt gelöscht - Rechnungen können per Fremdschlüssel auf sie
    verweisen (Issue #495)."""
    for feld in _PERSONENFELDER_KUNDE:
        setattr(kunde, feld, None)
    kunde.firmenname = f"Anonymisierter Kunde #{kunde.id}"
    kunde.ust_idnr_validiert = False
    kunde.aktiv = False
    for a in kunde.lieferadressen:
        for feld in ("bezeichnung", "name", "z_hd", "strasse", "hausnummer", "plz", "ort", "email"):
            setattr(a, feld, None)


def _loesche_kundendokumente(kunde: Kunde, db: Session) -> None:
    """Dokumente des Kunden samt Beleg und Datei entfernen (kein Datenmüll) - wie delete_kunde_beleg."""
    for kb in list(kunde.dokumente):
        beleg = kb.beleg
        if beleg is not None:
            pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
            if pfad.exists():
                pfad.unlink()
        kunde.dokumente.remove(kb)
        db.delete(kb)
        if beleg is not None:
            db.delete(beleg)


@router.post("/{kunde_id}/anonymisieren")
def anonymisiere_kunde(kunde_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 17 (Recht auf Vergessenwerden):
    Löscht den Kundenstammsatz und entfernt die Verknüpfung in allen
    nicht-immutable Buchungen und Rechnungen.

    Immutable Journaleinträge (nach Tagesabschluss) können nicht
    geändert werden (GoBD-Schutz, §147 AO hat Vorrang vor DSGVO Art. 17).
    """
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")

    name_teile = [kunde.firmenname, kunde.vorname, kunde.nachname]
    kunde_name = " ".join(t for t in name_teile if t) or f"Kunde #{kunde_id}"

    # Mutable Journaleinträge anonymisieren
    mutable = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.kunde_id == kunde_id, Journaleintrag.immutable == False)
        .all()
    )
    for e in mutable:
        e.kunde_id = None

    # Immutable Journaleinträge: GoBD-Trigger blockiert jede Änderung → nur zählen
    immutable_anzahl = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.kunde_id == kunde_id, Journaleintrag.immutable == True)
        .count()
    )

    # Issue #596: Mailadressen/Betreffe im Dokumentverlauf entfernen
    from utils.dokument_verlauf import anonymisiere as _verlauf_anonymisieren
    _verlauf_anonymisieren(db, kunde_id=kunde_id)

    # Rechnungen: kunde_id entfernen, Name als partner_freitext sichern
    rechnungen = db.query(Rechnung).filter(Rechnung.kunde_id == kunde_id).all()
    for r in rechnungen:
        if not r.partner_freitext:
            r.partner_freitext = kunde_name
        r.kunde_id = None

    _loesche_kundendokumente(kunde, db)
    # Issue #647: helloCash-Kunde künftig übergehen, sonst legte der Abgleich die Daten neu an
    from utils.hellocash_uebernahme import verknuepfungen_entfernen
    verknuepfungen_entfernen(db, ["kunde"], kunde.id, ignorieren=True)
    if immutable_anzahl:
        # Versiegelte Buchungen verweisen per Fremdschlüssel auf den Kunden und lassen sich nicht
        # ändern - ein Löschen scheiterte mit IntegrityError (FOREIGN KEY). Stattdessen bleibt der
        # Datensatz als leere Hülle stehen, alle personenbezogenen Daten werden entfernt
        # (Art. 17 DSGVO erfüllt, GoBD-Verweis bleibt gültig).
        _leere_kundendaten(kunde)
    else:
        # Lieferadressen werden mitgelöscht - Verweise der (bereits gelösten) Rechnungen vorher
        # entfernen, sonst scheitert das Löschen am Fremdschlüssel (Issue #495)
        for r in rechnungen:
            r.empfaenger_adresse_id = None
            r.lieferadresse_id = None
        db.delete(kunde)
    db.commit()

    # Seit #25 (Lieferadressen) stand dieser Block versehentlich in delete_lieferadresse() –
    # die Anonymisierung lieferte null (keine Bestätigung, kein GoBD-Hinweis), das Löschen einer
    # Lieferadresse brach nach dem Commit mit NameError (500) ab.
    return {
        "anonymisierte_buchungen": len(mutable),
        "anonymisierte_rechnungen": len(rechnungen),
        "unveraenderlich_verblieben": immutable_anzahl,
        "hinweis": (
            f"{immutable_anzahl} unveränderliche Journalbuchungen verweisen weiter auf den Kunden-Datensatz "
            f"(GoBD-Schutz, Aufbewahrungspflicht §147 AO). Seine personenbezogenen Daten wurden gelöscht, "
            f"übrig bleibt „Anonymisierter Kunde #{kunde_id}“."
            if immutable_anzahl else ""
        ),
    }


@router.get("/{kunde_id}/mahnungen")
def kunde_mahnungen(kunde_id: int, db: Session = Depends(get_db)):
    """Alle Mahnungen eines Kunden, auch konsolidierte über mehrere Rechnungen (Abschnitt B)."""
    from database.models import Mahnung, MahnungRechnung, Rechnung
    from .schemas import MahnungHistorieItem

    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    rows = db.query(Mahnung).filter(Mahnung.kunde_id == kunde_id).order_by(Mahnung.erstellt_am.desc()).all()
    kunde_name = (
        (kunde.firmenname or f"{kunde.vorname or ''} {kunde.nachname or ''}".strip() or "-") if kunde else "-"
    )
    ergebnis = []
    for m in rows:
        rechnung_ids = [
            rid for (rid,) in db.query(MahnungRechnung.rechnung_id).filter(MahnungRechnung.mahnung_id == m.id).all()
        ]
        nummern = ", ".join(
            nr for (nr,) in db.query(Rechnung.rechnungsnummer).filter(Rechnung.id.in_(rechnung_ids)).all() if nr
        )
        ergebnis.append(MahnungHistorieItem(
            id=m.id, mahnnummer=m.mahnnummer, kunde_id=m.kunde_id, stufe=m.stufe,
            bezeichnung=m.bezeichnung, erstellt_am=m.erstellt_am, versendet_am=m.versendet_am,
            mahngebuehr=m.mahngebuehr, verzugszinsen=m.verzugszinsen,
            mahngebuehr_bezahlt=m.mahngebuehr_bezahlt, verzugszinsen_bezahlt=m.verzugszinsen_bezahlt,
            uebernommene_gebuehr_vorperioden=m.uebernommene_gebuehr_vorperioden,
            uebertragen_in_mahnung_id=m.uebertragen_in_mahnung_id,
            offener_betrag_gesamt=m.offener_betrag_gesamt, status=m.status, rechnung_ids=rechnung_ids,
            kunde_name=kunde_name, kunde_email=kunde.email if kunde else None,
            kunde_email_cc=kunde.email_cc if kunde else None, rechnungsnummern=nummern,
        ))
    return ergebnis


# ---------------------------------------------------------------------------
# Lieferadressen
# ---------------------------------------------------------------------------

class LieferadresseCreate(BaseModel):
    bezeichnung: Optional[str] = None
    name: Optional[str] = None  # Issue #495: leer = Name/Firma aus den Stammdaten
    z_hd: Optional[str] = None
    strasse: Optional[str] = None
    hausnummer: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: str = "DE"
    email: Optional[str] = None  # Issue #495
    ist_standard: bool = False

class LieferadresseResponse(BaseModel):
    id: int
    kunde_id: int
    bezeichnung: Optional[str] = None
    name: Optional[str] = None
    z_hd: Optional[str] = None
    strasse: Optional[str] = None
    hausnummer: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: str
    email: Optional[str] = None
    ist_standard: bool
    model_config = {"from_attributes": True}


@router.get("/{kunde_id}/lieferadressen", response_model=list[LieferadresseResponse])
def list_lieferadressen(kunde_id: int, db: Session = Depends(get_db)):
    if not db.query(Kunde).filter(Kunde.id == kunde_id).first():
        raise HTTPException(404, "Kunde nicht gefunden.")
    return db.query(KundeLieferadresse).filter(KundeLieferadresse.kunde_id == kunde_id).all()


@router.post("/{kunde_id}/lieferadressen", response_model=LieferadresseResponse, status_code=201)
def create_lieferadresse(kunde_id: int, data: LieferadresseCreate, db: Session = Depends(get_db)):
    if not db.query(Kunde).filter(Kunde.id == kunde_id).first():
        raise HTTPException(404, "Kunde nicht gefunden.")
    if data.ist_standard:
        db.query(KundeLieferadresse).filter(KundeLieferadresse.kunde_id == kunde_id).update({"ist_standard": False})
    la = KundeLieferadresse(kunde_id=kunde_id, **data.model_dump())
    db.add(la)
    db.commit()
    db.refresh(la)
    return la


@router.put("/{kunde_id}/lieferadressen/{la_id}", response_model=LieferadresseResponse)
def update_lieferadresse(kunde_id: int, la_id: int, data: LieferadresseCreate, db: Session = Depends(get_db)):
    la = db.query(KundeLieferadresse).filter(
        KundeLieferadresse.id == la_id, KundeLieferadresse.kunde_id == kunde_id
    ).first()
    if not la:
        raise HTTPException(404, "Lieferadresse nicht gefunden.")
    if data.ist_standard:
        db.query(KundeLieferadresse).filter(
            KundeLieferadresse.kunde_id == kunde_id, KundeLieferadresse.id != la_id
        ).update({"ist_standard": False})
    for k, v in data.model_dump().items():
        setattr(la, k, v)
    db.commit()
    db.refresh(la)
    return la


@router.delete("/{kunde_id}/lieferadressen/{la_id}", status_code=204)
def delete_lieferadresse(kunde_id: int, la_id: int, db: Session = Depends(get_db)):
    la = db.query(KundeLieferadresse).filter(
        KundeLieferadresse.id == la_id, KundeLieferadresse.kunde_id == kunde_id
    ).first()
    if not la:
        raise HTTPException(404, "Lieferadresse nicht gefunden.")
    # Fremdschlüssel aus Dokumenten (Lieferort, Issue #495 auch Empfänger) – sonst IntegrityError (500)
    from database.models import Rechnung
    genutzt = db.query(Rechnung.rechnungsnummer).filter(
        (Rechnung.lieferadresse_id == la_id) | (Rechnung.empfaenger_adresse_id == la_id)
    ).limit(3).all()
    if genutzt:
        nummern = ", ".join(n for (n,) in genutzt if n) or "Entwürfe"
        raise HTTPException(409, f"Die Adresse wird in Dokumenten verwendet ({nummern}) und kann nicht gelöscht werden.")
    db.delete(la)
    db.commit()


# ---------------------------------------------------------------------------
# Dokumente im Kundenstamm
# ---------------------------------------------------------------------------

class KundeBelegResponse(BaseModel):
    id: int
    bezeichnung: Optional[str]
    loeschdatum: Optional[_date]
    erstellt_am: _datetime
    beleg: BelegResponse
    model_config = {"from_attributes": True}


@router.get("/{kunde_id}/belege", response_model=list[KundeBelegResponse])
def list_kunde_belege(kunde_id: int, db: Session = Depends(get_db)):
    if not db.query(Kunde).filter(Kunde.id == kunde_id).first():
        raise HTTPException(404, "Kunde nicht gefunden.")
    return db.query(KundeBeleg).filter(KundeBeleg.kunde_id == kunde_id).order_by(KundeBeleg.id).all()


@router.post("/{kunde_id}/belege", response_model=KundeBelegResponse, status_code=201)
async def upload_kunde_beleg(
    kunde_id: int,
    datei: UploadFile = File(...),
    bezeichnung: str = Form(""),
    loeschdatum: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    if not db.query(Kunde).filter(Kunde.id == kunde_id).first():
        raise HTTPException(404, "Kunde nicht gefunden.")
    mime = datei.content_type or ""
    if mime not in _ERLAUBTE_MIME:
        raise HTTPException(422, f"Dateityp '{mime}' nicht erlaubt.")

    inhalt = await datei.read()
    sha256 = hashlib.sha256(inhalt).hexdigest()
    jetzt = _datetime.now()
    ziel_dir = _BELEG_DIR / str(jetzt.year) / jetzt.strftime("%m")
    ziel_dir.mkdir(parents=True, exist_ok=True)

    original = Path(datei.filename or "dokument")
    stem = original.stem[:50]
    suffix = original.suffix.lower() or ".bin"
    dateiname_lokal = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    rel_pfad = f"belege/{jetzt.year}/{jetzt.strftime('%m')}/{dateiname_lokal}"
    (ziel_dir / dateiname_lokal).write_bytes(inhalt)

    beleg = Beleg(
        dateiname=rel_pfad,
        original_name=datei.filename or "dokument",
        mime_type=mime,
        dateigroesse=len(inhalt),
        sha256=sha256,
    )
    db.add(beleg)
    db.flush()

    from datetime import date as _date_cls
    ld = None
    if loeschdatum:
        try:
            ld = _date_cls.fromisoformat(loeschdatum)
        except ValueError:
            pass

    kb = KundeBeleg(
        kunde_id=kunde_id,
        beleg_id=beleg.id,
        bezeichnung=bezeichnung.strip() or None,
        loeschdatum=ld,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return kb


class KundeBelegUpdate(BaseModel):
    bezeichnung: Optional[str] = None
    loeschdatum: Optional[_date] = None
    loeschdatum_loeschen: bool = False

@router.patch("/{kunde_id}/belege/{kb_id}", response_model=KundeBelegResponse)
def update_kunde_beleg(
    kunde_id: int, kb_id: int,
    data: KundeBelegUpdate,
    db: Session = Depends(get_db),
):
    kb = db.query(KundeBeleg).filter(KundeBeleg.id == kb_id, KundeBeleg.kunde_id == kunde_id).first()
    if not kb:
        raise HTTPException(404, "Dokument nicht gefunden.")
    if data.bezeichnung is not None:
        kb.bezeichnung = data.bezeichnung.strip() or None
    if data.loeschdatum_loeschen:
        kb.loeschdatum = None
    elif data.loeschdatum is not None:
        kb.loeschdatum = data.loeschdatum
    db.commit()
    db.refresh(kb)
    return kb


@router.get("/{kunde_id}/belege/{kb_id}/download")
def download_kunde_beleg(kunde_id: int, kb_id: int, db: Session = Depends(get_db)):
    kb = db.query(KundeBeleg).filter(KundeBeleg.id == kb_id, KundeBeleg.kunde_id == kunde_id).first()
    if not kb:
        raise HTTPException(404, "Dokument nicht gefunden.")
    beleg = kb.beleg
    pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
    if not pfad.exists():
        raise HTTPException(404, "Datei nicht gefunden.")
    return _FileResponse(
        path=str(pfad),
        media_type=beleg.mime_type or "application/octet-stream",
        filename=beleg.original_name,
        content_disposition_type="inline",
    )


@router.delete("/{kunde_id}/belege/{kb_id}", status_code=204)
def delete_kunde_beleg(kunde_id: int, kb_id: int, db: Session = Depends(get_db)):
    kb = db.query(KundeBeleg).filter(KundeBeleg.id == kb_id, KundeBeleg.kunde_id == kunde_id).first()
    if not kb:
        raise HTTPException(404, "Dokument nicht gefunden.")
    beleg = kb.beleg
    pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
    if pfad.exists():
        pfad.unlink()
    db.delete(kb)
    db.delete(beleg)
    db.commit()


# Sortier-Tiebreaker bei gleichem Datum: Forderungen (Rechnung/Gebühr/Zinsen) vor Ausgleichs-
# Zeilen (Zahlung/Gutschrift/Storno) - sonst kann bei Buchungen am selben Tag eine Zahlung vor
# der Forderung erscheinen, die sie ausgleicht (Saldo-Endstand bleibt korrekt, Zwischenstand wirkt
# aber falsch).
_TYP_SORT_PRIO = {"rechnung": 0, "abschlag": 0, "mahngebuehr": 0, "verzugszinsen": 0, "zahlung": 1, "skonto": 1, "gutschrift": 1, "storno": 1, "verrechnung": 1}


def _rechnung_bewegungen(r: Rechnung) -> list[dict]:
    """Zeile(n) eines Ausgangsdokuments: Forderung bzw. Gutschrift, bei Storno die Gegenzeile.

    Issue #666: Gutschriften haben ein negatives brutto_gesamt (Positionen mit negierter Menge) -
    früher stand dadurch -(-X) = +X als Forderung im Kontokorrent. Jetzt immer -abs()."""
    if r.dokument_typ == "Rechnung":
        typ, betrag = "rechnung", float(r.brutto_gesamt)
    elif r.dokument_typ == "Abschlagsrechnung":
        typ, betrag = "abschlag", float(r.brutto_gesamt)
    elif r.dokument_typ == "Gutschrift":
        typ, betrag = "gutschrift", -abs(float(r.brutto_gesamt))
    else:  # Stornorechnung
        typ, betrag = "storno", -float(r.brutto_gesamt)
    datum = r.ausgegeben_am.date() if r.ausgegeben_am else r.datum
    zeilen = [{
        "datum": str(datum), "typ": typ,
        "belegnr": r.rechnungsnummer or str(r.id),
        "beschreibung": f"{r.dokument_typ} {r.rechnungsnummer or '—'}",
        "betrag": betrag,
    }]
    # Storno: eigene Gegenzeile, die die Forderung wieder ausgleicht - "Stornorechnung"
    # als dokument_typ existiert nicht wirklich (storniert ist ein Flag auf dem Original),
    # der Zweig oben griff dadurch nie. Eine bereits verbuchte Zahlung bleibt bewusst
    # stehen (keine automatische Rückerstattung) - das Ergebnis ist ein sichtbares
    # Guthaben, das über die bestehende Guthaben-Verrechnung ausgeglichen werden kann.
    if r.storniert and r.dokument_typ in ("Rechnung", "Abschlagsrechnung", "Gutschrift"):
        zeilen.append({
            "datum": str(r.storno_datum or datum), "typ": "storno",
            "belegnr": r.storno_rechnungsnummer or r.rechnungsnummer or str(r.id),
            "beschreibung": f"Storno {r.rechnungsnummer or '—'}",
            "betrag": -betrag,
        })
    return zeilen


def _zahlungen_kunde(rechnung_ids: set[int], db: Session):
    """Zahlungen und Skonto auf die Dokumente des Kunden. Issue #666: Skonto ist im Journal eine
    Ausgabe (Erlösschmälerung) und fiel deshalb aus dem Filter art=Einnahme - die Rechnung war
    bezahlt, im Kontokorrent blieb der Skontobetrag offen."""
    from sqlalchemy import or_
    return db.query(Journaleintrag).filter(
        Journaleintrag.rechnung_id.in_(rechnung_ids),
        or_(Journaleintrag.art == "Einnahme", Journaleintrag.zahlungsart == "Skonto"),
    )


def _zahlung_bewegung(j: Journaleintrag, guthaben_je_journal: dict[int, Decimal],
                      nummern: dict[int, str]) -> dict:
    # Issue #666: Beleg-Nr. = Nummer der bezahlten Rechnung (welche Rechnung wurde bezahlt?),
    # die Journalnummer steht in journal_nr (Tooltip in der Ansicht)
    belegnr = nummern.get(j.rechnung_id) or j.belegnr
    if j.zahlungsart == "Skonto":
        return {"datum": str(j.datum), "typ": "skonto", "belegnr": belegnr, "journal_nr": j.belegnr,
                "beschreibung": j.beschreibung, "betrag": -float(j.brutto_betrag)}
    # Issue #419 Phase 2b: Zahlung zeigt immer den tatsächlich gezahlten Betrag, nicht nur
    # den auf die Rechnung gekappten Journal-Betrag - ein eventuelles Guthaben ergibt sich
    # dadurch automatisch aus der Saldo-Summe, braucht keine eigene Zeile.
    tatsaechlich_gezahlt = float(j.brutto_betrag) + float(guthaben_je_journal.get(j.id, 0))
    return {"datum": str(j.datum), "typ": "zahlung", "belegnr": belegnr, "journal_nr": j.belegnr,
            "beschreibung": j.beschreibung, "betrag": -tatsaechlich_gezahlt}


class KontokorrentBewegung(BaseModel):
    datum: str
    typ: str          # rechnung | abschlag | zahlung | gutschrift | storno | mahngebuehr | verzugszinsen
    belegnr: str
    beschreibung: str
    betrag: float     # positiv = Forderung, negativ = Ausgleich
    saldo: float
    journal_nr: str | None = None  # Issue #666: Journalnummer einer Zahlung (Beleg-Nr. = Rechnung)


def _offene_kundenguthaben_je_journal(kunde_id: int, db: Session) -> dict[int, Decimal]:
    """journal_id -> Betrag der noch offenen Kundenguthaben-Forderung, die diese Journalbuchung
    erzeugt hat (Issue #419 Phase 2b).

    zahlung_bar_erstellen() kappt eine Zahlung bewusst auf den Rechnungsbetrag - der Überschuss
    bei einer Überzahlung landet separat in dieser Forderung, NICHT im Journaleintrag selbst.
    Die Zahlungs-Zeile im Kontokorrent soll aber immer den tatsächlich gezahlten Betrag zeigen
    (Nutzer-Vorgabe) - das Guthaben ergibt sich dann automatisch aus der Saldo-Summe, braucht
    keine eigene Zeile. Nur NOCH OFFENE Forderungen werden addiert: ist die Überzahlung bereits
    anderweitig verrechnet (status != "offen" - echte Zahlung auf eine andere Rechnung, oder
    Verrechnung in einer Schlussrechnung), zählt sie dort, nicht mehr hier - sonst würde sie
    doppelt im Saldo auftauchen."""
    offene = db.query(Forderung).filter(
        Forderung.typ == "kundenguthaben",
        Forderung.partner_typ == "kunde",
        Forderung.partner_id == kunde_id,
        Forderung.status == "offen",
        Forderung.journal_id.isnot(None),
    ).all()
    return {f.journal_id: f.betrag for f in offene}


def _verrechnung_bewegung(r: Rechnung, db: Session) -> dict | None:
    """Issue #657: Gegenzeile für den unbezahlten Rest einer in der Schlussrechnung verrechneten
    Abschlagsrechnung - der Rest steckt im Betrag der Schlussrechnung und darf nicht zusätzlich
    als Forderung stehen bleiben. Datum = Datum der Schlussrechnung."""
    if r.dokument_typ != "Abschlagsrechnung" or r.storniert:
        return None
    from utils.abschlag_verrechnung import verrechnende_schlussrechnung, verrechneter_rest
    rest = verrechneter_rest(db, r)
    if not rest:
        return None
    schluss = verrechnende_schlussrechnung(db, r)
    datum = schluss.ausgegeben_am.date() if schluss.ausgegeben_am else schluss.datum
    return {
        "datum": str(datum),
        "typ": "verrechnung",
        "belegnr": schluss.rechnungsnummer or str(schluss.id),
        "beschreibung": f"Rest {r.rechnungsnummer or '—'} verrechnet in {schluss.rechnungsnummer or '—'}",
        "betrag": -float(rest),
    }


def _mahngebuehr_bewegungen(kunde_id: int, db: Session) -> list[dict]:
    """Erhobene Mahngebühr/Verzugszinsen als eigene Forderungs-Zeilen (Datum = Versand der
    Mahnung) PLUS die dazugehörigen Verrechnungs-Zahlungen (utils/mahngebuehr_verrechnung.py).

    Beide werden hier explizit über kunde_id/Kategorie geholt statt über die normale
    rechnung_id-basierte Zahlungen-Query weiter unten - die Verrechnungs-Buchungen tragen
    bewusst KEINE rechnung_id (sonst würde eine spätere Neuberechnung von
    rechnung.bezahlt_betrag, z.B. bei einer Zahlungskorrektur, die Mahngebühr fälschlich als
    Teilzahlung der Rechnung selbst mitzählen, siehe Kommentar in mahngebuehr_verrechnung.py).
    Ohne die Forderungs-Zeile hier würde eine Mahngebühr-Zahlung den Saldo mindern, ohne dass
    die Gebühr je als Forderung erschienen ist - der Saldo wäre falsch."""
    from database.models import Kategorie

    mahnungen = (
        db.query(Mahnung)
        .filter(Mahnung.kunde_id == kunde_id, Mahnung.status == "versendet")
        .all()
    )
    # Issue #666: Eine Mahnung übernimmt offene Gebühr/Zinsen älterer Mahnungen in ihre eigenen
    # Felder (uebertragen_in_mahnung_id auf der alten). Die alte steht schon als Forderung da -
    # bei der neuen zählt nur der eigene Teil, sonst stünde die übernommene Gebühr zweimal im
    # Saldo. Übernommen = beim Übertragen offener Rest der alten (danach verrechnet keine Zahlung
    # mehr auf sie, utils/mahngebuehr_verrechnung.py).
    versendet = {m.id: m for m in mahnungen}
    uebernommen: dict[int, list[Decimal]] = {}
    for alte in mahnungen:
        ziel = alte.uebertragen_in_mahnung_id
        if ziel in versendet:
            werte = uebernommen.setdefault(ziel, [Decimal("0"), Decimal("0"), []])
            werte[0] += max((alte.mahngebuehr or Decimal("0")) - (alte.mahngebuehr_bezahlt or Decimal("0")), Decimal("0"))
            werte[1] += max((alte.verzugszinsen or Decimal("0")) - (alte.verzugszinsen_bezahlt or Decimal("0")), Decimal("0"))
            werte[2].append(alte.mahnnummer or str(alte.id))

    raw: list[dict] = []
    for m in mahnungen:
        datum = (m.versendet_am or m.erstellt_am).date()
        geb_alt, zins_alt, aus = uebernommen.get(m.id, [Decimal("0"), Decimal("0"), []])
        zusatz = f" (ohne übernommene Beträge aus {', '.join(aus)})" if aus else ""
        gebuehr = (m.mahngebuehr or Decimal("0")) - geb_alt
        zinsen = (m.verzugszinsen or Decimal("0")) - zins_alt
        if gebuehr > 0:
            raw.append({
                "datum": str(datum), "typ": "mahngebuehr",
                "belegnr": m.mahnnummer or str(m.id),
                "beschreibung": f"Mahngebühr {m.mahnnummer or ''}".strip() + zusatz,
                "betrag": float(gebuehr),
            })
        if zinsen > 0:
            raw.append({
                "datum": str(datum), "typ": "verzugszinsen",
                "belegnr": m.mahnnummer or str(m.id),
                "beschreibung": f"Verzugszinsen {m.mahnnummer or ''}".strip() + zusatz,
                "betrag": float(zinsen),
            })

    zahlungen = (
        db.query(Journaleintrag)
        .join(Kategorie, Kategorie.id == Journaleintrag.kategorie_id)
        .filter(
            Journaleintrag.kunde_id == kunde_id,
            Kategorie.name.in_(["Mahngebühren", "Verzugszinsen (Einnahme)"]),
        )
        .all()
    )
    for j in zahlungen:
        raw.append({
            "datum": str(j.datum), "typ": "zahlung", "journal_nr": j.belegnr,
            "belegnr": j.belegnr, "beschreibung": j.beschreibung,
            "betrag": -float(j.brutto_betrag),
        })
    return raw


@router.get("/{kunde_id}/kontokorrent", response_model=list[KontokorrentBewegung])
def kontokorrent_kunde(kunde_id: int, db: Session = Depends(get_db)):
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")

    bewegungen: list[dict] = []

    # Ausgangsrechnungen, Gutschriften, Stornorechnungen dieses Kunden
    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.kunde_id == kunde_id,
            Rechnung.typ == "ausgang",
            Rechnung.ist_entwurf == False,
            Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung", "Gutschrift", "Stornorechnung"]),
        )
        .all()
    )
    rechnung_ids = {r.id for r in rechnungen}
    nummern = {r.id: r.rechnungsnummer for r in rechnungen if r.rechnungsnummer}

    for r in rechnungen:
        bewegungen.extend(_rechnung_bewegungen(r))
        verrechnung = _verrechnung_bewegung(r, db)
        if verrechnung:
            bewegungen.append(verrechnung)

    # Zahlungseingänge und Skonto aus dem Journal
    guthaben_je_journal = _offene_kundenguthaben_je_journal(kunde_id, db)
    for j in _zahlungen_kunde(rechnung_ids, db).all():
        bewegungen.append(_zahlung_bewegung(j, guthaben_je_journal, nummern))

    bewegungen.extend(_mahngebuehr_bewegungen(kunde_id, db))
    bewegungen.sort(key=lambda b: (b["datum"], _TYP_SORT_PRIO.get(b["typ"], 0)))

    saldo = 0.0
    ergebnis: list[KontokorrentBewegung] = []
    for b in bewegungen:
        saldo += b["betrag"]
        ergebnis.append(KontokorrentBewegung(saldo=round(saldo, 2), **b))
    return ergebnis


def _kontokorrent_bewegungen(
    kunde_id: int, von: _date, bis: _date, db: Session
) -> tuple[list[dict], str]:
    """Gibt (bewegungen_dicts, partner_name) zurück, gefiltert nach Zeitraum."""
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    partner_name = (
        kunde.firmenname
        or " ".join(t for t in [kunde.vorname, kunde.nachname] if t)
        or f"Kunde #{kunde_id}"
    )

    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.kunde_id == kunde_id,
            Rechnung.typ == "ausgang",
            Rechnung.ist_entwurf == False,
            Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung", "Gutschrift", "Stornorechnung"]),
        )
        .all()
    )
    rechnung_ids = {r.id for r in rechnungen}
    nummern = {r.id: r.rechnungsnummer for r in rechnungen if r.rechnungsnummer}

    raw: list[dict] = []
    for r in rechnungen:
        # Jede Zeile (auch die Storno-Gegenzeile mit eigenem Datum) einzeln gegen den Zeitraum
        for zeile in _rechnung_bewegungen(r):
            if von <= _date.fromisoformat(zeile["datum"]) <= bis:
                raw.append(zeile)
        verrechnung = _verrechnung_bewegung(r, db)
        if verrechnung and von <= _date.fromisoformat(verrechnung["datum"]) <= bis:
            raw.append(verrechnung)

    zahlungen = _zahlungen_kunde(rechnung_ids, db).filter(
        Journaleintrag.datum >= von, Journaleintrag.datum <= bis,
    ).all()
    guthaben_je_journal = _offene_kundenguthaben_je_journal(kunde_id, db)
    for j in zahlungen:
        raw.append(_zahlung_bewegung(j, guthaben_je_journal, nummern))

    for mb in _mahngebuehr_bewegungen(kunde_id, db):
        if von <= _date.fromisoformat(mb["datum"]) <= bis:
            raw.append(mb)

    raw.sort(key=lambda b: (b["datum"], _TYP_SORT_PRIO.get(b["typ"], 0)))
    saldo = 0.0
    bewegungen: list[dict] = []
    for b in raw:
        saldo += b["betrag"]
        bewegungen.append({**b, "saldo": round(saldo, 2)})
    return bewegungen, partner_name


@router.get("/{kunde_id}/kontokorrent/pdf")
def kontokorrent_pdf(
    kunde_id: int,
    von: _date = None,
    bis: _date = None,
    db: Session = Depends(get_db),
):
    if not von:
        von = _date((_date.today().year), 1, 1)
    if not bis:
        bis = _date.today()
    bewegungen, partner_name = _kontokorrent_bewegungen(kunde_id, von, bis, db)
    unt = db.query(Unternehmen).first()
    unt_dict = {c.name: getattr(unt, c.name) for c in unt.__table__.columns} if unt else {}
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    adresse = [z for z in [
        getattr(kunde, "adresszusatz", None) or "",  # Issue #720
        " ".join(filter(None, [getattr(kunde, "strasse", None), getattr(kunde, "hausnummer", None)])),
        " ".join(filter(None, [getattr(kunde, "plz", None), getattr(kunde, "ort", None)])),
    ] if z.strip()] if kunde else []

    pdf_bytes = erstelle_kontokorrent_pdf(
        unternehmen=unt_dict,
        partner_name=partner_name,
        von=str(von),
        bis=str(bis),
        bewegungen=bewegungen,
        partner_nr=getattr(kunde, "debitor_nr", None),
        partner_adresse=adresse,
        nr_label="Debitorennr.",
    )
    dateiname = f"Kontokorrent_{partner_name.replace(' ', '_')}_{von}_{bis}.pdf"
    return _Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{dateiname}"'},
    )


class KontokorrentMailRequest(BaseModel):
    an: str
    cc: Optional[str] = None
    bcc: Optional[str] = None  # Issue #720
    betreff: str
    text: str
    von: Optional[_date] = None
    bis: Optional[_date] = None


@router.post("/{kunde_id}/kontokorrent/mail")
def kontokorrent_mail(
    kunde_id: int,
    data: KontokorrentMailRequest,
    db: Session = Depends(get_db),
):
    from .mail import _build_message, _smtp_einstellungen, _sende, pruefe_empfaenger
    von = data.von or _date(_date.today().year, 1, 1)
    bis = data.bis or _date.today()
    bewegungen, partner_name = _kontokorrent_bewegungen(kunde_id, von, bis, db)
    unt = _smtp_einstellungen(db)
    unt_dict = {c.name: getattr(unt, c.name) for c in unt.__table__.columns}
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    adresse = [z for z in [
        getattr(kunde, "adresszusatz", None) or "",  # Issue #720
        " ".join(filter(None, [getattr(kunde, "strasse", None), getattr(kunde, "hausnummer", None)])),
        " ".join(filter(None, [getattr(kunde, "plz", None), getattr(kunde, "ort", None)])),
    ] if z.strip()] if kunde else []

    pdf_bytes = erstelle_kontokorrent_pdf(
        unternehmen=unt_dict,
        partner_name=partner_name,
        von=str(von),
        bis=str(bis),
        bewegungen=bewegungen,
        partner_nr=getattr(kunde, "debitor_nr", None),
        partner_adresse=adresse,
        nr_label="Debitorennr.",
    )
    dateiname = f"Kontokorrent_{partner_name.replace(' ', '_')}_{von}_{bis}.pdf"
    ziel = pruefe_empfaenger(data.an, data.cc, data.bcc)  # Issue #720
    msg = _build_message(unt, ziel.an_text, ziel.cc_text, data.betreff, data.text,
                         attachments=[(pdf_bytes, dateiname)])
    hinweis = _sende(unt, msg, ziel.alle, db)  # db fehlte seit #336 (TypeError → „Failed to fetch“, #537)
    return {"ok": True, "hinweis": hinweis}


@router.get("/{kunde_id}", response_model=KundeResponse)
def get_kunde(kunde_id: int, db: Session = Depends(get_db)):
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    return kunde


@router.put("/{kunde_id}", response_model=KundeResponse)
def update_kunde(kunde_id: int, data: KundeUpdate, db: Session = Depends(get_db)):
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    dump = data.model_dump(exclude_none=True)
    for _feld in ("webseite", "mobil", "telefon", "adresszusatz", "email_cc", "rc_inland_gueltig_bis"):  # Issue #630: geleertes Feld ("" → None) auch speichern
        if _feld in data.model_fields_set:
            dump[_feld] = getattr(data, _feld)
    if "zahlungsziel_tage" in data.model_fields_set:  # Issue #633: leer = zurück zum Standard
        dump["zahlungsziel_tage"] = data.zahlungsziel_tage
    dump.pop("zusatzfelder", None)
    if "zusatzfelder" in data.model_fields_set:  # Migration 222: gesendet = ersetzt (Leeren möglich)
        from utils.zusatzfelder import bereinige_werte
        dump["zusatzfelder"] = bereinige_werte(db, "kunde", data.zusatzfelder, kunde.zusatzfelder)
    neue_nr = dump.get("kundennummer")
    if neue_nr and neue_nr != kunde.kundennummer:
        if db.query(Kunde).filter(Kunde.kundennummer == neue_nr, Kunde.id != kunde_id).first():
            raise HTTPException(status_code=409, detail=f"Kundennummer '{neue_nr}' ist bereits vergeben.")
    neue_debitor = dump.get("debitor_nr")
    if neue_debitor and neue_debitor != kunde.debitor_nr:
        if db.query(Kunde).filter(Kunde.debitor_nr == neue_debitor, Kunde.id != kunde_id).first():
            raise HTTPException(status_code=409, detail=f"Debitorennummer '{neue_debitor}' ist bereits vergeben.")
    for key, value in dump.items():
        # Issue #440: das Frontend schickt hier bewusst "" statt nichts, damit Leeren auch
        # tatsächlich gespeichert wird (exclude_none würde ein None verwerfen)
        if key in ("anrede", "anrede_individuell"):
            value = (value or "").strip() or None
        setattr(kunde, key, value)
    if zugferd_automatisch(kunde.firmenname, kunde.ust_idnr):
        kunde.zugferd_aktiv = True
    pruef = {"oeffentlicher_auftraggeber": kunde.oeffentlicher_auftraggeber,
             "leitweg_id": kunde.leitweg_id, "email": kunde.email}
    try:
        pruefe_oeffentlicher_auftraggeber(pruef)
    except HTTPException:
        db.rollback()
        raise
    kunde.leitweg_id = pruef["leitweg_id"]
    if pruef.get("zugferd_aktiv"):
        kunde.zugferd_aktiv = True
    db.commit()
    db.refresh(kunde)
    return kunde


@router.delete("/{kunde_id}", status_code=204)
def delete_kunde(kunde_id: int, db: Session = Depends(get_db)):
    """Löscht einen Kunden – nur wenn keine Buchungen oder Rechnungen verknüpft sind.
    Für Kunden mit verknüpften Daten stattdessen /anonymisieren verwenden."""
    kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
    if not kunde:
        raise HTTPException(status_code=404, detail="Kunde nicht gefunden.")
    hat_rechnungen = bool(kunde.rechnungen)
    hat_buchungen = (
        db.query(Journaleintrag).filter(Journaleintrag.kunde_id == kunde_id).count() > 0
    )
    if hat_rechnungen or hat_buchungen:
        raise HTTPException(
            status_code=409,
            detail="Kunde hat verknüpfte Rechnungen oder Journaleinträge. "
                   "Bitte 'Anonymisieren (DSGVO)' verwenden.",
        )
    from utils.hellocash_uebernahme import verknuepfungen_entfernen
    verknuepfungen_entfernen(db, ["kunde"], kunde_id)  # Issue #647
    db.delete(kunde)
    db.commit()
