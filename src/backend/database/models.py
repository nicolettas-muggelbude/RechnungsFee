"""
RechnungsFee - Datenbankmodelle (SQLAlchemy 2.0)

Alle Geldbeträge in NUMERIC(12,2) – kein Float wegen Rundungsfehlern.
GoBD-relevante Tabellen sind unveränderbar (immutable=True + Signatur).
"""

from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import (
    JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric,
    String, Text, UniqueConstraint, func, select,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship
from .connection import Base


# ---------------------------------------------------------------------------
# USt-Sätze (konfigurierbar)
# ---------------------------------------------------------------------------

class UstSatz(Base):
    """Konfigurierbare Mehrwertsteuersätze."""
    __tablename__ = "ust_saetze"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    satz: Mapped[Decimal] = mapped_column(Numeric(5, 2), unique=True, nullable=False)
    bezeichnung: Mapped[str | None] = mapped_column(String(100))
    ist_aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ist_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ist_standard: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # 0/7/19 – nicht löschbar


# ---------------------------------------------------------------------------
# Stammdaten
# ---------------------------------------------------------------------------

class Unternehmen(Base):
    """Stammdaten des Unternehmens / Selbstständigen (nur 1 Datensatz)."""
    __tablename__ = "unternehmen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    firmenname: Mapped[str] = mapped_column(String(200), nullable=False)
    vorname: Mapped[str | None] = mapped_column(String(100))
    nachname: Mapped[str | None] = mapped_column(String(100))
    strasse: Mapped[str] = mapped_column(String(200), nullable=False)
    hausnummer: Mapped[str] = mapped_column(String(20), nullable=False)
    plz: Mapped[str] = mapped_column(String(10), nullable=False)
    ort: Mapped[str] = mapped_column(String(100), nullable=False)
    land: Mapped[str] = mapped_column(String(2), default="DE", nullable=False)
    # Steuerliche Angaben
    steuernummer: Mapped[str | None] = mapped_column(String(30))
    ust_idnr: Mapped[str | None] = mapped_column(String(20))
    w_idnr: Mapped[str | None] = mapped_column(String(20))
    finanzamt: Mapped[str | None] = mapped_column(String(200))
    voranmeldungsrhythmus: Mapped[str] = mapped_column(String(12), default="quartal", nullable=False)  # monat|quartal|keine
    bundesland: Mapped[str | None] = mapped_column(String(2))  # z.B. BY, NW, BE
    dauerfristverlaengerung_ust: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    est_vorauszahlungen_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gewst_vorauszahlungen_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Status
    ist_kleinunternehmer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Issue #491: Kleinunternehmergrenze - Gründungsjahr (25.000 €) erkennen, Umsatz aus der Zeit
    # vor RechnungsFee (nur für die Warnung, nicht für die EÜR) mit Bezugsjahr
    taetigkeit_beginn: Mapped[date | None] = mapped_column(Date)
    umsatz_extern_jahr: Mapped[int | None] = mapped_column(Integer)
    umsatz_extern_vorjahr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    umsatz_extern_startjahr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Issue #492: Befreiungsgrund für steuerfreie Umsätze (None | "4_nr_14" | "4_nr_21")
    steuerbefreiung_4: Mapped[str | None] = mapped_column(String(20))
    bezieht_transferleistungen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Bürgergeld / Transferleistungen (für Anlage EKS)
    geburtsdatum: Mapped[date | None] = mapped_column(Date)
    bg_nummer: Mapped[str | None] = mapped_column(String(50))       # Bedarfsgemeinschaftsnummer
    jobcenter_name: Mapped[str | None] = mapped_column(String(200)) # z.B. "Jobcenter Berlin-Mitte"
    leistungsbescheid_monat: Mapped[str | None] = mapped_column(String(7))  # YYYY-MM – Beginn 6-Monats-Abrechnungszeitraum
    # Lieferschein / Angebote / Proforma / Aufträge
    lieferschein_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    angebote_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    proforma_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    auftraege_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    wiederkehrend_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    buchungsvorlagen_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    lagerführung_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    profilmanager_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    abschlagsrechnungen_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    bt22_bemerkung_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)  # Issue #474
    adressvorschlaege_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Migration 221: Reverse Charge im Inland (§ 13b Abs. 5 UStG) - Opt-in, Default aus
    rc_inland_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Migration 226 (Issue #670): Kontostände und Kontoblätter der Zahlungskonten - Opt-in
    kontostaende_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Migration 222: Branche (Schlüssel einer Vorlage in vorlagen/branchen/, NULL = keine)
    branche: Mapped[str | None] = mapped_column(String(40))
    # Buchführung
    versteuerungsart: Mapped[str] = mapped_column(String(4), default="ist", nullable=False)  # ist|soll
    kontenrahmen: Mapped[str] = mapped_column(String(10), default="SKR03", nullable=False)  # SKR03|SKR04|SKR49
    taetigkeitsart: Mapped[str] = mapped_column(String(20), default="freiberuflich", nullable=False)
    rechtsform: Mapped[str] = mapped_column(String(50), default="Einzelunternehmer", nullable=False)
    eu_handel_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    geschaeftsjahr_beginn: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # Monat 1-12
    wirtschaftsjahr_abweichend_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Rechtsangaben
    handelsregister_nr: Mapped[str | None] = mapped_column(String(100))  # z.B. "HRB 215517"
    handelsregister_gericht: Mapped[str | None] = mapped_column(String(100))  # z.B. "Oldenburg"
    # Kontakt
    email: Mapped[str | None] = mapped_column(String(200))
    telefon: Mapped[str | None] = mapped_column(String(50))
    webseite: Mapped[str | None] = mapped_column(String(200))
    # Bank (für Rechnungs-Vorlage)
    iban: Mapped[str | None] = mapped_column(String(34))
    bic: Mapped[str | None] = mapped_column(String(11))
    bank_name: Mapped[str | None] = mapped_column(String(100))
    # Beruf & Kammer
    berufsbezeichnung: Mapped[str | None] = mapped_column(String(100))       # z.B. "Rechtsanwältin"
    bezeichnung_des_gewerbes: Mapped[str | None] = mapped_column(String(200))  # Anlage G Z.4: "genaue Bezeichnung des Gewerbes"
    kammer_mitgliedschaft: Mapped[str | None] = mapped_column(String(200))   # z.B. "Rechtsanwaltskammer Berlin"
    # Rechnungs-PDF-Einstellungen
    zahlungshinweis_aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Issue #436: eigener Zahlungshinweis-Satz mit Platzhaltern; leer = Standardsatz
    zahlungshinweis_text: Mapped[str | None] = mapped_column(Text)
    # Issue #440: Anrede-Satz mit Platzhaltern (leer = "Hallo {vorname} {nachname},") +
    # Ersatzanrede, wenn ein benötigter Platzhalter leer bliebe (leer = "Hallo,")
    anrede_text: Mapped[str | None] = mapped_column(Text)
    anrede_fallback: Mapped[str | None] = mapped_column(Text)
    pdf_vorlage: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pdf_positionsnummern: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)  # Issue #475
    # Issue #562: Spalte „Art.-Nr.“ auf Dokumenten - eigener Eintrag (artikel.artikelcode), sonst
    # automatischer Code (artikel.artikelnummer); im absender_snapshot eingefroren
    pdf_artikelnummer: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #594: Spalte „Datum“ je Position in beiden Vorlagen und Datumsfeld im Positionsformular
    pdf_positionsdatum: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #667: Falz- und Lochmarken (DIN 5008) am linken Rand der ersten Seite
    pdf_falzmarken: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Migration 232 (Issue #682): erneute Ausgabe eines archivierten Originals mit KOPIE-Wasserzeichen;
    # aus = das gespeicherte Original geht unverändert erneut raus (Druck, PDF, alle Mailwege)
    kopien_kennzeichnen: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)
    einleitungstext: Mapped[str | None] = mapped_column(Text)
    schlusstext: Mapped[str | None] = mapped_column(Text)
    # Issue #368: eigene Standardtexte je optionalem Dokumenttyp (Rechnung nutzt weiterhin
    # obiges einleitungstext/schlusstext, kein Rename - vermeidet Migrationsrisiko für den
    # bereits produktiv genutzten Rechnung-Standardtext).
    einleitungstext_angebot: Mapped[str | None] = mapped_column(Text)
    schlusstext_angebot: Mapped[str | None] = mapped_column(Text)
    einleitungstext_auftrag: Mapped[str | None] = mapped_column(Text)
    schlusstext_auftrag: Mapped[str | None] = mapped_column(Text)
    einleitungstext_proforma: Mapped[str | None] = mapped_column(Text)
    schlusstext_proforma: Mapped[str | None] = mapped_column(Text)
    einleitungstext_lieferschein: Mapped[str | None] = mapped_column(Text)
    schlusstext_lieferschein: Mapped[str | None] = mapped_column(Text)
    # Issue #609: leer = Text der Rechnung (Rückfall, Bestandsverhalten)
    einleitungstext_abschlag: Mapped[str | None] = mapped_column(Text)
    schlusstext_abschlag: Mapped[str | None] = mapped_column(Text)
    # Logo & Mail-Vorlagen
    logo_pfad: Mapped[str | None] = mapped_column(String(500))
    mail_betreff_vorlage: Mapped[str | None] = mapped_column(String(500))
    mail_text_vorlage: Mapped[str | None] = mapped_column(Text)
    mail_betreff_angebot: Mapped[str | None] = mapped_column(String(500))
    mail_text_angebot: Mapped[str | None] = mapped_column(Text)
    mail_betreff_proforma: Mapped[str | None] = mapped_column(String(500))
    mail_text_proforma: Mapped[str | None] = mapped_column(Text)
    mail_betreff_auftrag: Mapped[str | None] = mapped_column(String(500))
    mail_text_auftrag: Mapped[str | None] = mapped_column(Text)
    # Issue #561: eigene Mailvorlage für Mahnungen (bisher fest eingebauter Text)
    mail_betreff_mahnung: Mapped[str | None] = mapped_column(String(500))
    mail_text_mahnung: Mapped[str | None] = mapped_column(Text)
    # Issue #609: eigene Mailvorlage für Abschlagsrechnungen, leer = Vorlage der Rechnung
    mail_betreff_abschlag: Mapped[str | None] = mapped_column(String(500))
    mail_text_abschlag: Mapped[str | None] = mapped_column(Text)
    # Issue #701: Erinnerung an Angebote vor Ablauf (Mailvorlage + Vorlauf fürs Dashboard-Widget)
    mail_betreff_angebot_erinnerung: Mapped[str | None] = mapped_column(String(500))
    mail_text_angebot_erinnerung: Mapped[str | None] = mapped_column(Text)
    angebot_erinnerung_tage: Mapped[int] = mapped_column(Integer, nullable=False, default=7, server_default="7")
    mail_signatur: Mapped[str | None] = mapped_column(Text)
    # SMTP
    smtp_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    smtp_host: Mapped[str | None] = mapped_column(String(200))
    smtp_port: Mapped[int] = mapped_column(Integer, default=587, server_default="587", nullable=False)
    smtp_ssl: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    smtp_user: Mapped[str | None] = mapped_column(String(200))
    smtp_passwort: Mapped[str | None] = mapped_column(String(500))
    smtp_von_adresse: Mapped[str | None] = mapped_column(String(200))
    # Opt-in für selbstsignierte/nicht vertrauenswürdige Zertifikate (z.B. TLS-Interception durch
    # Security-Software) - Verbindung bleibt verschlüsselt, nur die Zertifikatsprüfung entfällt,
    # daher weiterhin angreifbar bei aktivem Man-in-the-Middle (Issue #336)
    smtp_zertifikat_ignorieren: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Trust-on-First-Use: SHA-256-Fingerabdruck des beim ersten Verbindungsaufbau akzeptierten
    # Zertifikats (nur relevant/gesetzt wenn smtp_zertifikat_ignorieren aktiv ist, Issue #336)
    smtp_zertifikat_fingerprint: Mapped[str | None] = mapped_column(String(64))
    # Issue #596: Kopie gesendeter Mails per IMAP im Ordner „Gesendet“ ablegen (Opt-in; Benutzer
    # und Passwort vom Mailversand, nur Server/Port eigen) - utils/gesendet_ablage.py
    gesendet_imap_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    gesendet_imap_host: Mapped[str | None] = mapped_column(String(200))
    gesendet_imap_port: Mapped[int] = mapped_column(Integer, default=993, server_default="993", nullable=False)
    # Thunderbird als Mailversand-Option (Issue #147): hat Vorrang vor smtp_aktiv, wenn gesetzt -
    # RechnungsFee übergibt Empfänger/Betreff/Text/Anhang an ein Thunderbird-Compose-Fenster,
    # Versand (inkl. Signatur/Regeln/ggf. eingerichteter Verschlüsselung) übernimmt Thunderbird
    # selbst. Bisher nur für Rechnungen angeboten.
    thunderbird_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #451: Rechnungspostfach per IMAP - PDF/XML-Anhänge landen in einer Importliste
    # (postfach_eingang), übernommen wird jede Rechnung manuell wie beim Einzelimport.
    postfach_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #647: helloCash-Kasse anbinden (Opt-in). hellocash_token nur Marker (utils/geheimnisse.py),
    # hellocash_zuordnung JSON {helloCash-Zahlungsart: konto_id}
    hellocash_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    hellocash_token: Mapped[str | None] = mapped_column(Text)
    hellocash_zuordnung: Mapped[str | None] = mapped_column(Text)
    # Migration 236: neue Kunden aus helloCash im Hintergrund abholen, Minuten (0 = aus)
    hellocash_kunden_intervall: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Migration 238: Artikel, Dienstleistungen, Warengruppen und Bestand mit helloCash abgleichen
    # (Opt-in, schreibt nach helloCash); hellocash_bon_stand = Tag, bis zu dem Bons verarbeitet sind
    hellocash_artikel_abgleich: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    hellocash_bon_stand: Mapped[date | None] = mapped_column(Date)
    # Migration 241: Z-Bons als Tagesumsatz buchen ab Datum (NULL = aus), Abruf start|15|30|60|uhrzeit
    hellocash_zbon_ab: Mapped[date | None] = mapped_column(Date)
    hellocash_zbon_abruf: Mapped[str] = mapped_column(String(10), default="start", server_default="start", nullable=False)
    hellocash_zbon_uhrzeit: Mapped[str] = mapped_column(String(5), default="23:30", server_default="23:30", nullable=False)
    # Migration 244: Gutscheinverkauf (im Z-Bon zu 0 %) als Einzweckgutschein mit diesem Satz buchen, NULL = nicht
    hellocash_gutschein_satz: Mapped[int | None] = mapped_column(Integer)
    # Migration 242: Mollie-Abrechnungen (Settlements) abrufen und buchen – Opt-in, Token nur Marker
    # (Schlüsselbund, utils/geheimnisse.py), Konto des Zahlungsdienstleisters, buchen ab Datum
    mollie_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    mollie_token: Mapped[str | None] = mapped_column(Text)
    mollie_konto_id: Mapped[int | None] = mapped_column(Integer)
    mollie_ab: Mapped[date | None] = mapped_column(Date)
    # Migration 243: SumUp-Auszahlungen – Opt-in, API-Schlüssel nur Marker (Schlüsselbund; SumUp kennt
    # keine Leserechte, der Schlüssel hat vollen Zugriff, RechnungsFee liest nur), Händlernummer gemerkt
    sumup_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    sumup_token: Mapped[str | None] = mapped_column(Text)
    sumup_konto_id: Mapped[int | None] = mapped_column(Integer)
    sumup_ab: Mapped[date | None] = mapped_column(Date)
    sumup_haendler: Mapped[str | None] = mapped_column(String(20))
    imap_host: Mapped[str | None] = mapped_column(String(200))
    imap_port: Mapped[int] = mapped_column(Integer, default=993, server_default="993", nullable=False)
    imap_ssl: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)   # SSL/TLS (993) statt STARTTLS (143)
    imap_user: Mapped[str | None] = mapped_column(String(200))
    imap_passwort: Mapped[str | None] = mapped_column(Text)
    imap_ordner: Mapped[str] = mapped_column(String(200), default="INBOX", server_default="INBOX", nullable=False)
    imap_beim_start: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #592: Abruf im Hintergrund alle N Minuten, solange die App läuft (0 = aus)
    imap_intervall_minuten: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Trust-on-First-Use analog SMTP (Issue #336) - eigener Fingerabdruck, IMAP-Server kann ein anderer sein
    imap_zertifikat_ignorieren: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    imap_zertifikat_fingerprint: Mapped[str | None] = mapped_column(String(64))
    # interner Abrufstand {"ordner", "uidvalidity", "uid"} - nur Mails danach werden geprüft
    imap_abruf_stand: Mapped[str | None] = mapped_column(Text)
    zugferd_anhaenge_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #530: Opt-in – erst dann gibt es beim Kunden „Öffentlicher Auftraggeber“ + Leitweg-ID
    oeffentliche_auftraggeber_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    unterschrift_bild: Mapped[str | None] = mapped_column(Text)           # base64-PNG
    unterschrift_auf_rechnung: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    standard_zahlungsziel: Mapped[int] = mapped_column(Integer, default=14, server_default="14")
    qr_zahlung_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    standard_skonto_prozent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    standard_skonto_tage: Mapped[int | None] = mapped_column(Integer)
    backup_extern_pfad_1:  Mapped[str | None] = mapped_column(Text)
    backup_extern_pfad_2:  Mapped[str | None] = mapped_column(Text)
    backup_extern_passwort: Mapped[str | None] = mapped_column(Text)
    backup_smb_benutzer:   Mapped[str | None] = mapped_column(Text)
    backup_smb_passwort:   Mapped[str | None] = mapped_column(Text)
    # Security-Audit F6: smtp_passwort, imap_passwort, backup_extern_passwort und
    # backup_smb_passwort enthalten nur noch einen Marker (Schlüsselbund bzw. verschlüsselt),
    # nie den Klartext – lesen/schreiben ausschließlich über utils/geheimnisse.py.

    @property
    def smtp_passwort_gesetzt(self) -> bool:
        return bool(self.smtp_passwort)

    @property
    def imap_passwort_gesetzt(self) -> bool:
        return bool(self.imap_passwort)

    @property
    def hellocash_token_gesetzt(self) -> bool:
        return bool(self.hellocash_token)

    @property
    def mollie_token_gesetzt(self) -> bool:
        return bool(self.mollie_token)

    @property
    def sumup_token_gesetzt(self) -> bool:
        return bool(self.sumup_token)

    @property
    def backup_extern_passwort_gesetzt(self) -> bool:
        return bool(self.backup_extern_passwort)

    @property
    def backup_smb_passwort_gesetzt(self) -> bool:
        return bool(self.backup_smb_passwort)

    # Nutzer bestätigt bewusst, dass Pfad 1/2 auf dem Systemlaufwerk liegt (z.B. ein per
    # Sync-Client wie Dropbox/Proton Drive extern gesicherter lokaler Ordner) - ohne diese
    # Bestätigung blockt _ist_systemlaufwerk() den Pfad beim Backup weiterhin (Issue #348).
    backup_extern_pfad_1_lokal_ok: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    backup_extern_pfad_2_lokal_ok: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Issue #442: so viele externe Backups je Zielordner behalten, ältere werden nach einem
    # erfolgreichen Backup gelöscht (lokal bleibt fest bei 5, siehe _backup_datenbank())
    backup_extern_anzahl: Mapped[int] = mapped_column(Integer, default=5, server_default="5", nullable=False)
    # DATEV-Konfiguration
    datev_beraternummer:   Mapped[str | None] = mapped_column(String(10))
    datev_mandantennummer: Mapped[str | None] = mapped_column(String(10))
    datev_konto_bar:       Mapped[str | None] = mapped_column(String(10))
    datev_konto_bank:      Mapped[str | None] = mapped_column(String(10))
    datev_konto_karte:     Mapped[str | None] = mapped_column(String(10))
    datev_konto_paypal:    Mapped[str | None] = mapped_column(String(10))
    # GuV / §141 AO Buchführungspflicht
    guv_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Kontenübersicht (Kategorien-Summenliste mit SKR03/04-Kontonummern)
    kontenuebersicht_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Bank CSV-Import
    bank_import_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    bank_import_manuell: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Datenübernahme per CSV
    datenmigration_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Dashboard-Konfiguration (JSON: widget_order, widget_visibility, quicklinks)
    dashboard_config: Mapped[str | None] = mapped_column(Text)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Konto(Base):
    """Bankkonten und Zahlungsdienstleister des Unternehmens."""
    __tablename__ = "konten"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    anbieter: Mapped[str] = mapped_column(String(100), nullable=False)       # Bank- oder Dienstleistername
    kontoart: Mapped[str] = mapped_column(String(30), default="bank", nullable=False)   # bank|zahlungsdienstleister|kasse (#647)
    iban: Mapped[str | None] = mapped_column(String(34))                     # nur für kontoart=bank
    bic: Mapped[str | None] = mapped_column(String(11))
    kennung: Mapped[str | None] = mapped_column(String(200))                 # PayPal-E-Mail, Stripe-ID etc.
    kontotyp: Mapped[str] = mapped_column(String(20), default="geschaeftlich", nullable=False)  # geschaeftlich|mischkonto
    ist_standard: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    datev_kontonummer: Mapped[str | None] = mapped_column(String(8))  # individuelles DATEV-Gegenkonto (z.B. 1200, 1210)
    # Issue #604: Name wie bei der Bank hinterlegt (Empfängerüberprüfung) – Empfänger im
    # QR-Code/E-Rechnung, wenn dieses Konto die Rechnungs-IBAN ist; leer = Firmenname bzw. Vor-/Nachname
    kontoinhaber: Mapped[str | None] = mapped_column(String(70))
    # Migration 226 (Issue #670): Stand zu Beginn des Stichtags (= Endstand des Vortags laut
    # Kontoauszug); Buchungen vor dem Stichtag zählen nicht in den Kontostand
    anfangsbestand: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    anfangsbestand_datum: Mapped[date | None] = mapped_column(Date)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    transaktionen: Mapped[list["BankTransaktion"]] = relationship(back_populates="konto")
    imports: Mapped[list["BankImport"]] = relationship(back_populates="konto")


# ---------------------------------------------------------------------------
# Kategorien & Buchungslogik
# ---------------------------------------------------------------------------

class Kategorie(Base):
    """Buchungskategorien mit SKR03/SKR04-Konten und EKS-Zuordnung."""
    __tablename__ = "kategorien"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    kontenart: Mapped[str] = mapped_column(String(20), nullable=False)  # Aufwand|Erlös|Privat|Anlage|Neutral (#564: erfolgsneutral, beide Seiten)
    konto_skr03: Mapped[str | None] = mapped_column(String(10))
    konto_skr04: Mapped[str | None] = mapped_column(String(10))
    konto_skr49: Mapped[str | None] = mapped_column(String(10))
    konto_skr03_default: Mapped[str | None] = mapped_column(String(10))
    konto_skr04_default: Mapped[str | None] = mapped_column(String(10))
    user_modified_skr03: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    user_modified_skr04: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")
    # Persistente Sonderfall-Kennung (Issue #375): Quelle der Wahrheit für Reverse-Charge-
    # Klassifizierung, unabhängig vom (per user_modified_skr03/04 änderbaren) SKR-Konto.
    # ig_erwerb|13b_abs1|13b_abs2|einfuhr_ust|NULL (normale Kategorie).
    ust_sonderfall: Mapped[str | None] = mapped_column(String(20))
    eks_kategorie: Mapped[str | None] = mapped_column(String(10))  # B9, A1 etc.
    euer_zeile: Mapped[int | None] = mapped_column(Integer)
    # Issue #567: Einnahmen dieser Erlös-Kategorie sind (bis zum Freibetrag) steuerfrei -
    # "3_26" Übungsleiter (§ 3 Nr. 26 EStG), "3_26a" Ehrenamtspauschale (§ 3 Nr. 26a EStG), NULL = nein.
    # Wirkt auf EÜR Zeile 78 (Abzug vom Gewinn) und Anlage S Zeile 57.
    steuerfrei_paragraf: Mapped[str | None] = mapped_column(String(10))
    # Migration 225: Pauschale ohne Beleg/Zahlungsfluss - homeoffice|verpflegung|km|NULL (seed.PAUSCHALEN).
    # Auswertungen erkennen Pauschalen hierüber, nie über den Kategorienamen.
    pauschale: Mapped[str | None] = mapped_column(String(20))
    vorsteuer_prozent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=100, nullable=False)
    # Issue #617: Voreinstellung für die Aufteilung von Ausgaben dieser Kategorie (z. B. Bewirtung:
    # 30 % auf „Bewirtungskosten (nicht abzugsfähig)“) - Eingangsrechnung und Journal füllen sie
    # vor. Zielkategorie NULL = Privatentnahme; ohne ForeignKey wie Rechnung.aufteilung_kategorie_id.
    aufteilung_prozent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    aufteilung_kategorie_id: Mapped[int | None] = mapped_column(Integer)
    ust_satz_standard: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0|7|19
    ist_system: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    beschreibung: Mapped[str | None] = mapped_column(Text)  # Beispiele / Verwendungshinweis
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    journaleintraege: Mapped[list["Journaleintrag"]] = relationship(back_populates="kategorie")
    rechnungen: Mapped[list["Rechnung"]] = relationship(back_populates="kategorie")
    transaktionen: Mapped[list["BankTransaktion"]] = relationship(back_populates="kategorie")


