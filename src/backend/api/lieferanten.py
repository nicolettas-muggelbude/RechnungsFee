"""
API-Endpunkte für Lieferantenverwaltung.
"""

import json as _json
from datetime import date as _date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response as _Response, StreamingResponse
from io import BytesIO
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Journaleintrag, Lieferant, Rechnung, Nummernkreis, Unternehmen
from .nummernkreise import naechste_nummer as _naechste_nummer
from .schemas import LieferantCreate, LieferantUpdate, LieferantResponse
from utils.pdf_dsgvo import generate_dsgvo_pdf


router = APIRouter(prefix="/api/lieferanten", tags=["Stammdaten"])


@router.get("", response_model=list[LieferantResponse])
def list_lieferanten(nur_aktive: bool = True, db: Session = Depends(get_db)):
    q = db.query(Lieferant)
    if nur_aktive:
        q = q.filter(Lieferant.aktiv == True)
    return q.order_by(Lieferant.firmenname).all()


@router.post("", response_model=LieferantResponse, status_code=201)
def create_lieferant(data: LieferantCreate, db: Session = Depends(get_db)):
    lieferant_data = data.model_dump()
    if not lieferant_data.get("lieferantennummer"):
        lieferant_data["lieferantennummer"] = _naechste_nummer("lieferant", db)
    nr = lieferant_data.get("lieferantennummer")
    if nr and db.query(Lieferant).filter(Lieferant.lieferantennummer == nr).first():
        raise HTTPException(status_code=409, detail=f"Lieferantennummer '{nr}' ist bereits vergeben.")
    if not lieferant_data.get("kreditor_nr"):
        for _ in range(10):
            kandidat = _naechste_nummer("kreditor", db)
            if not db.query(Lieferant).filter(Lieferant.kreditor_nr == kandidat).first():
                lieferant_data["kreditor_nr"] = kandidat
                break
    lieferant = Lieferant(**lieferant_data)
    db.add(lieferant)
    db.commit()
    db.refresh(lieferant)
    return lieferant


@router.get("/naechste-kreditor-nr")
def naechste_kreditor_nr(db: Session = Depends(get_db)):
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "kreditor").first()
    if not nk:
        return {"naechste_nr": None}
    from .journal import _belegnr_aus_format
    kandidat_nr = nk.naechste_nr
    for _ in range(100):
        kandidat = _belegnr_aus_format(nk.format, _date.today(), kandidat_nr)
        if not db.query(Lieferant).filter(Lieferant.kreditor_nr == kandidat).first():
            return {"naechste_nr": kandidat}
        kandidat_nr += 1
    return {"naechste_nr": None}


