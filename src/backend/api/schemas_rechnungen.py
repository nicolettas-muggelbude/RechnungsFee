"""
Pydantic-Schemas für Rechnungen (Eingang + Ausgang).
Getrennt von schemas.py wegen Umfang.
"""

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional
from pydantic import BaseModel, field_validator, model_validator
from utils.dokument_adressen import empfaenger_email


# ---------------------------------------------------------------------------
# Beleg
# ---------------------------------------------------------------------------

class BelegResponse(BaseModel):
    id: int
    dateiname: str
    original_name: str
    mime_type: Optional[str]
    dateigroesse: Optional[int]
    sha256: Optional[str]
    hochgeladen_am: datetime
    pdfa_verfuegbar: bool = False

    model_config = {"from_attributes": True}

    @classmethod
    def from_beleg(cls, beleg) -> "BelegResponse":
        return cls(
            id=beleg.id,
            dateiname=beleg.dateiname,
            original_name=beleg.original_name,
            mime_type=beleg.mime_type,
            dateigroesse=beleg.dateigroesse,
            sha256=beleg.sha256,
            hochgeladen_am=beleg.hochgeladen_am,
            pdfa_verfuegbar=bool(beleg.beleg_pdfa_pfad),
        )


# ---------------------------------------------------------------------------
# Rechnungspositionen
# ---------------------------------------------------------------------------

class RechnungspositionCreate(BaseModel):
    beschreibung: str
    menge: Decimal = Decimal("1.000")
    einheit: str = "Stück"
    netto: Decimal
    rabatt_prozent: Decimal = Decimal("0")
    ust_satz: Decimal = Decimal("0")
    artikel_id: Optional[int] = None
    kategorie_id: Optional[int] = None
    differenzbesteuerung: bool = False
    # Issue #419 Phase 2: markiert eine automatisch generierte Abzugszeile (negierte Menge),
    # die eine Abschlagsrechnung in einer Schlussrechnung verrechnet.
    abschlag_rechnung_id: Optional[int] = None
    leistungsdatum: Optional[date] = None  # Issue #594

    @field_validator("ust_satz")
    @classmethod
    def check_ust_satz(cls, v: Decimal) -> Decimal:
        if v < Decimal("0") or v > Decimal("100"):
            raise ValueError("ust_satz muss zwischen 0 und 100 liegen")
        return v


class RechnungspositionResponse(BaseModel):
    id: int
    artikel_id: Optional[int] = None
    artikel_typ: Optional[str] = None
    kategorie_id: Optional[int] = None
    position_nr: int
    beschreibung: str
    menge: Decimal
    einheit: str
    netto: Decimal
    rabatt_prozent: Decimal = Decimal("0")
    ust_satz: Decimal
    ust_betrag: Decimal
    brutto: Decimal
    differenzbesteuerung: bool = False
    artikelcode: Optional[str] = None
    abschlag_rechnung_id: Optional[int] = None
    leistungsdatum: Optional[date] = None  # Issue #594

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Rechnung
# ---------------------------------------------------------------------------