class ImportMappingVorlage(Base):
    """Gespeicherte Spaltenzuordnungen für CSV-Stammdatenimporte."""
    __tablename__ = "import_mapping_vorlagen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    typ: Mapped[str] = mapped_column(String(20), nullable=False)
    hat_header: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    mapping_json: Mapped[str] = mapped_column(Text, nullable=False)
    typ_erkennung_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Schnellbuchung(Base):
    """Wiederverwendbare Vorlage für häufige manuelle Journalbuchungen (Issue #256).

    Anders als Buchungsvorlagen (terminiert/automatisch) ist dies ein reiner
    Schnellzugriff im Journal: Kategorie, Zahlungsart und Buchungstext sind
    fest hinterlegt, nur Betrag und Datum werden beim Buchen noch eingegeben.
    """
    __tablename__ = "schnellbuchungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # Button-Beschriftung, z.B. "Tankquittung"
    art: Mapped[str] = mapped_column(String(10), nullable=False)  # Einnahme|Ausgabe
    kategorie_id: Mapped[int] = mapped_column(ForeignKey("kategorien.id"), nullable=False)
    zahlungsart: Mapped[str] = mapped_column(String(20), nullable=False)  # Bar|Karte|Bank|PayPal
    beschreibung: Mapped[str] = mapped_column(String(500), nullable=False)  # Buchungstext-Vorlage
    reihenfolge: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    kategorie: Mapped["Kategorie"] = relationship()