@router.get("/{lieferant_id}/dsgvo-export")
def dsgvo_export(lieferant_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 15 (Auskunft) + Art. 20 (Datenportabilität):
    Alle gespeicherten Daten zu einem Lieferanten als JSON-Datei."""
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")

    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.lieferant_id == lieferant_id)
        .order_by(Rechnung.datum)
        .all()
    )
    eintraege = _journal_des_lieferanten(lieferant_id, db)

    name = lieferant.firmenname or " ".join(
        t for t in [lieferant.vorname, lieferant.nachname] if t
    ) or f"Lieferant-{lieferant_id}"

    result = {
        "export_datum": str(_date.today()),
        "grundlage": "DSGVO Art. 15 (Auskunft) + Art. 20 (Datenportabilität)",
        "lieferantendaten": {
            "id": lieferant.id,
            "lieferantennummer": lieferant.lieferantennummer,
            "firmenname": lieferant.firmenname,
            "vorname": lieferant.vorname,
            "nachname": lieferant.nachname,
            "strasse": lieferant.strasse,
            "hausnummer": lieferant.hausnummer,
            "plz": lieferant.plz,
            "ort": lieferant.ort,
            "land": lieferant.land,
            "email": lieferant.email,
            "telefon": lieferant.telefon,
            "mobil": lieferant.mobil,
            "webseite": lieferant.webseite,
            "ust_idnr": lieferant.ust_idnr,
            "notizen": lieferant.notizen,
        },
        # Issue #566: direkt gebuchte Ausgaben mit diesem Lieferanten
        "journal": [
            {
                "id": e.id, "datum": str(e.datum), "belegnr": e.belegnr, "beschreibung": e.beschreibung,
                "art": e.art, "brutto_betrag": str(e.brutto_betrag), "zahlungsart": e.zahlungsart,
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


@router.get("/{lieferant_id}/dsgvo-export-pdf")
def dsgvo_export_pdf(lieferant_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 15: Datenauskunft als lesbare PDF-Datei."""
    pdf_bytes, filename = dsgvo_pdf_lieferant(lieferant_id, db)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


def dsgvo_pdf_lieferant(lieferant_id: int, db: Session) -> tuple[bytes, str]:
    """Datenauskunft-PDF + Dateiname – gemeinsam für Ansicht und Mailversand (Issue #526)."""
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")

    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.lieferant_id == lieferant_id)
        .order_by(Rechnung.datum)
        .all()
    )

    name = lieferant.firmenname or " ".join(
        t for t in [lieferant.vorname, lieferant.nachname] if t
    ) or f"Lieferant-{lieferant_id}"

    stammdaten = {
        "id": lieferant.id, "lieferantennummer": lieferant.lieferantennummer,
        "firmenname": lieferant.firmenname, "vorname": lieferant.vorname,
        "nachname": lieferant.nachname, "strasse": lieferant.strasse,
        "hausnummer": lieferant.hausnummer, "plz": lieferant.plz,
        "ort": lieferant.ort, "land": lieferant.land, "email": lieferant.email,
        "telefon": lieferant.telefon, "mobil": lieferant.mobil, "webseite": lieferant.webseite, "ust_idnr": lieferant.ust_idnr,
        "notizen": lieferant.notizen,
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
        for e in _journal_des_lieferanten(lieferant_id, db)
    ]
    pdf_bytes = generate_dsgvo_pdf(stammdaten, rechnungen_dicts, journal_dicts or None, "Lieferant")
    return pdf_bytes, f"dsgvo-{name.replace(' ', '-')}-{_date.today()}.pdf"


@router.post("/{lieferant_id}/anonymisieren")
def anonymisiere_lieferant(lieferant_id: int, db: Session = Depends(get_db)):
    """DSGVO Art. 17 (Recht auf Vergessenwerden):
    Löscht den Lieferantenstammsatz und entfernt die Verknüpfung in allen Rechnungen."""
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")

    name = lieferant.firmenname or " ".join(
        t for t in [lieferant.vorname, lieferant.nachname] if t
    ) or f"Lieferant #{lieferant_id}"

    # Issue #596: Mailadressen/Betreffe im Dokumentverlauf entfernen
    from utils.dokument_verlauf import anonymisiere as _verlauf_anonymisieren
    _verlauf_anonymisieren(db, lieferant_id=lieferant_id)

    rechnungen = db.query(Rechnung).filter(Rechnung.lieferant_id == lieferant_id).all()
    for r in rechnungen:
        if not r.partner_freitext:
            r.partner_freitext = name
        r.lieferant_id = None

    # Issue #566: Journalbuchungen mit diesem Lieferanten - nur noch nicht versiegelte lösen,
    # versiegelte behalten die Nummer (ohne Stammdaten dahinter, GoBD-Schutz wie beim Kunden)
    mutable = db.query(Journaleintrag).filter(
        Journaleintrag.lieferant_id == lieferant_id, Journaleintrag.immutable == False,  # noqa: E712
    ).all()
    for e in mutable:
        e.lieferant_id = None
    immutable_anzahl = db.query(Journaleintrag).filter(
        Journaleintrag.lieferant_id == lieferant_id, Journaleintrag.immutable == True,  # noqa: E712
    ).count()

    db.delete(lieferant)
    db.commit()

    return {
        "anonymisierte_rechnungen": len(rechnungen),
        "anonymisierte_buchungen": len(mutable),
        "unveraenderlich_verblieben": immutable_anzahl,
        "hinweis": (
            f"{immutable_anzahl} unveränderliche Journalbuchungen verweisen weiter auf die interne "
            f"Lieferantennummer, die Stammdaten sind gelöscht (GoBD-Schutz, Aufbewahrungspflicht §147 AO)."
            if immutable_anzahl else ""
        ),
    }