class RechnungCreate(BaseModel):
    typ: str  # eingang|ausgang
    # Ausgangsrechnung wurde außerhalb von RechnungsFee erstellt (Datenübernahme) - gleiche Sperre
    # wie beim CSV-Import: kein neues PDF/ZUGFeRD, kein Versand, keine Mahnung (import_quelle='extern')
    extern_erstellt: bool = False
    rechnungsnummer: Optional[str] = None
    datum: date
    leistung_von: Optional[date] = None
    leistung_bis: Optional[date] = None
    faellig_am: Optional[date] = None
    kunde_id: Optional[int] = None
    lieferant_id: Optional[int] = None
    partner_freitext: Optional[str] = None
    partner_strasse: Optional[str] = None
    partner_hausnummer: Optional[str] = None
    partner_plz: Optional[str] = None
    partner_ort: Optional[str] = None
    partner_land: Optional[str] = None
    kategorie_id: Optional[int] = None
    notizen: Optional[str] = None
    einleitungstext: Optional[str] = None
    schlusstext: Optional[str] = None
    externe_belegnr: Optional[str] = None
    kunden_bestellnummer: Optional[str] = None
    bemerkung_erechnung: Optional[str] = None
    ist_entwurf: bool = True
    rabatt_prozent: Decimal = Decimal("0")
    rabatt_betrag: Optional[Decimal] = None
    skonto_prozent: Optional[Decimal] = None
    skonto_tage: Optional[int] = None
    dokument_typ: str = "Rechnung"
    lieferadresse_id: Optional[int] = None
    empfaenger_adresse_id: Optional[int] = None  # Issue #495
    gueltig_bis: Optional[date] = None
    dokumentenpaket_id: Optional[int] = None
    ist_reverse_charge: bool = False
    ist_eu_lieferung: bool = False
    ist_drittland_leistung: bool = False
    ist_ausfuhrlieferung: bool = False
    steuerfrei_4: bool = False  # Issue #492: steuerfreie Leistung nach § 4 UStG
    # Issue #503: privater Anteil (%) einer Eingangsrechnung mit §13b-Kategorie (0/None = keiner)
    aufteilung_prozent: Optional[Decimal] = None  # Issue #503/#617
    aufteilung_kategorie_id: Optional[int] = None  # leer = Privatentnahme
    eingabemodus: str = "netto"  # netto|brutto - siehe Rechnung.eingabemodus (Issue #332)
    # Sendungsverfolgung (Migration 226): Nummer und Anbieter am Beleg
    sendungsnummer: Optional[str] = None
    versanddienstleister: Optional[str] = None
    sendungsverfolgung_url: Optional[str] = None
    sendung_im_pdf: bool = True
    sendung_in_mail: bool = True
    sendung_qr_im_pdf: bool = False
    positionen: List[RechnungspositionCreate]

    @field_validator("eingabemodus")
    @classmethod
    def check_eingabemodus(cls, v: str) -> str:
        if v not in ("netto", "brutto"):
            raise ValueError("eingabemodus muss 'netto' oder 'brutto' sein")
        return v

    @model_validator(mode="after")
    def check_eu_flags(self) -> "RechnungCreate":
        if sum([self.ist_reverse_charge, self.ist_eu_lieferung, self.ist_drittland_leistung,
                self.ist_ausfuhrlieferung, self.steuerfrei_4]) > 1:
            raise ValueError(
                "Reverse Charge (EU-Dienstleistung), innergemeinschaftliche Lieferung (EU-Ware), "
                "Drittland-Dienstleistung, Ausfuhrlieferung (Drittland-Ware) und steuerfreie "
                "Leistung nach § 4 UStG schließen sich gegenseitig aus - bei gemischten "
                "Rechnungen bitte zwei Rechnungen erstellen."
            )
        return self

    @field_validator("dokument_typ")
    @classmethod
    def check_dokument_typ(cls, v: str) -> str:
        if v not in ("Rechnung", "Gutschrift", "Lieferschein", "Angebot", "Proforma", "Auftrag", "Abschlagsrechnung"):
            raise ValueError("dokument_typ muss 'Rechnung', 'Gutschrift', 'Lieferschein', 'Angebot', 'Proforma', 'Auftrag' oder 'Abschlagsrechnung' sein")
        return v

    @model_validator(mode="after")
    def check_leistungszeitraum(self) -> "RechnungCreate":
        if self.leistung_bis and self.leistung_von and self.leistung_bis < self.leistung_von:
            raise ValueError("leistung_bis darf nicht vor leistung_von liegen")
        return self

    # Issue #408: keine Sperre für netto=0 je Position oder in der Summe - beides sind legitime
    # Fälle (einzelne 0-€-Position neben regulären Positionen, z.B. importierte Eingangsrechnung
    # mit ausgewiesenem Gratis-Posten; komplett 0-€-Rechnung bei Gegenrechnung/Preiserlass/
    # 100%-Rabatt). Ursprünglich "netto muss positiv sein", nur für Gutschriften auf "nicht exakt
    # 0" gelockert (siehe fa1fa1a) - die verbliebene Einschränkung hatte keinen fachlichen Grund
    # mehr, keine Berechnung im Code dividiert durch pos.netto.

    # Direkt-Übernahme aus XML-Import – überschreibt die berechneten Gesamtbeträge
    netto_gesamt_override: Optional[Decimal] = None
    ust_gesamt_override: Optional[Decimal] = None
    brutto_gesamt_override: Optional[Decimal] = None

    @field_validator("typ")
    @classmethod
    def check_typ(cls, v: str) -> str:
        if v not in ("eingang", "ausgang"):
            raise ValueError("typ muss 'eingang' oder 'ausgang' sein")
        return v

    @field_validator("positionen")
    @classmethod
    def check_positionen(cls, v: List[RechnungspositionCreate]) -> List[RechnungspositionCreate]:
        if not v:
            raise ValueError("Mindestens eine Position erforderlich")
        return v

    @model_validator(mode="after")
    def check_partner(self) -> "RechnungCreate":
        if self.typ == "ausgang" and not self.kunde_id and not self.partner_freitext:
            raise ValueError("Ausgangsrechnung benötigt einen Kunden oder partner_freitext")
        if self.typ == "eingang" and not self.lieferant_id and not self.partner_freitext:
            raise ValueError("Eingangsrechnung benötigt einen Lieferanten oder partner_freitext")
        return self


