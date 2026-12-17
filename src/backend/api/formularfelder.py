"""Branchenvorlagen und Formularfelder (Migration 222, Stufe 1).

- GET  /api/branchen                         – Vorlagen für Wizard und Einstellungen
- POST /api/branchen/{schluessel}/uebernehmen – Branche setzen, fehlende Felder der Vorlage anlegen
  (?vorschau=true: nur auflisten, was dazukäme). Vorhandene Felder bleiben unangetastet, es wird
  nie etwas gelöscht oder ausgeschaltet.
- /api/formularfelder                        – Felder anzeigen, eigene anlegen, ändern, löschen
"""
import re
import unicodedata
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Formularfeld, Unternehmen
from utils.branchen import BEREICHE, VorlagenFehler, branche, lade_branchen, pruefe_feld
from utils.zusatzfelder import felder, ist_genutzt

router = APIRouter(prefix="/api", tags=["Formularfelder"])

Bereich = Literal["kunde", "artikel", "dienstleistung"]
Feldtyp = Literal["text", "zahl", "datum", "auswahl"]


# ---------------------------------------------------------------------------
# Branchen
# ---------------------------------------------------------------------------

class VorlagenFeld(BaseModel):
    schluessel: str
    bezeichnung: str
    typ: str
    optionen: Optional[list[str]] = None
    pflicht: bool = False
    auf_rechnung: bool = False


class BrancheResponse(BaseModel):
    schluessel: str
    name: str
    symbol: str
    berufsbezeichnung: str
    kammer: Optional[str] = None
    gewerbe: bool
    bezeichnung_des_gewerbes: str
    steuerbefreiung_4: Optional[str] = None
    felder: dict[str, list[VorlagenFeld]]


class NeuesFeld(BaseModel):
    bereich: str
    bezeichnung: str


class UebernehmenErgebnis(BaseModel):
    branche: str
    neue_felder: list[NeuesFeld]


@router.get("/branchen", response_model=list[BrancheResponse])
def branchen_liste():
    return list(lade_branchen())


def branche_uebernehmen(db: Session, schluessel: str, vorschau: bool = False) -> UebernehmenErgebnis:
    """Setzt die Branche und legt die Felder der Vorlage an, die es (je Bereich und Schlüssel)
    noch nicht gibt. Ändert, blendet aus oder löscht nie ein vorhandenes Feld. Kein commit."""
    vorlage = branche(schluessel)
    if vorlage is None:
        raise HTTPException(status_code=404, detail="Unbekannte Branche.")
    neue: list[NeuesFeld] = []
    for bereich in BEREICHE:
        vorhanden = {f.schluessel for f in felder(db, bereich)}
        start = max((f.sortierung for f in felder(db, bereich)), default=0)
        for i, feld in enumerate(f for f in vorlage["felder"][bereich] if f["schluessel"] not in vorhanden):
            neue.append(NeuesFeld(bereich=bereich, bezeichnung=feld["bezeichnung"]))
            if not vorschau:
                db.add(Formularfeld(
                    bereich=bereich, herkunft=schluessel, sortierung=start + (i + 1) * 10,
                    **{**feld, "auf_rechnung": feld["auf_rechnung"] and bereich != "kunde"},
                ))
    if not vorschau:
        unternehmen = db.query(Unternehmen).first()
        if unternehmen is not None:
            unternehmen.branche = schluessel
    return UebernehmenErgebnis(branche=schluessel, neue_felder=neue)


@router.post("/branchen/{schluessel}/uebernehmen", response_model=UebernehmenErgebnis)
def branche_uebernehmen_endpunkt(
    schluessel: str, vorschau: bool = Query(False), db: Session = Depends(get_db),
):
    ergebnis = branche_uebernehmen(db, schluessel, vorschau)
    if not vorschau:
        db.commit()
    return ergebnis


# ---------------------------------------------------------------------------
# Formularfelder
# ---------------------------------------------------------------------------

class FormularfeldResponse(BaseModel):
    id: int
    bereich: str
    schluessel: str
    bezeichnung: str
    typ: str
    optionen: Optional[list[str]] = None
    pflicht: bool
    auf_rechnung: bool
    ausgeblendet: bool
    sortierung: int
    herkunft: str
    genutzt: bool = False

    model_config = {"from_attributes": True}


class FormularfeldCreate(BaseModel):
    bereich: Bereich
    bezeichnung: str = Field(min_length=1, max_length=100)
    typ: Feldtyp = "text"
    optionen: Optional[list[str]] = None
    pflicht: bool = False
    auf_rechnung: bool = False


