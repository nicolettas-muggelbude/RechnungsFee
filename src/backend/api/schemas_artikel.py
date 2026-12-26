"""Pydantic-Schemas für den Artikelstamm."""

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional
from pydantic import BaseModel, field_validator, model_validator


GUELTIGE_TYPEN = {"artikel", "dienstleistung", "fremdleistung"}


def ean_normalisieren(v: Optional[str]) -> Optional[str]:
    """Migration 239: EAN/GTIN ohne Leerzeichen, nur Ziffern, höchstens 14 Stellen; leer = None."""
    if v is None:
        return None
    v = "".join(str(v).split())
    if not v:
        return None
    if not v.isdigit() or len(v) > 14:
        raise ValueError("Die EAN darf nur aus Ziffern bestehen und höchstens 14 Stellen haben.")
    return v


class ArtikelCreate(BaseModel):
    typ: str
    bezeichnung: str
    einheit: str = "Stück"
    steuersatz: Decimal = Decimal("19")
    vk_brutto: Decimal
    vk_netto: Optional[Decimal] = None
    vk_eingabe: str = "brutto"  # netto|brutto - welcher der beiden Preise die eingegebene Wahrheit ist
    ek_netto: Optional[Decimal] = None
    lieferant_id: Optional[int] = None
    lieferanten_artikelnr: Optional[str] = None
    hersteller: Optional[str] = None
    artikelcode: Optional[str] = None
    ean: Optional[str] = None  # Migration 239
    beschreibung: Optional[str] = None
    gruppe_id: Optional[int] = None
    erloes_kategorie_id: Optional[int] = None  # Issue #678, geprüft in artikel.py
    differenzbesteuerung: bool = False
    # Lagerführung
    lager_aktiv: bool = False
    bestand_aktuell: Optional[Decimal] = None
    mindestbestand: Decimal = Decimal("0")
    minusbestand_erlaubt: bool = False
    # Migration 222: Werte der Formularfelder {schluessel: wert}, geprüft in artikel.py
    zusatzfelder: Optional[dict[str, Any]] = None

    @field_validator("typ")
    @classmethod
    def check_typ(cls, v: str) -> str:
        if v not in GUELTIGE_TYPEN:
            raise ValueError(f"typ muss einer von {sorted(GUELTIGE_TYPEN)} sein")
        return v

    @field_validator("ean")
    @classmethod
    def check_ean(cls, v: Optional[str]) -> Optional[str]:
        return ean_normalisieren(v)

    @field_validator("vk_brutto")
    @classmethod
    def check_vk(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("vk_brutto darf nicht negativ sein")
        return v

    @field_validator("vk_eingabe")
    @classmethod
    def check_vk_eingabe(cls, v: str) -> str:
        if v not in ("netto", "brutto"):
            raise ValueError("vk_eingabe muss 'netto' oder 'brutto' sein")
        return v

    @model_validator(mode="after")
    def check_fremdleistung(self) -> "ArtikelCreate":
        if self.typ == "fremdleistung" and not self.lieferant_id:
            raise ValueError("Fremdleistung erfordert einen Lieferanten")
        return self


class ArtikelUpdate(BaseModel):
    typ: Optional[str] = None
    bezeichnung: Optional[str] = None
    einheit: Optional[str] = None
    steuersatz: Optional[Decimal] = None
    vk_brutto: Optional[Decimal] = None
    vk_netto: Optional[Decimal] = None
    vk_eingabe: Optional[str] = None  # netto|brutto
    ek_netto: Optional[Decimal] = None
    lieferant_id: Optional[int] = None
    lieferanten_artikelnr: Optional[str] = None
    hersteller: Optional[str] = None
    artikelcode: Optional[str] = None
    ean: Optional[str] = None  # Migration 239; gesendet als None/"" = leeren
    beschreibung: Optional[str] = None
    gruppe_id: Optional[int] = None
    erloes_kategorie_id: Optional[int] = None  # Issue #678; gesendet als None = automatisch
    aktiv: Optional[bool] = None
    differenzbesteuerung: Optional[bool] = None
    # Lagerführung
    lager_aktiv: Optional[bool] = None
    bestand_aktuell: Optional[Decimal] = None
    bestand_kommentar: Optional[str] = None  # Grund der Bestandskorrektur, landet am Verlauf
    mindestbestand: Optional[Decimal] = None
    minusbestand_erlaubt: Optional[bool] = None  # None = nicht geändert
    zusatzfelder: Optional[dict[str, Any]] = None  # Migration 222; nur gesendet = ersetzt

    @field_validator("typ")
    @classmethod
    def check_typ(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in GUELTIGE_TYPEN:
            raise ValueError(f"typ muss einer von {sorted(GUELTIGE_TYPEN)} sein")
        return v

    @field_validator("ean")
    @classmethod
    def check_ean(cls, v: Optional[str]) -> Optional[str]:
        return ean_normalisieren(v)

    @field_validator("vk_eingabe")
    @classmethod
    def check_vk_eingabe(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("netto", "brutto"):
            raise ValueError("vk_eingabe muss 'netto' oder 'brutto' sein")
        return v


class ArtikelLieferantKurz(BaseModel):
    id: int
    firmenname: str
    lieferantennummer: Optional[str] = None
    model_config = {"from_attributes": True}


class ArtikelGruppeKurz(BaseModel):
    id: int
    name: str
    model_config = {"from_attributes": True}


class ArtikelResponse(BaseModel):
    id: int
    artikelnummer: str
    typ: str
    bezeichnung: str
    einheit: str
    steuersatz: Decimal
    vk_brutto: Decimal
    vk_netto: Decimal
    vk_eingabe: str = "brutto"
    ek_netto: Optional[Decimal] = None
    ek_brutto: Optional[Decimal] = None
    lieferant_id: Optional[int] = None
    lieferant: Optional[ArtikelLieferantKurz] = None
    lieferanten_artikelnr: Optional[str] = None
    hersteller: Optional[str] = None
    artikelcode: Optional[str] = None
    ean: Optional[str] = None  # Migration 239
    beschreibung: Optional[str] = None
    gruppe_id: Optional[int] = None
    gruppe_obj: Optional[ArtikelGruppeKurz] = None
    erloes_kategorie_id: Optional[int] = None  # Issue #678
    differenzbesteuerung: bool = False
    # Lagerführung
    lager_aktiv: bool = False
    bestand_aktuell: Decimal = Decimal("0")
    mindestbestand: Decimal = Decimal("0")
    minusbestand_erlaubt: bool = False
    zusatzfelder: Optional[dict[str, Any]] = None  # Migration 222
    aktiv: bool
    erstellt_am: datetime
    aktualisiert_am: datetime
    model_config = {"from_attributes": True}


class ArtikelSucheResponse(BaseModel):
    """Kompaktes Schema für Autocomplete in Rechnungspositionen."""
    id: int
    artikelnummer: str
    artikelcode: Optional[str] = None  # Issue #562: eigene Artikelnummer, in der Auswahl angezeigt
    typ: str
    bezeichnung: str
    einheit: str
    steuersatz: Decimal
    vk_brutto: Decimal
    vk_netto: Decimal
    ek_brutto: Optional[Decimal] = None
    differenzbesteuerung: bool = False
    erloes_kategorie_id: Optional[int] = None  # Issue #678: belegt die Positionskategorie vor
    lieferant_name: Optional[str] = None
    # Lagerführung – für Bestandswarnung im Rechnungsformular
    beschreibung: Optional[str] = None
    lager_aktiv: bool = False
    bestand_aktuell: Decimal = Decimal("0")
    minusbestand_erlaubt: bool = True
    model_config = {"from_attributes": True}


class ArtikelRechnungKurz(BaseModel):
    """Rechnung in der ein Artikel vorkommt – für das Detail-Panel."""
    rechnung_id: int
    rechnungsnummer: Optional[str]
    datum: str
    menge: Decimal
    einheit: str
    vk_brutto: Decimal
    kunde_id: Optional[int]
    kunde_name: Optional[str]
    model_config = {"from_attributes": True}


class AbzugCreate(BaseModel):
    """Manueller Lagerabzug mit Pflichtkommentar (Schwund, Bruch, Eigenverbrauch)."""
    menge: Decimal
    kommentar: str

    @field_validator("menge")
    @classmethod
    def check_menge(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("menge muss größer als 0 sein")
        return v

    @field_validator("kommentar")
    @classmethod
    def check_kommentar(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Ein Abzug braucht einen Kommentar")
        return v.strip()


class ArtikelVerlaufEintrag(BaseModel):
    """Eine Lagerbewegung im Artikelverlauf, mit Bestand nach der Buchung."""
    id: int
    datum: datetime
    art: str
    art_label: str
    menge: Decimal
    bestand_danach: Decimal
    herkunft: Optional[str] = None
    herkunft_id: Optional[int] = None
    kommentar: Optional[str] = None
    storniert: bool = False
    model_config = {"from_attributes": True}


class ArtikelVerlaufResponse(BaseModel):
    """Bestandsverlauf eines Artikels für einen Zeitraum.

    anfangsbestand ist der Bestand vor dem ersten Eintrag des Zeitraums, endbestand der
    Bestand nach dem letzten. bestand_aktuell wird mitgeliefert, damit die Seite eine
    Abweichung (z. B. nach manueller Bestandskorrektur) sichtbar machen kann.

    abgang enthält nur wirksame Bewegungen. Stornierte Abgänge stehen getrennt in
    storno_abgang (als Betrag), damit ein Storno den Abgang nicht künstlich aufbläht.
    korrektur ist die Summe der Bestandskorrekturen über den Bestandszähler (vorzeichenbehaftet).
    """
    artikel_id: int
    einheit: str
    von: Optional[date] = None
    bis: Optional[date] = None
    anfangsbestand: Decimal
    abgang: Decimal
    storno_abgang: Decimal = Decimal("0")
    korrektur: Decimal = Decimal("0")
    endbestand: Decimal
    bestand_aktuell: Decimal
    eintraege: list[ArtikelVerlaufEintrag]