# ---------------------------------------------------------------------------
# Nummernkreise
# ---------------------------------------------------------------------------

class Nummernkreis(Base):
    """
    Konfigurierbare Nummernkreise für Belegnummern.
    Format-Vorlage: 'YY####' → '260001', 'YYYY-####' → '2026-0001', 'KB-YY####' → 'KB-260001'
    Y = Jahreszahl-Stelle, # = fortlaufende Nummer (Anzahl # = Stellen mit führenden Nullen).
    """
    __tablename__ = "nummernkreise"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bezeichnung: Mapped[str] = mapped_column(String(100), nullable=False)
    typ: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)  # journal, rechnung_ausgang, ...
    format: Mapped[str] = mapped_column(String(50), default="YY####", nullable=False)
    naechste_nr: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reset_jaehrlich: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    letztes_jahr: Mapped[int | None] = mapped_column(Integer)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


# ---------------------------------------------------------------------------
# Journal (GoBD-konform, unveränderbar)
# ---------------------------------------------------------------------------

class Journaleintrag(Base):
    """
    GoBD-konformes Journal.
    Einträge sind nach Erstellung unveränderbar (immutable=True).
    """
    __tablename__ = "journal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    datum: Mapped[date] = mapped_column(Date, nullable=False)
    belegnr: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    beschreibung: Mapped[str] = mapped_column(String(500), nullable=False)
    externe_belegnr: Mapped[str | None] = mapped_column(String(100))
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("kunden.id"))
    # Issue #566: Lieferant bei direkt gebuchten Ausgaben. Bewusst OHNE Datenbank-Fremdschlüssel:
    # versiegelte Zeilen sind unveränderlich, ein FK würde das Anonymisieren (Löschen) eines
    # Lieferanten blockieren bzw. ein ON DELETE SET NULL am GoBD-Trigger scheitern lassen.
    lieferant_id: Mapped[int | None] = mapped_column(Integer)
    # Issue #503: privater Teil einer §13b-Buchung - zeigt auf den betrieblichen Teil (beide werden
    # gemeinsam storniert/korrigiert). Ohne Fremdschlüssel, aus demselben Grund wie lieferant_id.
    privatanteil_zu_id: Mapped[int | None] = mapped_column(Integer)
    zahlungsart: Mapped[str] = mapped_column(String(20), nullable=False)  # Bar|Karte|Bank|PayPal
    art: Mapped[str] = mapped_column(String(10), nullable=False)  # Einnahme|Ausgabe
    netto_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ust_satz: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, nullable=False)
    ust_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    vorsteuer_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)  # abziehbarer Anteil (berücksichtigt vorsteuer_prozent der Kategorie, z.B. 70% Bewirtungskosten)
    brutto_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    vorsteuerabzug: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    steuerbefreiung_grund: Mapped[str | None] = mapped_column(String(100))  # z.B. "§19 UStG"
    rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"))
    beleg_id: Mapped[int | None] = mapped_column(ForeignKey("belege.id"))
    buchungsvorlage_id: Mapped[int | None] = mapped_column(ForeignKey("buchungsvorlagen.id"))
    konto_id: Mapped[int | None] = mapped_column(ForeignKey("konten.id", ondelete="SET NULL"))  # Bankkonto (für DATEV Gegenkonto per Konto)
    # Kontonummern-Snapshot (aus Kategorie zum Buchungszeitpunkt – unveränderbar)
    konto_skr03: Mapped[str | None] = mapped_column(String(10))
    konto_skr04: Mapped[str | None] = mapped_column(String(10))
    # USt-Gegenkonto (1776/1771 bei Einnahme, 1575/1570 bei Ausgabe in SKR03 etc.)
    konto_ust_skr03: Mapped[str | None] = mapped_column(String(10))
    konto_ust_skr04: Mapped[str | None] = mapped_column(String(10))
    # km-Pauschale (optional – für Fahrtkosten Privat-PKW)
    km_anzahl: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    # Innergemeinschaftlicher Erwerb §1a UStG: USt (KZ 89/93) + Vorsteuer (KZ 61) getrennt von KZ 66
    ist_ig_erwerb: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Reverse-Charge-Typ: ig_erwerb | 13b_abs1 | 13b_abs2 | NULL (normal)
    ust_sonderfall: Mapped[str | None] = mapped_column(String(20))
    # §25a Differenzbesteuerung: Brutto-Marge (VK − EK) für UStVA KZ 81/83
    marge_25a_brutto: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Verknuepft zusammengehoerige Buchungen (Original + Storno + ggf. Neubuchung einer
    # Korrektur) - zeigt auf die id der aeltesten Buchung der Kette (Original). Reine
    # Verknuepfungs-Metadaten, NICHT Teil der GoBD-Signatur (siehe utils/signatur.py).
    gruppe_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id"))
    # GoBD
    immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    signatur: Mapped[str | None] = mapped_column(String(64))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    erstellt_von: Mapped[str | None] = mapped_column(String(100))

    kategorie: Mapped["Kategorie | None"] = relationship(back_populates="journaleintraege")
    kunde: Mapped["Kunde | None"] = relationship()
    konto: Mapped["Konto | None"] = relationship(viewonly=True)  # nur Anzeige (Kontoname im Journal)
    # Issue #566: nur lesend, ohne DB-Fremdschlüssel (siehe lieferant_id)
    lieferant: Mapped["Lieferant | None"] = relationship(
        primaryjoin="foreign(Journaleintrag.lieferant_id) == Lieferant.id", viewonly=True,
    )
    rechnung: Mapped["Rechnung | None"] = relationship(back_populates="journaleintraege")
    beleg: Mapped["Beleg | None"] = relationship(foreign_keys=[beleg_id])
    # Issue #568 Stufe 2: alle Belege der Buchung (beleg_id bleibt der erste/Hauptbeleg)
    anhaenge: Mapped[list["JournalAnhang"]] = relationship(
        back_populates="journaleintrag", order_by="JournalAnhang.id",
    )


class JournalAnhang(Base):
    """Issue #568 Stufe 2: mehrere Belege je Journalbuchung (z. B. Vertrag + Monatsabrechnung).
    Nur im Korrekturfenster änderbar; bei festgeschriebener Buchung verhindert der Trigger
    protect_journal_anhaenge_delete das Entfernen (GoBD)."""
    __tablename__ = "journal_anhaenge"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"), nullable=False, index=True)
    beleg_id: Mapped[int] = mapped_column(ForeignKey("belege.id"), nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    journaleintrag: Mapped["Journaleintrag"] = relationship(back_populates="anhaenge")
    beleg: Mapped["Beleg"] = relationship()


class Tagesabschluss(Base):
    """Journal-Tagesabschluss (GoBD-konform, unveränderbar)."""
    __tablename__ = "tagesabschluesse"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    datum: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    uhrzeit: Mapped[str] = mapped_column(String(8), nullable=False)  # HH:MM:SS
    anfangsbestand: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    einnahmen_bar: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    ausgaben_bar: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    soll_endbestand: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ist_endbestand: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    differenz: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    differenz_begruendung: Mapped[str | None] = mapped_column(Text)
    differenz_buchungsart: Mapped[str | None] = mapped_column(String(30))  # Privatentnahme|Aufwand|Protokoll
    zaehlung_json: Mapped[str | None] = mapped_column(Text)  # JSON: Münzen/Scheine
    kassenbewegungen_anzahl: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    benutzer: Mapped[str | None] = mapped_column(String(100))
    immutable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    signatur: Mapped[str | None] = mapped_column(String(64))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AenderungsProtokoll(Base):
    """GoBD-Nachweis für nachträgliche Software-Eingriffe (Migrationen) auf bereits
    versiegelte (immutable) Zeilen in journal/vorsteuer_ansprueche/tagesabschluesse.

    Deckt NICHT normale Nutzerkorrekturen ab - die laufen über den Storno-Weg und sind
    dadurch bereits selbsterklärend im Journal sichtbar. Diese Tabelle dokumentiert nur
    den selteneren Fall, dass eine künftige Datenfix-Migration ein Feld auf einer
    bereits signierten Zeile ändert (Issue #385) - als Nachweis gegenüber einer
    Betriebsprüfung, dass es sich um einen dokumentierten Software-Fix handelt und nicht
    um eine nachträgliche Manipulation.
    """
    __tablename__ = "aenderungsprotokoll"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tabelle: Mapped[str] = mapped_column(String(50), nullable=False)
    datensatz_id: Mapped[int] = mapped_column(Integer, nullable=False)
    feld: Mapped[str] = mapped_column(String(100), nullable=False)
    alter_wert: Mapped[str | None] = mapped_column(Text)
    neuer_wert: Mapped[str | None] = mapped_column(Text)
    migration_version: Mapped[int] = mapped_column(Integer, nullable=False)
    grund: Mapped[str] = mapped_column(String(500), nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DokumentVerlauf(Base):
    """Issue #596: was wann mit einem Dokument passiert ist (gedruckt/PDF erzeugt, per SMTP
    gesendet, an Thunderbird/Mailprogramm übergeben, Mahnung versendet). Nur Anhängen, nie
    ändern. kunde_id/lieferant_id als Stand zum Zeitpunkt des Ereignisses, damit der Verlauf
    im Kunden-/Lieferantenstamm auch Mahnungen (mehrere Rechnungen) zeigt. Bewusst ohne FK auf
    kunden/lieferanten (Anonymisieren leert nur empfaenger/betreff, siehe utils/dokument_verlauf)."""
    __tablename__ = "dokument_verlauf"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id", ondelete="CASCADE"), index=True)
    mahnung_id: Mapped[int | None] = mapped_column(Integer, index=True)
    kunde_id: Mapped[int | None] = mapped_column(Integer, index=True)
    lieferant_id: Mapped[int | None] = mapped_column(Integer, index=True)
    # gedruckt | pdf | mail_gesendet | mail_uebergeben | mahnung_gesendet | mahnung_uebergeben | ausgegeben
    art: Mapped[str] = mapped_column(String(30), nullable=False)
    # druck | smtp | thunderbird | mailprogramm | unbekannt
    kanal: Mapped[str] = mapped_column(String(20), nullable=False, default="unbekannt")
    kopie: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    empfaenger: Mapped[str | None] = mapped_column(String(500))
    betreff: Mapped[str | None] = mapped_column(String(500))

    rechnung: Mapped["Rechnung | None"] = relationship(back_populates="verlauf")


# ---------------------------------------------------------------------------
# Kunden & Lieferanten
# ---------------------------------------------------------------------------

class Kunde(Base):
    """Kundenstammdaten."""
    __tablename__ = "kunden"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    firmenname: Mapped[str | None] = mapped_column(String(200))
    # Issue #440: herr | frau | divers | NULL – für {anrede}/{sehr_geehrte} im Anrede-Satz
    anrede: Mapped[str | None] = mapped_column(String(10))
    # Issue #440: eigene Anrede nur für diesen Kunden, überschreibt den globalen Satz
    anrede_individuell: Mapped[str | None] = mapped_column(String(200))
    adresszusatz: Mapped[str | None] = mapped_column(String(200))  # Issue #720: Zeile unter dem Namen im Adressfeld
    vorname: Mapped[str | None] = mapped_column(String(100))
    nachname: Mapped[str | None] = mapped_column(String(100))
    strasse: Mapped[str | None] = mapped_column(String(200))
    hausnummer: Mapped[str | None] = mapped_column(String(20))
    plz: Mapped[str | None] = mapped_column(String(10))
    ort: Mapped[str | None] = mapped_column(String(100))
    land: Mapped[str] = mapped_column(String(2), default="DE", nullable=False)
    ust_idnr: Mapped[str | None] = mapped_column(String(20))
    ust_idnr_validiert: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    ust_idnr_validierung_datum: Mapped[date | None] = mapped_column(Date)
    # Steuer-/Unternehmens-ID für Drittland-Kunden (z.B. Schweizer UID CHE-xxx.xxx.xxx MWST) -
    # bewusst getrennt von ust_idnr, das für die EU-USt-IdNr. reserviert bleibt (Issue #315)
    steuernummer_ausland: Mapped[str | None] = mapped_column(String(50))
    # Migration 221: Kunde schuldet die Steuer nach § 13b Abs. 5 UStG (Bescheinigung USt 1 TG, gültig bis)
    rc_inland: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    rc_inland_gueltig_bis: Mapped[date | None] = mapped_column(Date)
    email: Mapped[str | None] = mapped_column(String(200))
    email_cc: Mapped[str | None] = mapped_column(String(500))  # Issue #720: weitere Adressen, kommagetrennt (CC beim Versand)
    telefon: Mapped[str | None] = mapped_column(String(50))
    mobil: Mapped[str | None] = mapped_column(String(50))  # Migration 217
    webseite: Mapped[str | None] = mapped_column(String(200))  # Issue #630
    # Vereins-spezifisch (Issue #14)
    ist_verein: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    ist_gemeinnuetzig: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    bescheinigung_paragraph: Mapped[str | None] = mapped_column(String(50))  # §4 Nr. 21 UStG
    bescheinigung_nummer: Mapped[str | None] = mapped_column(String(100))
    bescheinigung_behoerde: Mapped[str | None] = mapped_column(String(200))
    bescheinigung_gueltig_bis: Mapped[date | None] = mapped_column(Date)
    kundennummer: Mapped[str | None] = mapped_column(String(50))
    debitor_nr: Mapped[str | None] = mapped_column(String(20), unique=True)
    z_hd: Mapped[str | None] = mapped_column(String(200))
    notizen: Mapped[str | None] = mapped_column(Text)
    # Migration 222: Werte der Formularfelder ({schluessel: wert}, Definition in formularfelder)
    zusatzfelder: Mapped[dict | None] = mapped_column(JSON)
    zugferd_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #530: öffentlicher Auftraggeber → Rechnung ist die XRechnung-XML (PDF nur Sichtkopie)
    oeffentlicher_auftraggeber: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    leitweg_id: Mapped[str | None] = mapped_column(String(50))
    skonto_prozent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    skonto_tage: Mapped[int | None] = mapped_column(Integer)
    # Issue #633: eigenes Zahlungsziel in Tagen (0 = sofort fällig), NULL = Unternehmens-Standard
    zahlungsziel_tage: Mapped[int | None] = mapped_column(Integer)
    mahnung_gesperrt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    mahnung_warnung: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    mahnsperre_bis: Mapped[date | None] = mapped_column(Date)
    mahnsperre_grund: Mapped[str | None] = mapped_column(String(500))
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    rechnungen: Mapped[list["Rechnung"]] = relationship(back_populates="kunde")
    lieferadressen: Mapped[list["KundeLieferadresse"]] = relationship(
        back_populates="kunde", cascade="all, delete-orphan", order_by="KundeLieferadresse.id"
    )
    dokumente: Mapped[list["KundeBeleg"]] = relationship(
        back_populates="kunde", cascade="all, delete-orphan", order_by="KundeBeleg.id"
    )


class KundeBeleg(Base):
    """Dokument am Kundenstammsatz (Vertrag, Bescheinigung, Dokumentation …)."""
    __tablename__ = "kunden_belege"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kunde_id: Mapped[int] = mapped_column(ForeignKey("kunden.id", ondelete="CASCADE"), nullable=False)
    beleg_id: Mapped[int] = mapped_column(ForeignKey("belege.id", ondelete="CASCADE"), nullable=False)
    bezeichnung: Mapped[str | None] = mapped_column(String(200))
    loeschdatum: Mapped[date | None] = mapped_column(Date)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    kunde: Mapped["Kunde"] = relationship(back_populates="dokumente")
    beleg: Mapped["Beleg"] = relationship()


class RechnungZugferdAnhang(Base):
    """Rechnungsbegleitendes Dokument (z.B. Stundennachweis, Vertrag), das als
    AdditionalReferencedDocument in die ZUGFeRD-PDF/A-3 eingebettet wird (Issue #383).
    Nur bei ist_entwurf=True änderbar - danach eingefroren, analog zu original_pdf_pfad,
    damit eine einmal versendete Rechnung reproduzierbar identisch bleibt."""
    __tablename__ = "rechnung_zugferd_anhaenge"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rechnung_id: Mapped[int] = mapped_column(ForeignKey("rechnungen.id", ondelete="CASCADE"), nullable=False)
    beleg_id: Mapped[int] = mapped_column(ForeignKey("belege.id", ondelete="CASCADE"), nullable=False)
    bezeichnung: Mapped[str | None] = mapped_column(String(200))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    rechnung: Mapped["Rechnung"] = relationship(back_populates="zugferd_anhaenge")
    beleg: Mapped["Beleg"] = relationship()


class KundeLieferadresse(Base):
    """Separate Lieferadressen eines Kunden (abweichend von Rechnungsadresse)."""
    __tablename__ = "kunden_lieferadressen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kunde_id: Mapped[int] = mapped_column(ForeignKey("kunden.id"), nullable=False)
    bezeichnung: Mapped[str | None] = mapped_column(String(100))   # z.B. „Lager Nord", „Filiale Berlin"
    # Issue #495: abweichender Name/Firma im Adressfeld – leer = Name/Firma aus den Kundenstammdaten
    name: Mapped[str | None] = mapped_column(String(200))
    z_hd: Mapped[str | None] = mapped_column(String(200))
    strasse: Mapped[str | None] = mapped_column(String(200))
    hausnummer: Mapped[str | None] = mapped_column(String(20))
    plz: Mapped[str | None] = mapped_column(String(10))
    ort: Mapped[str | None] = mapped_column(String(100))
    land: Mapped[str] = mapped_column(String(2), default="DE", nullable=False)
    email: Mapped[str | None] = mapped_column(String(200))  # Issue #495: eigene Mailadresse je Adresse
    ist_standard: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    kunde: Mapped["Kunde"] = relationship(back_populates="lieferadressen")


class Lieferant(Base):
    """Lieferantenstammdaten."""
    __tablename__ = "lieferanten"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    firmenname: Mapped[str] = mapped_column(String(200), nullable=False)
    vorname: Mapped[str | None] = mapped_column(String(100))
    nachname: Mapped[str | None] = mapped_column(String(100))
    strasse: Mapped[str | None] = mapped_column(String(200))
    hausnummer: Mapped[str | None] = mapped_column(String(20))
    plz: Mapped[str | None] = mapped_column(String(10))
    ort: Mapped[str | None] = mapped_column(String(100))
    land: Mapped[str] = mapped_column(String(2), default="DE", nullable=False)
    ust_idnr: Mapped[str | None] = mapped_column(String(20))
    ust_idnr_validiert: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    ust_idnr_validierung_datum: Mapped[date | None] = mapped_column(Date)
    email: Mapped[str | None] = mapped_column(String(200))
    telefon: Mapped[str | None] = mapped_column(String(50))
    mobil: Mapped[str | None] = mapped_column(String(50))  # Migration 217
    webseite: Mapped[str | None] = mapped_column(String(200))  # Issue #630
    lieferantennummer: Mapped[str | None] = mapped_column(String(50))
    kreditor_nr: Mapped[str | None] = mapped_column(String(20), unique=True)
    z_hd: Mapped[str | None] = mapped_column(String(200))
    notizen: Mapped[str | None] = mapped_column(Text)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    rechnungen: Mapped[list["Rechnung"]] = relationship(back_populates="lieferant")
    artikel: Mapped[list["Artikel"]] = relationship(back_populates="lieferant")


# ---------------------------------------------------------------------------
# Artikelstamm
# ---------------------------------------------------------------------------

class ArtikelGruppe(Base):
    """Warengruppen / Servicegruppen / Fremdleistungsgruppen."""
    __tablename__ = "artikel_gruppen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    typ: Mapped[str] = mapped_column(String(20), nullable=False)   # artikel|dienstleistung|fremdleistung
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    artikel: Mapped[list["Artikel"]] = relationship(back_populates="gruppe_obj")

    __table_args__ = (UniqueConstraint("typ", "name", name="uix_artikel_gruppen_typ_name"),)


class Artikel(Base):
    """Artikel- und Dienstleistungsstammdaten."""
    __tablename__ = "artikel"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artikelnummer: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    typ: Mapped[str] = mapped_column(String(20), nullable=False)  # artikel|dienstleistung|fremdleistung
    bezeichnung: Mapped[str] = mapped_column(String(200), nullable=False)
    einheit: Mapped[str] = mapped_column(String(50), nullable=False, default="Stück")
    steuersatz: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=19)
    # 4 statt 2 Nachkommastellen: ist vk_eingabe="netto", ist vk_brutto der abgeleitete Wert und
    # darf nicht auf den Cent gerundet werden - sonst weicht eine Brutto-Rechnung mit diesem
    # Artikel von einer Netto-Rechnung mit demselben Artikel ab (Issue #332/#344, analog vk_netto).
    vk_brutto: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    vk_netto: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)  # aus vk_brutto abgeleitet, nicht auf Cent gerundet (Issue #332)
    vk_eingabe: Mapped[str] = mapped_column(String(10), nullable=False, default="brutto", server_default="brutto")  # netto|brutto - welcher der beiden Preise die eingegebene Wahrheit ist, der andere wird daraus abgeleitet
    ek_netto: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ek_brutto: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    lieferant_id: Mapped[int | None] = mapped_column(ForeignKey("lieferanten.id"))
    lieferanten_artikelnr: Mapped[str | None] = mapped_column(String(100))
    hersteller: Mapped[str | None] = mapped_column(String(100))
    artikelcode: Mapped[str | None] = mapped_column(String(100))
    # Migration 239: EAN/GTIN (nur Ziffern, höchstens 14, je Artikel eindeutig – wie in helloCash)
    ean: Mapped[str | None] = mapped_column(String(40))
    beschreibung: Mapped[str | None] = mapped_column(Text)
    gruppe_id: Mapped[int | None] = mapped_column(ForeignKey("artikel_gruppen.id"))
    # Migration 231 (Issue #678): Erlös-Kategorie, mit der eine Rechnungsposition dieses Artikels
    # vorbelegt wird; leer = automatisch
    erloes_kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    differenzbesteuerung: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Lagerführung-Light
    lager_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    bestand_aktuell: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=0, server_default="0", nullable=False)
    mindestbestand: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=0, server_default="0", nullable=False)
    minusbestand_erlaubt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)
    # Migration 222: Werte der Formularfelder ({schluessel: wert}, Bereich artikel bzw. dienstleistung)
    zusatzfelder: Mapped[dict | None] = mapped_column(JSON)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    lieferant: Mapped["Lieferant | None"] = relationship(back_populates="artikel")
    gruppe_obj: Mapped["ArtikelGruppe | None"] = relationship(back_populates="artikel")
    positionen: Mapped[list["Rechnungsposition"]] = relationship(back_populates="artikel")


