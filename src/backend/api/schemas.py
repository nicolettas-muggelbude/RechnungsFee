"""
Pydantic-Schemas für Request/Response-Validierung.
Getrennt von den SQLAlchemy-Models (database/models.py).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Optional, List
from pydantic import BaseModel, Field, field_validator, model_validator

from .schemas_rechnungen import BelegResponse


class JournalAnhangResponse(BelegResponse):
    """Issue #568 Stufe 2: ein Beleg einer Journalbuchung (anhang_id = journal_anhaenge.id)."""
    anhang_id: int


# ---------------------------------------------------------------------------
# Unternehmen
# ---------------------------------------------------------------------------

# Issue #492: Befreiungsgründe für steuerfreie Umsätze → Pflichthinweis auf der Rechnung
# (§ 14 Abs. 4 Nr. 8 UStG) und Befreiungsgrund der E-Rechnung (BT-120)
STEUERBEFREIUNGEN_4: dict[str, str] = {
    "4_nr_14": "§ 4 Nr. 14 UStG",
    "4_nr_21": "§ 4 Nr. 21 UStG",
}


class UnternehmenBase(BaseModel):
    firmenname: str
    vorname: Optional[str] = None
    nachname: Optional[str] = None
    strasse: str
    hausnummer: str
    plz: str
    ort: str
    land: str = "DE"
    steuernummer: Optional[str] = None
    ust_idnr: Optional[str] = None
    w_idnr: Optional[str] = None
    finanzamt: Optional[str] = None
    voranmeldungsrhythmus: str = "quartal"
    bundesland: Optional[str] = None
    dauerfristverlaengerung_ust: bool = False
    est_vorauszahlungen_aktiv: bool = False
    gewst_vorauszahlungen_aktiv: bool = False
    ist_kleinunternehmer: bool = False
    # Issue #491: Gründungsjahr + Umsatz vor RechnungsFee (nur für die Kleinunternehmer-Warnung)
    taetigkeit_beginn: Optional[date] = None
    umsatz_extern_jahr: Optional[int] = None
    umsatz_extern_vorjahr: Optional[Decimal] = None
    umsatz_extern_startjahr: Optional[Decimal] = None
    # Issue #492: steuerfreie Umsätze nach § 4 UStG
    steuerbefreiung_4: Optional[str] = None
    bezieht_transferleistungen: bool = False
    geburtsdatum: Optional[date] = None
    bg_nummer: Optional[str] = None
    jobcenter_name: Optional[str] = None
    leistungsbescheid_monat: Optional[str] = None
    versteuerungsart: str = "ist"
    kontenrahmen: str = "SKR03"
    taetigkeitsart: str = "freiberuflich"
    rechtsform: str = "Einzelunternehmer"
    eu_handel_aktiv: bool = False
    geschaeftsjahr_beginn: int = 1
    wirtschaftsjahr_abweichend_aktiv: bool = False
    email: Optional[str] = None
    telefon: Optional[str] = None
    webseite: Optional[str] = None
    handelsregister_nr: Optional[str] = None
    handelsregister_gericht: Optional[str] = None
    iban: Optional[str] = None
    bic: Optional[str] = None
    bank_name: Optional[str] = None
    berufsbezeichnung: Optional[str] = None
    bezeichnung_des_gewerbes: Optional[str] = None
    kammer_mitgliedschaft: Optional[str] = None
    zahlungshinweis_aktiv: bool = True
    zahlungshinweis_text: Optional[str] = None
    anrede_text: Optional[str] = None
    anrede_fallback: Optional[str] = None
    pdf_vorlage: int = 0
    pdf_positionsnummern: bool = False
    pdf_artikelnummer: bool = False  # Issue #562
    pdf_positionsdatum: bool = False  # Issue #594
    pdf_falzmarken: bool = False  # Issue #667
    kopien_kennzeichnen: bool = True  # Issue #682: erneute Ausgabe mit KOPIE-Wasserzeichen
    einleitungstext: Optional[str] = None
    schlusstext: Optional[str] = None
    einleitungstext_angebot: Optional[str] = None
    schlusstext_angebot: Optional[str] = None
    einleitungstext_auftrag: Optional[str] = None
    schlusstext_auftrag: Optional[str] = None
    einleitungstext_proforma: Optional[str] = None
    schlusstext_proforma: Optional[str] = None
    einleitungstext_lieferschein: Optional[str] = None
    schlusstext_lieferschein: Optional[str] = None
    einleitungstext_abschlag: Optional[str] = None  # Issue #609, leer = Text der Rechnung
    schlusstext_abschlag: Optional[str] = None
    logo_pfad: Optional[str] = None
    mail_betreff_vorlage: Optional[str] = None
    mail_text_vorlage: Optional[str] = None
    mail_betreff_angebot: Optional[str] = None
    mail_text_angebot: Optional[str] = None
    mail_betreff_proforma: Optional[str] = None
    mail_text_proforma: Optional[str] = None
    mail_betreff_auftrag: Optional[str] = None
    mail_text_auftrag: Optional[str] = None
    mail_betreff_mahnung: Optional[str] = None  # Issue #561
    mail_text_mahnung: Optional[str] = None
    mail_betreff_abschlag: Optional[str] = None  # Issue #609, leer = Vorlage der Rechnung
    mail_text_abschlag: Optional[str] = None
    # Issue #701: Erinnerung an Angebote vor Ablauf
    mail_betreff_angebot_erinnerung: Optional[str] = None
    mail_text_angebot_erinnerung: Optional[str] = None
    angebot_erinnerung_tage: int = 7
    mail_signatur: Optional[str] = None
    smtp_aktiv: bool = False
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_ssl: bool = False
    smtp_user: Optional[str] = None
    smtp_von_adresse: Optional[str] = None
    smtp_zertifikat_ignorieren: bool = False
    smtp_zertifikat_fingerprint: Optional[str] = None
    # Issue #596: Kopie im Ordner „Gesendet“ per IMAP
    gesendet_imap_aktiv: bool = False
    gesendet_imap_host: Optional[str] = None
    gesendet_imap_port: int = 993
    thunderbird_aktiv: bool = False
    postfach_aktiv: bool = False
    hellocash_aktiv: bool = False      # Issue #647
    hellocash_zuordnung: Optional[str] = None  # JSON {helloCash-Zahlungsart: konto_id}
    hellocash_kunden_intervall: int = 0  # Migration 236: 0 = aus, sonst 15/30/60 Minuten
    hellocash_artikel_abgleich: bool = False  # Migration 238: Artikel/Bestand mit helloCash abgleichen
    hellocash_zbon_ab: Optional[date] = None  # Migration 241: Z-Bons buchen ab (None = aus)
    hellocash_zbon_abruf: str = "start"       # start | 15 | 30 | 60 | uhrzeit
    hellocash_zbon_uhrzeit: str = "23:30"     # HH:MM, nur bei abruf=uhrzeit
    hellocash_gutschein_satz: Optional[int] = None  # Migration 244: Gutscheinverkauf (0 % im Z-Bon) mit 7/19 % buchen
    mollie_aktiv: bool = False                # Migration 242: Mollie-Abrechnungen buchen
    mollie_konto_id: Optional[int] = None     # Konto des Zahlungsdienstleisters
    mollie_ab: Optional[date] = None          # Abrechnungen buchen ab (None = aus)
    sumup_aktiv: bool = False                 # Migration 243: SumUp-Auszahlungen buchen
    sumup_konto_id: Optional[int] = None
    sumup_ab: Optional[date] = None
    imap_host: Optional[str] = None
    imap_port: int = 993
    imap_ssl: bool = True
    imap_user: Optional[str] = None
    imap_ordner: str = "INBOX"
    imap_beim_start: bool = False
    imap_intervall_minuten: int = 0  # Issue #592: 0 = aus, sonst 15/30/60
    imap_zertifikat_ignorieren: bool = False
    imap_zertifikat_fingerprint: Optional[str] = None
    zugferd_anhaenge_aktiv: bool = False
    oeffentliche_auftraggeber_aktiv: bool = False
    unterschrift_bild: Optional[str] = None
    unterschrift_auf_rechnung: bool = False
    standard_zahlungsziel: int = 14
    qr_zahlung_aktiv: bool = False
    standard_skonto_prozent: Optional[Decimal] = None
    standard_skonto_tage: Optional[int] = None
    lieferschein_aktiv: bool = False
    angebote_aktiv: bool = False
    proforma_aktiv: bool = False
    auftraege_aktiv: bool = False
    wiederkehrend_aktiv: bool = False
    buchungsvorlagen_aktiv: bool = False
    lagerführung_aktiv: bool = False
    profilmanager_aktiv: bool = False
    abschlagsrechnungen_aktiv: bool = False
    bt22_bemerkung_aktiv: bool = False
    adressvorschlaege_aktiv: bool = False
    rc_inland_aktiv: bool = False  # Migration 221: § 13b im Inland
    kontostaende_aktiv: bool = False  # Migration 226: Kontostände (Issue #670)
    # Migration 222: Schlüssel der Branchenvorlage (utils/branchen.py), None = keine
    branche: Optional[str] = None
    backup_extern_pfad_1:   Optional[str] = None
    backup_extern_pfad_2:   Optional[str] = None
    backup_smb_benutzer:    Optional[str] = None
    backup_extern_pfad_1_lokal_ok: bool = False
    backup_extern_pfad_2_lokal_ok: bool = False
    backup_extern_anzahl:   int = 5
    datev_beraternummer:    Optional[str] = None
    datev_mandantennummer:  Optional[str] = None
    datev_konto_bar:        Optional[str] = None
    datev_konto_bank:       Optional[str] = None
    datev_konto_karte:      Optional[str] = None
    datev_konto_paypal:     Optional[str] = None
    guv_aktiv: bool = False
    kontenuebersicht_aktiv: bool = False
    bank_import_aktiv: bool = False
    bank_import_manuell: bool = False
    dashboard_config: Optional[str] = None
    datenmigration_aktiv: bool = False

    @field_validator("hellocash_zuordnung")
    @classmethod
    def check_hellocash_zuordnung(cls, v: Optional[str]) -> Optional[str]:
        # Issue #647: JSON {helloCash-Zahlungsart: konto_id}
        if v in (None, ""):
            return None
        import json
        try:
            d = json.loads(v)
        except ValueError as e:
            raise ValueError("hellocash_zuordnung muss JSON sein") from e
        # Konto-ID 0 = bewusst nicht buchen (z. B. Rechnung, Gutschein), Migration 241
        if not isinstance(d, dict) or not all(isinstance(k, str) and isinstance(i, int) and i >= 0 for k, i in d.items()):
            raise ValueError("hellocash_zuordnung: Zahlungsart → Konto-ID")
        return json.dumps(d, ensure_ascii=False)

    @field_validator("hellocash_zbon_abruf")
    @classmethod
    def check_hellocash_zbon_abruf(cls, v: str) -> str:
        if v not in ("start", "15", "30", "60", "uhrzeit"):
            raise ValueError("Z-Bon-Abruf muss start, 15, 30, 60 oder uhrzeit sein")
        return v

    @field_validator("hellocash_gutschein_satz")
    @classmethod
    def check_hellocash_gutschein_satz(cls, v: Optional[int]) -> Optional[int]:
        if v not in (None, 7, 19):
            raise ValueError("Gutscheinverkauf: nicht buchen, 7 oder 19 %")
        return v

    @field_validator("hellocash_zbon_uhrzeit")
    @classmethod
    def check_hellocash_zbon_uhrzeit(cls, v: str) -> str:
        import re
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v or ""):
            raise ValueError("Uhrzeit für den Z-Bon-Abruf als HH:MM")
        return v

    @field_validator("angebot_erinnerung_tage")
    @classmethod
    def check_angebot_erinnerung_tage(cls, v: int) -> int:
        if not 1 <= v <= 90:
            raise ValueError("Vorlauf für die Angebotserinnerung muss zwischen 1 und 90 Tagen liegen")
        return v

    @field_validator("hellocash_kunden_intervall")
    @classmethod
    def check_hellocash_kunden_intervall(cls, v: int) -> int:
        if v not in (0, 15, 30, 60):
            raise ValueError("Abrufintervall muss 0 (aus), 15, 30 oder 60 Minuten sein")
        return v

    @field_validator("imap_intervall_minuten")
    @classmethod
    def check_imap_intervall(cls, v: int) -> int:
        if v not in (0, 15, 30, 60):
            raise ValueError("Abrufintervall muss 0 (aus), 15, 30 oder 60 Minuten sein")
        return v

    @field_validator("versteuerungsart")
    @classmethod
    def check_versteuerungsart(cls, v: str) -> str:
        if v not in ("ist", "soll"):
            raise ValueError("versteuerungsart muss 'ist' oder 'soll' sein")
        return v

    @field_validator("voranmeldungsrhythmus")
    @classmethod
    def check_voranmeldungsrhythmus(cls, v: str) -> str:
        # "keine": vom Finanzamt von der Abgabepflicht befreit (§18 Abs. 2 Satz 3 UStG,
        # Vorjahressteuer ≤ 2.000 €) - Issue #430.
        if v not in ("monat", "quartal", "keine"):
            raise ValueError("voranmeldungsrhythmus muss 'monat', 'quartal' oder 'keine' sein")
        return v

    @field_validator("kontenrahmen")
    @classmethod
    def check_kontenrahmen(cls, v: str) -> str:
        if v not in ("SKR03", "SKR04", "SKR49"):
            raise ValueError("kontenrahmen muss SKR03, SKR04 oder SKR49 sein")
        return v

    @field_validator("geschaeftsjahr_beginn")
    @classmethod
    def check_geschaeftsjahr(cls, v: int) -> int:
        if not 1 <= v <= 12:
            raise ValueError("geschaeftsjahr_beginn muss zwischen 1 und 12 liegen")
        return v

    @field_validator("steuerbefreiung_4")
    @classmethod
    def check_steuerbefreiung_4(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        if v not in STEUERBEFREIUNGEN_4:
            raise ValueError(f"steuerbefreiung_4 muss einer von {', '.join(STEUERBEFREIUNGEN_4)} sein")
        return v

    @field_validator("umsatz_extern_vorjahr", "umsatz_extern_startjahr")
    @classmethod
    def check_umsatz_extern(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        if v is not None and v < 0:
            raise ValueError("Umsatz vor RechnungsFee darf nicht negativ sein")
        return v

    @field_validator("backup_extern_anzahl")
    @classmethod
    def check_backup_extern_anzahl(cls, v: int) -> int:
        if not 1 <= v <= 999:
            raise ValueError("Anzahl externer Backups muss zwischen 1 und 999 liegen")
        return v

    @field_validator("gesendet_imap_port")
    @classmethod
    def check_gesendet_imap_port(cls, v: int) -> int:
        if not 1 <= v <= 65535:
            raise ValueError("IMAP-Port muss zwischen 1 und 65535 liegen")
        return v

    @field_validator("smtp_host", "smtp_user", "smtp_von_adresse", "imap_host", "imap_user", "gesendet_imap_host")
    @classmethod
    def bereinige_mailzugang(cls, v: Optional[str]) -> Optional[str]:
        # Issue #537: unsichtbare Zeichen aus kopierten Zugangsdaten (sonst UnicodeEncodeError)
        from utils.mailfelder import bereinige_mailfeld
        return bereinige_mailfeld(v)

    @field_validator("branche")
    @classmethod
    def check_branche(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        from utils.branchen import branche
        if branche(v) is None:
            raise ValueError(f"Unbekannte Branche: {v}")
        return v

    @model_validator(mode="after")
    def erzwinge_kalenderjahr_wenn_inaktiv(self):
        # geschaeftsjahr_beginn ist die einzige Quelle der Wahrheit für die Zeitraumberechnung
        # (siehe euer.py/anlage_g.py) - wirtschaftsjahr_abweichend_aktiv steuert nur die
        # UI-Sichtbarkeit des Monatsfelds. Ohne diese Absicherung könnte ein Request mit
        # abweichend_aktiv=False aber geschaeftsjahr_beginn!=1 einen inkonsistenten Zustand
        # speichern (z.B. wenn das Frontend das Zurücksetzen vergisst oder ein direkter
        # API-Call erfolgt) - dann würden EÜR & Co. still mit dem falschen Zeitraum rechnen.
        if not self.wirtschaftsjahr_abweichend_aktiv:
            self.geschaeftsjahr_beginn = 1
        return self


class GeheimnisEingabe(BaseModel):
    """Security-Audit F6: Passwörter werden nur geschrieben, nie zurückgegeben.

    Leer oder nicht gesendet = unverändert; `<feld>_entfernen=true` löscht das Passwort.
    Abgelegt werden sie über utils/geheimnisse.py (Schlüsselbund bzw. verschlüsselte Datei)."""
    smtp_passwort: Optional[str] = None
    imap_passwort: Optional[str] = None
    backup_extern_passwort: Optional[str] = None
    backup_smb_passwort: Optional[str] = None
    hellocash_token: Optional[str] = None  # Issue #647
    mollie_token: Optional[str] = None     # Migration 242
    sumup_token: Optional[str] = None      # Migration 243
    smtp_passwort_entfernen: bool = False
    imap_passwort_entfernen: bool = False
    backup_extern_passwort_entfernen: bool = False
    backup_smb_passwort_entfernen: bool = False
    hellocash_token_entfernen: bool = False
    mollie_token_entfernen: bool = False
    sumup_token_entfernen: bool = False


# Felder aus GeheimnisEingabe – laufen nie durch die setattr-Schleife der Stammdaten-Endpunkte
GEHEIMNIS_EINGABE_FELDER: set[str] = set(GeheimnisEingabe.model_fields)


class UnternehmenCreate(GeheimnisEingabe, UnternehmenBase):
    pass


class UnternehmenUpdate(GeheimnisEingabe, UnternehmenBase):
    # Alle Felder optional beim Update
    firmenname: Optional[str] = None
    strasse: Optional[str] = None
    hausnummer: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None


class UnternehmenResponse(UnternehmenBase):
    id: int
    erstellt_am: datetime
    aktualisiert_am: datetime
    # Security-Audit F6: nur ob ein Passwort hinterlegt ist, nie der Wert selbst
    smtp_passwort_gesetzt: bool = False
    imap_passwort_gesetzt: bool = False
    backup_extern_passwort_gesetzt: bool = False
    backup_smb_passwort_gesetzt: bool = False
    hellocash_token_gesetzt: bool = False
    mollie_token_gesetzt: bool = False
    sumup_token_gesetzt: bool = False
    sumup_haendler: Optional[str] = None   # Migration 243: per Verbindungstest ermittelt

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Konten
# ---------------------------------------------------------------------------

class KontoBase(BaseModel):
    name: str
    anbieter: str
    kontoart: str = "bank"          # bank|zahlungsdienstleister|kasse (Kassensystem, Issue #647)
    iban: Optional[str] = None
    bic: Optional[str] = None
    kennung: Optional[str] = None   # PayPal-E-Mail, Stripe-ID etc.
    kontotyp: str = "geschaeftlich" # geschaeftlich|mischkonto|privat
    ist_standard: bool = False
    datev_kontonummer: Optional[str] = None  # individuelles DATEV-Gegenkonto (z.B. 1200, 1210)
    kontoinhaber: Optional[str] = Field(None, max_length=70)  # Issue #604, EPC-QR: max. 70 Zeichen
    # Issue #670: Anfangsbestand zu Beginn des Stichtags (beide oder keins)
    anfangsbestand: Optional[Decimal] = Field(None, max_digits=12, decimal_places=2)
    anfangsbestand_datum: Optional[date] = None

    @field_validator("kontoinhaber")
    @classmethod
    def leer_ist_standard(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None

    @model_validator(mode="after")
    def check_felder(self) -> "KontoBase":
        if self.kontoart == "bank":
            if not self.iban:
                raise ValueError("IBAN ist für Bankkonten erforderlich")
            iban = self.iban.replace(" ", "").upper()
            if len(iban) < 15 or len(iban) > 34:
                raise ValueError("IBAN muss zwischen 15 und 34 Zeichen lang sein")
            self.iban = iban
        elif self.kontoart == "zahlungsdienstleister":
            if not self.kennung:
                raise ValueError("Kennung (z.B. E-Mail-Adresse) ist für Zahlungsdienstleister erforderlich")
        return self

    @field_validator("kontoart")
    @classmethod
    def check_kontoart(cls, v: str) -> str:
        if v not in ("bank", "zahlungsdienstleister", "kasse"):
            raise ValueError("kontoart muss 'bank', 'zahlungsdienstleister' oder 'kasse' sein")
        return v

    @field_validator("kontotyp")
    @classmethod
    def check_kontotyp(cls, v: str) -> str:
        if v not in ("geschaeftlich", "mischkonto", "privat"):
            raise ValueError("kontotyp muss 'geschaeftlich', 'mischkonto' oder 'privat' sein")
        return v


class KontoCreate(KontoBase):
    pass


class KontoUpdate(BaseModel):
    name: Optional[str] = None
    anbieter: Optional[str] = None
    kontoart: Optional[str] = None
    iban: Optional[str] = None
    bic: Optional[str] = None
    kennung: Optional[str] = None
    kontotyp: Optional[str] = None
    ist_standard: Optional[bool] = None
    datev_kontonummer: Optional[str] = None
    kontoinhaber: Optional[str] = Field(None, max_length=70)  # "" = zurück auf Standard
    # Issue #670: nur übernommen, wenn im Request (None = Anfangsbestand entfernen)
    anfangsbestand: Optional[Decimal] = Field(None, max_digits=12, decimal_places=2)
    anfangsbestand_datum: Optional[date] = None
    aktiv: Optional[bool] = None


class KontoResponse(KontoBase):
    id: int
    aktiv: bool
    erstellt_am: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Kategorien
# ---------------------------------------------------------------------------

class KategorieResponse(BaseModel):
    id: int
    name: str
    kontenart: str
    konto_skr03: Optional[str]
    konto_skr04: Optional[str]
    konto_skr49: Optional[str]
    konto_skr03_default: Optional[str]
    konto_skr04_default: Optional[str]
    user_modified_skr03: bool
    user_modified_skr04: bool
    eks_kategorie: Optional[str]
    euer_zeile: Optional[int]
    steuerfrei_paragraf: Optional[str] = None  # Issue #567: 3_26 | 3_26a | None
    pauschale: Optional[str] = None  # Migration 225: homeoffice | verpflegung | km | None
    ust_sonderfall: Optional[str] = None  # ig_erwerb | 13b_abs1 | 13b_abs2 | einfuhr_ust (Issue #503: nur lesend)
    vorsteuer_prozent: Decimal
    # Issue #617: Voreinstellung der Aufteilung (Ziel leer = Privatentnahme)
    aufteilung_prozent: Optional[Decimal] = None
    aufteilung_kategorie_id: Optional[int] = None
    ust_satz_standard: int
    ist_system: bool
    aktiv: bool
    beschreibung: Optional[str] = None

    model_config = {"from_attributes": True}


class KategorieAufteilungUpdate(BaseModel):
    """Issue #617: Voreinstellung der Aufteilung, auch für Systemkategorien. 0/leer = keine."""
    aufteilung_prozent: Optional[Decimal] = None
    aufteilung_kategorie_id: Optional[int] = None


class KategorieKontoUpdate(BaseModel):
    konto_skr03: Optional[str] = None
    konto_skr04: Optional[str] = None
    euer_zeile: Optional[int] = None
    euer_zeile_loeschen: bool = False


class KategorieBeschreibungUpdate(BaseModel):
    beschreibung: Optional[str] = None


class KategorieCreate(BaseModel):
    name: str
    kontenart: str
    konto_skr03: Optional[str] = None
    konto_skr04: Optional[str] = None
    euer_zeile: Optional[int] = None
    eks_kategorie: Optional[str] = None
    vorsteuer_prozent: Decimal = Decimal("100")
    ust_satz_standard: int = 0
    beschreibung: Optional[str] = None
    steuerfrei_paragraf: Optional[str] = None  # Issue #567: 3_26 | 3_26a | None (nur Erlös)
    # Migration 225: eigene Kategorie als Pauschale kennzeichnen (nur Aufwand); beim Bearbeiten nur
    # übernommen, wenn es im Request steht - ältere Formulare ohne das Feld löschen es nicht
    pauschale: Optional[str] = None

KategorieUpdate = KategorieCreate


# ---------------------------------------------------------------------------
# Setup-Status (wird beim Start abgefragt)
# ---------------------------------------------------------------------------

class SetupStatus(BaseModel):
    ist_eingerichtet: bool
    hat_unternehmen: bool
    hat_konto: bool
    hat_kategorien: bool


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------

class JournalEintragCreate(BaseModel):
    datum: date
    beschreibung: str
    kategorie_id: Optional[int] = None
    kunde_id: Optional[int] = None
    lieferant_id: Optional[int] = None  # Issue #566: nur bei Ausgaben
    zahlungsart: str = "Bar"  # Bar|Karte|Bank|PayPal
    konto_id: Optional[int] = None  # Issue #670: Zahlungskonto (nur Bank/Karte/PayPal), nur wenn mitgeschickt
    art: str  # Einnahme|Ausgabe
    brutto_betrag: Decimal
    ust_satz: Decimal = Decimal("0")
    vorsteuerabzug: bool = False
    externe_belegnr: Optional[str] = None
    km_anzahl: Optional[Decimal] = None  # Fahrtkosten Privat-PKW: EÜR=km×0,30 gespeichert, EKS rechnet km×0,10
    ist_ig_erwerb: bool = False  # veraltet – wird zu ust_sonderfall='ig_erwerb' migriert
    ust_sonderfall: Optional[str] = None  # ig_erwerb | 13b_abs1 | 13b_abs2 | None
    # Issue #503: privater Anteil (%) bei §13b - nur beim Anlegen, teilt in zwei Buchungen
    aufteilung_prozent: Optional[Decimal] = None  # Issue #503/#617
    aufteilung_kategorie_id: Optional[int] = None  # leer = Privatentnahme

    @field_validator("zahlungsart")
    @classmethod
    def check_zahlungsart(cls, v: str) -> str:
        if v not in ("Bar", "Karte", "Bank", "PayPal", "Keine", "Privat"):  # Privat: Issue #470
            raise ValueError("zahlungsart muss Bar, Karte, Bank, PayPal oder Keine sein")
        return v

    @field_validator("art")
    @classmethod
    def check_art(cls, v: str) -> str:
        if v not in ("Einnahme", "Ausgabe"):
            raise ValueError("art muss Einnahme oder Ausgabe sein")
        return v

    @field_validator("brutto_betrag")
    @classmethod
    def check_betrag(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("brutto_betrag muss positiv sein")
        return v


class JournalEintragResponse(BaseModel):
    id: int
    datum: date
    belegnr: str
    beschreibung: str
    kategorie_id: Optional[int]
    kategorie_kontenart: Optional[str] = None  # Erlös|Aufwand|Privat|Anlage
    kategorie_name: Optional[str] = None       # Anzeige im Journal (Issue #567)
    kunde_id: Optional[int]
    kunde_name: Optional[str] = None   # aus Relationship befüllt
    kunde_email: Optional[str] = None
    lieferant_id: Optional[int] = None    # Issue #566
    privatanteil_zu_id: Optional[int] = None  # Issue #503: privater Teil → betrieblicher Teil
    lieferant_name: Optional[str] = None
    zahlungsart: str
    konto_id: Optional[int] = None  # Issue #670: Zahlungskonto, falls an der Buchung gesetzt
    konto_name: Optional[str] = None  # Issue #647: Name des Zahlungskontos (Anzeige)
    art: str
    netto_betrag: Decimal
    ust_satz: Decimal
    ust_betrag: Decimal
    brutto_betrag: Decimal
    vorsteuerabzug: bool
    steuerbefreiung_grund: Optional[str]
    externe_belegnr: Optional[str] = None
    rechnung_id: Optional[int] = None
    rechnung_nr: Optional[str] = None
    rechnung_datum: Optional[date] = None
    konto_skr03: Optional[str] = None
    konto_skr04: Optional[str] = None
    konto_ust_skr03: Optional[str] = None
    konto_ust_skr04: Optional[str] = None
    immutable: bool
    erstellt_am: datetime
    km_anzahl: Optional[Decimal] = None
    ist_ig_erwerb: bool = False
    ust_sonderfall: Optional[str] = None
    gruppe_id: Optional[int] = None
    beleg_id: Optional[int] = None
    beleg: Optional[BelegResponse] = None
    # Issue #568 Stufe 2: alle Belege der Buchung (beleg = erster davon)
    belege_anhaenge: List[JournalAnhangResponse] = []
    # Storno-Status (Issue #321) - bisher nur ueber String-Praefix "STORNO " in der
    # Beschreibung erkennbar; wird jetzt vom Server ausgewertet und mitgeliefert.
    storniert: bool = False               # True wenn eine Gegenbuchung existiert
    storno_belegnr: Optional[str] = None  # Belegnr der Gegenbuchung, falls storniert
    ist_storno: bool = False              # True wenn dieser Eintrag selbst eine Gegenbuchung ist
    storno_von_belegnr: Optional[str] = None  # Belegnr der Originalbuchung, falls ist_storno
    # Hinweis beim Buchen (Issue #497, zm_meldezeitraum.hinweis_freie_ig_buchung) - nur in der
    # Antwort auf das Anlegen/Korrigieren gesetzt, nicht in Listen
    hinweis: Optional[str] = None

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm_with_kunde(cls, obj) -> "JournalEintragResponse":
        data = cls.model_validate(obj)
        if obj.beleg:
            data.beleg = BelegResponse.from_beleg(obj.beleg)
        data.belege_anhaenge = [
            JournalAnhangResponse(anhang_id=a.id, **BelegResponse.from_beleg(a.beleg).model_dump())
            for a in getattr(obj, "anhaenge", None) or [] if a.beleg is not None
        ]
        if obj.kunde:
            parts = [obj.kunde.firmenname or "", obj.kunde.vorname or "", obj.kunde.nachname or ""]
            data.kunde_name = " ".join(p for p in parts if p) or None
            data.kunde_email = obj.kunde.email
        if getattr(obj, "lieferant", None):
            l = obj.lieferant
            data.lieferant_name = l.firmenname or " ".join(p for p in [l.vorname, l.nachname] if p) or None
        if obj.kategorie:
            data.kategorie_kontenart = obj.kategorie.kontenart
            data.kategorie_name = obj.kategorie.name
        if getattr(obj, "konto", None):
            data.konto_name = obj.konto.name
        if obj.rechnung:
            data.rechnung_nr = obj.rechnung.rechnungsnummer
            data.rechnung_datum = obj.rechnung.datum
            # Issue #577: Zahlungen zu Rechnungen tragen keinen eigenen Kunden/Lieferanten -
            # für die Anzeige den Partner der Rechnung nehmen (wirkt auch für Altbuchungen,
            # ohne versiegelte Zeilen zu ändern; DATEV bleibt unberührt)
            r = obj.rechnung
            if not data.kunde_name and r.kunde is not None:
                k = r.kunde
                data.kunde_name = " ".join(p for p in [k.firmenname, k.vorname, k.nachname] if p) or None
                data.kunde_email = k.email
            if not data.lieferant_name and getattr(r, "lieferant", None) is not None:
                l = r.lieferant
                data.lieferant_name = l.firmenname or " ".join(p for p in [l.vorname, l.nachname] if p) or None
            if not data.kunde_name and not data.lieferant_name and r.partner_freitext:
                if r.typ == "eingang":
                    data.lieferant_name = r.partner_freitext
                else:
                    data.kunde_name = r.partner_freitext
        return data


class StornoRequest(BaseModel):
    grund: str
    datum: Optional[date] = None  # Storno-Buchungsdatum - Vorgabe: Datum der Originalbuchung (Issue #320)


class SplitPosition(BaseModel):
    beschreibung: str
    kategorie_id: Optional[int] = None
    brutto_betrag: Decimal
    ust_satz: Decimal = Decimal("0")
    vorsteuerabzug: bool = False
    ist_ig_erwerb: bool = False
    ust_sonderfall: Optional[str] = None

    @field_validator("brutto_betrag")
    @classmethod
    def check_betrag(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("brutto_betrag muss positiv sein")
        return v


class SplitBuchungCreate(BaseModel):
    datum: date
    art: str
    zahlungsart: str = "Bar"
    konto_id: Optional[int] = None  # Issue #670: Zahlungskonto für alle Positionen
    externe_belegnr: Optional[str] = None
    kunde_id: Optional[int] = None
    lieferant_id: Optional[int] = None  # Issue #566: nur bei Ausgaben
    positionen: List[SplitPosition]
    beleg_id: Optional[int] = None  # vorab hochgeladener Beleg (Issue #310) - Split-Buchungen
    # sind ab Erstellung immutable, ein Beleg kann daher nicht wie bei Einzelbuchungen per
    # separatem Upload NACH der Erstellung angehaengt werden, sondern muss schon beim
    # Anlegen mitgegeben werden.
    beleg_ids: List[int] = []  # Issue #568 Stufe 2: mehrere vorab hochgeladene Belege

    def alle_beleg_ids(self) -> list[int]:
        return list(dict.fromkeys(([self.beleg_id] if self.beleg_id else []) + list(self.beleg_ids)))

    @field_validator("art")
    @classmethod
    def check_art(cls, v: str) -> str:
        if v not in ("Einnahme", "Ausgabe"):
            raise ValueError("art muss Einnahme oder Ausgabe sein")
        return v

    @field_validator("zahlungsart")
    @classmethod
    def check_zahlungsart(cls, v: str) -> str:
        if v not in ("Bar", "Karte", "Bank", "PayPal", "Keine", "Privat"):  # Privat: Issue #470
            raise ValueError("zahlungsart muss Bar, Karte, Bank, PayPal oder Keine sein")
        return v

    @field_validator("positionen")
    @classmethod
    def check_positionen(cls, v: List[SplitPosition]) -> List[SplitPosition]:
        if len(v) < 2:
            raise ValueError("Mindestens 2 Positionen erforderlich")
        return v


class MonatsUebersicht(BaseModel):
    monat: str  # YYYY-MM
    einnahmen: Decimal
    ausgaben: Decimal
    saldo: Decimal
    anzahl_buchungen: int


# ---------------------------------------------------------------------------
# Tagesabschluss
# ---------------------------------------------------------------------------

class TagesabschlussCreate(BaseModel):
    datum: date
    ist_endbestand: Decimal
    zaehlung_json: Optional[str] = None  # JSON: Scheine/Münzen-Zählung
    differenz_begruendung: Optional[str] = None
    differenz_buchungsart: Optional[str] = None  # Privatentnahme|Aufwand|Protokoll


class TagesabschlussResponse(BaseModel):
    id: int
    datum: date
    uhrzeit: str
    anfangsbestand: Decimal
    einnahmen_bar: Decimal
    ausgaben_bar: Decimal
    soll_endbestand: Decimal
    ist_endbestand: Decimal
    differenz: Decimal
    differenz_begruendung: Optional[str]
    differenz_buchungsart: Optional[str]
    zaehlung_json: Optional[str]
    kassenbewegungen_anzahl: int
    immutable: bool
    signatur: Optional[str] = None
    erstellt_am: datetime

    model_config = {"from_attributes": True}


class TagesabschlussVorschau(BaseModel):
    datum: date
    anfangsbestand: Decimal
    einnahmen_bar: Decimal
    ausgaben_bar: Decimal
    soll_endbestand: Decimal
    kassenbewegungen_anzahl: int


# ---------------------------------------------------------------------------
# Kunden
# ---------------------------------------------------------------------------

def _webseite_normalisieren(v: Optional[str]) -> Optional[str]:
    """Issue #630: Leerzeichen weg, leer = keine Webseite. Ein "" vom Formular leert das Feld."""
    return (v or "").strip() or None


class KundeBase(BaseModel):
    firmenname: Optional[str] = None
    adresszusatz: Optional[str] = None  # Issue #720
    anrede: Optional[Literal["herr", "frau", "divers", ""]] = None
    anrede_individuell: Optional[str] = None
    vorname: Optional[str] = None
    nachname: Optional[str] = None
    strasse: Optional[str] = None
    hausnummer: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: str = "DE"
    ust_idnr: Optional[str] = None
    ust_idnr_validiert: bool = False
    ust_idnr_validierung_datum: Optional[date] = None
    steuernummer_ausland: Optional[str] = None
    email: Optional[str] = None
    email_cc: Optional[str] = None  # Issue #720: kommagetrennt, belegt CC beim Versand vor
    telefon: Optional[str] = None
    mobil: Optional[str] = None  # Migration 217
    webseite: Optional[str] = None  # Issue #630
    ist_verein: bool = False
    ist_gemeinnuetzig: bool = False
    kundennummer: Optional[str] = None
    debitor_nr: Optional[str] = None
    z_hd: Optional[str] = None
    notizen: Optional[str] = None
    zugferd_aktiv: bool = False
    oeffentlicher_auftraggeber: bool = False
    leitweg_id: Optional[str] = None
    skonto_prozent: Optional[Decimal] = None
    skonto_tage: Optional[int] = None
    # Issue #633: eigenes Zahlungsziel (Tage), leer = Unternehmens-Standard
    zahlungsziel_tage: Optional[int] = Field(default=None, ge=0, le=365)
    # Migration 221: schuldet die Steuer nach § 13b Abs. 5 UStG (Bescheinigung USt 1 TG)
    rc_inland: bool = False
    rc_inland_gueltig_bis: Optional[date] = None
    # Migration 222: Werte der Formularfelder {schluessel: wert}, geprüft in kunden.py
    zusatzfelder: Optional[dict[str, Any]] = None

    @field_validator("webseite", "mobil", "telefon", "adresszusatz")
    @classmethod
    def _webseite(cls, v):
        return _webseite_normalisieren(v)

    @field_validator("email_cc")
    @classmethod
    def _email_cc(cls, v):
        from utils.mailfelder import mail_adressen
        return ", ".join(mail_adressen(v)) or None


class KundeCreate(KundeBase):
    pass


class KundeUpdate(KundeBase):
    aktiv: Optional[bool] = None


class KundeResponse(KundeBase):
    id: int
    aktiv: bool
    mahnung_gesperrt: bool
    mahnung_warnung: bool
    mahnsperre_bis: Optional[date] = None
    mahnsperre_grund: Optional[str] = None
    hellocash_nr: Optional[str] = None  # Issue #647: Nummer in helloCash, nur lesend
    erstellt_am: datetime
    aktualisiert_am: datetime

    model_config = {"from_attributes": True}


class MahnsperreSetzenRequest(BaseModel):
    bis: date
    grund: Optional[str] = None


# ---------------------------------------------------------------------------
# Lieferanten
# ---------------------------------------------------------------------------

class LieferantBase(BaseModel):
    firmenname: str
    vorname: Optional[str] = None
    nachname: Optional[str] = None
    strasse: Optional[str] = None
    hausnummer: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: str = "DE"
    ust_idnr: Optional[str] = None
    ust_idnr_validiert: bool = False
    ust_idnr_validierung_datum: Optional[date] = None
    email: Optional[str] = None
    telefon: Optional[str] = None
    mobil: Optional[str] = None  # Migration 217
    webseite: Optional[str] = None  # Issue #630
    lieferantennummer: Optional[str] = None
    kreditor_nr: Optional[str] = None
    z_hd: Optional[str] = None
    notizen: Optional[str] = None

    @field_validator("webseite", "mobil", "telefon")
    @classmethod
    def _webseite(cls, v):
        return _webseite_normalisieren(v)


class LieferantCreate(LieferantBase):
    pass


class LieferantUpdate(LieferantBase):
    firmenname: Optional[str] = None
    aktiv: Optional[bool] = None


class LieferantResponse(LieferantBase):
    id: int
    aktiv: bool
    erstellt_am: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Nummernkreise
# ---------------------------------------------------------------------------

class NummernkreisUpdate(BaseModel):
    bezeichnung: Optional[str] = None
    format: Optional[str] = None
    naechste_nr: Optional[int] = None
    reset_jaehrlich: Optional[bool] = None
    aktiv: Optional[bool] = None

    @field_validator("format")
    @classmethod
    def check_format(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if "#" not in v:
            raise ValueError("Format muss mindestens ein '#' als Nummernplatzhalter enthalten")
        return v

    @field_validator("naechste_nr")
    @classmethod
    def check_naechste_nr(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 1:
            raise ValueError("naechste_nr muss >= 1 sein")
        return v


class NummernkreisResponse(BaseModel):
    id: int
    bezeichnung: str
    typ: str
    format: str
    naechste_nr: int
    reset_jaehrlich: bool
    letztes_jahr: Optional[int]
    aktiv: bool
    vorschau: Optional[str] = None  # wird im Router befüllt

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# EKS-Einstellungen
# ---------------------------------------------------------------------------

class EksEinstellungenBase(BaseModel):
    taetigkeitsart_text: Optional[str] = None
    taetigkeitsbeginn: Optional[str] = None
    taetigkeitsende: Optional[str] = None
    wohnung_gewerblich: bool = False
    gewerbliche_raeume: Optional[str] = None
    gewerbliche_flaeche: Optional[str] = None
    produkte_kostenfrei: bool = False
    personal_beschaeftigt: bool = False
    anzahl_beschaeftigte: Optional[str] = None
    weiteres_personal: bool = False
    anzahl_weiteres_personal: Optional[str] = None
    personal_ab: Optional[str] = None
    umsatzsteuerpflichtig: bool = False
    zuschuss_erhalten: bool = False
    zuschuss_beantragt: bool = False
    darlehen: bool = False
    darlehen_hoehe: Optional[str] = None
    darlehen_eingang: Optional[str] = None
    darlehen_rueckzahlung_ab: Optional[str] = None
    darlehen_tilgung: Optional[str] = None
    darlehen_ausgaben_art: Optional[str] = None
    darlehen_ausgaben_hoehe: Optional[str] = None
    kind_ausserhalb: bool = False
    unterhalt: bool = False
    fahrten_betriebsstaette: bool = False
    km_einfach: Optional[str] = None
    arbeitstage_pro_woche: Optional[str] = None
    mehraufwand_verpflegung: bool = False
    arbeitstage_verpflegung: Optional[str] = None


class EksEinstellungenCreate(EksEinstellungenBase):
    pass


class EksEinstellungenResponse(EksEinstellungenBase):
    id: int
    aktualisiert_am: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Datenübernahme / CSV-Import
# ---------------------------------------------------------------------------

class ImportVorschauZeile(BaseModel):
    zeile: int
    daten: dict
    status: str          # neu | duplikat | fehler
    duplikat_id: Optional[int] = None
    fehler: Optional[str] = None


class ImportZeileAktion(BaseModel):
    zeile: int
    daten: dict
    aktion: str          # übernehmen | ignorieren | überschreiben
    duplikat_id: Optional[int] = None


class ImportRequest(BaseModel):
    zeilen: List[ImportZeileAktion]


class ImportErgebnis(BaseModel):
    importiert: int
    aktualisiert: int
    ignoriert: int
    fehler: List[dict]


class ImportSpaltenResponse(BaseModel):
    spaltennamen: List[str]        # aus Header oder ["Spalte 1", "Spalte 2", ...]
    vorschau: List[List[str]]      # erste 5 Zeilen als Liste von Zellwerten
    delimiter: str
    encoding: str


class ImportMappingVorlageCreate(BaseModel):
    name: str
    typ: str                       # kunden | lieferanten | artikel | gemischt
    hat_header: bool = True
    mapping_json: str              # JSON: {"col_0": "firmenname", ...}
    typ_erkennung_aktiv: bool = False


class ImportMappingVorlageResponse(ImportMappingVorlageCreate):
    id: int
    erstellt_am: datetime

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Mahnwesen (docs/plan-mahnwesen.md, Abschnitt A)
# ---------------------------------------------------------------------------

class MahnstufeBase(BaseModel):
    stufe: int
    bezeichnung: str = "Zahlungserinnerung"
    tage_nach_faelligkeit: int = 7
    tage_nach_vorheriger: int = 14
    betreff_vorlage: Optional[str] = None
    text_vorlage: Optional[str] = None
    mahngebuehr_aktiv: bool = False
    mahngebuehr_privat: Decimal = Decimal("5.00")
    mahngebuehr_gewerblich: Decimal = Decimal("40.00")
    aktiv: bool = True
    anhang_rechnung: bool = False
    anhang_bisherige_mahnungen: bool = False
    anhang_kontokorrent: bool = False


class MahnstufeCreate(MahnstufeBase):
    pass


class MahnstufeUpdate(BaseModel):
    stufe: Optional[int] = None
    bezeichnung: Optional[str] = None
    tage_nach_faelligkeit: Optional[int] = None
    tage_nach_vorheriger: Optional[int] = None
    betreff_vorlage: Optional[str] = None
    text_vorlage: Optional[str] = None
    mahngebuehr_aktiv: Optional[bool] = None
    mahngebuehr_privat: Optional[Decimal] = None
    mahngebuehr_gewerblich: Optional[Decimal] = None
    aktiv: Optional[bool] = None
    anhang_rechnung: Optional[bool] = None
    anhang_bisherige_mahnungen: Optional[bool] = None
    anhang_kontokorrent: Optional[bool] = None


class MahnstufeResponse(MahnstufeBase):
    id: int
    loeschbar: bool = True  # False sobald mind. eine Mahnung diese Stufe per FK referenziert

    model_config = {"from_attributes": True}


class MahnwesenEinstellungenBase(BaseModel):
    aktiv: bool = False
    automation_modus: str = "halb"           # manuell | halb | voll
    versand_mail: bool = True
    versand_pdf: bool = False
    konsolidiert_ab_stufe: int = 2  # Issue #635: 0 = nie zusammenfassen, jede Rechnung einzeln
    kundensperrung_aktiv: bool = False
    # Zweistufig statt eine Schwelle + ein Modus: Warnung ab einer (niedrigeren) Stufe, harte
    # Sperre erst ab einer weiteren (höheren) Stufe - beide unabhängig voneinander optional.
    kundensperrung_warnung_ab_stufe: Optional[int] = None
    kundensperrung_sperrung_ab_stufe: Optional[int] = None
    verzugszinsen_aktiv: bool = False
    verzugszinsen_ab_stufe: int = 2
    basiszinssatz: Decimal = Decimal("2.12")
    verzugszinsen_aufschlag_privat: Decimal = Decimal("5.0")
    verzugszinsen_aufschlag_gewerblich: Decimal = Decimal("9.0")

    @field_validator("automation_modus")
    @classmethod
    def check_automation_modus(cls, v: str) -> str:
        if v not in ("manuell", "halb", "voll"):
            raise ValueError("automation_modus muss manuell, halb oder voll sein")
        return v


class MahnwesenEinstellungenUpdate(MahnwesenEinstellungenBase):
    pass


class MahnwesenEinstellungenResponse(MahnwesenEinstellungenBase):
    id: int
    mahnstufen: List[MahnstufeResponse] = []

    model_config = {"from_attributes": True}


class MahnungFaelligItem(BaseModel):
    rechnung_id: int
    rechnungsnummer: Optional[str] = None
    kunde_id: Optional[int] = None
    kunde_name: str
    faellig_am: Optional[date] = None
    offener_betrag: Decimal
    mahnstufe_aktuell: int
    empfohlene_stufe: int
    empfohlene_stufe_bezeichnung: str


class MahnungVorschauRequest(BaseModel):
    rechnung_ids: List[int] = []
    kunde_id: Optional[int] = None  # nur bei rechnung_ids=[] - reine Gebühren-Eskalation ohne Rechnung
    stufe: Optional[int] = None


class MahnungVorschauPosition(BaseModel):
    rechnung_id: int
    rechnungsnummer: Optional[str] = None
    offener_betrag: Decimal
    tage_ueberfaellig: int


class MahnungVorschauResponse(BaseModel):
    kunde_id: Optional[int] = None
    kunde_name: str
    stufe: int
    bezeichnung: str
    positionen: List[MahnungVorschauPosition]
    offener_betrag_gesamt: Decimal
    mahngebuehr: Decimal
    verzugszinsen: Decimal
    gebuehr_vorperioden: Decimal = Decimal("0")
    gesamtforderung: Decimal
    # Issue #366: Betrag, der beim Anlegen automatisch mit offenen Kundengutschriften
    # verrechnet wird - offener_betrag_gesamt/gesamtforderung sind bereits um diesen Betrag
    # gemindert, das Feld dient nur der Transparenz in der UI.
    gutschrift_verrechnung: Decimal = Decimal("0")


class MahnungErstellenRequest(BaseModel):
    rechnung_ids: List[int] = []
    kunde_id: Optional[int] = None  # nur bei rechnung_ids=[] - reine Gebühren-Eskalation ohne Rechnung
    stufe: Optional[int] = None


class KundenGebuehrZahlungRequest(BaseModel):
    betrag: Decimal
    datum: date
    zahlungsart: str


class MahnungZahlungRequest(BaseModel):
    betrag: Decimal
    datum: date
    zahlungsart: str = "Bank"


class MahnungZahlungPosition(BaseModel):
    rechnung_id: int
    rechnungsnummer: Optional[str] = None
    betrag: Decimal


class MahnungZahlungResponse(BaseModel):
    verteilung: List[MahnungZahlungPosition] = []
    gebuehr_verrechnet: Decimal = Decimal("0")
    kundenguthaben: Decimal = Decimal("0")


class MahnungResponse(BaseModel):
    id: int
    mahnnummer: Optional[str] = None
    kunde_id: Optional[int] = None
    stufe: int
    bezeichnung: Optional[str] = None
    erstellt_am: datetime
    versendet_am: Optional[datetime] = None
    mahngebuehr: Decimal
    verzugszinsen: Decimal
    mahngebuehr_bezahlt: Decimal = Decimal("0")
    verzugszinsen_bezahlt: Decimal = Decimal("0")
    uebernommene_gebuehr_vorperioden: Decimal = Decimal("0")
    uebertragen_in_mahnung_id: Optional[int] = None
    offener_betrag_gesamt: Optional[Decimal] = None
    status: str
    rechnung_ids: List[int] = []

    model_config = {"from_attributes": True}


class MahnungHistorieItem(MahnungResponse):
    kunde_name: str
    kunde_email: Optional[str] = None
    kunde_email_cc: Optional[str] = None  # Issue #720
    rechnungsnummern: str


class MahnwesenRechnungMini(BaseModel):
    rechnung_id: int
    rechnungsnummer: Optional[str] = None
    dokument_typ: Optional[str] = None  # Issue #714: Abschlagsrechnung öffnet ihre eigene Seite
    faellig_am: Optional[date] = None
    offener_betrag: Decimal
    mahnstufe_aktuell: int
    zahlungserinnerung_faellig: bool  # Stufe 1 (immer 1:1 zur Rechnung) ist jetzt fällig
    letzter_mahnung_status: Optional[str] = None  # entwurf | versendet | None (nie gemahnt)
    # Issue #635: Stufe, die für diese Rechnung allein jetzt ansteht (bei „nie zusammenfassen“
    # auch Stufen > 1 – dann ist zahlungserinnerung_faellig für jede fällige Stufe gesetzt)
    faellige_stufe: Optional[int] = None


class MahnwesenKundeUebersicht(BaseModel):
    kunde_id: int
    kunde_name: str
    anzahl_offene_rechnungen: int
    aeltestes_faellig_am: Optional[date] = None
    offener_betrag_gesamt: Decimal
    aktionsfaellig: bool  # ob JETZT eine echte Mahnstufe (>= konsolidiert_ab_stufe) ansteht
    naechste_stufe: Optional[int] = None
    naechste_stufe_bezeichnung: Optional[str] = None
    # Aufschlüsselung über alle Rechnungen des Kunden - ein Kunde kann mehrere dieser
    # Zustände gleichzeitig haben (z.B. 1 versendet, 1 Entwurf, 2 fällig), ein einzelnes
    # "Status"-Label würde das verfälschen (Nutzer-Feedback 2026-08-01).
    anzahl_zahlungserinnerung_faellig: int = 0
    anzahl_entwurf: int = 0
    anzahl_versendet: int = 0
    anzahl_offen: int = 0
    mahnsperre_bis: Optional[date] = None
    mahnsperre_grund: Optional[str] = None
    rechnungen: List[MahnwesenRechnungMini] = []
    # Kunde hat keine offene Rechnung mehr, aber noch offene Mahngebühr/Verzugszinsen aus
    # früheren Mahnungen (Kontokorrent-Konsistenz, Abschnitt E) - offener_betrag_gesamt trägt
    # in diesem Fall die offene Gebühr/Zinsen-Summe statt einer Rechnungssumme, rechnungen ist leer.
    nur_offene_gebuehr: bool = False