def _journal_des_lieferanten(lieferant_id: int, db: Session) -> list[Journaleintrag]:
    """Issue #566: Journalbuchungen, an denen der Lieferant direkt hängt."""
    return (
        db.query(Journaleintrag)
        .filter(Journaleintrag.lieferant_id == lieferant_id)
        .order_by(Journaleintrag.datum)
        .all()
    )


class KontokorrentBewegung(BaseModel):
    datum: str
    typ: str          # rechnung | zahlung | gutschrift | storno
    belegnr: str
    beschreibung: str
    betrag: float     # positiv = Verbindlichkeit, negativ = Ausgleich
    saldo: float
    journal_nr: str | None = None  # Issue #666: Journalnummer einer Zahlung (Beleg-Nr. = Rechnung)


def _storno_bewegung(r: Rechnung) -> dict | None:
    """Gegenzeile für einen stornierten Eingangsbeleg (Issue #533) - analog zum Kunden-
    Kontokorrent. Ohne sie blieb eine stornierte Eingangsrechnung dauerhaft als offene
    Verbindlichkeit stehen. Eine bereits verbuchte Zahlung bleibt stehen (deren Storno-
    Gegenbuchung ist art=Einnahme und zählt hier nicht) - Ergebnis ist ein sichtbares
    Guthaben beim Lieferanten, wie beim Kunden. Gilt auch für stornierte Lieferanten-
    gutschriften (negatives brutto_gesamt → positive Gegenzeile)."""
    if not r.storniert:
        return None
    return {
        "datum": str(r.storno_datum or r.datum),
        "typ": "storno",
        "belegnr": r.storno_rechnungsnummer or r.externe_belegnr or r.rechnungsnummer or str(r.id),
        "beschreibung": f"Storno {r.externe_belegnr or r.rechnungsnummer or '—'}",
        "betrag": -float(r.brutto_gesamt),
    }


@router.get("/{lieferant_id}/kontokorrent", response_model=list[KontokorrentBewegung])
def kontokorrent_lieferant(lieferant_id: int, db: Session = Depends(get_db)):
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")

    bewegungen: list[dict] = []

    # Eingangsrechnungen dieses Lieferanten
    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.lieferant_id == lieferant_id,
            Rechnung.typ == "eingang",
            Rechnung.ist_entwurf == False,
        )
        .all()
    )
    rechnung_ids = {r.id for r in rechnungen}
    nummern = {r.id: r.externe_belegnr or r.rechnungsnummer for r in rechnungen}

    for r in rechnungen:
        bewegungen.append({
            "datum": str(r.datum),
            "typ": "rechnung",
            "belegnr": r.externe_belegnr or r.rechnungsnummer or str(r.id),
            "beschreibung": f"Eingangsrechnung {r.externe_belegnr or r.rechnungsnummer or '—'}",
            "betrag": float(r.brutto_gesamt),
        })
        storno = _storno_bewegung(r)
        if storno:
            bewegungen.append(storno)

    # Zahlungsausgänge aus dem Journal
    zahlungen = (
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.rechnung_id.in_(rechnung_ids),
            # Issue #666: erhaltener Skonto ist im Journal eine Einnahme
            or_(Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Skonto"),
        )
        .all()
    )
    for j in zahlungen:
        bewegungen.append({
            "datum": str(j.datum),
            "typ": "skonto" if j.zahlungsart == "Skonto" else "zahlung",
            "belegnr": nummern.get(j.rechnung_id) or j.belegnr, "journal_nr": j.belegnr,
            "beschreibung": j.beschreibung,
            "betrag": -float(j.brutto_betrag),
        })

    bewegungen.sort(key=lambda b: b["datum"])

    saldo = 0.0
    ergebnis: list[KontokorrentBewegung] = []
    for b in bewegungen:
        saldo += b["betrag"]
        ergebnis.append(KontokorrentBewegung(saldo=round(saldo, 2), **b))
    return ergebnis


