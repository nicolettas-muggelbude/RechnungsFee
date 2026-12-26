"""
Migration 243: SumUp-Auszahlungen. Stufe 1: Zugang und Verbindungstest (Händlernummer, Zahl der
Auszahlungen der letzten 31 Tage). Das Buchen folgt, sobald der Aufbau der echten Daten geprüft ist.
"""
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Unternehmen
from utils import geheimnisse, sumup

router = APIRouter(prefix="/api/sumup", tags=["SumUp"])


def sumup_token(db: Session) -> str:
    u = db.query(Unternehmen).first()
    if not u or not u.sumup_aktiv:
        raise HTTPException(409, "Die SumUp-Anbindung ist nicht eingeschaltet.")
    if not u.sumup_token:
        raise HTTPException(409, "Für SumUp ist noch kein API-Schlüssel hinterlegt.")
    try:
        token = geheimnisse.passwort(u, "sumup_token")
    except geheimnisse.GeheimnisFehlt:
        token = None
    if not token:
        raise HTTPException(409, "Der SumUp-Schlüssel ist auf diesem Rechner nicht lesbar. Bitte unter Einstellungen neu eintragen.")
    return token


class SumUpTestErgebnis(BaseModel):
    haendler: str
    auszahlungen: int
    letzte: Optional[date] = None


@router.post("/test", response_model=SumUpTestErgebnis)
def verbindung_testen(db: Session = Depends(get_db)):
    """Prüft den Schlüssel, merkt sich die Händlernummer und zählt die Auszahlungen der letzten 31 Tage."""
    token = sumup_token(db)
    u = db.query(Unternehmen).first()
    heute = date.today()
    try:
        haendler = sumup.haendlernummer(token)
        liste = sumup.auszahlungen(token, haendler, (heute - timedelta(days=31)).isoformat(), heute.isoformat())
    except sumup.SumUpFehler as e:
        raise HTTPException(502, str(e)) from e
    u.sumup_haendler = haendler[:20]
    db.commit()
    tage = []
    for p in liste:
        try:
            tage.append(date.fromisoformat(str(p.get("date"))[:10]))
        except ValueError:
            pass
    return SumUpTestErgebnis(haendler=haendler, auszahlungen=len(liste), letzte=max(tage) if tage else None)