class Lagerbewegung(Base):
    """Issue #505: jede durch ein Dokument ausgelöste Bestandsänderung – Storno bucht genau diese
    Bewegungen zurück, und Lieferschein/Rechnung sehen, was das Gegenstück schon abgebucht hat."""
    __tablename__ = "lagerbewegungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    artikel_id: Mapped[int] = mapped_column(ForeignKey("artikel.id", ondelete="CASCADE"), nullable=False)
    # Nullable, weil ein manueller Abzug ohne Rechnung gebucht wird (Artikel-Verlauf).
    rechnung_id: Mapped[int | None] = mapped_column(
        ForeignKey("rechnungen.id", ondelete="CASCADE"), nullable=True)
    menge: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)  # < 0 = Abgang, > 0 = Zugang
    art: Mapped[str] = mapped_column(String(20), nullable=False)            # abgang | storno | abzug_manuell
    kommentar: Mapped[str | None] = mapped_column(Text, nullable=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Formularfeld(Base):
    """Migration 222: zusätzliches Feld im Kunden- bzw. Artikelformular. Kommt aus der
    Branchenvorlage (herkunft = Schlüssel der Branche, beim Übernehmen kopiert) oder ist selbst
    angelegt (herkunft = "eigen"). Die Werte stehen in kunden/artikel.zusatzfelder unter `schluessel`."""
    __tablename__ = "formularfelder"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bereich: Mapped[str] = mapped_column(String(20), nullable=False)       # kunde | artikel | dienstleistung
    schluessel: Mapped[str] = mapped_column(String(60), nullable=False)
    bezeichnung: Mapped[str] = mapped_column(String(100), nullable=False)
    typ: Mapped[str] = mapped_column(String(10), nullable=False, default="text")  # text | zahl | datum | auswahl
    optionen: Mapped[list | None] = mapped_column(JSON)                    # nur bei auswahl
    pflicht: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    auf_rechnung: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    ausgeblendet: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    sortierung: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    herkunft: Mapped[str] = mapped_column(String(40), default="eigen", server_default="eigen", nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("bereich", "schluessel", name="uq_formularfeld_bereich_schluessel"),
    )


class ZahlungsdienstleisterAbrechnung(Base):
    """Migration 242: gebuchte Abrechnung eines Zahlungsdienstleisters (Mollie-Settlement, später
    SumUp). Je Abrechnung höchstens einmal gebucht: Gebühren als Ausgabe, Auszahlung als
    Geldtransit vom Konto des Zahlungsdienstleisters. journal_ids = JSON-Liste der Buchungen."""
    __tablename__ = "zahlungsdienstleister_abrechnungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    anbieter: Mapped[str] = mapped_column(String(20), nullable=False)
    abrechnung_id: Mapped[str] = mapped_column(String(60), nullable=False)
    referenz: Mapped[str | None] = mapped_column(String(60))
    datum: Mapped[date] = mapped_column(Date, nullable=False)
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gebuehren: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    journal_ids: Mapped[str | None] = mapped_column(Text)
    hinweise: Mapped[str | None] = mapped_column(Text)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("anbieter", "abrechnung_id", name="uq_zdl_abrechnung"),
    )