def _kontokorrent_bewegungen_lieferant(
    lieferant_id: int, von: _date, bis: _date, db: Session
) -> tuple[list[dict], str]:
    """Gibt (bewegungen_dicts, partner_name) zurück, gefiltert nach Zeitraum."""
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")
    partner_name = (
        lieferant.firmenname
        or " ".join(t for t in [lieferant.vorname, lieferant.nachname] if t)
        or f"Lieferant #{lieferant_id}"
    )

    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.lieferant_id == lieferant_id,
            Rechnung.typ == "eingang",
            Rechnung.ist_entwurf == False,
        )
        .all()
    )
    rechnung_ids = {r.id for r in rechnungen}
    nummern = {r.id: r.externe_belegnr or r.rechnungsnummer for r in rechnungen}

    raw: list[dict] = []
    for r in rechnungen:
        datum = r.datum
        if von <= datum <= bis:
            raw.append({
                "datum": str(datum), "typ": "rechnung",
                "belegnr": r.externe_belegnr or r.rechnungsnummer or str(r.id),
                "beschreibung": f"Eingangsrechnung {r.externe_belegnr or r.rechnungsnummer or '—'}",
                "betrag": float(r.brutto_gesamt),
            })
        # Storno mit eigenem Datum - unabhängig vom Zeitraum der Rechnung selbst geprüft
        storno = _storno_bewegung(r)
        if storno and von <= _date.fromisoformat(storno["datum"]) <= bis:
            raw.append(storno)

    zahlungen = (
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.rechnung_id.in_(rechnung_ids),
            # Issue #666: erhaltener Skonto ist im Journal eine Einnahme
            or_(Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Skonto"),
            Journaleintrag.datum >= von,
            Journaleintrag.datum <= bis,
        )
        .all()
    )
    for j in zahlungen:
        raw.append({
            "datum": str(j.datum), "typ": "skonto" if j.zahlungsart == "Skonto" else "zahlung",
            "belegnr": nummern.get(j.rechnung_id) or j.belegnr, "journal_nr": j.belegnr,
            "beschreibung": j.beschreibung, "betrag": -float(j.brutto_betrag),
        })

    raw.sort(key=lambda b: b["datum"])
    saldo = 0.0
    bewegungen: list[dict] = []
    for b in raw:
        saldo += b["betrag"]
        bewegungen.append({**b, "saldo": round(saldo, 2)})
    return bewegungen, partner_name


@router.get("/{lieferant_id}/kontokorrent/pdf")
def kontokorrent_pdf_lieferant(
    lieferant_id: int,
    von: _date = None,
    bis: _date = None,
    db: Session = Depends(get_db),
):
    from utils.pdf_kontokorrent import erstelle_kontokorrent_pdf
    if not von:
        von = _date(_date.today().year, 1, 1)
    if not bis:
        bis = _date.today()
    bewegungen, partner_name = _kontokorrent_bewegungen_lieferant(lieferant_id, von, bis, db)
    unt = db.query(Unternehmen).first()
    unt_dict = {c.name: getattr(unt, c.name) for c in unt.__table__.columns} if unt else {}
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    adresse = [z for z in [
        " ".join(filter(None, [getattr(lieferant, "strasse", None), getattr(lieferant, "hausnummer", None)])),
        " ".join(filter(None, [getattr(lieferant, "plz", None), getattr(lieferant, "ort", None)])),
    ] if z.strip()] if lieferant else []

    pdf_bytes = erstelle_kontokorrent_pdf(
        unternehmen=unt_dict,
        partner_name=partner_name,
        von=str(von),
        bis=str(bis),
        bewegungen=bewegungen,
        partner_nr=getattr(lieferant, "kreditor_nr", None),
        partner_adresse=adresse,
        nr_label="Kreditorennr.",
    )
    dateiname = f"Kontokorrent_{partner_name.replace(' ', '_')}_{von}_{bis}.pdf"
    return _Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{dateiname}"'},
    )


class KontokorrentMailRequestLieferant(BaseModel):
    an: str
    cc: Optional[str] = None
    bcc: Optional[str] = None  # Issue #720
    betreff: str
    text: str
    von: Optional[_date] = None
    bis: Optional[_date] = None


