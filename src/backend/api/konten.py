"""
API-Endpunkte für Bankkonten-Verwaltung.
"""

import csv
import io
import re
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Konto, BankImport, BankTransaktion
from utils.datev_konten import geldtransit_konto, kontenrahmen, naechste_freie_kontonummer
from utils.kontostaende import kontoblatt, kontostaende, nicht_zugeordnet
from .schemas import KontoCreate, KontoUpdate, KontoResponse

router = APIRouter(prefix="/api/konten", tags=["Stammdaten"])


def _pruefe_anfangsbestand(konto: Konto) -> None:
    """Issue #670: Anfangsbestand und Stichtag nur gemeinsam."""
    if (konto.anfangsbestand is None) != (konto.anfangsbestand_datum is None):
        raise HTTPException(status_code=422, detail="Anfangsbestand und Stichtag bitte gemeinsam angeben.")


@router.get("", response_model=list[KontoResponse])
def list_konten(nur_aktive: bool = True, db: Session = Depends(get_db)):
    """Gibt alle Konten zurück (standardmäßig nur aktive)."""
    q = db.query(Konto)
    if nur_aktive:
        q = q.filter(Konto.aktiv == True)
    return q.order_by(Konto.ist_standard.desc(), Konto.name).all()


@router.post("", response_model=KontoResponse, status_code=201)
def create_konto(data: KontoCreate, db: Session = Depends(get_db)):
    """Legt ein neues Bankkonto an."""
    if data.iban and db.query(Konto).filter(Konto.iban == data.iban).first():
        raise HTTPException(status_code=409, detail=f"IBAN {data.iban} bereits vorhanden.")
    # Erstes Konto wird automatisch Standard
    ist_erstes = db.query(Konto).count() == 0
    konto_data = data.model_dump()
    # Issue #647: eine Kasse (Kassensystem) ist nie das Standardkonto für Rechnungen/Bank
    konto_data["ist_standard"] = (data.ist_standard or ist_erstes) and data.kontoart != "kasse"
    # Jedes Konto bekommt ein eigenes DATEV-Finanzkonto, auch wenn niemand eins einträgt
    # (Setup-Wizard, Schnittstelle) - sonst landen z. B. PayPal-Umsätze auf Geldtransit
    konto_data["datev_kontonummer"] = (data.datev_kontonummer or "").strip() or \
        naechste_freie_kontonummer(db, data.kontoart)
    konto = Konto(**konto_data)
    _pruefe_anfangsbestand(konto)
    # Wenn dieses Konto Standard wird, alle anderen zurücksetzen
    if konto.ist_standard:
        db.query(Konto).update({"ist_standard": False})
    db.add(konto)
    db.commit()
    db.refresh(konto)
    return konto