class HelloCashVerknuepfung(Base):
    """Issue #647: Datensatz in helloCash ↔ Datensatz in RechnungsFee (Grundlage für Stufe 2:
    Lagerabgang aus Bon-Positionen, Kunden am Bon). bereich artikel | dienstleistung (beide →
    artikel.id, eigene ID-Räume in helloCash) | kunde (→ kunden.id) | geparkt (geparkter Beleg →
    übernommener Rechnungs-Entwurf, rechnungen.id). Bewusst ohne ForeignKey, weil
    ziel_id je nach Bereich auf zwei Tabellen zeigt; Verknüpfungen auf gelöschte Ziele gelten als
    nicht vorhanden."""
    __tablename__ = "hellocash_verknuepfungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bereich: Mapped[str] = mapped_column(String(20), nullable=False)
    hellocash_id: Mapped[str] = mapped_column(String(40), nullable=False)
    ziel_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # Sichtbare Nummer in helloCash (Kunde: user_number). Die eigentliche Kundennummer vergibt
    # RechnungsFee, helloCash kann keine fremden Nummern übernehmen (Vorschlag 2, 2026-12-13).
    hellocash_nummer: Mapped[str | None] = mapped_column(String(40))
    # Migration 237: zuletzt abgeglichener Stand (JSON, nur Kunden). helloCash meldet keine
    # Änderungszeit – geänderte Felder erkennt der Abgleich am Vergleich beider Seiten mit diesem Stand
    abgleich_stand: Mapped[str | None] = mapped_column(Text)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("bereich", "hellocash_id", name="uq_hellocash_verknuepfung"),
    )


# Issue #647: helloCash-Kundennummer am Kunden lesbar (KundeResponse.hellocash_nr), nur Anzeige/Suche
Kunde.hellocash_nr = column_property(
    select(HelloCashVerknuepfung.hellocash_nummer)
    .where(HelloCashVerknuepfung.bereich == "kunde", HelloCashVerknuepfung.ziel_id == Kunde.id)
    .limit(1)
    .correlate_except(HelloCashVerknuepfung)
    .scalar_subquery()
)


# ---------------------------------------------------------------------------
# Belege (Dateianhänge an Rechnungen und Journaleinträge)
# ---------------------------------------------------------------------------

class PostfachEingang(Base):
    """Issue #451: aus dem Rechnungspostfach abgerufener PDF-/XML-Anhang, der auf die manuelle
    Übernahme wartet. Bleibt nach Übernahme/Verwerfen als Zeile erhalten (sha256 = Dublettenschutz
    beim nächsten Abruf), die Datei selbst wird beim Verwerfen gelöscht."""
    __tablename__ = "postfach_eingang"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    datei_pfad: Mapped[str | None] = mapped_column(String(500))      # relativ zu uploads/, NULL nach Verwerfen
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    dateigroesse: Mapped[int] = mapped_column(Integer, nullable=False)
    absender: Mapped[str | None] = mapped_column(String(300))
    betreff: Mapped[str | None] = mapped_column(String(500))
    mail_datum: Mapped[datetime | None] = mapped_column(DateTime)
    # Wiederfinden der Mail beim Übernehmen (dann erst wird sie verschoben): UID gilt nur solange
    # UIDVALIDITY des Ordners unverändert ist, sonst Suche per Message-ID
    mail_ordner: Mapped[str | None] = mapped_column(String(200))
    mail_uidvalidity: Mapped[str | None] = mapped_column(String(32))
    mail_uid: Mapped[str | None] = mapped_column(String(32))
    mail_message_id: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="offen", server_default="offen", nullable=False)  # offen|uebernommen|verworfen
    rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id", ondelete="SET NULL"))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Beleg(Base):
    """Dateianhang (PDF, Bild) – verknüpfbar mit Rechnungen und Journaleinträgen."""
    __tablename__ = "belege"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dateiname: Mapped[str] = mapped_column(String(500), nullable=False)         # relativer Pfad im uploads-Verzeichnis
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)     # Dateiname beim Upload
    mime_type: Mapped[str | None] = mapped_column(String(100))
    dateigroesse: Mapped[int | None] = mapped_column(Integer)                   # Bytes
    sha256: Mapped[str | None] = mapped_column(String(64))                      # GoBD: Unveränderlichkeit prüfbar
    hochgeladen_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    beleg_pdfa_pfad: Mapped[str | None] = mapped_column(String(500))            # rel. Pfad PDF/A-3-Version (GoBD-Archiv)


# ---------------------------------------------------------------------------
# Dokumentenpakete (Anhang-Gruppen für Angebote / Auftragsbestätigungen)
# ---------------------------------------------------------------------------

class DokumentenPaket(Base):
    """Wiederverwendbares Paket aus Dokumenten (AGB, DSE, Leistungsverzeichnis …)."""
    __tablename__ = "dokumentenpakete"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    beschreibung: Mapped[str | None] = mapped_column(Text)
    aktiv: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    dateien: Mapped[list["DokumentenPaketBeleg"]] = relationship(
        "DokumentenPaketBeleg", back_populates="paket",
        cascade="all, delete-orphan",
        # id als Zweitschlüssel: Altbestände können doppelte sort_order haben (Issue #524)
        order_by="[DokumentenPaketBeleg.sort_order, DokumentenPaketBeleg.id]"
    )


class DokumentenPaketBeleg(Base):
    """Eintrag eines Belegs in einem Dokumentenpaket."""
    __tablename__ = "dokumentenpaket_belege"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paket_id: Mapped[int] = mapped_column(Integer, ForeignKey("dokumentenpakete.id", ondelete="CASCADE"), nullable=False)
    beleg_id: Mapped[int] = mapped_column(Integer, ForeignKey("belege.id", ondelete="CASCADE"), nullable=False)
    bezeichnung: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    paket: Mapped["DokumentenPaket"] = relationship("DokumentenPaket", back_populates="dateien")
    beleg: Mapped["Beleg"] = relationship("Beleg")


# ---------------------------------------------------------------------------
# Rechnungen
# ---------------------------------------------------------------------------