@router.post("/{lieferant_id}/kontokorrent/mail")
def kontokorrent_mail_lieferant(
    lieferant_id: int,
    data: KontokorrentMailRequestLieferant,
    db: Session = Depends(get_db),
):
    from utils.pdf_kontokorrent import erstelle_kontokorrent_pdf
    from api.mail import _build_message, _smtp_einstellungen, _sende, pruefe_empfaenger
    von = data.von or _date(_date.today().year, 1, 1)
    bis = data.bis or _date.today()
    bewegungen, partner_name = _kontokorrent_bewegungen_lieferant(lieferant_id, von, bis, db)
    unt = _smtp_einstellungen(db)
    unt_dict = {c.name: getattr(unt, c.name) for c in unt.__table__.columns}
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    adresse = [z for z in [
        " ".join(filter(None, [getattr(lieferant, "strasse", None), getattr(lieferant, "hausnummer", None)])),
        " ".join(filter(None, [getattr(lieferant, "plz", None), getattr(lieferant, "ort", None)])),
    ] if z.strip()] if lieferant else []

    pdf_bytes = erstelle_kontokorrent_pdf(
        unternehmen=unt_dict,
        partner_name=partner_name,
        von=str(von),
        bis=str(bis),
        bewegungen=bewegungen,
        partner_nr=getattr(lieferant, "kreditor_nr", None),
        partner_adresse=adresse,
        nr_label="Kreditorennr.",
    )
    dateiname = f"Kontokorrent_{partner_name.replace(' ', '_')}_{von}_{bis}.pdf"
    ziel = pruefe_empfaenger(data.an, data.cc, data.bcc)  # Issue #720
    msg = _build_message(unt, ziel.an_text, ziel.cc_text, data.betreff, data.text,
                         attachments=[(pdf_bytes, dateiname)])
    hinweis = _sende(unt, msg, ziel.alle, db)  # db fehlte seit #336 (TypeError → „Failed to fetch“, #537)
    return {"ok": True, "hinweis": hinweis}


@router.get("/{lieferant_id}", response_model=LieferantResponse)
def get_lieferant(lieferant_id: int, db: Session = Depends(get_db)):
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")
    return lieferant


@router.put("/{lieferant_id}", response_model=LieferantResponse)
def update_lieferant(lieferant_id: int, data: LieferantUpdate, db: Session = Depends(get_db)):
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")
    dump = data.model_dump(exclude_none=True)
    for _feld in ("webseite", "mobil", "telefon"):  # Issue #630: geleertes Feld ("" → None) auch speichern
        if _feld in data.model_fields_set:
            dump[_feld] = getattr(data, _feld)
    neue_nr = dump.get("lieferantennummer")
    if neue_nr and neue_nr != lieferant.lieferantennummer:
        if db.query(Lieferant).filter(Lieferant.lieferantennummer == neue_nr, Lieferant.id != lieferant_id).first():
            raise HTTPException(status_code=409, detail=f"Lieferantennummer '{neue_nr}' ist bereits vergeben.")
    neue_kreditor = dump.get("kreditor_nr")
    if neue_kreditor and neue_kreditor != lieferant.kreditor_nr:
        if db.query(Lieferant).filter(Lieferant.kreditor_nr == neue_kreditor, Lieferant.id != lieferant_id).first():
            raise HTTPException(status_code=409, detail=f"Kreditorennummer '{neue_kreditor}' ist bereits vergeben.")
    for key, value in dump.items():
        setattr(lieferant, key, value)
    db.commit()
    db.refresh(lieferant)
    return lieferant


@router.delete("/{lieferant_id}", status_code=204)
def delete_lieferant(lieferant_id: int, db: Session = Depends(get_db)):
    """Löscht einen Lieferanten – nur wenn keine Rechnungen verknüpft sind.
    Für Lieferanten mit verknüpften Daten stattdessen /anonymisieren verwenden."""
    lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
    if not lieferant:
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden.")
    if lieferant.rechnungen:
        raise HTTPException(
            status_code=409,
            detail="Lieferant hat verknüpfte Rechnungen. "
                   "Bitte 'Anonymisieren (DSGVO)' verwenden.",
        )
    db.delete(lieferant)
    db.commit()
