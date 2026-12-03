"""Pydantic-Schemas für den Wareneingang (Eingangslieferschein mit Teillieferungen)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, field_validator, model_validator

QUALITAETEN = {"ok", "mangel", "gesperrt"}


class WareneingangPositionCreate(BaseModel):
    position_nr: Optional[int] = None
    artikel_id: Optional[int] = None
    beschreibung: str
    menge_soll: Decimal
    einheit: str = "Stück"
    notizen: Optional[str] = None

    @field_validator("beschreibung")
    @classmethod
    def check_beschreibung(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("beschreibung darf nicht leer sein")
        return v.strip()

    @field_validator("menge_soll")
    @classmethod
    def check_menge_soll(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("menge_soll muss größer als 0 sein")
        return v


class WareneingangLieferscheinCreate(BaseModel):
    lieferscheinnummer: str
    lieferant_id: int
    datum: date
    beleg_id: Optional[int] = None
    notizen: Optional[str] = None
    positionen: list[WareneingangPositionCreate]

    @field_validator("lieferscheinnummer")
    @classmethod
    def check_nummer(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("lieferscheinnummer darf nicht leer sein")
        return v.strip()

    @model_validator(mode="after")
    def check_positionen(self) -> "WareneingangLieferscheinCreate":
        if not self.positionen:
            raise ValueError("Ein Eingangslieferschein braucht mindestens eine Position")
        return self


class WareneingangLieferscheinUpdate(WareneingangLieferscheinCreate):
    """Vollständiges Ersetzen von Kopf und Positionen – nur solange nichts angekommen ist."""


class WareneingangPositionResponse(BaseModel):
    id: int
    position_nr: int
    artikel_id: Optional[int] = None
    artikelnummer: Optional[str] = None
    beschreibung: str
    menge_soll: Decimal
    einheit: str
    geliefert: Decimal
    offen: Decimal
    notizen: Optional[str] = None
    charge_pflicht: bool = False
    seriennummer_pflicht: bool = False


class AnlieferungPositionCreate(BaseModel):
    wareneingang_position_id: int
    menge: Decimal
    charge: Optional[str] = None
    seriennummer: Optional[str] = None
    qualitaet: str = "ok"
    qualitaetsvermerk: Optional[str] = None
    bemerkung: Optional[str] = None

    @field_validator("menge")
    @classmethod
    def check_menge(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("menge muss größer als 0 sein")
        return v

    @field_validator("qualitaet")
    @classmethod
    def check_qualitaet(cls, v: str) -> str:
        if v not in QUALITAETEN:
            raise ValueError(f"qualitaet muss einer von {sorted(QUALITAETEN)} sein")
        return v


class AnlieferungCreate(BaseModel):
    ankunftsdatum: date
    beleg_id: Optional[int] = None
    notiz: Optional[str] = None
    positionen: list[AnlieferungPositionCreate]

    @field_validator("ankunftsdatum")
    @classmethod
    def check_datum(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("ankunftsdatum darf nicht in der Zukunft liegen")
        return v

    @model_validator(mode="after")
    def check_positionen(self) -> "AnlieferungCreate":
        if not self.positionen:
            raise ValueError("Eine Anlieferung braucht mindestens eine Position")
        return self


class StornoCreate(BaseModel):
    grund: str

    @field_validator("grund")
    @classmethod
    def check_grund(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Ein Storno braucht einen Grund")
        return v.strip()


class AnlieferungPositionResponse(BaseModel):
    id: int
    wareneingang_position_id: int
    position_nr: int
    menge: Decimal
    charge: Optional[str] = None
    seriennummer: Optional[str] = None
    qualitaet: str
    qualitaetsvermerk: Optional[str] = None
    bemerkung: Optional[str] = None


class AnlieferungResponse(BaseModel):
    id: int
    ankunftsdatum: date
    beleg_id: Optional[int] = None
    notiz: Optional[str] = None
    storniert: bool
    storno_grund: Optional[str] = None
    storno_datum: Optional[date] = None
    erfasst_am: Optional[datetime] = None
    positionen: list[AnlieferungPositionResponse] = []


class WareneingangLieferscheinResponse(BaseModel):
    id: int
    lieferscheinnummer: str
    eigene_nummer: Optional[str] = None
    lieferant_id: int
    lieferant_name: Optional[str] = None
    datum: date
    status: str
    ueberliefert: bool
    beleg_id: Optional[int] = None
    notizen: Optional[str] = None
    erstellt_am: Optional[datetime] = None
    aktualisiert_am: Optional[datetime] = None
    positionen: list[WareneingangPositionResponse] = []
    anlieferungen: list[AnlieferungResponse] = []
    offene_positionen: int = 0
    offene_menge: Decimal = Decimal("0")


class OffenePositionResponse(BaseModel):
    lieferschein_id: int
    lieferscheinnummer: str
    eigene_nummer: Optional[str] = None
    lieferant_id: int
    lieferant_name: Optional[str] = None
    datum: date
    status: str
    position_id: int
    position_nr: int
    beschreibung: str
    einheit: str
    menge_soll: Decimal
    geliefert: Decimal
    offen: Decimal


class EingangsrechnungKurz(BaseModel):
    """Eingangsrechnung als Quelle für die Positionsübernahme in einen Eingangslieferschein."""
    id: int
    rechnungsnummer: Optional[str] = None
    externe_belegnr: Optional[str] = None
    datum: date
    lieferant_id: Optional[int] = None
    lieferant_name: Optional[str] = None
    netto_gesamt: Decimal
    brutto_gesamt: Decimal
    positionen_anzahl: int


class RechnungPositionUebernahme(BaseModel):
    """Rechnungsposition, bereits auf die Felder einer Wareneingangsposition abgebildet."""
    artikel_id: Optional[int] = None
    artikelnummer: Optional[str] = None
    beschreibung: str
    menge: Decimal
    einheit: str