class Rechnung(Base):
    """Eingangs- und Ausgangsrechnungen."""
    __tablename__ = "rechnungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    typ: Mapped[str] = mapped_column(String(20), nullable=False)  # eingang|ausgang
    rechnungsnummer: Mapped[str | None] = mapped_column(String(50))
    datum: Mapped[date] = mapped_column(Date, nullable=False)
    faellig_am: Mapped[date | None] = mapped_column(Date)
    # Partner
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("kunden.id"))
    lieferant_id: Mapped[int | None] = mapped_column(ForeignKey("lieferanten.id"))
    partner_freitext: Mapped[str | None] = mapped_column(String(200))  # Falls kein Stammdatensatz
    partner_strasse: Mapped[str | None] = mapped_column(String(200))
    partner_hausnummer: Mapped[str | None] = mapped_column(String(20))
    partner_plz: Mapped[str | None] = mapped_column(String(20))
    partner_ort: Mapped[str | None] = mapped_column(String(200))
    partner_land: Mapped[str | None] = mapped_column(String(2))
    # Kategorie
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    # Beträge (Summen, automatisch aus Positionen berechnet)
    netto_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    ust_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    brutto_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    # Zahlung (Zufluss-/Abfluss-Prinzip)
    bezahlt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    bezahlt_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    zahlungsstatus: Mapped[str] = mapped_column(String(20), default="offen", nullable=False)  # offen|teilweise|bezahlt
    zahlungsdatum: Mapped[date | None] = mapped_column(Date)
    konto_id: Mapped[int | None] = mapped_column(ForeignKey("konten.id"))
    # Vorsteuer (nur Eingangsrechnungen)
    vorsteuer_abzugsfaehig: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    vorsteuer_prozent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=100, nullable=False)
    vorsteuer_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    # EU / International
    land: Mapped[str] = mapped_column(String(2), default="DE", nullable=False)
    ist_eu_lieferung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ist_eu_erwerb: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Steuerbefreiung
    steuerbefreiung_grund: Mapped[str | None] = mapped_column(String(100))
    # Reverse Charge
    ist_reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Drittland-Dienstleistung (§3a Abs. 2 UStG) - z.B. Schweiz, GB, USA (Issue #315)
    ist_drittland_leistung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Migration 221: Reverse Charge im Inland (§ 13b Abs. 5 UStG) - Kunde schuldet die Steuer, UStVA KZ 60
    ist_rc_inland: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Ausfuhrlieferung - Warenlieferung ins Drittland (§4 Nr. 1a i.V.m. §6 UStG, Issue #323)
    ist_ausfuhrlieferung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Dateianhang
    datei_pfad: Mapped[str | None] = mapped_column(String(500))
    datei_name: Mapped[str | None] = mapped_column(String(200))
    beleg_id: Mapped[int | None] = mapped_column(ForeignKey("belege.id"))
    notizen: Mapped[str | None] = mapped_column(Text)
    externe_belegnr: Mapped[str | None] = mapped_column(String(100))  # Lieferanten-Rechnungsnr. (nur Eingang)
    import_quelle: Mapped[str | None] = mapped_column(String(30))  # z. B. papierkram; historisch, kein neues PDF/kein Versand (mahnbar seit Migration 196)
    kunden_bestellnummer: Mapped[str | None] = mapped_column(String(100))  # Bestellnummer des Kunden (nur Ausgang) -> ZUGFeRD BT-13
    bemerkung_erechnung: Mapped[str | None] = mapped_column(Text)  # eigene Bemerkung -> ZUGFeRD BT-22, Vorrang vor notizen (Issue #474)
    # Issue #492: steuerfreie Leistung nach § 4 UStG (Grund aus unternehmen.steuerbefreiung_4,
    # im absender_snapshot eingefroren) - Positionen 0 %, Pflichthinweis, ZUGFeRD-Kategorie E
    steuerfrei_4: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    # Issue #617 (vorher #503 „privatanteil_prozent“): Aufteilung einer Eingangsrechnung - beim
    # Bezahlen geht dieser Anteil jeder Buchung auf aufteilung_kategorie_id (NULL = Privatentnahme),
    # Steuersätze bleiben, Vorsteuer des Teils nach der Zielkategorie (Privat: keine; §13b: Steuer voll)
    aufteilung_prozent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # Bewusst ohne ForeignKey: ein zweiter Pfad nach kategorien machte Rechnung.kategorie mehrdeutig;
    # eine gelöschte Zielkategorie fällt beim Buchen auf Privatentnahme zurück.
    aufteilung_kategorie_id: Mapped[int | None] = mapped_column(Integer)
    leistung_von: Mapped[date | None] = mapped_column(Date)
    leistung_bis: Mapped[date | None] = mapped_column(Date)
    # Einleitungstext (überschreibt globalen Text aus unternehmen.einleitungstext/-typspezifisch)
    einleitungstext: Mapped[str | None] = mapped_column(Text)
    # Schlusstext (Issue #368) - analog einleitungstext, universelles Override unabhängig
    # vom Dokumenttyp (Typ-Unterscheidung passiert nur bei den Unternehmen-Standardwerten)
    schlusstext: Mapped[str | None] = mapped_column(Text)
    # Rabatt
    rabatt_prozent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False, server_default="0")
    rabatt_betrag: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # Berechnungsrichtung (Migration 139, Issue #332): "netto" = Netto-Einzelpreis ist der
    # Anker, USt wird einmal daraus berechnet; "brutto" = Brutto-Einzelpreis ist der Anker,
    # Netto wird einmal daraus zurückgerechnet. Legt fest, wie rechnungspositionen.netto
    # (Original-Einzelpreis vor Positionsrabatt) zu interpretieren ist.
    eingabemodus: Mapped[str] = mapped_column(String(10), default="netto", nullable=False, server_default="netto")
    # Skonto
    skonto_prozent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    skonto_tage: Mapped[int | None] = mapped_column(Integer)
    # GoBD
    ist_entwurf: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    storniert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ueberzahlung_anerkannt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mahnstufe_aktuell: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Migration 196: im Altsystem bereits verschickte Mahnstufe einer importierten/extern erstellten
    # Rechnung (0 = keine) und deren Datum - Untergrenze für mahnstufe_aktuell, Basis der Fälligkeit
    altsystem_mahnstufe: Mapped[int] = mapped_column(Integer, default=0, nullable=False, server_default="0")
    altsystem_gemahnt_am: Mapped[date | None] = mapped_column(Date, nullable=True)
    storno_grund: Mapped[str | None] = mapped_column(String(500))
    storno_datum: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Tag des Forderungsausfalls (zahlungsstatus "uneinbringlich", §17 Abs. 2 Nr. 1 UStG) - Monat
    # der Korrektur in ZM und UStVA KZ 41/21 (Issue #497, utils/zm_meldezeitraum.py)
    ausfall_datum: Mapped[date | None] = mapped_column(Date, nullable=True)
    storno_rechnungsnummer: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ausgegeben: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ausgegeben_am: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    original_pdf_pfad: Mapped[str | None] = mapped_column(String(500))
    # Issue #530: archivierte XRechnung-XML (Original bei öffentlichen Auftraggebern, GoBD)
    original_xml_pfad: Mapped[str | None] = mapped_column(String(500))
    # Issue #505: beim Finalisieren nach der neuen Lagerregel gebucht (Bewegungen in lagerbewegungen,
    # ggf. keine). False bei Altdokumenten – deren Abgang wird nach der alten Regel angenommen.
    lager_erfasst: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    absender_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Gutschrift / Lieferschein
    dokument_typ: Mapped[str] = mapped_column(String(20), default="Rechnung", nullable=False, server_default="Rechnung")
    gutschrift_zu_rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    lieferschein_zu_rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    lieferadresse_id: Mapped[int | None] = mapped_column(ForeignKey("kunden_lieferadressen.id"), nullable=True)
    # Issue #495: Adresse im Adressfeld (Empfänger bzw. Rechnungsadresse) – Filiale/Standort statt Kunde,
    # siehe utils/dokument_adressen.py (beim Lieferschein steht stattdessen die Lieferadresse im Adressfeld)
    empfaenger_adresse_id: Mapped[int | None] = mapped_column(ForeignKey("kunden_lieferadressen.id"), nullable=True)
    # Angebote
    angebot_status: Mapped[str | None] = mapped_column(String(20), default="offen")   # offen|akzeptiert|abgelehnt|abgelaufen
    gueltig_bis: Mapped[date | None] = mapped_column(Date)
    # Issue #701: Frist, für die der Ablauf schon verarbeitet ist - ein von Hand wieder geöffnetes
    # Angebot springt so nicht erneut um, eine neue Frist wird wieder geprüft
    angebot_ablauf_geprueft: Mapped[date | None] = mapped_column(Date)
    dokumentenpaket_id: Mapped[int | None] = mapped_column(ForeignKey("dokumentenpakete.id"), nullable=True)
    rechnung_zu_angebot_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    lieferschein_zu_angebot_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    # Proforma: gespeichert auf dem Angebot (welche Proforma daraus entstand) und auf der Proforma (welche Rechnung)
    proforma_zu_angebot_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    rechnung_zu_proforma_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    # Aufträge
    auftrag_status: Mapped[str | None] = mapped_column(String(20))  # offen|in_bearbeitung|abgeschlossen|storniert
    vorlage_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungsvorlagen.id", ondelete="SET NULL"), nullable=True)
    buchungsvorlage_id: Mapped[int | None] = mapped_column(ForeignKey("buchungsvorlagen.id", ondelete="SET NULL"), nullable=True)
    auftrag_zu_angebot_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)   # auf Angebot: welcher Auftrag entstand
    rechnung_zu_auftrag_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)  # auf Auftrag: welche Rechnung entstand
    lieferschein_zu_auftrag_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    proforma_zu_auftrag_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)

    # Ersatzrechnung (Issue #304): auf der stornierten Rechnung zeigt ersatzrechnung_id
    # vorwaerts auf die neue Rechnung; auf der neuen Rechnung zeigt ersatz_fuer_rechnung_id
    # zurueck auf die stornierte. Beide Felder sind reine Verknuepfungs-Metadaten.
    ersatzrechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    ersatz_fuer_rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)

    # Abschlagsrechnung-Verrechnung (Issue #419 Phase 2): sitzt auf der Abschlagsrechnung
    # (Quelle, zeitlich VOR dem Ziel) und zeigt vorwaerts auf die Schlussrechnung, in der sie
    # verrechnet wurde - bewusst umgekehrte Richtung zum sonst ueblichen Muster oben, weil hier
    # die Quelle zeitlich zuerst entsteht statt aus dem Ziel abgeleitet zu werden.
    verrechnet_in_rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)
    # Issue #597: auf der Abschlagsrechnung, aus welchem Angebot/Auftrag sie erstellt wurde
    # (mehrere Abschläge je Dokument möglich, daher auf der Abschlagsrechnung statt am Dokument)
    abschlag_zu_dokument_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"), nullable=True)

    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    kunde: Mapped["Kunde | None"] = relationship(back_populates="rechnungen")
    lieferant: Mapped["Lieferant | None"] = relationship(back_populates="rechnungen")
    kategorie: Mapped["Kategorie | None"] = relationship(back_populates="rechnungen")
    beleg: Mapped["Beleg | None"] = relationship(foreign_keys=[beleg_id])
    empfaenger_adresse: Mapped["KundeLieferadresse | None"] = relationship(foreign_keys=[empfaenger_adresse_id])
    lieferadresse: Mapped["KundeLieferadresse | None"] = relationship(foreign_keys=[lieferadresse_id])
    positionen: Mapped[list["Rechnungsposition"]] = relationship(
        back_populates="rechnung", cascade="all, delete-orphan",
        foreign_keys="Rechnungsposition.rechnung_id",
    )
    journaleintraege: Mapped[list["Journaleintrag"]] = relationship(back_populates="rechnung")
    vorsteuer_ansprueche: Mapped[list["VorsteuerAnspruch"]] = relationship(back_populates="rechnung")
    zugferd_anhaenge: Mapped[list["RechnungZugferdAnhang"]] = relationship(back_populates="rechnung", cascade="all, delete-orphan", order_by="RechnungZugferdAnhang.id")
    # Issue #596: Druck/Versand-Verlauf; selectin = ein Query für die ganze Rechnungsliste
    verlauf: Mapped[list["DokumentVerlauf"]] = relationship(
        back_populates="rechnung", cascade="all, delete-orphan", lazy="selectin",
        order_by="DokumentVerlauf.zeitpunkt",
    )


class Rechnungsposition(Base):
    """Einzelpositionen einer Rechnung (für Mischrechnungen mit verschiedenen Steuersätzen)."""
    __tablename__ = "rechnungspositionen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rechnung_id: Mapped[int] = mapped_column(ForeignKey("rechnungen.id", ondelete="CASCADE"), nullable=False)
    artikel_id: Mapped[int | None] = mapped_column(ForeignKey("artikel.id"))
    position_nr: Mapped[int] = mapped_column(Integer, nullable=False)
    beschreibung: Mapped[str] = mapped_column(String(500), nullable=False)
    menge: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=1, nullable=False)
    einheit: Mapped[str] = mapped_column(String(20), default="Stück", nullable=False)
    netto: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    rabatt_prozent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False, server_default="0")
    # Issue #713: Rabatt in € auf die ganze Position (in der Eingaberichtung des Dokuments,
    # netto oder brutto); gesetzt hat er Vorrang vor rabatt_prozent
    rabatt_betrag: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ust_satz: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, nullable=False)
    ust_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    brutto: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    differenzbesteuerung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ek_netto_25a: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # EK-Preis zum Zeitpunkt der Rechnung
    ust_satz_25a: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))   # nominaler USt-Satz (19/7) für Margensteuer

    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    # Issue #419 Phase 2: markiert automatisch aus einer Abschlagsrechnung generierte
    # Abzugszeilen in einer Schlussrechnung (negierte Menge/Betraege, analog zur Gutschrift-
    # Positions-Kopie). Verhindert, dass der generische Positions-Editor eine solche Zeile
    # unbemerkt loescht/aendert, ohne dass die Abschlagsrechnung davon erfaehrt.
    abschlag_rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"))
    # Issue #594: Leistungsdatum der einzelnen Position (Sammelrechnung); leer = Leistungsdatum
    # bzw. -zeitraum der Rechnung
    leistungsdatum: Mapped[date | None] = mapped_column(Date)
    # Migration 222: beim Finalisieren eingefrorene Formularfelder des Artikels, die auf die Rechnung
    # gehören ([{"bezeichnung", "wert"}], GoBD). NULL = nicht eingefroren (Entwurf oder Altbestand)
    zusatzfelder: Mapped[list | None] = mapped_column(JSON)

    rechnung: Mapped["Rechnung"] = relationship(back_populates="positionen", foreign_keys=[rechnung_id])
    abschlag_rechnung: Mapped["Rechnung | None"] = relationship(foreign_keys=[abschlag_rechnung_id])
    artikel: Mapped["Artikel | None"] = relationship(back_populates="positionen")

    __table_args__ = (
        UniqueConstraint("rechnung_id", "position_nr", name="uq_rechnung_position"),
    )


class VorsteuerAnspruch(Base):
    """
    Vorsteuer-Anspruch nach Soll-Prinzip (§15 UStG) - GoBD-unveränderbar.

    Vorsteuer ist rechtlich bereits mit Rechnungseingang (Leistungsbezug + ordnungsgemäße
    Rechnung) abzugsfähig, unabhängig vom Zahlungsdatum und unabhängig davon, ob das eigene
    Unternehmen für seine Ausgangsumsätze Ist- oder Soll-versteuert (§20 UStG betrifft nur die
    eigene USt-Schuld, nicht den Vorsteuerabzug). journal.vorsteuer_betrag bleibt davon getrennt
    und weiterhin zahlungsdatumsbasiert - das ist für EÜR (Zufluss-/Abflussprinzip §11 EStG) und
    DATEV korrekt und wird durch diese Tabelle nicht berührt (Issue #338).

    'datum' wird bei Finalisierung der Eingangsrechnung aus rechnung.datum eingefroren (Snapshot,
    analog rechnung.absender_snapshot) - eine spätere Änderung der Kategorie/vorsteuer_prozent
    darf eine bereits gemeldete Periode nicht rückwirkend verändern.

    typ='anspruch': ursprünglicher Vorsteuer-Anspruch bei Finalisierung.
    typ='korrektur': Storno-Gegenbuchung, datiert auf den Tag des Stornos (nicht rechnung.datum) -
    §17 Abs. 1 Satz 2 UStG verlangt Berichtigung im Voranmeldungszeitraum der Änderung, nicht
    rückwirkend (analog zur Journal-Storno-Konvention in storno_rechnung()).
    """
    __tablename__ = "vorsteuer_ansprueche"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rechnung_id: Mapped[int] = mapped_column(ForeignKey("rechnungen.id"), nullable=False)
    datum: Mapped[date] = mapped_column(Date, nullable=False)
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    # Kontonummern-Snapshot (aus Kategorie zum Zeitpunkt der Finalisierung - unveränderbar)
    konto_skr03: Mapped[str | None] = mapped_column(String(10))
    konto_skr04: Mapped[str | None] = mapped_column(String(10))
    konto_ust_skr03: Mapped[str | None] = mapped_column(String(10))
    konto_ust_skr04: Mapped[str | None] = mapped_column(String(10))
    netto_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ust_satz: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, nullable=False)
    ust_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    vorsteuer_betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    ust_sonderfall: Mapped[str | None] = mapped_column(String(20))  # ig_erwerb|13b_abs1|13b_abs2|einfuhr_ust|NULL
    typ: Mapped[str] = mapped_column(String(20), nullable=False)  # anspruch|korrektur
    bezug_id: Mapped[int | None] = mapped_column(ForeignKey("vorsteuer_ansprueche.id"))  # bei typ=korrektur: Original
    korrektur_grund: Mapped[str | None] = mapped_column(String(500))
    immutable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    signatur: Mapped[str | None] = mapped_column(String(64))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    rechnung: Mapped["Rechnung"] = relationship(back_populates="vorsteuer_ansprueche")
    kategorie: Mapped["Kategorie | None"] = relationship()