@router.get("/datev-vorschlag")
def datev_vorschlag(kontoart: str = "bank", konto_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Nächste freie DATEV-Nummer für ein (neues oder bestehendes) Konto, dazu die Nummer für
    Geldtransit - PayPal ohne eigene Nummer landet im Export sonst dort."""
    return {
        "kontonummer": naechste_freie_kontonummer(db, kontoart, ausser_konto_id=konto_id),
        "geldtransit": geldtransit_konto(kontenrahmen(db)),
    }


@router.get("/kontostaende")
def get_kontostaende(db: Session = Depends(get_db)):
    """Issue #670: aktueller Stand je aktivem Zahlungskonto (ohne Anfangsbestand: saldo null)."""
    return {"konten": kontostaende(db), "nicht_zugeordnet": nicht_zugeordnet(db)}


@router.get("/{konto_id}/kontoblatt")
def get_kontoblatt(
    konto_id: int,
    von: Optional[date] = None,
    bis: Optional[date] = None,
    format: str = Query("json", pattern="^(json|csv|pdf)$"),
    db: Session = Depends(get_db),
):
    """Issue #670: Bewegungen eines Zahlungskontos mit laufendem Saldo ab dem Stichtag."""
    konto = db.query(Konto).filter(Konto.id == konto_id).first()
    if not konto:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    blatt = kontoblatt(db, konto, von, bis)
    if format == "json":
        return blatt
    dateiname = re.sub(r"[^A-Za-z0-9_-]+", "_", konto.name).strip("_") or "Konto"
    if format == "pdf":
        from database.models import Unternehmen
        from utils.pdf_kontoblatt import erstelle_kontoblatt_pdf
        unt = db.query(Unternehmen).first()
        firmenname = (unt.firmenname or f"{unt.vorname or ''} {unt.nachname or ''}".strip()) if unt else ""
        anschrift = ", ".join(t for t in (
            f"{unt.strasse or ''} {unt.hausnummer or ''}".strip(),
            f"{unt.plz or ''} {unt.ort or ''}".strip(),
        ) if t) if unt else ""
        return Response(
            content=erstelle_kontoblatt_pdf(firmenname, blatt, konto.iban, anschrift),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="Kontoblatt_{dateiname}.pdf"'},
        )

    def geld(v: Optional[str]) -> str:
        return f"{Decimal(v):.2f}".replace(".", ",") if v is not None else ""

    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Datum", "Beleg-Nr.", "Beschreibung", "Kategorie", "Zahlungsart",
                "Einnahme (EUR)", "Ausgabe (EUR)", "Kontostand (EUR)"])
    if blatt["anfangsstand"] is not None:
        w.writerow([blatt["von"] or "", "", "Anfangsbestand", "", "", "", "", geld(blatt["anfangsstand"])])
    for z in blatt["zeilen"]:
        w.writerow([z["datum"], z["belegnr"], z["beschreibung"], z["kategorie"], z["zahlungsart"],
                    geld(z["einnahme"]), geld(z["ausgabe"]), geld(z["saldo"])])
    if blatt["endstand"] is not None:
        w.writerow(["", "", "Endbestand", "", "", "", "", geld(blatt["endstand"])])
    return Response(
        content=("﻿" + out.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="Kontoblatt_{dateiname}.csv"'},
    )


@router.get("/{konto_id}", response_model=KontoResponse)
def get_konto(konto_id: int, db: Session = Depends(get_db)):
    konto = db.query(Konto).filter(Konto.id == konto_id).first()
    if not konto:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    return konto


@router.put("/{konto_id}", response_model=KontoResponse)
def update_konto(konto_id: int, data: KontoUpdate, db: Session = Depends(get_db)):
    """Aktualisiert ein Konto."""
    konto = db.query(Konto).filter(Konto.id == konto_id).first()
    if not konto:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    # Standard-Konto wechseln
    if data.ist_standard is True:
        db.query(Konto).update({"ist_standard": False})
    for key, value in data.model_dump(exclude_none=True).items():
        setattr(konto, key, value)
    # Leere Kennung/BIC/DATEV-Nummer beim Bearbeiten wirklich leeren statt "" zu speichern
    for feld in ("kennung", "bic", "datev_kontonummer"):
        if feld in data.model_fields_set:
            setattr(konto, feld, (getattr(data, feld) or "").strip() or None)
    # Issue #604: leerer Kontoinhaber setzt auf Standard (Firmenname) zurück
    if "kontoinhaber" in data.model_fields_set:
        konto.kontoinhaber = (data.kontoinhaber or "").strip() or None
    # Issue #670: Anfangsbestand auch entfernbar (None im Request)
    for feld in ("anfangsbestand", "anfangsbestand_datum"):
        if feld in data.model_fields_set:
            setattr(konto, feld, getattr(data, feld))
    _pruefe_anfangsbestand(konto)
    db.commit()
    db.refresh(konto)
    return konto


@router.delete("/{konto_id}", status_code=204)
def delete_konto(konto_id: int, db: Session = Depends(get_db)):
    """Löscht ein Konto – nur wenn keine Transaktionen verknüpft sind."""
    konto = db.query(Konto).filter(Konto.id == konto_id).first()
    if not konto:
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    hat_transaktionen = db.query(BankTransaktion).filter(
        BankTransaktion.konto_id == konto_id
    ).first()
    if hat_transaktionen:
        raise HTTPException(
            status_code=409,
            detail="Konto kann nicht gelöscht werden – es sind Transaktionen verknüpft. "
                   "Bitte das Konto deaktivieren.",
        )
    if konto.ist_standard:
        raise HTTPException(
            status_code=409,
            detail="Das Standard-Konto kann nicht gelöscht werden. "
                   "Bitte zuerst ein anderes Konto als Standard festlegen.",
        )
    # Import-Protokolle hängen mit NOT NULL am Konto; ohne Konto sind sie wertlos.
    # SQLAlchemy würde sonst konto_id auf NULL setzen und SQLite lehnt das ab.
    import_ids = [i.id for i in db.query(BankImport.id).filter(BankImport.konto_id == konto_id).all()]
    if import_ids:
        belegt = db.query(BankTransaktion.id).filter(
            BankTransaktion.import_id.in_(import_ids)
        ).first()
        if belegt:
            raise HTTPException(
                status_code=409,
                detail="Konto kann nicht gelöscht werden – es sind Transaktionen verknüpft. "
                       "Bitte das Konto deaktivieren.",
            )
        db.query(BankImport).filter(BankImport.konto_id == konto_id).delete(synchronize_session=False)
    db.delete(konto)
    db.commit()