class RechnungUpdate(BaseModel):
    rechnungsnummer: Optional[str] = None
    datum: Optional[date] = None
    leistung_von: Optional[date] = None
    leistung_bis: Optional[date] = None
    faellig_am: Optional[date] = None
    kunde_id: Optional[int] = None
    lieferant_id: Optional[int] = None
    partner_freitext: Optional[str] = None
    partner_strasse: Optional[str] = None
    partner_hausnummer: Optional[str] = None
    partner_plz: Optional[str] = None
    partner_ort: Optional[str] = None
    partner_land: Optional[str] = None
    kategorie_id: Optional[int] = None
    notizen: Optional[str] = None
    # Issue #368: fehlten hier komplett - Bearbeiten eines bestehenden Entwurfs speicherte
    # einleitungstext bisher nie (nur das Neuanlegen funktionierte), schlusstext ist neu und
    # muss von Anfang an korrekt verdrahtet sein. Absichtlich nicht ins generische
    # "val is not None"-Kopiermuster in update_rechnung() aufgenommen, sondern dort separat
    # über model_fields_set behandelt, damit sich ein Text auch bewusst wieder leeren lässt.
    einleitungstext: Optional[str] = None
    schlusstext: Optional[str] = None
    externe_belegnr: Optional[str] = None
    kunden_bestellnummer: Optional[str] = None
    bemerkung_erechnung: Optional[str] = None
    # Issue #495: fehlte - eine beim Bearbeiten gewählte Lieferadresse wurde verworfen
    lieferadresse_id: Optional[int] = None
    empfaenger_adresse_id: Optional[int] = None  # Issue #495: Standort im Adressfeld
    ist_entwurf: Optional[bool] = None
    skonto_prozent: Optional[Decimal] = None
    skonto_tage: Optional[int] = None
    gueltig_bis: Optional[date] = None
    dokumentenpaket_id: Optional[int] = None
    ist_reverse_charge: Optional[bool] = None
    ist_eu_lieferung: Optional[bool] = None
    ist_drittland_leistung: Optional[bool] = None
    ist_ausfuhrlieferung: Optional[bool] = None
    steuerfrei_4: Optional[bool] = None  # Issue #492
    aufteilung_prozent: Optional[Decimal] = None  # Issue #503/#617 (0 = entfernen)
    aufteilung_kategorie_id: Optional[int] = None  # Issue #617: leer = Privatentnahme
    eingabemodus: Optional[str] = None  # netto|brutto - siehe Rechnung.eingabemodus (Issue #332)
    # Sendungsverfolgung (Migration 226): über model_fields_set, damit sich Nummer und URL leeren lassen
    sendungsnummer: Optional[str] = None
    versanddienstleister: Optional[str] = None
    sendungsverfolgung_url: Optional[str] = None
    sendung_im_pdf: Optional[bool] = None
    sendung_in_mail: Optional[bool] = None
    sendung_qr_im_pdf: Optional[bool] = None
    rabatt_prozent: Optional[Decimal] = None
    rabatt_betrag: Optional[Decimal] = None
    positionen: Optional[List[RechnungspositionCreate]] = None

    @field_validator("eingabemodus")
    @classmethod
    def check_eingabemodus(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ("netto", "brutto"):
            raise ValueError("eingabemodus muss 'netto' oder 'brutto' sein")
        return v


# ---------------------------------------------------------------------------
# Vorschau (Issue #332) – Frontend fragt die tatsächliche Berechnung beim Backend ab,
# statt sie selbst nachzubauen. Nimmt bewusst nur die für die Berechnung nötigen Felder
# entgegen (kein Kunde/Datum/Notizen etc.) - die Vorschau soll bei jeder Positions-/
# Rabatt-Änderung im Formular unkompliziert (debounced) aufrufbar sein.
# ---------------------------------------------------------------------------

class RechnungVorschauRequest(BaseModel):
    # Default "ausgang" (Issue #397): Angebot/Auftrag/Proforma sind immer Ausgangsdokumente
    # und schicken typ nicht mit - nur RechnungenPage.tsx setzt es explizit fuer Eingang/Ausgang.
    typ: str = "ausgang"
    positionen: List[RechnungspositionCreate]
    # Issue #459: Kategorie der Rechnung (Fallback für Positionen ohne eigene) - erkennt
    # Reverse-Charge-Eingangsrechnungen, deren USt nicht zum Rechnungsbetrag zählt
    kategorie_id: Optional[int] = None
    eingabemodus: str = "netto"
    rabatt_prozent: Decimal = Decimal("0")
    rabatt_betrag: Optional[Decimal] = None
    ist_reverse_charge: bool = False
    ist_eu_lieferung: bool = False
    ist_drittland_leistung: bool = False
    ist_ausfuhrlieferung: bool = False
    steuerfrei_4: bool = False  # Issue #492

    @field_validator("eingabemodus")
    @classmethod
    def check_eingabemodus_vorschau(cls, v: str) -> str:
        if v not in ("netto", "brutto"):
            raise ValueError("eingabemodus muss 'netto' oder 'brutto' sein")
        return v


class RechnungVorschauPosition(BaseModel):
    ust_satz: Decimal
    ust_betrag: Decimal
    brutto: Decimal
    netto_eff: Decimal  # Positionssumme (Einzelpreis x Menge, nach Positionsrabatt) - keine Stückpreise


class RechnungVorschauResponse(BaseModel):
    positionen: List[RechnungVorschauPosition]
    netto_gesamt: Decimal
    ust_gesamt: Decimal
    brutto_gesamt: Decimal


# Ein Dokument in der Ersatzrechnungs-Kette (Original -> Storno -> Ersatzrechnung -> ...)
class RechnungsKettenGlied(BaseModel):
    id: int
    rechnungsnummer: Optional[str] = None
    ist_entwurf: bool
    storniert: bool
    zahlungsstatus: str
    ist_aktuell: bool = False

    model_config = {"from_attributes": True}


# Kompakte Zahlungsinfo für die Rechnung-Response
class ZahlungKompakt(BaseModel):
    id: int
    belegnr: str
    beschreibung: str
    datum: date
    brutto_betrag: Decimal
    art: str
    zahlungsart: str
    gruppe_id: Optional[int] = None
    rechnung_id: Optional[int] = None
    # Storno-Status (Issue #321-Fortsetzung) - analog zu JournalEintragResponse, damit das
    # Frontend nicht mehr auf beschreibung.startsWith('STORNO ') angewiesen ist.
    storniert: bool = False
    ist_storno: bool = False

    model_config = {"from_attributes": True}


class VerlaufEintrag(BaseModel):
    """Issue #596: ein Ereignis im Dokumentverlauf (utils/dokument_verlauf.py)."""
    id: int
    zeitpunkt: datetime
    art: str
    kanal: str
    kopie: bool = False
    empfaenger: Optional[str] = None
    betreff: Optional[str] = None
    rechnung_id: Optional[int] = None
    mahnung_id: Optional[int] = None
    # nur im Partner-Verlauf (Kunden-/Lieferantenstamm) gefüllt
    rechnungsnummer: Optional[str] = None
    dokument_typ: Optional[str] = None
    mahnnummer: Optional[str] = None

    model_config = {"from_attributes": True}


class AbschlagKompakt(BaseModel):
    """Issue #597: Abschlagsrechnung zu einem Angebot/Auftrag (Detailansicht)."""
    id: int
    rechnungsnummer: Optional[str] = None
    datum: date
    brutto_gesamt: Decimal
    bezahlt_betrag: Decimal = Decimal("0")
    zahlungsstatus: Optional[str] = None
    ist_entwurf: bool = False
    storniert: bool = False
    verrechnet_in_rechnung_id: Optional[int] = None


class SendungsverfolgungUpdate(BaseModel):
    """Sendungsdaten am Beleg - auch nach dem Finalisieren setzbar (reine Versand-Metadaten)."""
    sendungsnummer: Optional[str] = None
    versanddienstleister: Optional[str] = None
    sendungsverfolgung_url: Optional[str] = None
    sendung_im_pdf: Optional[bool] = None
    sendung_in_mail: Optional[bool] = None
    sendung_qr_im_pdf: Optional[bool] = None
    # Migration 227: die drei Schalter zugleich als Voreinstellung für neue Lieferscheine merken
    als_standard: bool = False


class RechnungResponse(BaseModel):
    id: int
    typ: str
    rechnungsnummer: Optional[str]
    datum: date
    faellig_am: Optional[date]
    kunde_id: Optional[int]
    kunde_name: Optional[str] = None
    kunde_email: Optional[str] = None
    kunde_zugferd_aktiv: bool = False
    kunde_oeffentlich: bool = False  # Issue #530: XRechnung-XML als eigene Datei
    lieferant_id: Optional[int]
    lieferant_name: Optional[str] = None
    lieferant_email: Optional[str] = None
    partner_freitext: Optional[str]
    partner_strasse: Optional[str] = None
    partner_hausnummer: Optional[str] = None
    partner_plz: Optional[str] = None
    partner_ort: Optional[str] = None
    partner_land: Optional[str] = None
    kategorie_id: Optional[int]
    netto_gesamt: Decimal
    ust_gesamt: Decimal
    brutto_gesamt: Decimal
    bezahlt: bool
    bezahlt_betrag: Decimal
    zahlungsstatus: str
    zahlungsdatum: Optional[date]
    mahnstufe_aktuell: int = 0
    altsystem_mahnstufe: int = 0                 # Migration 196
    altsystem_gemahnt_am: Optional[date] = None
    notizen: Optional[str]
    einleitungstext: Optional[str] = None
    schlusstext: Optional[str] = None
    externe_belegnr: Optional[str]
    import_quelle: Optional[str] = None
    kunden_bestellnummer: Optional[str] = None
    bemerkung_erechnung: Optional[str] = None
    leistung_von: Optional[date]
    leistung_bis: Optional[date]
    rabatt_prozent: Decimal = Decimal("0")
    rabatt_betrag: Optional[Decimal] = None
    eingabemodus: str = "netto"
    skonto_prozent: Optional[Decimal] = None
    skonto_tage: Optional[int] = None
    ist_entwurf: bool
    ist_reverse_charge: bool = False
    ist_eu_lieferung: bool = False
    ist_drittland_leistung: bool = False
    ist_ausfuhrlieferung: bool = False
    steuerfrei_4: bool = False  # Issue #492
    aufteilung_prozent: Optional[Decimal] = None  # Issue #503/#617
    aufteilung_kategorie_id: Optional[int] = None
    ausgegeben: bool
    ausgegeben_am: Optional[datetime] = None
    # Issue #596: Druck-/Versandverlauf und letzter Versand (Spalte „Versand“ in der Liste)
    verlauf: List[VerlaufEintrag] = []
    letzter_versand: Optional[VerlaufEintrag] = None
    positionen: List[RechnungspositionResponse] = []
    zahlungen: List[ZahlungKompakt] = []
    # Wie zahlungen, aber dokumentuebergreifend: bezieht bei einer Ersatzrechnungs-Kette
    # auch Buchungen anderer Dokumente der Kette mit ein (z.B. Storno-Gegenbuchung ohne
    # eigene rechnung_id, oder die Zahlung der verknuepften Ersatzrechnung). Nur fuer die
    # Kette-Anzeige gedacht - zahlungen bleibt fuer Zaehlungen/Warnungen unveraendert.
    zahlungen_kette: List[ZahlungKompakt] = []
    beleg: Optional[BelegResponse] = None
    immutable: bool
    storniert: bool
    storno_grund: Optional[str] = None
    storno_datum: Optional[date] = None
    ausfall_datum: Optional[date] = None         # Forderungsausfall (uneinbringlich), Issue #497
    storno_rechnungsnummer: Optional[str] = None
    ersatzrechnung_id: Optional[int] = None         # auf stornierter Rechnung: welche Ersatzrechnung entstand
    ersatzrechnung_nr: Optional[str] = None         # wird in from_orm_extended befüllt
    ersatz_fuer_rechnung_id: Optional[int] = None   # auf Ersatzrechnung: für welche stornierte Rechnung
    ersatz_fuer_rechnung_nr: Optional[str] = None   # wird in from_orm_extended befüllt
    rechnungs_kette: List[RechnungsKettenGlied] = []  # ganze Original+Ersatzrechnungs-Kette, wird in from_orm_extended befüllt
    dokument_typ: str = "Rechnung"
    gutschrift_zu_rechnung_id: Optional[int] = None
    gutschrift_zu_rechnung_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    # Issue #419 Phase 2: auf der Abschlagsrechnung, in welcher Schlussrechnung sie verrechnet ist
    verrechnet_in_rechnung_id: Optional[int] = None
    verrechnet_in_rechnung_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    lieferschein_zu_rechnung_id: Optional[int] = None
    lieferschein_rechnung_ist_entwurf: Optional[bool] = None  # wird in from_orm_extended befüllt
    lieferschein_zu_rechnung_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    hat_lieferschein: bool = False      # wird in from_orm_extended befüllt
    lieferschein_anzahl: int = 0        # wird in from_orm_extended befüllt
    linked_lieferschein_id: Optional[int] = None   # nur bei genau 1 Lieferschein
    linked_lieferschein_nr: Optional[str] = None   # nur bei genau 1 Lieferschein
    lieferadresse_id: Optional[int] = None
    lieferadresse_text: Optional[str] = None  # wird in from_orm_extended befüllt
    empfaenger_adresse_id: Optional[int] = None
    # Sendungsverfolgung (Migration 226)
    sendungsnummer: Optional[str] = None
    versanddienstleister: Optional[str] = None
    sendungsverfolgung_url: Optional[str] = None
    sendung_im_pdf: bool = True
    sendung_in_mail: bool = True
    sendung_qr_im_pdf: bool = False
    sendungsverfolgung_link: Optional[str] = None  # wird in from_orm_extended befüllt
    # Nur lesend aus dem verknüpften Lieferschein (die Nummer gehört dorthin)
    sendungsnummer_lieferschein: Optional[str] = None
    sendungsverfolgung_link_lieferschein: Optional[str] = None
    # Angebote
    angebot_status: Optional[str] = None
    gueltig_bis: Optional[date] = None
    dokumentenpaket_id: Optional[int] = None
    rechnung_zu_angebot_id: Optional[int] = None
    rechnung_zu_angebot_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    lieferschein_zu_angebot_id: Optional[int] = None
    lieferschein_zu_angebot_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    # Proforma: auf Angebot → welche Proforma daraus entstand
    proforma_zu_angebot_id: Optional[int] = None
    proforma_zu_angebot_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    # Proforma: auf Proforma → welche Rechnung daraus entstand + aus welchem Angebot
    rechnung_zu_proforma_id: Optional[int] = None
    rechnung_zu_proforma_nr: Optional[str] = None  # wird in from_orm_extended befüllt
    angebot_zu_proforma_id: Optional[int] = None   # wird in from_orm_extended befüllt
    angebot_zu_proforma_nr: Optional[str] = None   # wird in from_orm_extended befüllt
    # Aufträge
    auftrag_status: Optional[str] = None
    auftrag_zu_angebot_id: Optional[int] = None     # auf Angebot: welcher Auftrag entstand
    auftrag_zu_angebot_nr: Optional[str] = None     # wird in from_orm_extended befüllt
    rechnung_zu_auftrag_id: Optional[int] = None    # auf Auftrag: welche Rechnung entstand
    rechnung_zu_auftrag_nr: Optional[str] = None
    lieferschein_zu_auftrag_id: Optional[int] = None
    lieferschein_zu_auftrag_nr: Optional[str] = None
    proforma_zu_auftrag_id: Optional[int] = None
    proforma_zu_auftrag_nr: Optional[str] = None
    angebot_zu_auftrag_id: Optional[int] = None     # auf Auftrag: aus welchem Angebot
    angebot_zu_auftrag_nr: Optional[str] = None
    # Herkunftsdokument (Lieferschein/Proforma/Rechnung: aus welchem Angebot/Auftrag/Proforma erstellt)
    herkunft_angebot_id: Optional[int] = None
    herkunft_angebot_nr: Optional[str] = None
    herkunft_auftrag_id: Optional[int] = None
    herkunft_auftrag_nr: Optional[str] = None
    herkunft_proforma_id: Optional[int] = None
    herkunft_proforma_nr: Optional[str] = None
    # Issue #597: Abschlagsrechnung aus Angebot/Auftrag
    abschlag_zu_dokument_id: Optional[int] = None   # auf Abschlagsrechnung: Herkunft
    abschlag_zu_dokument_nr: Optional[str] = None   # wird in from_orm_extended befüllt
    abschlag_zu_dokument_typ: Optional[str] = None  # wird in from_orm_extended befüllt
    abschlaege: List[AbschlagKompakt] = []           # auf Angebot/Auftrag, wird in from_orm_extended befüllt
    erstellt_am: datetime
    aktualisiert_am: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm_extended(cls, obj) -> "RechnungResponse":
        data = cls.model_validate(obj)
        for pos_data, pos_orm in zip(data.positionen, obj.positionen):
            if pos_orm.artikel:
                pos_data.artikel_typ = pos_orm.artikel.typ
                pos_data.artikelcode = pos_orm.artikel.artikelcode
        if obj.kunde:
            parts = [obj.kunde.firmenname or "", obj.kunde.vorname or "", obj.kunde.nachname or ""]
            data.kunde_name = " ".join(p for p in parts if p) or None
            # Issue #495: Mailadresse der Filiale/des Standorts im Adressfeld, sonst die des Kunden
            data.kunde_email = empfaenger_email(obj)
            data.kunde_zugferd_aktiv = bool(getattr(obj.kunde, "zugferd_aktiv", False))
            data.kunde_oeffentlich = bool(getattr(obj.kunde, "oeffentlicher_auftraggeber", False))
        if obj.lieferant:
            parts = [obj.lieferant.firmenname or "", obj.lieferant.vorname or "", obj.lieferant.nachname or ""]
            data.lieferant_name = " ".join(p for p in parts if p) or None
            data.lieferant_email = obj.lieferant.email
        data.zahlungen = [
            ZahlungKompakt(
                id=e.id,
                belegnr=e.belegnr,
                beschreibung=e.beschreibung,
                datum=e.datum,
                brutto_betrag=e.brutto_betrag,
                art=e.art,
                zahlungsart=e.zahlungsart,
                gruppe_id=e.gruppe_id,
                rechnung_id=e.rechnung_id,
            )
            for e in obj.journaleintraege
        ]
        data.zahlungen_kette = list(data.zahlungen)
        if obj.ersatzrechnung_id or obj.ersatz_fuer_rechnung_id:
            # Ersatzrechnungs-Kette: Buchungen aller Dokumente der Kette per gruppe_id
            # zusammenfuehren (Storno-Gegenbuchungen aus storno_rechnung() haben z.B.
            # bewusst keine eigene rechnung_id, haengen aber ueber gruppe_id zusammen).
            try:
                from sqlalchemy import inspect as _sa_inspect
                from database.models import Journaleintrag as _JE
                session = _sa_inspect(obj).session
                wurzel = None
                for _e in obj.journaleintraege:
                    wurzel = _e.gruppe_id or _e.id
                    break
                if session and wurzel is not None:
                    kette = session.query(_JE).filter(
                        (_JE.id == wurzel) | (_JE.gruppe_id == wurzel)
                    ).order_by(_JE.id).all()
                    vorhandene_ids = {z.id for z in data.zahlungen_kette}
                    for _e in kette:
                        if _e.id not in vorhandene_ids:
                            data.zahlungen_kette.append(ZahlungKompakt(
                                id=_e.id, belegnr=_e.belegnr, beschreibung=_e.beschreibung,
                                datum=_e.datum, brutto_betrag=_e.brutto_betrag,
                                art=_e.art, zahlungsart=_e.zahlungsart,
                                gruppe_id=_e.gruppe_id, rechnung_id=_e.rechnung_id,
                            ))
                            vorhandene_ids.add(_e.id)
            except Exception:
                pass
        # Storno-Status je Zahlung (Issue #321-Fortsetzung): "STORNO "-Praefix + gesetztes
        # gruppe_id (laesst sich clientseitig nicht setzen, siehe journal.py._storno_infos)
        # statt reiner Beschreibungs-Textpruefung im Frontend.
        # Storniert nur das Glied, dessen Belegnr. eine Gegenbuchung nennt (Issue #601).
        from utils.storno_kette import ist_storno as _ist_storno, stornos_je_glied
        for _z in data.zahlungen_kette:
            _z.ist_storno = _ist_storno(_z)
        _storno_je_glied = stornos_je_glied(data.zahlungen_kette)
        for _z in data.zahlungen_kette:
            if not _z.ist_storno:
                _z.storniert = (_z.gruppe_id or _z.id, _z.belegnr) in _storno_je_glied
        # Rechnungs-Kette (Original -> Storno -> Ersatzrechnung -> ...): unabhaengig von
        # Zahlungen/Journalbuchungen sichtbar, da die Verknuepfung ueber ersatzrechnung_id/
        # ersatz_fuer_rechnung_id direkt auf Dokumentebene liegt (Issue #304).
        if obj.ersatzrechnung_id or obj.ersatz_fuer_rechnung_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    wurzel_doc = obj
                    rueckwaerts_besucht = {wurzel_doc.id}
                    while wurzel_doc.ersatz_fuer_rechnung_id and wurzel_doc.ersatz_fuer_rechnung_id not in rueckwaerts_besucht:
                        vor = session.get(obj.__class__, wurzel_doc.ersatz_fuer_rechnung_id)
                        if not vor:
                            break
                        wurzel_doc = vor
                        rueckwaerts_besucht.add(wurzel_doc.id)
                    # Eigene besucht-Menge fuer den Vorwaertslauf (NICHT mit obj.id vorbelegt,
                    # sonst wuerde obj selbst uebersprungen wenn obj != wurzel_doc ist).
                    kette_docs = [wurzel_doc]
                    vorwaerts_besucht = {wurzel_doc.id}
                    cur_doc = wurzel_doc
                    while cur_doc.ersatzrechnung_id and cur_doc.ersatzrechnung_id not in vorwaerts_besucht:
                        nxt = session.get(obj.__class__, cur_doc.ersatzrechnung_id)
                        if not nxt:
                            break
                        kette_docs.append(nxt)
                        vorwaerts_besucht.add(nxt.id)
                        cur_doc = nxt
                    data.rechnungs_kette = [
                        RechnungsKettenGlied(
                            id=d.id, rechnungsnummer=d.rechnungsnummer, ist_entwurf=d.ist_entwurf,
                            storniert=d.storniert, zahlungsstatus=d.zahlungsstatus, ist_aktuell=(d.id == obj.id),
                        )
                        for d in kette_docs
                    ]
            except Exception:
                pass
        if obj.beleg_id and hasattr(obj, "beleg") and obj.beleg:
            data.beleg = BelegResponse.from_beleg(obj.beleg)
        if obj.gutschrift_zu_rechnung_id:
            if hasattr(obj, "_gutschrift_original_nr"):
                data.gutschrift_zu_rechnung_nr = obj._gutschrift_original_nr
            else:
                try:
                    from sqlalchemy import inspect as _sa_inspect
                    session = _sa_inspect(obj).session
                    if session:
                        original = session.get(obj.__class__, obj.gutschrift_zu_rechnung_id)
                        data.gutschrift_zu_rechnung_nr = original.rechnungsnummer if original else None
                except Exception:
                    pass
        if obj.lieferadresse_id:
            la = obj.lieferadresse
            if la:
                teile = [la.bezeichnung, la.z_hd,
                         " ".join(filter(None, [la.strasse, la.hausnummer])),
                         " ".join(filter(None, [la.plz, la.ort]))]
                data.lieferadresse_text = "\n".join(t for t in teile if t)
        # Sendungsverfolgung (Migration 226): Link lokal aus Anbieter und Nummer bauen
        try:
            from utils.sendungsverfolgung import link_fuer
            data.sendungsverfolgung_link = link_fuer(
                getattr(obj, "versanddienstleister", None),
                getattr(obj, "sendungsnummer", None),
                getattr(obj, "sendungsverfolgung_url", None),
            )
        except Exception:
            pass
        # An der Rechnung die Nummer des verknüpften Lieferscheins nur lesend anzeigen
        if getattr(obj, "dokument_typ", None) == "Rechnung":
            try:
                from sqlalchemy import inspect as _sa_inspect
                from utils.sendungsverfolgung import link_fuer
                session = _sa_inspect(obj).session
                if session:
                    ls = session.query(obj.__class__).filter(
                        obj.__class__.lieferschein_zu_rechnung_id == obj.id,
                        obj.__class__.dokument_typ == "Lieferschein",
                        obj.__class__.storniert == False,
                    ).first()
                    if ls and (ls.sendungsnummer or "").strip():
                        data.sendungsnummer_lieferschein = ls.sendungsnummer
                        data.sendungsverfolgung_link_lieferschein = link_fuer(
                            ls.versanddienstleister, ls.sendungsnummer, ls.sendungsverfolgung_url,
                        )
            except Exception:
                pass
        if obj.lieferschein_zu_rechnung_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked = session.get(obj.__class__, obj.lieferschein_zu_rechnung_id)
                    if linked:
                        data.lieferschein_rechnung_ist_entwurf = linked.ist_entwurf
                        data.lieferschein_zu_rechnung_nr = linked.rechnungsnummer
            except Exception:
                pass
        try:
            from sqlalchemy import inspect as _sa_inspect
            session = _sa_inspect(obj).session
            if session:
                ls_list = session.query(obj.__class__).filter(
                    obj.__class__.lieferschein_zu_rechnung_id == obj.id,
                    obj.__class__.dokument_typ == "Lieferschein",
                    obj.__class__.storniert == False,
                ).all()
                if ls_list:
                    data.hat_lieferschein = True
                    data.lieferschein_anzahl = len(ls_list)
                    if len(ls_list) == 1:
                        data.linked_lieferschein_id = ls_list[0].id
                        data.linked_lieferschein_nr = ls_list[0].rechnungsnummer
        except Exception:
            pass
        # Rechnungsnummer der aus dem Angebot erstellten Rechnung
        if obj.rechnung_zu_angebot_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked_re = session.get(obj.__class__, obj.rechnung_zu_angebot_id)
                    if linked_re:
                        data.rechnung_zu_angebot_nr = linked_re.rechnungsnummer
            except Exception:
                pass
        if obj.lieferschein_zu_angebot_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked_ls = session.get(obj.__class__, obj.lieferschein_zu_angebot_id)
                    if linked_ls:
                        data.lieferschein_zu_angebot_nr = linked_ls.rechnungsnummer
            except Exception:
                pass
        # Proforma-Links auflösen
        if obj.proforma_zu_angebot_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked_pf = session.get(obj.__class__, obj.proforma_zu_angebot_id)
                    if linked_pf:
                        data.proforma_zu_angebot_nr = linked_pf.rechnungsnummer
            except Exception:
                pass
        if obj.rechnung_zu_proforma_id:
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked_re = session.get(obj.__class__, obj.rechnung_zu_proforma_id)
                    if linked_re:
                        data.rechnung_zu_proforma_nr = linked_re.rechnungsnummer
            except Exception:
                pass
        # Bei Proforma: Eltern-Angebot ermitteln (Angebot, das proforma_zu_angebot_id == this.id hat)
        if getattr(obj, "dokument_typ", None) == "Proforma":
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    eltern_ang = session.query(obj.__class__).filter(
                        obj.__class__.proforma_zu_angebot_id == obj.id,
                        obj.__class__.dokument_typ == "Angebot",
                    ).first()
                    if eltern_ang:
                        data.angebot_zu_proforma_id = eltern_ang.id
                        data.angebot_zu_proforma_nr = eltern_ang.rechnungsnummer
            except Exception:
                pass
        # Auftrag-Links auflösen
        def _resolve(field_id, target_attr):
            val = getattr(obj, field_id, None)
            if not val:
                return
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    linked = session.get(obj.__class__, val)
                    if linked:
                        setattr(data, target_attr, linked.rechnungsnummer)
            except Exception:
                pass
        _resolve("auftrag_zu_angebot_id",    "auftrag_zu_angebot_nr")
        _resolve("rechnung_zu_auftrag_id",   "rechnung_zu_auftrag_nr")
        _resolve("rechnung_zu_proforma_id",  "rechnung_zu_proforma_nr")
        _resolve("lieferschein_zu_auftrag_id","lieferschein_zu_auftrag_nr")
        _resolve("proforma_zu_angebot_id",   "proforma_zu_angebot_nr")
        _resolve("proforma_zu_auftrag_id",   "proforma_zu_auftrag_nr")
        _resolve("ersatzrechnung_id",        "ersatzrechnung_nr")
        _resolve("ersatz_fuer_rechnung_id",  "ersatz_fuer_rechnung_nr")
        _resolve("verrechnet_in_rechnung_id", "verrechnet_in_rechnung_nr")
        # Bei Auftrag: Eltern-Angebot ermitteln
        if getattr(obj, "dokument_typ", None) == "Auftrag":
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    eltern_ang = session.query(obj.__class__).filter(
                        obj.__class__.auftrag_zu_angebot_id == obj.id,
                        obj.__class__.dokument_typ == "Angebot",
                    ).first()
                    if eltern_ang:
                        data.angebot_zu_auftrag_id = eltern_ang.id
                        data.angebot_zu_auftrag_nr = eltern_ang.rechnungsnummer
            except Exception:
                pass
        # Bei Lieferschein: Eltern-Angebot oder Eltern-Auftrag ermitteln
        if getattr(obj, "dokument_typ", None) == "Lieferschein":
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    eltern_ang = session.query(obj.__class__).filter(
                        obj.__class__.lieferschein_zu_angebot_id == obj.id,
                        obj.__class__.dokument_typ == "Angebot",
                    ).first()
                    if eltern_ang:
                        data.herkunft_angebot_id = eltern_ang.id
                        data.herkunft_angebot_nr = eltern_ang.rechnungsnummer
                    else:
                        eltern_au = session.query(obj.__class__).filter(
                            obj.__class__.lieferschein_zu_auftrag_id == obj.id,
                            obj.__class__.dokument_typ == "Auftrag",
                        ).first()
                        if eltern_au:
                            data.herkunft_auftrag_id = eltern_au.id
                            data.herkunft_auftrag_nr = eltern_au.rechnungsnummer
            except Exception:
                pass
        # Bei Proforma: Eltern-Angebot oder Eltern-Auftrag ermitteln
        if getattr(obj, "dokument_typ", None) == "Proforma":
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    eltern_ang = session.query(obj.__class__).filter(
                        obj.__class__.proforma_zu_angebot_id == obj.id,
                        obj.__class__.dokument_typ == "Angebot",
                    ).first()
                    if eltern_ang:
                        data.herkunft_angebot_id = eltern_ang.id
                        data.herkunft_angebot_nr = eltern_ang.rechnungsnummer
                    else:
                        eltern_au = session.query(obj.__class__).filter(
                            obj.__class__.proforma_zu_auftrag_id == obj.id,
                            obj.__class__.dokument_typ == "Auftrag",
                        ).first()
                        if eltern_au:
                            data.herkunft_auftrag_id = eltern_au.id
                            data.herkunft_auftrag_nr = eltern_au.rechnungsnummer
            except Exception:
                pass
        # Bei Rechnung: Eltern-Auftrag oder Eltern-Proforma ermitteln
        if getattr(obj, "dokument_typ", None) in ("Rechnung", None):
            try:
                from sqlalchemy import inspect as _sa_inspect
                session = _sa_inspect(obj).session
                if session:
                    eltern_au = session.query(obj.__class__).filter(
                        obj.__class__.rechnung_zu_auftrag_id == obj.id,
                        obj.__class__.dokument_typ == "Auftrag",
                    ).first()
                    if eltern_au:
                        data.herkunft_auftrag_id = eltern_au.id
                        data.herkunft_auftrag_nr = eltern_au.rechnungsnummer
                    else:
                        eltern_prf = session.query(obj.__class__).filter(
                            obj.__class__.rechnung_zu_proforma_id == obj.id,
                            obj.__class__.dokument_typ == "Proforma",
                        ).first()
                        if eltern_prf:
                            data.herkunft_proforma_id = eltern_prf.id
                            data.herkunft_proforma_nr = eltern_prf.rechnungsnummer
            except Exception:
                pass
        # Issue #597: Abschlagsrechnungen zu Angebot/Auftrag und Herkunft einer Abschlagsrechnung
        try:
            from sqlalchemy import inspect as _sa_inspect
            session = _sa_inspect(obj).session
            if session is not None:
                _dt = getattr(obj, "dokument_typ", None)
                if _dt in ("Angebot", "Auftrag"):
                    from api.rechnungen import abschlaege_zu_dokument
                    data.abschlaege = [AbschlagKompakt.model_validate(a, from_attributes=True)
                                       for a in abschlaege_zu_dokument(session, obj)]
                elif _dt == "Abschlagsrechnung" and obj.abschlag_zu_dokument_id:
                    _quelle = session.get(obj.__class__, obj.abschlag_zu_dokument_id)
                    if _quelle:
                        data.abschlag_zu_dokument_nr = _quelle.rechnungsnummer
                        data.abschlag_zu_dokument_typ = _quelle.dokument_typ
        except Exception:
            pass
        # Issue #596
        from utils.dokument_verlauf import VERSAND_ARTEN
        versand = [v for v in data.verlauf if v.art in VERSAND_ARTEN]
        data.letzter_versand = versand[-1] if versand else None
        return data


# ---------------------------------------------------------------------------
# Analyse-Ergebnis (Stufe 2 – ZUGFeRD/XRechnung-Import)
# ---------------------------------------------------------------------------

class AnalysePositionResponse(BaseModel):
    beschreibung: str
    menge: str
    einheit: str
    netto: str
    ust_satz: str
    artikel_nr: Optional[str] = None


class AnalyseFelder(BaseModel):
    externe_belegnr: Optional[str] = None
    datum: Optional[str] = None
    faellig_am: Optional[str] = None
    gesamt_netto: Optional[str] = None
    gesamt_ust: Optional[str] = None
    gesamt_brutto: Optional[str] = None
    ust_satz: Optional[str] = None
    lieferant_name: Optional[str] = None
    lieferant_ust_id: Optional[str] = None
    lieferant_email: Optional[str] = None
    lieferant_strasse: Optional[str] = None
    lieferant_plz: Optional[str] = None
    lieferant_ort: Optional[str] = None
    konfidenz: Dict[str, str] = {}


class LieferantVorschlag(BaseModel):
    id: int
    name: str
    score: float


class AnalyseResponse(BaseModel):
    format: str   # zugferd | xrechnung | pdf | unbekannt
    felder: AnalyseFelder
    positionen: List[AnalysePositionResponse]
    warnungen: List[str]
    positionen_modus: str = "netto"   # "netto" | "brutto"
    temp_url: Optional[str] = None
    lieferant_vorschlaege: List[LieferantVorschlag] = []


# ---------------------------------------------------------------------------
# Bar-Zahlung
# ---------------------------------------------------------------------------

class ZahlungSplitPosition(BaseModel):
    kategorie_id: int
    betrag: Decimal  # Brutto-Anteil dieser Split-Position
    beschreibung: str  # Positionsbeschreibung aus der Rechnungsposition
    # Issue #486-Folgefund: Rechnungsposition dieser Split-Zeile - ihr USt-Satz gilt statt des
    # Standardsatzes der Kategorie (fehlt sie, bleibt es beim Kategorie-Standardsatz)
    position_id: Optional[int] = None

    @field_validator("betrag")
    @classmethod
    def check_betrag(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("betrag muss positiv sein")
        return v


class ZahlungAufteilung(BaseModel):
    """Issue #622: eigener Betrag je Buchungsgruppe einer Ausgangsrechnung (USt-Satz bzw. Satz +
    Kategorie) statt der automatischen anteiligen Verteilung einer Teilzahlung."""
    schluessel: str
    betrag: Decimal

    @field_validator("betrag")
    @classmethod
    def check_betrag(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("betrag darf nicht negativ sein")
        return v


class ZahlungsGruppe(BaseModel):
    schluessel: str
    bezeichnung: str
    ust_satz: int
    brutto: Decimal
    offen: Decimal
    vorschlag: Decimal


class BarZahlungCreate(BaseModel):
    betrag: Optional[Decimal] = None  # None = Restbetrag
    datum: date
    zahlungsart: str = "Bar"  # Bar|Karte|PayPal|Bank
    beschreibung: Optional[str] = None
    kategorie_id: Optional[int] = None  # Pflicht für Eingangsrechnungen (ohne Split), wird beim Endpoint geprüft
    split: Optional[List["ZahlungSplitPosition"]] = None  # Split: ersetzt kategorie_id, Summe muss betrag ergeben
    aufteilung: Optional[List[ZahlungAufteilung]] = None  # Issue #622: nur Ausgangsrechnungen
    skonto_betrag: Optional[Decimal] = None  # Skontobetrag wenn Skonto gewährt wird

    @field_validator("zahlungsart")
    @classmethod
    def check_zahlungsart(cls, v: str) -> str:
        if v not in ("Bar", "Karte", "PayPal", "Bank", "Privat"):  # Privat: Issue #470
            raise ValueError("zahlungsart muss Bar, Karte, PayPal oder Bank sein")
        return v

    @field_validator("betrag")
    @classmethod
    def check_betrag(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        if v is not None and v <= 0:
            raise ValueError("betrag muss positiv sein")
        return v


class BarZahlungResult(BaseModel):
    journaleintrag_id: int
    journaleintrag_belegnr: str
    # Überzahlungs-Transparenz (Issue #419-Fortsetzung): zahlung_bar_erstellen kappt die
    # Journalbuchung bewusst auf den Restbetrag und erfasst den Überschuss separat (Mahngebühr-
    # Verrechnung + Kundenguthaben). Ohne diese Felder wusste die UI nach dem Buchen nicht,
    # dass ein Kundenguthaben entstanden ist - Nutzerinnen suchten den Differenzbetrag im
    # Journal und hielten die Zahlung für falsch gebucht.
    mahngebuehr_verrechnet: Decimal = Decimal("0")
    kundenguthaben_betrag: Decimal = Decimal("0")
    rechnung: RechnungResponse