# ---------------------------------------------------------------------------
# Wiederkehrende Ausgangsrechnungen
# ---------------------------------------------------------------------------

class Rechnungsvorlage(Base):
    """Vorlage für wiederkehrende Ausgangsrechnungen (Abo-Modell)."""
    __tablename__ = "rechnungsvorlagen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bezeichnung: Mapped[str] = mapped_column(String(200), nullable=False)
    intervall: Mapped[str] = mapped_column(String(20), nullable=False)  # taeglich|woechentlich|alle4wochen|monatlich|quartalsweise|jaehrlich
    naechstes_datum: Mapped[date] = mapped_column(Date, nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    beendet: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("kunden.id", ondelete="SET NULL"))
    zahlungsziel_tage: Mapped[int | None] = mapped_column(Integer)  # NULL = Unternehmens-Standard
    notizen: Mapped[str | None] = mapped_column(Text)
    positionen_json: Mapped[str] = mapped_column(Text, nullable=False, server_default="[]")
    # Issue #710: wie rechnungen.eingabemodus (#332) - Bedeutung von "netto" je Position
    # (netto = Einzelpreis ohne, brutto = mit USt); wird an den erzeugten Entwurf weitergegeben
    eingabemodus: Mapped[str] = mapped_column(String(10), default="netto", nullable=False, server_default="netto")
    letzte_erstellung: Mapped[date | None] = mapped_column(Date)
    erstellte_rechnungen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    auftrag_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id", ondelete="SET NULL"))
    beleg_id: Mapped[int | None] = mapped_column(ForeignKey("belege.id", ondelete="SET NULL"))

    kunde: Mapped["Kunde | None"] = relationship(foreign_keys=[kunde_id])
    auftrag: Mapped["Rechnung | None"] = relationship(foreign_keys=[auftrag_id])
    beleg: Mapped["Beleg | None"] = relationship(foreign_keys=[beleg_id])


class Anlagegut(Base):
    """Wirtschaftsgut im Anlagevermögen (Anlage AVEÜR – Abschreibungsplan)."""
    __tablename__ = "anlageverzeichnis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bezeichnung: Mapped[str] = mapped_column(String(200), nullable=False)
    typ: Mapped[str] = mapped_column(String(20), default="sonstig", nullable=False)  # kfz | edv | sonstig
    kaufdatum: Mapped[date] = mapped_column(Date, nullable=False)
    kaufpreis_netto: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    nutzungsdauer_jahre: Mapped[int] = mapped_column(Integer, nullable=False)
    afa_methode: Mapped[str] = mapped_column(String(20), default="linear", nullable=False)
    # Issue #578: voller Abzug im Anschaffungsjahr (BMF-Schreiben Computerhardware/Software,
    # Nutzungsdauer 1 Jahr) statt monatsgenauer Verteilung - nur EDV mit ND 1, bewusst Opt-in
    afa_sofort: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    kennzeichen: Mapped[str | None] = mapped_column(String(20))          # KFZ
    privat_anteil_prozent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, nullable=False)
    verkauft_am: Mapped[date | None] = mapped_column(Date)
    notizen: Mapped[str | None] = mapped_column(Text)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Issue #607: Buchung (Anlage-Kategorie), aus der das Gut eingetragen wurde - Hinweis
    # „nicht im Anlagenverzeichnis“ in Cockpit/EÜR erkennt eingetragene Käufe darüber
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Buchungsvorlage(Base):
    """Vorlage für wiederkehrende Journal-Buchungen (Miete, Leasing, Abonnements)."""
    __tablename__ = "buchungsvorlagen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bezeichnung: Mapped[str] = mapped_column(String(200), nullable=False)
    lieferant_id: Mapped[int | None] = mapped_column(ForeignKey("lieferanten.id", ondelete="SET NULL"))
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id", ondelete="SET NULL"))
    konto_id: Mapped[int | None] = mapped_column(ForeignKey("konten.id", ondelete="SET NULL"))
    # Issue #566: Zahlungsart der Buchung (bisher fest Bank) und Kunde bei Einnahme-Vorlagen
    zahlungsart: Mapped[str] = mapped_column(String(20), default="Bank", server_default="Bank", nullable=False)
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("kunden.id", ondelete="SET NULL"))
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ist_brutto: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ust_satz: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0, nullable=False)
    intervall: Mapped[str] = mapped_column(String(20), nullable=False)  # taeglich|alle4wochen|woechentlich|monatlich|quartalsweise|jaehrlich
    naechstes_datum: Mapped[date] = mapped_column(Date, nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    modus: Mapped[str] = mapped_column(String(20), default="direkt", nullable=False)  # direkt|beleg
    art: Mapped[str] = mapped_column(String(20), default="Ausgabe", server_default="Ausgabe", nullable=False)  # Einnahme|Ausgabe
    notizen: Mapped[str | None] = mapped_column(Text)
    beleg_id: Mapped[int | None] = mapped_column(ForeignKey("belege.id", ondelete="SET NULL"))
    letzte_buchung: Mapped[date | None] = mapped_column(Date)
    erstellte_buchungen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    lieferant: Mapped["Lieferant | None"] = relationship(foreign_keys=[lieferant_id])
    kategorie: Mapped["Kategorie | None"] = relationship(foreign_keys=[kategorie_id])
    konto: Mapped["Konto | None"] = relationship(foreign_keys=[konto_id])
    kunde: Mapped["Kunde | None"] = relationship(foreign_keys=[kunde_id])
    beleg: Mapped["Beleg | None"] = relationship(foreign_keys=[beleg_id])


# ---------------------------------------------------------------------------
# Bank-Integration
# ---------------------------------------------------------------------------

class BankTemplate(Base):
    """CSV-Import-Vorlagen für verschiedene Banken."""
    __tablename__ = "bank_templates"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)  # z.B. "sparkasse-lzo-mt940"
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    bank: Mapped[str] = mapped_column(String(100), nullable=False)
    format: Mapped[str] = mapped_column(String(20), nullable=False)  # MT940|CAMT|Standard
    delimiter: Mapped[str] = mapped_column(String(5), default=";", nullable=False)
    encoding: Mapped[str] = mapped_column(String(20), default="UTF-8", nullable=False)
    decimal_separator: Mapped[str] = mapped_column(String(1), default=",", nullable=False)
    date_format: Mapped[str] = mapped_column(String(20), default="DD.MM.YYYY", nullable=False)
    skip_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    column_mapping: Mapped[str] = mapped_column(Text, nullable=False)  # JSON
    ist_system: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    autor: Mapped[str | None] = mapped_column(String(100))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    imports: Mapped[list["BankImport"]] = relationship(back_populates="template")


class BankImport(Base):
    """Protokoll jedes CSV-Imports."""
    __tablename__ = "bank_imports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    konto_id: Mapped[int] = mapped_column(ForeignKey("konten.id"), nullable=False)
    template_id: Mapped[str] = mapped_column(ForeignKey("bank_templates.id"), nullable=False)
    dateiname: Mapped[str] = mapped_column(String(200), nullable=False)
    anzahl_zeilen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erfolg: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fehler: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplikate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    importiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    konto: Mapped["Konto"] = relationship(back_populates="imports")
    template: Mapped["BankTemplate"] = relationship(back_populates="imports")
    transaktionen: Mapped[list["BankTransaktion"]] = relationship(back_populates="import_")


class BankTransaktion(Base):
    """Importierte Bank-Transaktion."""
    __tablename__ = "bank_transaktionen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    konto_id: Mapped[int] = mapped_column(ForeignKey("konten.id"), nullable=False)
    import_id: Mapped[int] = mapped_column(ForeignKey("bank_imports.id"), nullable=False)
    datum: Mapped[date] = mapped_column(Date, nullable=False)
    valuta: Mapped[date | None] = mapped_column(Date)
    buchungstext: Mapped[str | None] = mapped_column(String(500))
    verwendungszweck: Mapped[str | None] = mapped_column(Text)
    partner_name: Mapped[str | None] = mapped_column(String(200))
    partner_iban: Mapped[str | None] = mapped_column(String(34))
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    waehrung: Mapped[str] = mapped_column(String(3), default="EUR", nullable=False)
    saldo: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Klassifizierung (Mischkonto)
    ist_geschaeftlich: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ist_privatentnahme: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ist_einlage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ist_rueckerstattung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ignoriert: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_vorschlag: Mapped[str | None] = mapped_column(String(20))
    user_ueberschrieben: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dedupe_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    notiz: Mapped[str | None] = mapped_column(Text, nullable=True)  # freie Notiz am Bank-Posten
    # Zuordnung
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id"))
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    konto: Mapped["Konto"] = relationship(back_populates="transaktionen")
    import_: Mapped["BankImport"] = relationship(back_populates="transaktionen")
    kategorie: Mapped["Kategorie | None"] = relationship(back_populates="transaktionen")


class BankTransaktionRechnung(Base):
    """Issue #686: Sammelzahlung – eine Bank-Transaktion bezahlt mehrere Rechnungen. Je Rechnung eine
    Zeile mit der ersten Zahlungsbuchung. BankTransaktion.rechnung_id/journal_id zeigen weiter auf
    die erste (Anzeige, ältere Leser); die Transaktion gilt erst als offen, wenn alle Zeilen
    storniert sind (`utils/bank_zuordnung.py`). Einzelabgleich legt keine Zeilen an."""
    __tablename__ = "bank_transaktion_rechnungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transaktion_id: Mapped[int] = mapped_column(
        ForeignKey("bank_transaktionen.id", ondelete="CASCADE"), nullable=False, index=True)
    rechnung_id: Mapped[int] = mapped_column(ForeignKey("rechnungen.id", ondelete="CASCADE"), nullable=False)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"))
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)   # gebuchter Zahlbetrag
    skonto: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AutoFilterRegel(Base):
    """Automatische Klassifizierungsregeln für Bank-Transaktionen."""
    __tablename__ = "auto_filter_regeln"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    partner_pattern: Mapped[str | None] = mapped_column(String(200))  # SQL LIKE, z.B. "%Amazon%"
    verwendungszweck_pattern: Mapped[str | None] = mapped_column(String(200))
    vorschlag: Mapped[str] = mapped_column(String(20), nullable=False)  # geschaeftlich|privat|privatentnahme
    kategorie_id: Mapped[int | None] = mapped_column(ForeignKey("kategorien.id"))
    prioritaet: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Forderung(Base):
    """Offene Verrechnungsposten – Fundament für Forderungsmanagement."""
    __tablename__ = "forderungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    typ: Mapped[str] = mapped_column(String(50), default="lieferantenguthaben", nullable=False)
    # offen | ausgeglichen | ausgebucht | storniert (Zahlung zurückgenommen, Issue #724)
    status: Mapped[str] = mapped_column(String(20), default="offen", nullable=False)
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    waehrung: Mapped[str] = mapped_column(String(3), default="EUR", nullable=False)
    faellig_am: Mapped[date | None] = mapped_column(Date, nullable=True)
    # partner_typ: lieferant | kunde (kein FK-Constraint für Flexibilität)
    partner_typ: Mapped[str | None] = mapped_column(String(20), nullable=True)
    partner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rechnung_id: Mapped[int | None] = mapped_column(ForeignKey("rechnungen.id", ondelete="SET NULL"), nullable=True)
    # journal_id: Buchung die den Posten erzeugt hat
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"), nullable=True)
    # ausgleich_journal_id: gesetzt bei Ausgleich oder Ausbuchen
    ausgleich_journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"), nullable=True)
    notiz: Mapped[str | None] = mapped_column(Text, nullable=True)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    @property
    def ueber_verrechnungskonto(self) -> bool:
        """Nebenfund Issue #502: Überschuss wurde beim Entstehen aufs Verrechnungskonto gebucht
        (False = Guthaben von vor dem Umbau, läuft auf dem alten Weg)."""
        from sqlalchemy.orm import object_session
        session = object_session(self)
        if session is None or self.id is None:
            return False
        return session.query(ForderungBuchung.id).filter(
            ForderungBuchung.forderung_id == self.id, ForderungBuchung.art == "entstehung",
        ).first() is not None


