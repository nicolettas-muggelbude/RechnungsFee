"""
Migration 242: Mollie-Abrechnungen (Settlements) abrufen und buchen (`utils/mollie_abrechnung.py`).
Nur lesend gegenüber Mollie. Opt-in unter Einstellungen → Unternehmen → POS → Mollie.
"""
import threading
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Unternehmen
from utils import geheimnisse, mollie

router = APIRouter(prefix="/api/mollie", tags=["Mollie"])


def mollie_token(db: Session) -> str:
    u = db.query(Unternehmen).first()
    if not u or not u.mollie_aktiv:
        raise HTTPException(409, "Die Mollie-Anbindung ist nicht eingeschaltet.")
    if not u.mollie_token:
        raise HTTPException(409, "Für Mollie ist noch kein Zugriffstoken hinterlegt.")
    try:
        token = geheimnisse.passwort(u, "mollie_token")
    except geheimnisse.GeheimnisFehlt:
        token = None
    if not token:
        raise HTTPException(409, "Das Mollie-Token ist auf diesem Rechner nicht lesbar. Bitte unter Einstellungen neu eintragen.")
    return token


class MollieTestErgebnis(BaseModel):
    abrechnungen: int
    letzte: Optional[date] = None


@router.post("/test", response_model=MollieTestErgebnis)
def verbindung_testen(db: Session = Depends(get_db)):
    """Prüft das Token: liest die erste Seite der Abrechnungen."""
    from utils.mollie_abrechnung import _tag
    token = mollie_token(db)
    try:
        liste = mollie.abrechnungen(token, bis_erstellt="9999-12-31")   # nur erste Seite
    except mollie.MollieFehler as e:
        raise HTTPException(502, str(e)) from e
    tage = [t for t in (_tag(s.get("settledAt")) for s in liste) if t]
    return MollieTestErgebnis(abrechnungen=len(liste), letzte=max(tage) if tage else None)


class MollieGebucht(BaseModel):
    referenz: str
    datum: date
    umsatz: Decimal
    abzuege: Decimal = Decimal("0")
    gebuehren: Decimal
    betrag: Decimal
    buchungen: int
    hinweise: list[str]


class MollieOffen(BaseModel):
    referenz: str
    datum: date
    betrag: Decimal
    grund: str


class MollieAbgleich(BaseModel):
    gebucht: list[MollieGebucht]
    offen: list[MollieOffen]
    hinweise: list[str]


_SPERRE = threading.Lock()


@router.post("/abgleich", response_model=MollieAbgleich)
def abgleich(db: Session = Depends(get_db)):
    """Neue ausgezahlte Abrechnungen ab „Abrechnungen buchen ab“ buchen: Gebühren als Ausgabe,
    Auszahlung als Geldtransit vom Mollie-Konto. Jede Abrechnung höchstens einmal."""
    from utils.mollie_abrechnung import abrechnungen_buchen

    token = mollie_token(db)
    with _SPERRE:
        db.expire_all()
        try:
            erg = abrechnungen_buchen(db, token)
            db.commit()
        except mollie.MollieFehler as e:
            db.rollback()
            raise HTTPException(502, str(e)) from e
        except Exception:
            db.rollback()
            raise
    return MollieAbgleich(**erg)
