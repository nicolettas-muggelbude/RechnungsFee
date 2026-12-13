"""
Issue #647: helloCash-Kasse anbinden.

Stufe 1: Verbindungstest (Token prüfen, Zahlungsarten und Kassensaldo lesen). Der Abruf von
Bons und Kassenbuch folgt in Stufe 2.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Unternehmen
from utils import geheimnisse, hellocash

router = APIRouter(prefix="/api/hellocash", tags=["helloCash"])


class HelloCashZahlungsart(BaseModel):
    id: str
    name: str


class HelloCashTestErgebnis(BaseModel):
    zahlungsarten: list[HelloCashZahlungsart]
    kassensaldo: Optional[str] = None


def hellocash_token(db: Session) -> str:
    """Token aus dem Schlüsselbund – nur bei eingeschalteter Anbindung."""
    u = db.query(Unternehmen).first()
    if not u or not u.hellocash_aktiv:
        raise HTTPException(409, "Die helloCash-Anbindung ist nicht eingeschaltet.")
    if not u.hellocash_token:
        raise HTTPException(409, "Für helloCash ist noch kein Token hinterlegt.")
    try:
        token = geheimnisse.passwort(u, "hellocash_token")
    except geheimnisse.GeheimnisFehlt:
        token = None
    if not token:
        raise HTTPException(
            409, "Das helloCash-Token ist auf diesem Rechner nicht lesbar. Bitte unter Einstellungen neu eintragen.")
    return token


@router.post("/test", response_model=HelloCashTestErgebnis)
def verbindung_testen(db: Session = Depends(get_db)):
    """Prüft das Token und liefert die Zahlungsarten der Kasse (Grundlage der Zuordnung zu Konten)."""
    token = hellocash_token(db)
    try:
        arten = hellocash.zahlungsarten(token)
        saldo = hellocash.kassensaldo(token)
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    return HelloCashTestErgebnis(zahlungsarten=[HelloCashZahlungsart(**a) for a in arten], kassensaldo=saldo)


class HelloCashUebernahmeAnfrage(BaseModel):
    artikel: bool = True
    dienstleistungen: bool = True
    kunden: bool = True
    bestaende: bool = True


class HelloCashUebernahmeZeile(BaseModel):
    hellocash_id: str
    name: str
    aktion: str            # neu | verknuepfen | verknuepft | uebersprungen
    grund: str = ""
    ziel_id: Optional[int] = None
    ziel_nummer: Optional[str] = None
    bestand_alt: Optional[str] = None
    bestand_neu: Optional[str] = None


class HelloCashUebernahmeErgebnis(BaseModel):
    vorschau: bool
    artikel: list[HelloCashUebernahmeZeile]
    dienstleistungen: list[HelloCashUebernahmeZeile]
    kunden: list[HelloCashUebernahmeZeile]
    hinweise: list[str]


@router.post("/uebernahme", response_model=HelloCashUebernahmeErgebnis)
def stammdaten_uebernehmen(data: HelloCashUebernahmeAnfrage, vorschau: bool = False,
                           db: Session = Depends(get_db)):
    """Artikel, Dienstleistungen und Kunden aus helloCash abgleichen, verknüpfen bzw. anlegen.
    Mit vorschau=true derselbe Lauf ohne Speichern."""
    from utils.hellocash_uebernahme import uebernehmen

    token = hellocash_token(db)
    try:
        artikel = hellocash.artikel(token) if data.artikel else None
        try:   # Warengruppen sind nur Beiwerk, ein Fehler dort soll die Übernahme nicht verhindern
            kategorien = hellocash.artikel_kategorien(token) if data.artikel else {}
        except hellocash.HelloCashFehler:
            kategorien = {}
        dienstleistungen = hellocash.dienstleistungen(token) if data.dienstleistungen else None
        kunden = hellocash.kunden(token) if data.kunden else None
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    try:
        ergebnis = uebernehmen(db, artikel=artikel, dienstleistungen=dienstleistungen, kunden=kunden,
                               kategorien=kategorien, bestaende=data.bestaende)
        if vorschau:
            db.rollback()
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise
    return HelloCashUebernahmeErgebnis(vorschau=vorschau, **ergebnis)