class BuchungspruefungGeprueft(Base):
    """Als richtig bestätigte Hinweise der Buchungsprüfung (Issue #724, Migration 246). Eigene
    Tabelle, weil versiegelte Buchungen nicht geändert werden dürfen; ohne FK auf quelle_id, die je
    nach quelle auf journal oder rechnungen zeigt."""
    __tablename__ = "buchungspruefung_geprueft"
    __table_args__ = (UniqueConstraint("quelle", "quelle_id", "regel", name="uq_buchungspruefung_geprueft"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quelle: Mapped[str] = mapped_column(String(20), nullable=False)  # journal | rechnung
    quelle_id: Mapped[int] = mapped_column(Integer, nullable=False)
    regel: Mapped[str] = mapped_column(String(30), nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ForderungBuchung(Base):
    """Buchungen eines Guthabens auf dem Verrechnungskonto (Nebenfund Issue #502, Migration 206).

    art="entstehung": Überschuss vom Zahlungskonto auf das Verrechnungskonto (Kategorie
    „Verrechnungskonto Guthaben“, Kontenart Neutral). art="aufloesung": Verrechnung, Ausbuchen
    oder Rückzahlung, Gegenkonto im DATEV-Export ist das Verrechnungskonto. art="abschlag":
    Überzahlung einer Abschlagsrechnung als Einnahme in der Schlussrechnung (samt Storno).
    art="altbestand": Verrechnung eines Guthabens ohne Entstehungsbuchung (von vor dem Umbau),
    ab dem Umbau gebucht - im DATEV-Export ebenfalls gegen das Verrechnungskonto, mit Hinweis,
    die damalige Überzahlung nachzubuchen."""
    __tablename__ = "forderung_buchungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    forderung_id: Mapped[int] = mapped_column(ForeignKey("forderungen.id", ondelete="CASCADE"), nullable=False, index=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id", ondelete="CASCADE"), nullable=False, index=True)
    art: Mapped[str] = mapped_column(String(20), nullable=False)
    betrag: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------------------------------------------------------------------------
# Mahnwesen
# ---------------------------------------------------------------------------

class MahnwesenEinstellungen(Base):
    """Globale Mahnwesen-Konfiguration (Singleton id=1)."""
    __tablename__ = "mahnwesen_einstellungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    automation_modus: Mapped[str] = mapped_column(String(10), default="halb", nullable=False)  # manuell|halb|voll
    versand_mail: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    versand_pdf: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    konsolidiert_ab_stufe: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    kundensperrung_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kundensperrung_warnung_ab_stufe: Mapped[int | None] = mapped_column(Integer)
    kundensperrung_sperrung_ab_stufe: Mapped[int | None] = mapped_column(Integer)
    verzugszinsen_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verzugszinsen_ab_stufe: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    basiszinssatz: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("2.12"), nullable=False)
    verzugszinsen_aufschlag_privat: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("5.0"), nullable=False)
    verzugszinsen_aufschlag_gewerblich: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("9.0"), nullable=False)


class Mahnstufe(Base):
    """Konfigurierbare Mahnstufe (z. B. Zahlungserinnerung, 1./2. Mahnung)."""
    __tablename__ = "mahnstufen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stufe: Mapped[int] = mapped_column(Integer, nullable=False)
    bezeichnung: Mapped[str] = mapped_column(String(100), default="Zahlungserinnerung", nullable=False)
    tage_nach_faelligkeit: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    tage_nach_vorheriger: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    betreff_vorlage: Mapped[str | None] = mapped_column(Text)
    text_vorlage: Mapped[str | None] = mapped_column(Text)
    mahngebuehr_aktiv: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mahngebuehr_privat: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("5.00"), nullable=False)
    mahngebuehr_gewerblich: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("40.00"), nullable=False)
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Zusätzliche Dokumentanhänge beim Mail-Versand dieser Mahnstufe (Migration 137, Nutzer-
    # Feedback: "Unter Einstellungen will ich für jede Mahnstufe festlegen können welche
    # Dokumente ich anhängen möchte"). Bewusst je Stufe konfigurierbar, nicht global - eine
    # Zahlungserinnerung braucht i.d.R. keinen Kontokorrent-Auszug, eine letzte Mahnung schon.
    anhang_rechnung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anhang_bisherige_mahnungen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anhang_kontokorrent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Migration 138, Nutzer-Feedback 2026-08-02: "nur neu hinzugefügte Mahnstufen löschbar machen,
    # alle anderen sind nicht löschbar" - die vier Standard-Stufen aus dem Seed sind system_stufe=1
    # und damit nie löschbar (nur deaktivierbar); über "+ Neue Stufe" angelegte Stufen sind
    # system_stufe=0 und damit löschbar, solange sie noch keine Mahnung referenziert.
    system_stufe: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Mahnung(Base):
    """Mahnhistorie – eine Mahnung auf einer bestimmten Stufe, ggf. konsolidiert über mehrere Rechnungen."""
    __tablename__ = "mahnungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mahnnummer: Mapped[str | None] = mapped_column(String(50))
    kunde_id: Mapped[int | None] = mapped_column(ForeignKey("kunden.id", ondelete="CASCADE"))
    mahnstufe_id: Mapped[int | None] = mapped_column(ForeignKey("mahnstufen.id", ondelete="SET NULL"))
    stufe: Mapped[int] = mapped_column(Integer, nullable=False)          # Snapshot beim Erstellen
    bezeichnung: Mapped[str | None] = mapped_column(String(100))          # Snapshot beim Erstellen
    # Ortszeit wie versendet_am: Datum der Mahnung (PDF) und Jahr der Nummer hängen daran, die
    # DB-Vorgabe ist UTC und lag kurz nach Mitternacht noch auf dem Vortag
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, server_default=func.now())
    versendet_am: Mapped[datetime | None] = mapped_column(DateTime)
    versand_mail: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    versand_pdf: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mahngebuehr: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    verzugszinsen: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    # Bereits durch eine Zahlung verrechneter Anteil (Migration 134) - getrennt statt einem
    # Summenfeld, damit die Verrechnung je Kategorie (Mahngebühren/Verzugszinsen (Einnahme))
    # korrekt gebucht werden kann, siehe utils/mahngebuehr_verrechnung.py.
    mahngebuehr_bezahlt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    verzugszinsen_bezahlt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    # Kundenweite Übernahme offener Gebühr/Zinsen aus älteren Mahnungen (Migration 135) - zeigt
    # auf die NEUE Mahnung, die die (dann nicht mehr separat offene) Gebühr/Zinsen dieser Mahnung
    # übernommen hat. uebernommene_gebuehr_vorperioden ist rein informativ für PDF/Audit (wie viel
    # von mahngebuehr+verzugszinsen dieser Mahnung selbst aus einer Vorperiode stammt) - die
    # eigentliche Zahlungsverrechnung läuft unverändert über mahngebuehr_bezahlt/verzugszinsen_bezahlt,
    # da der übernommene Betrag direkt in mahngebuehr/verzugszinsen mit eingerechnet wird.
    uebertragen_in_mahnung_id: Mapped[int | None] = mapped_column(ForeignKey("mahnungen.id", ondelete="SET NULL"))
    uebernommene_gebuehr_vorperioden: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0, nullable=False)
    offener_betrag_gesamt: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Issue #635: weitere bereits angemahnte, offene Rechnungen des Kunden beim Anlegen (JSON-Liste
    # je rechnungsnummer/offener_betrag/bezeichnung/gemahnt_am) - Hinweis im PDF, festgehalten,
    # damit eine versendete Mahnung beim erneuten Öffnen unverändert bleibt
    weitere_offene: Mapped[str | None] = mapped_column(Text)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journal.id", ondelete="SET NULL"))
    pdf_pfad: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="entwurf", nullable=False)  # entwurf|versendet|storniert


class MahnungRechnung(Base):
    """M:N Mahnung <-> Rechnung(en) – für konsolidierte Mahnungen über mehrere offene Rechnungen."""
    __tablename__ = "mahnungen_rechnungen"

    mahnung_id: Mapped[int] = mapped_column(ForeignKey("mahnungen.id", ondelete="CASCADE"), primary_key=True)
    rechnung_id: Mapped[int] = mapped_column(ForeignKey("rechnungen.id", ondelete="CASCADE"), primary_key=True)
    offener_betrag: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # Snapshot beim Erstellen


# ---------------------------------------------------------------------------
# Steuerexporte
# ---------------------------------------------------------------------------

class UstvaExport(Base):
    """Gespeicherte UStVA-Daten pro Zeitraum."""
    __tablename__ = "ustva_exporte"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zeitraum: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM oder YYYY-QN
    zeitraum_typ: Mapped[str] = mapped_column(String(20), default="monatlich", nullable=False)
    # Kennziffern
    kz_81: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # Umsätze 19%
    kz_83: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # USt 19%
    kz_86: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # Umsätze 7%
    kz_88: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # USt 7%
    kz_41: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # EU-Lieferungen
    kz_89: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # EU-Erwerb
    kz_93: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # USt aus EU-Erwerb
    kz_61: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # Vorsteuer EU-Erwerb
    kz_66: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)   # Vorsteuer Inland
    zahllast: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    daten_json: Mapped[str | None] = mapped_column(Text)
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("zeitraum", name="uq_ustva_zeitraum"),
    )


class EksExport(Base):
    """Anlage EKS Export-Protokoll."""
    __tablename__ = "eks_exporte"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zeitraum_von: Mapped[date] = mapped_column(Date, nullable=False)
    zeitraum_bis: Mapped[date] = mapped_column(Date, nullable=False)
    art: Mapped[str] = mapped_column(String(20), default="vorlaeufig", nullable=False)  # vorlaeufig|abschliessend
    datei_pfad: Mapped[str | None] = mapped_column(String(500))
    daten_json: Mapped[str | None] = mapped_column(Text)
    exportiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class EuerExport(Base):
    """EÜR Export-Protokoll."""
    __tablename__ = "euer_exporte"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    jahr: Mapped[int] = mapped_column(Integer, nullable=False)
    einnahmen_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    ausgaben_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    afa_gesamt: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    gewinn: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    export_format: Mapped[str] = mapped_column(String(20), default="csv", nullable=False)
    datei_pfad: Mapped[str | None] = mapped_column(String(500))
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DatevExportLog(Base):
    """DATEV-Export Protokoll."""
    __tablename__ = "datev_export_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zeitraum_von: Mapped[date] = mapped_column(Date, nullable=False)
    zeitraum_bis: Mapped[date] = mapped_column(Date, nullable=False)
    anzahl_buchungen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    datei_pfad: Mapped[str | None] = mapped_column(String(500))
    exportiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------------------------------------------------------------------------
# EU-Stammdaten
# ---------------------------------------------------------------------------

class EuLand(Base):
    """EU-Mitgliedsstaaten für EU-Handel."""
    __tablename__ = "eu_laender"

    code: Mapped[str] = mapped_column(String(2), primary_key=True)  # DE, FR, AT ...
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    mwst_satz_standard: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    mwst_satz_reduziert: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    ust_idnr_format: Mapped[str | None] = mapped_column(String(50))  # Regex-Muster


# ---------------------------------------------------------------------------
# EKS-Einstellungen (Singleton)
# ---------------------------------------------------------------------------

class EksEinstellungen(Base):
    """Persistente EKS-Formularfelder Abschnitte D / F / Seite 9 (Singleton id=1)."""
    __tablename__ = "eks_einstellungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    taetigkeitsart_text: Mapped[str | None] = mapped_column(String(200))
    taetigkeitsbeginn: Mapped[str | None] = mapped_column(String(7))
    taetigkeitsende: Mapped[str | None] = mapped_column(String(7))
    wohnung_gewerblich: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    gewerbliche_raeume: Mapped[str | None] = mapped_column(String(10))
    gewerbliche_flaeche: Mapped[str | None] = mapped_column(String(20))
    produkte_kostenfrei: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    personal_beschaeftigt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anzahl_beschaeftigte: Mapped[str | None] = mapped_column(String(10))
    weiteres_personal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anzahl_weiteres_personal: Mapped[str | None] = mapped_column(String(10))
    personal_ab: Mapped[str | None] = mapped_column(String(10))
    umsatzsteuerpflichtig: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    zuschuss_erhalten: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    zuschuss_beantragt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    darlehen: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    darlehen_hoehe: Mapped[str | None] = mapped_column(String(20))
    darlehen_eingang: Mapped[str | None] = mapped_column(String(10))
    darlehen_rueckzahlung_ab: Mapped[str | None] = mapped_column(String(10))
    darlehen_tilgung: Mapped[str | None] = mapped_column(String(20))
    darlehen_ausgaben_art: Mapped[str | None] = mapped_column(String(200))
    darlehen_ausgaben_hoehe: Mapped[str | None] = mapped_column(String(20))
    kind_ausserhalb: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    unterhalt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fahrten_betriebsstaette: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    km_einfach: Mapped[str | None] = mapped_column(String(10))
    arbeitstage_pro_woche: Mapped[str | None] = mapped_column(String(5))
    mehraufwand_verpflegung: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    arbeitstage_verpflegung: Mapped[str | None] = mapped_column(String(5))
    aktualisiert_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


# Migration 222: Formularfelder beim Finalisieren einfrieren (before_flush-Listener)
import utils.zusatzfelder  # noqa: E402,F401