class FormularfeldUpdate(BaseModel):
    bezeichnung: Optional[str] = Field(None, min_length=1, max_length=100)
    typ: Optional[Feldtyp] = None
    optionen: Optional[list[str]] = None
    pflicht: Optional[bool] = None
    auf_rechnung: Optional[bool] = None
    ausgeblendet: Optional[bool] = None
    sortierung: Optional[int] = None


def _response(db: Session, f: Formularfeld) -> FormularfeldResponse:
    r = FormularfeldResponse.model_validate(f)
    r.genutzt = ist_genutzt(db, f.bereich, f.schluessel)
    return r


def _schluessel_aus(bezeichnung: str, vergeben: set[str]) -> str:
    text = unicodedata.normalize("NFKD", bezeichnung.lower()
                                 .replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss"))
    basis = re.sub(r"[^a-z0-9]+", "_", text.encode("ascii", "ignore").decode()).strip("_")[:50] or "feld"
    schluessel, n = basis, 1
    while schluessel in vergeben:
        n += 1
        schluessel = f"{basis}_{n}"
    return schluessel


def _pruefe(bereich: str, feld: dict) -> dict:
    try:
        geprueft = pruefe_feld(feld, "Feld")
    except VorlagenFehler as e:
        raise HTTPException(status_code=422, detail=str(e).removeprefix("Feld: ")) from e
    if bereich == "kunde":
        geprueft["auf_rechnung"] = False  # Stufe 1: nur Artikel-/Dienstleistungsangaben auf der Rechnung
    return geprueft


@router.get("/formularfelder", response_model=list[FormularfeldResponse])
def formularfelder_liste(bereich: Optional[Bereich] = None, db: Session = Depends(get_db)):
    bereiche = [bereich] if bereich else list(BEREICHE)
    return [_response(db, f) for b in bereiche for f in felder(db, b)]


@router.post("/formularfelder", response_model=FormularfeldResponse, status_code=201)
def formularfeld_anlegen(data: FormularfeldCreate, db: Session = Depends(get_db)):
    vorhandene = felder(db, data.bereich)
    schluessel = _schluessel_aus(data.bezeichnung, {f.schluessel for f in vorhandene})
    feld = _pruefe(data.bereich, {**data.model_dump(exclude={"bereich"}), "schluessel": schluessel})
    neu = Formularfeld(
        bereich=data.bereich, herkunft="eigen",
        sortierung=max((f.sortierung for f in vorhandene), default=0) + 10, **feld,
    )
    db.add(neu)
    db.commit()
    db.refresh(neu)
    return _response(db, neu)


@router.put("/formularfelder/{feld_id}", response_model=FormularfeldResponse)
def formularfeld_aendern(feld_id: int, data: FormularfeldUpdate, db: Session = Depends(get_db)):
    f = db.get(Formularfeld, feld_id)
    if f is None:
        raise HTTPException(status_code=404, detail="Feld nicht gefunden.")
    aenderung = data.model_dump(exclude_unset=True)
    if "typ" in aenderung and aenderung["typ"] != f.typ and ist_genutzt(db, f.bereich, f.schluessel):
        raise HTTPException(status_code=409, detail="Der Typ lässt sich nur ändern, solange das Feld nirgends ausgefüllt ist.")
    zusammen = {
        "schluessel": f.schluessel, "bezeichnung": f.bezeichnung, "typ": f.typ, "optionen": f.optionen,
        "pflicht": f.pflicht, "auf_rechnung": f.auf_rechnung,
        **{k: v for k, v in aenderung.items() if k not in ("ausgeblendet", "sortierung")},
    }
    for k, v in _pruefe(f.bereich, zusammen).items():
        setattr(f, k, v)
    if "ausgeblendet" in aenderung and aenderung["ausgeblendet"] is not None:
        f.ausgeblendet = aenderung["ausgeblendet"]
    if "sortierung" in aenderung and aenderung["sortierung"] is not None:
        f.sortierung = aenderung["sortierung"]
    db.commit()
    db.refresh(f)
    return _response(db, f)


@router.delete("/formularfelder/{feld_id}", status_code=204)
def formularfeld_loeschen(feld_id: int, db: Session = Depends(get_db)):
    f = db.get(Formularfeld, feld_id)
    if f is None:
        raise HTTPException(status_code=404, detail="Feld nicht gefunden.")
    if ist_genutzt(db, f.bereich, f.schluessel):
        raise HTTPException(status_code=409, detail="Das Feld ist schon ausgefüllt und lässt sich nur ausblenden, nicht löschen.")
    db.delete(f)
    db.commit()
