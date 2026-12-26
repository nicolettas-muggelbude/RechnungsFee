"""
API-Endpunkte für Bank-CSV-Import.
"""

import hashlib
import logging
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import (
    BankImport, BankTemplate, BankTransaktion, Forderung, Journaleintrag,
    Kategorie, Konto, Kunde, Lieferant, Mahnung, Rechnung, Unternehmen,
)
from utils.bank_csv_parser import (
    decode_csv_text,
    detect_delimiter,
    detect_encoding,
    extract_eigene_email,
    extract_konto_iban,
    extract_konto_iban_camt,
    extract_xml_from_zip,
    find_best_template,
    is_camt,
    is_xlsx,
    is_zip,
    parse_camt,
    parse_camt_from_zip,
    parse_csv_mit_template,
    xlsx_zu_csv_text,
)
from utils.signatur import signatur_journaleintrag
from utils.mahngebuehr_verrechnung import verrechne_mahngebuehren
from utils.verrechnungskonto import buche_rueckzahlung, guthaben_anlegen
from utils.aufteilung import aufteilung_abspalten
from utils.zm_meldezeitraum import hinweis_freie_ig_buchung
from .journal import _felder_aus_data, _naechste_belegnr, storno_eintrag
from .rechnungen import (
    _aktualisiere_zahlungsstatus, _ausgangs_buchungsgruppen, _berechne_vorsteuer, _erloes_kategorie,
    _erstelle_skonto_eintrag, _kette_gruppe_id, _klassifiziere_sonderfall, _partner_name, _ust_konto,
    _satz_ratios_je_satz, _verteile_nach_satz, ausgangs_positionskategorien_aktiv,
)
from .schemas import JournalEintragCreate, StornoRequest

router = APIRouter(prefix="/api/bank-import", tags=["Bank-Import"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class TransaktionVorschau(BaseModel):
    datum: date
    valuta: Optional[date] = None
    buchungstext: Optional[str] = None
    verwendungszweck: Optional[str] = None
    partner_name: Optional[str] = None
    partner_iban: Optional[str] = None
    betrag: Decimal
    waehrung: str = "EUR"
    saldo: Optional[Decimal] = None
    referenz: Optional[str] = None
    quell_konto: Optional[str] = None       # Herkunftskonto aus der Datei: IBAN, E-Mail oder Konto-ID
    quell_konto_name: Optional[str] = None  # Anzeigename des Herkunftskontos
    konto_id: Optional[int] = None          # Zielkonto dieser Zeile, überschreibt ImportiereRequest.konto_id
    dedupe_hash: str
    ist_duplikat: bool = False


class KontenGruppe(BaseModel):
    """Alle Zeilen eines Herkunftskontos aus einer Multi-Konto-Datei."""
    quell_konto: str
    quell_konto_name: Optional[str] = None
    art: str = "id"                     # iban | email | id
    anzahl: int
    konto_id: Optional[int] = None      # zugeordnetes Konto im System (None = noch offen)
    konto_name: Optional[str] = None
    erkannt_ueber: Optional[str] = None  # iban | kennung | name
    privat: bool = False                # als Privatkonto erkannt → wird nicht übernommen


class KontoZuordnung(BaseModel):
    """IBAN/E-Mail/Konto-ID aus der Datei dauerhaft am Konto hinterlegen."""
    quell_konto: str
    konto_id: int


class VorschauResponse(BaseModel):
    erkanntes_template: Optional[str] = None
    template_name: Optional[str] = None
    encoding: str
    konto_iban: Optional[str] = None          # aus CSV-Header extrahierte eigene IBAN
    erkanntes_konto_id: Optional[int] = None  # passendes Konto im System (None = nicht gefunden)
    erkannte_email: Optional[str] = None      # eigene Adresse, wenn der Export keine IBAN trägt
    email_konto_ids: list[int] = []           # Zahlungsdienstleister mit dieser Kennung
    konten: list[KontenGruppe] = []           # nur bei Multi-Konto-Dateien gefüllt
    transaktionen: list[TransaktionVorschau]


class ImportiereRequest(BaseModel):
    konto_id: Optional[int] = None            # Fallback für Zeilen ohne eigenes konto_id
    template_id: str
    dateiname: str
    transaktionen: list[TransaktionVorschau]
    zuordnungen_speichern: list[KontoZuordnung] = []


class ImportKontoErgebnis(BaseModel):
    konto_id: int
    import_id: int
    erfolg: int
    duplikate: int
    fehler: int


class ImportiereResponse(BaseModel):
    import_id: int
    erfolg: int
    duplikate: int
    fehler: int
    konten: list[ImportKontoErgebnis] = []
    nicht_gespeichert: list[str] = []         # Zuordnungen, die eine andere IBAN/Kennung am Konto überschrieben hätten


class BankImportResponse(BaseModel):
    id: int
    konto_id: int
    template_id: str
    dateiname: str
    anzahl_zeilen: int
    erfolg: int
    fehler: int
    duplikate: int
    importiert_am: str

    model_config = {"from_attributes": True}


class RechnungKurzinfo(BaseModel):
    rechnungsnummer: str
    partner: str
    brutto_gesamt: Decimal
    gebuchter_betrag: Decimal


class BankTransaktionResponse(BaseModel):
    id: int
    import_id: int
    konto_id: int
    datum: date
    valuta: Optional[date] = None
    buchungstext: Optional[str] = None
    verwendungszweck: Optional[str] = None
    partner_name: Optional[str] = None
    partner_iban: Optional[str] = None
    betrag: Decimal
    waehrung: str
    saldo: Optional[Decimal] = None
    ist_geschaeftlich: bool
    ist_privatentnahme: bool
    ist_einlage: bool
    ist_rueckerstattung: bool = False
    ignoriert: bool = False
    auto_vorschlag: Optional[str] = None
    user_ueberschrieben: bool
    kategorie_id: Optional[int] = None
    rechnung_id: Optional[int] = None
    journal_id: Optional[int] = None
    ist_umbuchung: bool = False
    forderung_id: Optional[int] = None
    dedupe_hash: Optional[str] = None
    notiz: Optional[str] = None
    rechnung_info: Optional[RechnungKurzinfo] = None
    weitere_rechnungen: list[str] = []  # Issue #686: weitere Rechnungen einer Sammelzahlung
    hinweis: Optional[str] = None  # nur in der Antwort auf das Buchen (Issue #497)

    model_config = {"from_attributes": True}


class BankTransaktionenListResponse(BaseModel):
    total: int
    transaktionen: list[BankTransaktionResponse]


class BuchungsRequest(BaseModel):
    rechnung_id: Optional[int] = None
    betrag_zu_buchen: Optional[Decimal] = None
    # Issue #502: Rest einer Abbuchung über den offenen Rechnungsbetrag hinaus ist privater
    # Anteil (Mischkonto-Beleg, private Artikel auf dem Bon) statt Lieferantenguthaben
    rest_privat: bool = False
    # Issue #546: Kategorie für Eingangsrechnungen ohne Positions-/Hauptkategorie (vor dem
    # Kategorie-Stichtag finalisiert) - wie im Dialog „Zahlung buchen“, wird als Hauptkategorie
    # an die Rechnung zurückgeschrieben
    kategorie_id: Optional[int] = None


class AbgleichVorschlag(BaseModel):
    rechnung_id: int
    typ: str = "eingang"
    dokument_typ: str = "Rechnung"
    rechnungsnummer: str
    externe_belegnr: Optional[str] = None
    partner: str
    datum: date
    brutto_gesamt: Decimal
    restbetrag: Decimal
    score: int
    betrag_match: bool
    nummer_match: bool
    name_match: bool
    # Issue #686: Betrag mit Skonto, falls am Zahlungstag noch gültig, und ob die Rechnung in eine
    # Sammelzahlung aufgenommen werden kann (keine Gutschrift, keine negative Schlussrechnung)
    skonto_betrag: Optional[Decimal] = None
    skonto_bis: Optional[date] = None
    sammel_moeglich: bool = True


class SammelRequest(BaseModel):
    rechnung_ids: list[int]


class SammelPosition(BaseModel):
    rechnung_id: int
    rechnungsnummer: str
    restbetrag: Decimal
    betrag: Decimal          # wird gebucht (0 = bleibt offen)
    skonto: bool = False


class SammelVorschau(BaseModel):
    fall: str                # skonto | voll | teilweise_skonto | verteilt
    positionen: list[SammelPosition]
    zahlung: Decimal
    ueberschuss: Decimal     # Rest nach allen Rechnungen (→ Mahngebühren/Guthaben)
    text: str


class TransaktionKlassifizierung(BaseModel):
    ist_geschaeftlich: bool = True
    ist_privatentnahme: bool = False
    ist_einlage: bool = False
    ignoriert: bool = False
    kategorie_id: Optional[int] = None
    notiz: Optional[str] = None


class AutoBuchenResult(BaseModel):
    gebucht: int
    offen: int
    import_id: Optional[int] = None
    forderungen: int
    fehler: int
    hinweis: Optional[str] = None  # Issue #497: mind. eine freie Buchung auf ig. Lieferung ab Stichtag


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

_IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


def _quell_art(quell_konto: str) -> str:
    """iban | email | id – wie das Herkunftskonto in der Datei bezeichnet ist."""
    wert = quell_konto.replace(" ", "").upper()
    if _IBAN_RE.match(wert):
        return "iban"
    if "@" in quell_konto:
        return "email"
    return "id"


def _kennung_teile(kennung: Optional[str]) -> list[str]:
    """Kennung darf mehrere Werte enthalten, getrennt durch Komma oder Semikolon
    (z. B. PayPal-E-Mail und Konto-ID aus einem früheren Import)."""
    return [t.strip() for t in re.split(r"[,;]", kennung or "") if t.strip()]


def _konto_fuer_quelle(db: Session, quell_konto: str, quell_name: Optional[str]) -> tuple[Optional[Konto], Optional[str]]:
    """Sucht das Konto im System zum Herkunftskonto der Datei.

    Reihenfolge: IBAN → Kennung (E-Mail, Konto-ID aus einer früheren Zuordnung) → Kontoname.
    Privatkonten werden mit erkannt, damit der Dialog ihre Gruppe automatisch auf „Privat –
    nicht übernehmen" stellen kann; als Importziel sind sie nicht wählbar.
    Gibt (Konto, worüber erkannt) zurück."""
    konten = (
        db.query(Konto)
        .filter(Konto.aktiv == True)
        .order_by(Konto.id)
        .all()
    )
    ziel = _norm(quell_konto)
    if ziel:
        for konto in konten:
            if konto.iban and _norm(konto.iban) == ziel:
                return konto, "iban"
        for konto in konten:
            if any(_norm(teil) == ziel for teil in _kennung_teile(konto.kennung)):
                return konto, "kennung"
    name = _norm(quell_name or "")
    if name:
        gleich = [k for k in konten if _norm(k.name) == name]
        if len(gleich) == 1:
            return gleich[0], "name"
        # Teiltreffer nur bei aussagekräftigen Namen (≥ 5 Zeichen, mit Buchstaben) und nur,
        # wenn genau ein Konto passt – sonst würde z. B. ein Konto „2" auf „C24 Smartkonto" passen.
        teil = []
        for konto in konten:
            kname = _norm(konto.name)
            kurz = min(kname, name, key=len)
            if len(kurz) >= 5 and any(c.isalpha() for c in kurz) and (kname in name or name in kname):
                teil.append(konto)
        if len(teil) == 1:
            return teil[0], "name"
    return None, None


def _konten_gruppen(db: Session, transaktionen: list[TransaktionVorschau]) -> list[KontenGruppe]:
    """Gruppiert die Vorschau nach dem Herkunftskonto der Datei und ordnet jeder Gruppe ein
    Konto im System zu (setzt dafür konto_id je Zeile).

    Ohne Herkunftsspalte oder bei nur einem Herkunftskonto bleibt die Liste leer – dann läuft
    der Import wie bisher über das eine in der Anfrage gewählte Konto."""
    quellen: dict[str, Optional[str]] = {}
    for tx in transaktionen:
        schluessel = (tx.quell_konto or "").strip()
        if schluessel and schluessel not in quellen:
            quellen[schluessel] = (tx.quell_konto_name or "").strip() or None
    if len(quellen) < 2:
        return []

    treffer = {s: _konto_fuer_quelle(db, s, n) for s, n in quellen.items()}
    # Ein über den Namen gefundenes Konto, das mehreren Herkunftskonten zugeordnet würde,
    # ist mehrdeutig – dann lieber manuell wählen lassen.
    name_konten = [k.id for k, ueber in treffer.values() if k and ueber == "name"]
    for s, (k, ueber) in treffer.items():
        if k and ueber == "name" and name_konten.count(k.id) > 1:
            treffer[s] = (None, None)

    gruppen: list[KontenGruppe] = []
    for schluessel, name in quellen.items():
        konto, erkannt_ueber = treffer[schluessel]
        privat = bool(konto and konto.kontotyp == "privat")
        if konto and not privat:
            for tx in transaktionen:
                if (tx.quell_konto or "").strip() == schluessel:
                    tx.konto_id = konto.id
        gruppen.append(KontenGruppe(
            quell_konto=schluessel,
            quell_konto_name=name,
            art=_quell_art(schluessel),
            anzahl=sum(1 for tx in transaktionen if (tx.quell_konto or "").strip() == schluessel),
            konto_id=konto.id if konto else None,
            konto_name=konto.name if konto else None,
            erkannt_ueber=erkannt_ueber,
            privat=privat,
        ))
    return gruppen


def _zuordnung_am_konto_speichern(db: Session, konto: Konto, quell_konto: str) -> bool:
    """Hinterlegt IBAN bzw. E-Mail/Konto-ID am Konto, damit der nächste Import es direkt erkennt.
    Eine IBAN wird nie überschrieben; Kennungen werden als Liste (Komma getrennt) ergänzt."""
    if _quell_art(quell_konto) == "iban":
        iban = quell_konto.replace(" ", "").upper()
        if konto.iban:
            return _norm(konto.iban) == _norm(iban)
        konto.iban = iban
        return True
    teile = _kennung_teile(konto.kennung)
    if any(_norm(teil) == _norm(quell_konto) for teil in teile):
        return True
    neu = ", ".join([*teile, quell_konto.strip()])
    if len(neu) > 200:
        return False
    konto.kennung = neu
    return True


def _dedupe_hash(tx: dict) -> str:
    raw = f"{tx.get('datum')}|{tx.get('betrag')}|{tx.get('partner_iban') or ''}|{tx.get('verwendungszweck') or ''}"
    # Referenz (z.B. PayPal-Transaktionscode) zusätzlich einbeziehen wenn vorhanden – bei
    # Banken ohne IBAN/Verwendungszweck im Export ist das sonst die einzige eindeutige ID
    # (Issue #248). Nur bei vorhandenem Wert angehängt, damit sich der Hash für alle anderen
    # Templates (die referenz nie befüllen) nicht ändert und bestehende Dedupe-Historien gültig bleiben.
    referenz = tx.get('referenz')
    if referenz:
        raw += f"|{referenz}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _vorhandene_hashes(db: Session, konto_id: int) -> set[str]:
    rows = db.execute(
        text("SELECT dedupe_hash FROM bank_transaktionen WHERE konto_id = :kid AND dedupe_hash IS NOT NULL"),
        {"kid": konto_id},
    ).fetchall()
    return {r[0] for r in rows}


def _skonto_zielbetrag(rechnung: Rechnung, tx_datum: Optional[date]) -> Optional[Decimal]:
    """Erwarteter Zahlbetrag bei Skontoabzug, wenn die Skonto-Frist (Rechnungsdatum + skonto_tage)
    eingehalten wurde. Gibt None zurück wenn kein Skonto konfiguriert ist oder die Frist verstrichen ist."""
    if not rechnung.skonto_prozent or not rechnung.skonto_tage or not tx_datum:
        return None
    frist = rechnung.datum + timedelta(days=rechnung.skonto_tage)
    if tx_datum > frist:
        return None
    faktor = (Decimal("100") - rechnung.skonto_prozent) / Decimal("100")
    return (rechnung.brutto_gesamt * faktor).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _betrag_match(rechnung: Rechnung, tx_betrag: Decimal, tx_datum: Optional[date] = None) -> bool:
    restbetrag = abs(rechnung.brutto_gesamt - rechnung.bezahlt_betrag)
    tx_abs = abs(tx_betrag)
    # Exakter Treffer (±2 Cent)
    if abs(restbetrag - tx_abs) <= Decimal("0.02"):
        return True
    # Skonto-Zahlung: Betrag entspricht dem Rechnungsbetrag abzüglich Skonto, Frist eingehalten (Issue #252)
    skonto_ziel = _skonto_zielbetrag(rechnung, tx_datum)
    if skonto_ziel is not None and abs(skonto_ziel - tx_abs) <= Decimal("0.02"):
        return True
    # Überzahlung: tx deckt den Restbetrag vollständig → Surplus wird als Forderung gebucht
    if tx_abs > restbetrag + Decimal("0.02"):
        return True
    return False


_TRENNER = str.maketrans('', '', '-/.:(), ')

def _norm(s: str) -> str:
    return s.upper().translate(_TRENNER)

def _nummer_match(rechnung: Rechnung, verwendungszweck: str | None, buchungstext: str | None = None) -> bool:
    """Prüft ob eine Rechnungsnummer im Verwendungszweck oder Buchungstext steht.
    Normalisierung entfernt alle Trennzeichen inkl. Leerzeichen.
    Kunden schreiben oft nur den Zahlenteil ohne Präfix (RE-24-0001 → 240001),
    daher wird zusätzlich der numerische Suffix der Nummer geprüft."""
    suchtext = ' '.join(filter(None, [verwendungszweck, buchungstext]))
    if not suchtext:
        return False
    st_norm = _norm(suchtext)
    for ref in filter(None, [rechnung.rechnungsnummer, rechnung.externe_belegnr]):
        ref_norm = _norm(ref)
        if not ref_norm:
            continue
        if ref_norm in st_norm:
            return True
        # Nur der Zahlenteil am Ende (mind. 3 Ziffern), z.B. "RE240001" → "240001"
        m = re.search(r'\d{3,}$', ref_norm)
        if m and m.group() in st_norm:
            return True
    return False


def _match_mahnung(db: Session, tx: BankTransaktion) -> Optional[Mahnung]:
    """Sucht eine versendete (ggf. konsolidierte) Mahnung, deren Mahnnummer im Verwendungszweck
    oder Buchungstext der Transaktion vorkommt (Format MHN-YY####, Nummernkreis-Seed).

    Nutzer-Vorgabe 2026-08-02 (Abschnitt E, "Zahlungsverteilung bei konsolidierten Mahnungen"):
    Bank-Import soll Mahnungsnummern automatisch erkennen, damit ein Zahlungseingang der die
    Gesamtforderung einer konsolidierten Mahnung deckt nicht mehr manuell pro Rechnung
    abgeglichen werden muss. Nur für eingehende Zahlungen relevant (Mahnungen sind stets
    Ausgangsrechnungen); die Rechnungsnummer-Prüfung (_nummer_match) bleibt unverändert davor
    ungenutzt, falls der Kunde stattdessen die Rechnungsnummer nennt.
    """
    if tx.betrag <= 0:
        return None
    suchtext = ' '.join(filter(None, [tx.verwendungszweck, tx.buchungstext]))
    if not suchtext:
        return None
    st_norm = _norm(suchtext)
    kandidaten = db.query(Mahnung).filter(Mahnung.status == "versendet", Mahnung.mahnnummer.isnot(None)).all()
    for m in kandidaten:
        m_norm = _norm(m.mahnnummer)
        if m_norm and m_norm in st_norm:
            return m
    return None


def _name_match(partner_rechnung: str, partner_tx: str | None) -> bool:
    if not partner_tx:
        return False
    a = partner_rechnung.lower().strip()
    b = partner_tx.lower().strip()
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    words_a = {w for w in a.split() if len(w) >= 3}
    words_b = {w for w in b.split() if len(w) >= 3}
    return bool(words_a & words_b)


def _abgleich_score(rechnung: Rechnung, tx: BankTransaktion) -> tuple[int, bool, bool, bool]:
    """Gibt (score, betrag_match, nummer_match, name_match) zurück."""
    bm = _betrag_match(rechnung, tx.betrag, tx.datum)
    nm = _nummer_match(rechnung, tx.verwendungszweck, tx.buchungstext)
    nam = _name_match(_partner_name(rechnung), tx.partner_name)
    return int(bm) + int(nm) + int(nam), bm, nm, nam


def _sammel_moeglich(rechnung: Rechnung) -> bool:
    """Issue #686: nur normale Rechnungen (auch Abschlag) in eine Sammelzahlung – keine Gutschriften
    und keine negativen Schlussrechnungen, sonst müssten Plus und Minus gegeneinander laufen."""
    return rechnung.dokument_typ != "Gutschrift" and rechnung.brutto_gesamt >= 0


def _sammel_skonto(rechnung: Rechnung, tx_datum: Optional[date], rest: Decimal) -> Optional[Decimal]:
    """Betrag mit Skonto, wenn am Zahlungstag gültig und kleiner als der offene Rest (nicht bei
    bereits angezahlten Rechnungen, dort passt der Skontobetrag nicht zum Rest)."""
    if rechnung.bezahlt_betrag:
        return None
    ziel = _skonto_zielbetrag(rechnung, tx_datum)
    return ziel if ziel is not None and ziel < rest - Decimal("0.02") else None


SAMMEL_MAX_SKONTO = 10  # höchstens 2^10 Kombinationen


def _eur(betrag: Decimal) -> str:
    return f"{betrag:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def _sammel_verteilung(rechnungen: list[Rechnung], zahlung: Decimal, tx_datum: Optional[date]) -> SammelVorschau:
    """Issue #686: Zahlung auf mehrere Rechnungen verteilen.

    Passt die Zahlung (± 2 Cent) auf genau eine Kombination „mit Skonto“/„ohne Skonto“ der
    Rechnungen mit gültigem Skonto, wird so gebucht (alle mit Skonto, keine oder einige). Sonst
    ohne Skonto nach Rechnungsdatum, die älteste zuerst; die jüngste bleibt ggf. teilweise offen,
    ein Rest über allen Rechnungen läuft wie beim Einzelabgleich (Mahngebühren, Guthaben)."""
    toleranz = Decimal("0.02")
    sortiert = sorted(rechnungen, key=lambda r: (r.datum, r.id))
    reste = [abs(r.brutto_gesamt - r.bezahlt_betrag) for r in sortiert]
    skonti = [_sammel_skonto(r, tx_datum, rest) for r, rest in zip(sortiert, reste)]
    mit_skonto = [i for i, sk in enumerate(skonti) if sk is not None]

    treffer: list[frozenset[int]] = []
    if len(mit_skonto) <= SAMMEL_MAX_SKONTO:
        for maske in range(1 << len(mit_skonto)):
            auswahl = frozenset(mit_skonto[b] for b in range(len(mit_skonto)) if maske >> b & 1)
            summe = sum((skonti[i] if i in auswahl else reste[i]) for i in range(len(sortiert)))
            if abs(summe - zahlung) <= toleranz:
                treffer.append(auswahl)

    def _pos(i: int, betrag: Decimal, skonto: bool = False) -> SammelPosition:
        return SammelPosition(rechnung_id=sortiert[i].id, rechnungsnummer=sortiert[i].rechnungsnummer or "?",
                              restbetrag=reste[i], betrag=betrag, skonto=skonto)

    if len(treffer) == 1:
        auswahl = treffer[0]
        positionen = [_pos(i, skonti[i] if i in auswahl else reste[i], i in auswahl) for i in range(len(sortiert))]
        # Cent-Differenz der Toleranz an der letzten Rechnung ausgleichen
        diff = zahlung - sum(p.betrag for p in positionen)
        positionen[-1].betrag += diff
        if not auswahl:
            fall, text = "voll", "Die Zahlung passt auf die offenen Beträge, ohne Skonto."
        elif len(auswahl) == len(mit_skonto):
            fall = "skonto"
            text = "Die Zahlung passt mit Skonto bei " + ", ".join(p.rechnungsnummer for p in positionen if p.skonto) + "."
        else:
            fall = "teilweise_skonto"
            text = ("Die Zahlung passt mit Skonto nur bei "
                    + ", ".join(p.rechnungsnummer for p in positionen if p.skonto) + ".")
        return SammelVorschau(fall=fall, positionen=positionen, zahlung=zahlung, ueberschuss=Decimal("0"), text=text)

    verbleibend = zahlung
    positionen = []
    for i in range(len(sortiert)):
        betrag = min(reste[i], verbleibend) if verbleibend > 0 else Decimal("0")
        positionen.append(_pos(i, betrag))
        verbleibend -= betrag
    offen = [p for p in positionen if p.betrag < p.restbetrag - toleranz]
    if len(treffer) > 1:
        text = "Mit Skonto passen mehrere Kombinationen, deshalb wird ohne Skonto verteilt."
    elif mit_skonto:
        text = "Die Zahlung passt weder mit noch ohne Skonto, deshalb wird ohne Skonto verteilt."
    else:
        text = "Die Zahlung passt nicht genau auf die offenen Beträge."
    if offen:
        text += " Offen bleibt " + ", ".join(f"{p.rechnungsnummer} ({_eur(p.restbetrag - p.betrag)})" for p in offen) + "."
    if verbleibend > toleranz:
        text += f" Der Rest von {_eur(verbleibend)} wird wie bei einer Überzahlung erfasst."
    return SammelVorschau(fall="verteilt", positionen=positionen, zahlung=zahlung,
                          ueberschuss=max(verbleibend, Decimal("0")), text=text)


def _sammel_rechnungen(db: Session, tx: BankTransaktion, rechnung_ids: list[int]) -> list[Rechnung]:
    """Ausgewählte Rechnungen prüfen: mindestens zwei, alle offen und passend zur Transaktion."""
    ids = list(dict.fromkeys(rechnung_ids))
    if len(ids) < 2:
        raise HTTPException(status_code=422, detail="Für eine Sammelzahlung mindestens zwei Rechnungen auswählen.")
    kandidaten = {r.id: r for r in _offene_rechnungen_fuer_tx(db, tx)}
    rechnungen = []
    for rid in ids:
        r = kandidaten.get(rid)
        if r is None:
            raise HTTPException(status_code=409, detail="Eine der Rechnungen ist nicht mehr offen oder passt nicht zur Zahlung.")
        if not _sammel_moeglich(r):
            raise HTTPException(status_code=422, detail=f"{r.rechnungsnummer} kann nicht Teil einer Sammelzahlung sein.")
        rechnungen.append(r)
    return rechnungen


def _offene_rechnungen_fuer_tx(db: Session, tx: BankTransaktion) -> list[Rechnung]:
    """Kandidaten für den Rechnungsabgleich einer Banktransaktion (Issue #364).

    Eine eingehende (positive) Transaktion kann entweder eine normale Ausgangsrechnung
    begleichen ODER die Erstattung einer Lieferantengutschrift sein (negative Eingangsrechnung,
    dokument_typ="Gutschrift"). Eine ausgehende (negative) Transaktion spiegelbildlich: normale
    Eingangsrechnung ODER Erstattung einer Kundengutschrift. Vor Issue #364 wurde hier nur
    dokument_typ="Rechnung" nach reinem typ-Vorzeichen gesucht - Gutschrift-Erstattungen fanden
    in beide Richtungen nie einen Kandidaten (auch nicht die schon länger bestehende
    Ausgangsrechnungs-Gutschrift bei Rückerstattung per Bank).

    Negative Schlussrechnung (Abschläge übersteigen die Leistung, Issue #419): Rückzahlung an den
    Kunden, also Kandidat für eine ausgehende Transaktion wie eine Kundengutschrift - nie für eine
    eingehende."""
    schluss_negativ = (
        (Rechnung.typ == "ausgang") & (Rechnung.dokument_typ == "Rechnung") & (Rechnung.brutto_gesamt < 0)
    )
    if tx.betrag > 0:
        normal = (
            (Rechnung.typ == "ausgang")
            & (Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung"]))
            & (Rechnung.brutto_gesamt >= 0)
        )
        gutschrift = (Rechnung.typ == "eingang") & (Rechnung.dokument_typ == "Gutschrift")
    else:
        normal = (Rechnung.typ == "eingang") & (Rechnung.dokument_typ == "Rechnung")
        gutschrift = ((Rechnung.typ == "ausgang") & (Rechnung.dokument_typ == "Gutschrift")) | schluss_negativ
    return (
        db.query(Rechnung)
        .filter(
            Rechnung.ist_entwurf == False,
            Rechnung.storniert == False,
            Rechnung.zahlungsstatus != "bezahlt",
            or_(normal, gutschrift),
        )
        .all()
    )


_RUECKERSTATTUNG_KEYWORDS = {"erstattung", "rueckerstattung", "rückerstattung", "refund", "rueck", "rück"}


def _match_kundenguthaben(
    db: Session,
    tx: BankTransaktion,
) -> Optional[Forderung]:
    """Sucht ein offenes Kundenguthaben das zur ausgehenden Transaktion passt.

    Matching-Kriterien (mind. eines muss zutreffen):
    1. Betrag ±0,02 € + Kundenname-Overlap im partner_name der Transaktion
    2. Betrag ±0,02 € + Keyword (ERSTATTUNG, RUECKERSTATTUNG, …) im Verwendungszweck
    """
    if tx.betrag >= 0:
        return None

    tx_abs = abs(tx.betrag)

    kandidaten = (
        db.query(Forderung)
        .filter(
            Forderung.typ == "kundenguthaben",
            Forderung.status == "offen",
            Forderung.betrag.between(tx_abs - Decimal("0.02"), tx_abs + Decimal("0.02")),
        )
        .all()
    )

    if not kandidaten:
        return None

    verwendung_lower = (tx.verwendungszweck or "").lower().replace("-", "")
    hat_keyword = any(kw in verwendung_lower for kw in _RUECKERSTATTUNG_KEYWORDS)

    for f in kandidaten:
        # Kundenname aus verknüpfter Rechnung holen
        if f.rechnung_id:
            rechnung = db.query(Rechnung).filter(Rechnung.id == f.rechnung_id).first()
            if rechnung and rechnung.kunde_id:
                kunde = db.query(Kunde).filter(Kunde.id == rechnung.kunde_id).first()
                if kunde:
                    kunde_name = (kunde.firmenname or f"{kunde.vorname or ''} {kunde.nachname or ''}").strip()
                    if _name_match(kunde_name, tx.partner_name):
                        return f

        # Fallback: Keyword im Verwendungszweck reicht auch ohne Namens-Match
        if hat_keyword:
            return f

    return None


def _rueckerstattung_buchen(db: Session, tx: BankTransaktion, guthaben: Forderung) -> None:
    """Schließt ein Guthaben mit seiner Rückerstattung. Neuer Weg (Nebenfund Issue #502): die
    Rückzahlung wird vom Verrechnungskonto aufs Bankkonto gebucht, die Transaktion ist damit
    gebucht. Altbestand ohne Verrechnungskonto-Buchung: wie bisher ohne Buchung."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == guthaben.rechnung_id).first() if guthaben.rechnung_id else None
    eintrag = buche_rueckzahlung(
        db, guthaben, datum=tx.datum, betrag=abs(tx.betrag), zahlungsart="Bank", konto_id=tx.konto_id,
        partner_name=_partner_name(rechnung) if rechnung else (tx.partner_name or ""),
    )
    guthaben.status = "ausgeglichen"
    tx.ist_rueckerstattung = True
    if eintrag:
        guthaben.ausgleich_journal_id = eintrag.id
        tx.journal_id = eintrag.id


def _match_lieferantenguthaben(
    db: Session,
    tx: BankTransaktion,
) -> Optional[Forderung]:
    """Sucht ein offenes Lieferantenguthaben das zur eingehenden Transaktion passt.

    Matching: Betrag ±0,02 € + Lieferantenname-Overlap ODER Keyword im Verwendungszweck.
    """
    if tx.betrag <= 0:
        return None

    kandidaten = (
        db.query(Forderung)
        .filter(
            Forderung.typ == "lieferantenguthaben",
            Forderung.status == "offen",
            Forderung.betrag.between(tx.betrag - Decimal("0.02"), tx.betrag + Decimal("0.02")),
        )
        .all()
    )

    if not kandidaten:
        return None

    verwendung_lower = (tx.verwendungszweck or "").lower().replace("-", "")
    hat_keyword = any(kw in verwendung_lower for kw in _RUECKERSTATTUNG_KEYWORDS)

    for f in kandidaten:
        if f.rechnung_id:
            rechnung = db.query(Rechnung).filter(Rechnung.id == f.rechnung_id).first()
            if rechnung and rechnung.lieferant_id:
                lieferant = db.query(Lieferant).filter(Lieferant.id == rechnung.lieferant_id).first()
                if lieferant:
                    lieferant_name = (lieferant.firmenname or f"{lieferant.vorname or ''} {lieferant.nachname or ''}").strip()
                    if _name_match(lieferant_name, tx.partner_name):
                        return f

        if hat_keyword:
            return f

    return None


def _eingangs_kategorie_id(rechnung: Rechnung) -> Optional[int]:
    """Kategorie für die Zahlung einer Eingangsrechnung: die Kategorie mit dem größten
    Bruttoanteil der Positionen, Positionen ohne eigene Kategorie zählen mit der Hauptkategorie
    der Rechnung (Issue #546 - bisher wurde rechnung.kategorie_id hier gar nicht beachtet)."""
    kat_gruppen: dict[int, Decimal] = {}
    for pos in rechnung.positionen:
        k = pos.kategorie_id or rechnung.kategorie_id
        if k is not None:
            kat_gruppen[k] = kat_gruppen.get(k, Decimal("0")) + abs(pos.brutto)
    if kat_gruppen:
        return max(kat_gruppen, key=lambda k: kat_gruppen[k])
    return rechnung.kategorie_id


def _buche_pfad_a(
    db: Session,
    tx: BankTransaktion,
    rechnung: Rechnung,
    betrag_zu_buchen: Optional[Decimal] = None,
    unternehmen: Optional[Unternehmen] = None,
    rest_privat: bool = False,
    kategorie_id: Optional[int] = None,
    verfuegbar: Optional[Decimal] = None,
) -> tuple[Journaleintrag, Optional[Forderung]]:
    """Bucht Transaktion gegen Rechnung. Bei Überzahlung: Split + Forderung (Lieferanten-/Kundenguthaben),
    bei rest_privat (nur Eingangsrechnung) statt des Lieferantenguthabens eine Privatentnahme.

    verfuegbar (Issue #686, Sammelzahlung): Anteil der Transaktion für diese Rechnung statt des ganzen
    Betrags – Überschuss/Guthaben bezieht sich dann nur auf diesen Anteil."""
    if unternehmen is None:
        unternehmen = db.query(Unternehmen).first()

    restbetrag = abs(rechnung.brutto_gesamt - rechnung.bezahlt_betrag)
    art = "Einnahme" if rechnung.typ == "ausgang" else "Ausgabe"
    tx_abs = verfuegbar if verfuegbar is not None else abs(tx.betrag)
    # Gutschrift (Issue #364): bis hier arbeitet die gesamte Verteil-/Rundungslogik bewusst
    # unverändert mit positiven Magnitudenwerten (wie im Normalfall) - erst unmittelbar vor dem
    # Erzeugen des Journaleintrags wird pro Satzgruppe negiert, siehe unten.
    # Negative Schlussrechnung (Issue #419): Rückzahlung an den Kunden, gebucht wie eine
    # Kundengutschrift (negierte Einnahme = Erlösminderung), wie in zahlung_bar_erstellen()
    ist_gutschrift = rechnung.dokument_typ == "Gutschrift" or (
        rechnung.typ == "ausgang" and rechnung.brutto_gesamt < 0
    )

    if betrag_zu_buchen is None:
        # Bei Überzahlung immer nur den Restbetrag buchen – Surplus wird als Guthaben erfasst
        betrag_zu_buchen = restbetrag if tx_abs > restbetrag + Decimal("0.02") else tx_abs

    steuerbefreiung_grund = "§19 UStG" if (unternehmen and unternehmen.ist_kleinunternehmer) else None
    ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    kat_id = None
    kat = None
    satz_ratios: list[tuple[int, Decimal]] = [(0, Decimal("1"))]  # Default: Kleinunternehmer/keine Positionen
    hat_gemischte_25a = False
    gruppen_keys: list[tuple[int, bool]] = []
    gruppen_kategorie: dict[tuple[int, bool], tuple[int | None, "Kategorie | None"]] = {}
    gruppen_marge: dict[tuple[int, bool], Decimal] = {}
    gruppen_brutto_mixed: dict[tuple[int, bool], Decimal] = {}
    ust_satz_dom = Decimal("0")
    eingang_kategorie_gruppen = False

    if art == "Einnahme":
        # Ausgangsrechnung: dieselbe Kategorie-/Margen-Ermittlung wie beim manuellen
        # "Zahlung erfassen"-Dialog (Issue #305) - pos.kategorie_id ist bei Erloes-
        # Positionen i.d.R. gar nicht gesetzt (Kategorie wird generisch ueber den USt-Satz
        # bzw. bei §25a ueber die Automatikkonto-Kategorie ermittelt), anders als bei
        # Eingangsrechnungen, wo jede Position ihre eigene Kategorie hat.
        (
            satz_ratios, ust_satz_dom, hat_gemischte_25a, gruppen_keys,
            gruppen_kategorie, gruppen_marge, gruppen_brutto_mixed,
        ) = _ausgangs_buchungsgruppen(db, rechnung, ist_ku, nach_offenem=True)
        if not hat_gemischte_25a:
            kat_id, kat = _erloes_kategorie(db, rechnung)
    elif rechnung.positionen:
        # Eingangsrechnung: §19 UStG sperrt nur den Vorsteuerabzug (unten via g_vst_abzug),
        # nicht die Netto/USt-Aufteilung nach dem realen Lieferanten-USt-Satz (Issue #397) -
        # "not ist_ku" hier entfernt, sonst wuerde die Zahlung eines Kleinunternehmers immer
        # in einen einzigen 0%-Topf ohne Kategorie fallen statt die echten Rechnungspositionen
        # zu spiegeln.
        gruppen_brutto: dict[int, Decimal] = {}
        kat_satz_brutto: dict[tuple, Decimal] = {}
        for pos in rechnung.positionen:
            s = int(pos.ust_satz_25a if pos.differenzbesteuerung and pos.ust_satz_25a else pos.ust_satz)
            gruppen_brutto[s] = gruppen_brutto.get(s, Decimal("0")) + pos.brutto
            k = (s, False, pos.kategorie_id or rechnung.kategorie_id or kategorie_id)
            kat_satz_brutto[k] = kat_satz_brutto.get(k, Decimal("0")) + pos.brutto
        gesamt_pos_brutto = sum(gruppen_brutto.values())
        satz_ratios = [(s, gruppen_brutto[s] / gesamt_pos_brutto) for s in sorted(gruppen_brutto)]

        # Issue #636: Positionen mit verschiedenen Kategorien je Kategorie buchen wie die
        # manuelle Zahlung (Split je Position), nicht alles auf die größte Kategorie. Nur wenn
        # jede Position eine Kategorie hat; Gruppen ohne Betrag fallen weg.
        kat_satz_brutto = {k: v for k, v in kat_satz_brutto.items() if v != 0}
        if (
            len({k[2] for k in kat_satz_brutto}) > 1
            and all(k[2] is not None for k in kat_satz_brutto)
            and all(v > 0 for v in kat_satz_brutto.values())
        ):
            eingang_kategorie_gruppen = True
            hat_gemischte_25a = True  # Gruppen mit eigener Kategorie (wie #305/#567)
            gruppen_keys = sorted(kat_satz_brutto, key=lambda k: (k[0], k[2]))
            gesamt_kat = sum(kat_satz_brutto.values())
            satz_ratios = [(k[0], kat_satz_brutto[k] / gesamt_kat) for k in gruppen_keys]
            gruppen_brutto_mixed = dict(kat_satz_brutto)
            for k in gruppen_keys:
                gruppen_kategorie[k] = (k[2], db.query(Kategorie).filter(Kategorie.id == k[2]).first())

    if art == "Ausgabe":
        kat_id = _eingangs_kategorie_id(rechnung)
        if kat_id is None and kategorie_id is not None:
            # Issue #546: vom Nutzer im Abgleich gewählt - wie zahlung_bar_erstellen() als
            # Hauptkategorie an die Rechnung zurückschreiben (Folgezahlungen finden sie dann)
            if not db.query(Kategorie).filter(Kategorie.id == kategorie_id).first():
                raise HTTPException(status_code=404, detail="Kategorie nicht gefunden.")
            kat_id = kategorie_id
            rechnung.kategorie_id = kat_id
        kat = db.query(Kategorie).filter(Kategorie.id == kat_id).first() if kat_id else None

    # Kategorie ist bei Eingangsrechnungen Pflicht - sonst bucht der Bank-Import klaglos
    # mit kategorie_id=NULL durch (kein Sachkonto, DATEV-Importfehler beim Export). Weiterhin
    # "not ist_ku": Alt-Eingangsrechnungen von Kleinunternehmern (vor Issue #397) haben u.U.
    # nie eine Kategorie bekommen, weil sie bislang gar nicht verlangt wurde - diese duerfen
    # weiter ohne Kategorie durchgebucht werden. Neue Kleinunternehmer-Rechnungen MIT Kategorie
    # nutzen sie oben trotzdem (kat_id wird jetzt korrekt ermittelt, siehe elif oben).
    if art == "Ausgabe" and not ist_ku and kat_id is None:
        raise HTTPException(status_code=422, detail="keine_kategorie")

    # Aufteilung nach USt-Satz-Gruppen (Issue #295: bei gemischten Saetzen darf nicht nur
    # der dominante Satz fuer die gesamte Zahlung verwendet werden).
    ust_gruppen = _verteile_nach_satz(betrag_zu_buchen, satz_ratios, art)

    # §25a Marge vorberechnen fuer den NICHT gemischten Fall (reine §25a-Rechnung, genau
    # eine Satz-Gruppe) - bei gemischten Rechnungen liefert gruppen_marge oben bereits die
    # korrekte, pro Gruppe zugeordnete Marge (Issue #305).
    _marge_25a_gesamt = Decimal("0")
    if not hat_gemischte_25a:
        for _pos in rechnung.positionen:
            if _pos.differenzbesteuerung:
                _ek = _pos.ek_netto_25a
                if _ek is None and _pos.artikel_id:
                    from database.models import Artikel as _Artikel
                    _art = db.query(_Artikel).filter(_Artikel.id == _pos.artikel_id).first()
                    _ek = _art.ek_netto if _art else None
                if _ek is not None:
                    # _pos.brutto ist bereits die Positionssumme (inkl. Menge, Issue #332)
                    _marge_25a_gesamt += (_pos.brutto - _ek * _pos.menge)
        _marge_25a_gesamt = _marge_25a_gesamt.quantize(Decimal("0.01"), ROUND_HALF_UP)

    _gruppe_id_kette = _kette_gruppe_id(rechnung, db)

    eintrag = None
    for i, (g_satz, g_betrag, g_ust_skr03, g_ust_skr04) in enumerate(ust_gruppen):
        # Issue #567-Folgefund: keine 0-€-Buchung für eine bereits voll bezahlte Kategorie
        if g_betrag == 0 and len(ust_gruppen) > 1:
            continue
        if hat_gemischte_25a and i < len(gruppen_keys):
            key = gruppen_keys[i]
            g_kat_id, g_kat_obj = gruppen_kategorie.get(key, (kat_id, kat))
            g_marge_gesamt = gruppen_marge.get(key)
            g_marge = (
                (g_marge_gesamt * g_betrag / gruppen_brutto_mixed[key]).quantize(Decimal("0.01"), ROUND_HALF_UP)
                if g_marge_gesamt and gruppen_brutto_mixed.get(key) else None
            )
        else:
            g_kat_id, g_kat_obj = kat_id, kat
            g_marge = _marge_25a_gesamt if _marge_25a_gesamt > 0 else None

        # Sonderfall-Klassifizierung (Issue #375): bisher pruefte dieser Pfad nur das
        # Ausgangsrechnungs-Flag rechnung.ist_reverse_charge - Eingangsrechnungen mit einer
        # §13b/ig.-Erwerb-Kategorie (EU-/Drittland-Dienstleistungen, Bauleistungen,
        # Wareneinkauf EU) bekamen dadurch bei einer per Bank-Import automatisch verbuchten
        # Zahlung NIE die additive Netto/USt-Aufteilung und NIE die passende UStVA-Kennziffer.
        # "and art == 'Ausgabe'" (analog zum #372-Fix in rechnungen.py::_erstelle_eintrag()):
        # ist_reverse_charge kennzeichnet bei Ausgangsrechnungen eine nicht steuerbare
        # EU-/Drittland-Dienstleistung (KZ 21/45, siehe _berechne_kz() in ustva.py) - keinesfalls
        # den §13b-Abs.1-Fall (wir schulden USt als Leistungsempfaenger).
        g_sonderfall, g_ust03, g_ust04 = _klassifiziere_sonderfall(
            g_kat_obj, rechnung.ist_reverse_charge and art == "Ausgabe", g_satz, g_ust_skr03, g_ust_skr04
        )

        if g_satz > 0:
            if g_marge is not None:
                g_ust = (g_marge * g_satz / (100 + g_satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
                g_netto = (g_betrag - g_ust).quantize(Decimal("0.01"), ROUND_HALF_UP)
            elif g_sonderfall == "einfuhr_ust":
                # Einfuhrumsatzsteuer: der Zahlbetrag IST bereits die Steuer, kein Netto-Anteil.
                g_netto, g_ust = Decimal("0.00"), g_betrag
            elif g_sonderfall:
                # Reverse Charge (ig. Erwerb/§13b): der Zahlbetrag IST bereits der Nettobetrag -
                # der auslaendische Lieferant weist keine deutsche USt aus. USt wird additiv
                # aufgeschlagen statt aus dem Zahlbetrag herausgerechnet zu werden, analog
                # zu rechnungen.py._erstelle_eintrag() (Issue #339-Folgefund).
                g_netto = g_betrag
                g_ust = (g_netto * g_satz / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
            else:
                g_netto = (g_betrag * 100 / (100 + g_satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
                g_ust = (g_betrag - g_netto).quantize(Decimal("0.01"), ROUND_HALF_UP)
        else:
            g_netto, g_ust = g_betrag, Decimal("0.00")

        if ist_gutschrift:
            # Kundengutschrift (art=Einnahme, negiert = Erlösminderung) oder Lieferanten-
            # gutschrift (art=Ausgabe, negiert = Aufwandsminderung) - analog zum bereits
            # bestehenden Vorzeichen-Verfahren in zahlung_bar_erstellen()/_erstelle_eintrag().
            g_betrag = -g_betrag
            g_netto = -g_netto
            g_ust = -g_ust
            if g_marge is not None:
                g_marge = -g_marge

        # Kleinunternehmer §19 UStG: nie Vorsteuerabzug, auch wenn g_satz jetzt den realen
        # Lieferanten-USt-Satz zeigt (Issue #397).
        g_vst_abzug = art == "Ausgabe" and g_satz > 0 and not ist_ku
        e = Journaleintrag(
            datum=tx.datum,
            belegnr=_naechste_belegnr(db, tx.datum),
            beschreibung=f"Zahlung {rechnung.rechnungsnummer}: {_partner_name(rechnung)}",
            kategorie_id=g_kat_id,
            konto_skr03=g_kat_obj.konto_skr03 if g_kat_obj else None,
            konto_skr04=g_kat_obj.konto_skr04 if g_kat_obj else None,
            konto_ust_skr03=g_ust03,
            konto_ust_skr04=g_ust04,
            zahlungsart="Bank",
            art=art,
            netto_betrag=g_netto,
            ust_satz=g_satz,
            ust_betrag=g_ust,
            marge_25a_brutto=g_marge,
            vorsteuer_betrag=_berechne_vorsteuer(g_ust, g_vst_abzug, g_kat_obj, bool(g_sonderfall)),
            brutto_betrag=g_betrag,
            vorsteuerabzug=g_vst_abzug,
            steuerbefreiung_grund=steuerbefreiung_grund,
            rechnung_id=rechnung.id,
            gruppe_id=_gruppe_id_kette,
            konto_id=tx.konto_id,
            ust_sonderfall=g_sonderfall,
            immutable=True,
        )
        e.signatur = signatur_journaleintrag(e)
        db.add(e)
        if rechnung.typ == "eingang":  # Issue #503/#617: Aufteilung auf eine zweite Kategorie
            aufteilung_abspalten(db, e, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)
        if eintrag is None:
            eintrag = e
    db.flush()

    # Skonto-Erkennung: Differenz zwischen Restbetrag und gebuchtem Betrag entspricht dem
    # konfigurierten Skontoabzug und die Frist wurde eingehalten (Issue #252)
    differenz = restbetrag - betrag_zu_buchen
    if differenz > Decimal("0.02"):
        skonto_ziel = _skonto_zielbetrag(rechnung, tx.datum)
        if skonto_ziel is not None and abs(skonto_ziel - betrag_zu_buchen) <= Decimal("0.02"):
            skonto_betrag = differenz.quantize(Decimal("0.01"), ROUND_HALF_UP)
            skonto_ratios = (  # Issue #567: Kategorie-Gruppen gleichen Satzes zusammenfassen
                _satz_ratios_je_satz(satz_ratios)
                if ausgangs_positionskategorien_aktiv(rechnung) or eingang_kategorie_gruppen else satz_ratios
            )
            skonto_gruppen = _verteile_nach_satz(skonto_betrag, skonto_ratios, art)
            _erstelle_skonto_eintrag(db, rechnung, rechnung.id, tx.datum, skonto_gruppen,
                                     steuerbefreiung_grund, art)
            db.flush()

    tx.rechnung_id = rechnung.id
    tx.journal_id = eintrag.id
    _aktualisiere_zahlungsstatus(rechnung)

    # Überschuss zuerst gegen offene Mahngebühr/Verzugszinsen verrechnen (Abschnitt E Mahnwesen,
    # nur Ausgangsrechnungen - Mahnwesen gilt nur für Kunden), erst der danach verbleibende Rest
    # wird als Guthaben erfasst.
    surplus = tx_abs - betrag_zu_buchen
    if surplus > Decimal("0.02") and rechnung.typ == "ausgang":
        surplus, _ = verrechne_mahngebuehren(
            db, rechnung.id, surplus, tx.datum, "Bank", _naechste_belegnr, konto_id=tx.konto_id,
        )

    # Guthaben bei Überzahlung: Lieferantenguthaben (Eingang) oder Kundenguthaben (Ausgang)
    forderung = None
    if surplus > Decimal("0.02") and rest_privat and rechnung.typ == "eingang" and not ist_gutschrift:
        _buche_privatanteil(db, tx, rechnung, surplus)
    elif surplus > Decimal("0.02"):
        # Nebenfund Issue #502: Überschuss vom Bankkonto aufs Verrechnungskonto
        ist_eingang = rechnung.typ == "eingang"
        forderung = guthaben_anlegen(
            db,
            typ="lieferantenguthaben" if ist_eingang else "kundenguthaben",
            betrag=surplus,
            partner_typ="lieferant" if ist_eingang else "kunde",
            partner_id=rechnung.lieferant_id if ist_eingang else rechnung.kunde_id,
            partner_name=_partner_name(rechnung),
            notiz=f"Überzahlung: {_partner_name(rechnung)} · {surplus:.2f} €",
            datum=tx.datum, zahlungsart="Bank", konto_id=tx.konto_id,
            rechnung_id=rechnung.id, journal_id=eintrag.id,
        )

    return eintrag, forderung


def _privatentnahme_kategorie(db: Session) -> Optional[Kategorie]:
    """Standardkategorie „Privatentnahme“, sonst eine andere Entnahme-Kategorie (Privat, EÜR-Zeile 106)."""
    kat = db.query(Kategorie).filter(Kategorie.name == "Privatentnahme", Kategorie.kontenart == "Privat").first()
    if kat:
        return kat
    return (
        db.query(Kategorie)
        .filter(Kategorie.kontenart == "Privat", Kategorie.euer_zeile == 106)
        .order_by(Kategorie.id)
        .first()
    )


def _buche_privatanteil(db: Session, tx: BankTransaktion, rechnung: Rechnung, betrag: Decimal) -> Journaleintrag:
    """Privater Anteil einer Abbuchung als Privatentnahme vom Bankkonto der Transaktion (Issue #502).

    Bewusst ohne rechnung_id: _aktualisiere_zahlungsstatus() summiert alle verknüpften Einträge,
    die Entnahme würde sonst als Zahlung auf die Rechnung zählen."""
    kat = _privatentnahme_kategorie(db)
    if not kat:
        raise HTTPException(status_code=422, detail="Kategorie „Privatentnahme“ nicht gefunden.")
    journal_data = JournalEintragCreate(
        datum=tx.datum,
        beschreibung=f"Privatanteil zu Zahlung {rechnung.rechnungsnummer}: {_partner_name(rechnung)}"[:255],
        kategorie_id=kat.id,
        zahlungsart="Bank",
        art="Ausgabe",
        brutto_betrag=betrag,
        ust_satz=Decimal("0"),
        vorsteuerabzug=False,
    )
    felder = _felder_aus_data(journal_data, db)
    eintrag = Journaleintrag(
        belegnr=_naechste_belegnr(db, tx.datum), konto_id=tx.konto_id, immutable=False, **felder,
    )
    eintrag.signatur = signatur_journaleintrag(eintrag)
    db.add(eintrag)
    db.flush()
    return eintrag


def _buche_pfad_b(db: Session, tx: BankTransaktion, gruppe_id: Optional[int] = None) -> Journaleintrag:
    """Freie Buchung ohne Rechnungsbezug – Kategorie muss gesetzt sein.

    gruppe_id verknüpft die Buchung mit einer bestehenden Buchungsgruppe (Umbuchung:
    beide Seiten und eine evtl. Bar-Gegenbuchung teilen sich die Wurzel-id)."""
    art = "Einnahme" if tx.betrag > 0 else "Ausgabe"
    brutto = abs(tx.betrag)
    teile = [t for t in [tx.partner_name, tx.verwendungszweck] if t]
    beschreibung = " / ".join(teile)[:255] or "Bank-Transaktion"

    journal_data = JournalEintragCreate(
        datum=tx.datum,
        beschreibung=beschreibung,
        kategorie_id=tx.kategorie_id,
        zahlungsart="Bank",
        art=art,
        brutto_betrag=brutto,
        ust_satz=Decimal("0"),
        vorsteuerabzug=True,
    )
    felder = _felder_aus_data(journal_data, db)
    belegnr = _naechste_belegnr(db, tx.datum)
    eintrag = Journaleintrag(belegnr=belegnr, konto_id=tx.konto_id, gruppe_id=gruppe_id,
                             immutable=False, **felder)
    eintrag.signatur = signatur_journaleintrag(eintrag)
    db.add(eintrag)
    db.flush()
    tx.journal_id = eintrag.id
    return eintrag


def _enriche_tx(tx: BankTransaktion, rechnungen_map: dict, journale_map: dict) -> BankTransaktionResponse:
    """Reichert eine BankTransaktion mit Rechnung-Kurzinfo an."""
    resp = BankTransaktionResponse.model_validate(tx)
    from database.seed import GELDTRANSIT_NAME
    resp.ist_umbuchung = bool(tx.kategorie and tx.kategorie.name == GELDTRANSIT_NAME)
    if tx.rechnung_id and tx.rechnung_id in rechnungen_map:
        r = rechnungen_map[tx.rechnung_id]
        j = journale_map.get(tx.journal_id) if tx.journal_id else None
        resp.rechnung_info = RechnungKurzinfo(
            rechnungsnummer=r.rechnungsnummer or "?",
            partner=_partner_name(r),
            brutto_gesamt=r.brutto_gesamt,
            gebuchter_betrag=j.brutto_betrag if j else abs(tx.betrag),
        )
    return resp


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def _konten_mit_kennung(db: Session, email: str) -> list[int]:
    """Aktive Konten, deren Kennung exakt der Adresse entspricht.

    Gilt für Zahlungsdienstleister und Bankkonten: Finanzguru führt ein Konto je nach Anbindung
    unter seiner Konto-ID statt unter der IBAN. Vergleich ohne Großschreibung und ohne
    Leerzeichen am Rand. Privatkonten sind für den Import nicht wählbar.
    """
    ziel = email.strip().lower()
    konten = (
        db.query(Konto)
        .filter(
            Konto.aktiv == True,
            Konto.kontotyp != "privat",
        )
        .order_by(Konto.id)
        .all()
    )
    return [k.id for k in konten if any(t.lower() == ziel for t in _kennung_teile(k.kennung))]


def _vorschau_fuer_bytes(
    raw: bytes,
    konto_id: Optional[int],
    template_id: Optional[str],
    db: Session,
) -> "VorschauResponse":
    """Vorschau-Logik für hochgeladene Bytes (Upload über /vorschau)."""

    # -----------------------------------------------------------------------
    # XLSX: erstes Arbeitsblatt in CSV-Text umwandeln, danach läuft derselbe
    # Template-/CSV-Pfad wie bei einer CSV-Datei. Muss vor is_zip() stehen,
    # weil eine XLSX-Datei ebenfalls ein ZIP ist.
    # -----------------------------------------------------------------------
    excel_raw = raw
    ist_excel = is_xlsx(raw)
    if ist_excel:
        raw = xlsx_zu_csv_text(raw).encode("utf-8")

    # -----------------------------------------------------------------------
    # ZIP-Extraktion: CAMT-Export der Sparkasse kommt als ZIP mit mehreren XMLs
    # parse_camt_from_zip liest alle XMLs (eine pro Monat) und gibt alle Buchungen zurück.
    # -----------------------------------------------------------------------
    if is_zip(raw):
        konto_iban, rohe = parse_camt_from_zip(raw)
        if not rohe:
            raise HTTPException(status_code=422, detail="ZIP-Datei enthält keine verwertbaren CAMT-XML-Dateien.")
        erkanntes_konto_id = konto_id
        if konto_iban and konto_id is None:
            konto = db.query(Konto).filter(Konto.iban == konto_iban, Konto.aktiv == True).first()
            if konto:
                erkanntes_konto_id = konto.id

        hashes = _vorhandene_hashes(db, erkanntes_konto_id) if erkanntes_konto_id else set()
        result = []
        for tx in rohe:
            h = _dedupe_hash(tx)
            result.append(TransaktionVorschau(
                datum=tx["datum"],
                valuta=tx.get("valuta"),
                buchungstext=tx.get("buchungstext"),
                verwendungszweck=tx.get("verwendungszweck"),
                partner_name=tx.get("partner_name"),
                partner_iban=tx.get("partner_iban"),
                betrag=tx["betrag"],
                waehrung=tx.get("waehrung", "EUR"),
                saldo=tx.get("saldo"),
                referenz=tx.get("referenz"),
                dedupe_hash=h,
                ist_duplikat=h in hashes,
            ))
        return VorschauResponse(
            erkanntes_template="CAMT_XML",
            template_name="CAMT / ISO 20022 (automatisch erkannt)",
            encoding="UTF-8",
            konto_iban=konto_iban,
            erkanntes_konto_id=erkanntes_konto_id,
            transaktionen=result,
        )

    # -----------------------------------------------------------------------
    # CAMT ISO 20022 XML (camt.053 / camt.054)
    # -----------------------------------------------------------------------
    if is_camt(raw):
        konto_iban = extract_konto_iban_camt(raw)
        erkanntes_konto_id = konto_id
        if konto_iban and konto_id is None:
            konto = db.query(Konto).filter(Konto.iban == konto_iban, Konto.aktiv == True).first()
            if konto:
                erkanntes_konto_id = konto.id

        rohe = parse_camt(raw)
        if not rohe:
            raise HTTPException(status_code=422, detail="CAMT-Datei enthält keine Buchungen oder konnte nicht gelesen werden.")

        hashes = _vorhandene_hashes(db, erkanntes_konto_id) if erkanntes_konto_id else set()
        result = []
        for tx in rohe:
            h = _dedupe_hash(tx)
            result.append(TransaktionVorschau(
                datum=tx["datum"],
                valuta=tx.get("valuta"),
                buchungstext=tx.get("buchungstext"),
                verwendungszweck=tx.get("verwendungszweck"),
                partner_name=tx.get("partner_name"),
                partner_iban=tx.get("partner_iban"),
                betrag=tx["betrag"],
                waehrung=tx.get("waehrung", "EUR"),
                saldo=tx.get("saldo"),
                referenz=tx.get("referenz"),
                dedupe_hash=h,
                ist_duplikat=h in hashes,
            ))
        return VorschauResponse(
            erkanntes_template="CAMT_XML",
            template_name="CAMT / ISO 20022 (automatisch erkannt)",
            encoding="UTF-8",
            konto_iban=konto_iban,
            erkanntes_konto_id=erkanntes_konto_id,
            transaktionen=result,
        )

    # -----------------------------------------------------------------------
    # CSV-Pfad
    # -----------------------------------------------------------------------
    templates = db.query(BankTemplate).all()

    if template_id:
        template = db.query(BankTemplate).filter(BankTemplate.id == template_id).first()
        if not template:
            raise HTTPException(status_code=404, detail="Template nicht gefunden.")
    else:
        enc = detect_encoding(raw)
        text_content = decode_csv_text(raw, enc)
        delim = detect_delimiter(text_content)
        import csv as csv_mod
        lines = text_content.splitlines()
        # Header steht bei den meisten Banken in Zeile 1 - manche (z.B. DKB) stellen davor
        # aber eine Anzahl Metazeilen voran (Kontobezeichnung, Kontostand), die zwischen
        # Exports variieren kann (Issue #398). Zeilen der Reihe nach prüfen und beim ersten
        # Treffer stoppen - bei Banken mit Header in Zeile 1 weiterhin sofortiger Treffer
        # wie bisher, das Scannen greift nur wenn Zeile 1 bei keinem Template passt.
        template = None
        for zeile in lines[:20]:
            reader = csv_mod.reader([zeile], delimiter=delim, quotechar='"')
            header = next(reader, [])
            template = find_best_template(header, templates)
            if template:
                break

    if not template:
        raise HTTPException(
            status_code=422,
            detail="Kein passendes Template gefunden. Bitte Template manuell auswählen.",
        )

    # Zahlen mit dem Dezimaltrennzeichen der Vorlage ausgeben (z. B. "1.234,56" vs. "1,234.56"),
    # damit parse_betrag() sie unabhängig von der Vorlage richtig liest.
    if ist_excel:
        raw = xlsx_zu_csv_text(excel_raw, template.decimal_separator).encode("utf-8")

    # IBAN aus CSV-Header extrahieren und Konto im System suchen.
    # Fehlt die IBAN (PayPal), gilt die eigene E-Mail gegen die Kennung der Zahlungsdienstleister.
    konto_iban = extract_konto_iban(raw, template)
    erkanntes_konto_id = konto_id  # übernehmen falls manuell übergeben
    erkannte_email: Optional[str] = None
    email_konto_ids: list[int] = []

    if konto_iban and konto_id is None:
        konto = db.query(Konto).filter(
            Konto.iban == konto_iban,
            Konto.aktiv == True,
        ).first()
        if konto:
            erkanntes_konto_id = konto.id
    elif konto_id is None:
        erkannte_email = extract_eigene_email(raw)
        if erkannte_email:
            email_konto_ids = _konten_mit_kennung(db, erkannte_email)
            if len(email_konto_ids) == 1:
                erkanntes_konto_id = email_konto_ids[0]
            elif not email_konto_ids:
                erkannte_email = None

    transaktionen, enc = parse_csv_mit_template(raw, template)

    # Datei mit Herkunftsspalte (z. B. Finanzguru), aber nur einem Herkunftskonto: Gruppen gibt es
    # erst ab zwei Konten (_konten_gruppen), das eine Konto wird wie eine Bank-IBAN im Kopf erkannt.
    # Nur über IBAN oder E-Mail-Kennung, nicht über den Namen (Teiltreffer wären hier zu unsicher).
    if konto_id is None and erkanntes_konto_id is None and not konto_iban:
        quellen = {(tx.get("quell_konto") or "").strip() for tx in transaktionen} - {""}
        if len(quellen) == 1:
            quelle = quellen.pop()
            konto, ueber = _konto_fuer_quelle(db, quelle, None)
            iban = quelle.replace(" ", "").upper()
            if konto and konto.kontotyp != "privat" and ueber == "iban":
                konto_iban, erkanntes_konto_id = iban, konto.id
            elif konto and konto.kontotyp != "privat" and ueber == "kennung" and "@" in quelle:
                erkannte_email, erkanntes_konto_id = quelle, konto.id
            elif not konto and _quell_art(quelle) == "iban":
                konto_iban = iban            # Hinweis „IBAN nicht gefunden“ mit Anlegen-Angebot

    hashes = _vorhandene_hashes(db, erkanntes_konto_id) if erkanntes_konto_id else set()

    result = []
    for tx in transaktionen:
        h = _dedupe_hash(tx)
        result.append(TransaktionVorschau(
            datum=tx["datum"],
            valuta=tx.get("valuta"),
            buchungstext=tx.get("buchungstext"),
            verwendungszweck=tx.get("verwendungszweck"),
            partner_name=tx.get("partner_name"),
            partner_iban=tx.get("partner_iban"),
            betrag=tx["betrag"],
            waehrung=tx.get("waehrung", "EUR"),
            saldo=tx.get("saldo"),
            referenz=tx.get("referenz"),
            quell_konto=tx.get("quell_konto"),
            quell_konto_name=tx.get("quell_konto_name"),
            dedupe_hash=h,
            ist_duplikat=h in hashes,
        ))

    return VorschauResponse(
        erkanntes_template=template.id,
        template_name=template.name,
        encoding=enc,
        konto_iban=konto_iban,
        erkanntes_konto_id=erkanntes_konto_id,
        erkannte_email=erkannte_email,
        email_konto_ids=email_konto_ids,
        konten=_konten_gruppen(db, result),
        transaktionen=result,
    )


@router.post("/vorschau", response_model=VorschauResponse)
async def vorschau_import(
    datei: UploadFile = File(...),
    konto_id: Optional[int] = Form(None),
    template_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    if konto_id is not None and not db.query(Konto).filter(Konto.id == konto_id).first():
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
    raw = await datei.read()
    return _vorschau_fuer_bytes(raw, konto_id, template_id, db)


@router.post("/importieren", response_model=ImportiereResponse, status_code=201)
def importieren(data: ImportiereRequest, db: Session = Depends(get_db)):
    if data.template_id != "CAMT_XML" and not db.query(BankTemplate).filter(BankTemplate.id == data.template_id).first():
        raise HTTPException(status_code=404, detail="Template nicht gefunden.")

    # Zielkonto je Zeile: Zeilen aus einer Multi-Konto-Datei bringen ihr Konto selbst mit,
    # alle anderen nutzen das eine Konto der Anfrage.
    offene_gruppen = sorted({
        (tx.quell_konto or "").strip() or "ohne Herkunftskonto"
        for tx in data.transaktionen
        if tx.konto_id is None and data.konto_id is None
    })
    if offene_gruppen:
        raise HTTPException(
            status_code=422,
            detail="Diesen Herkunftskonten ist noch kein Konto zugeordnet: " + ", ".join(offene_gruppen),
        )

    nach_konto: dict[int, list[TransaktionVorschau]] = {}
    for tx in data.transaktionen:
        konto_id = tx.konto_id if tx.konto_id is not None else data.konto_id
        if konto_id is None:
            raise HTTPException(status_code=422, detail="Kein Konto für den Import angegeben.")
        nach_konto.setdefault(konto_id, []).append(tx)
    if not nach_konto:
        raise HTTPException(status_code=422, detail="Keine Transaktionen zum Import.")
    for konto_id in nach_konto:
        if not db.query(Konto).filter(Konto.id == konto_id).first():
            raise HTTPException(status_code=404, detail="Konto nicht gefunden.")

    nicht_gespeichert: list[str] = []
    for zuordnung in data.zuordnungen_speichern:
        konto = db.query(Konto).filter(Konto.id == zuordnung.konto_id).first()
        if not konto:
            raise HTTPException(status_code=404, detail="Konto nicht gefunden.")
        if not _zuordnung_am_konto_speichern(db, konto, zuordnung.quell_konto.strip()):
            nicht_gespeichert.append(zuordnung.quell_konto)
    db.commit()

    BATCH_GROESSE = 500  # Zwischen-Commits bei großen Importdateien – begrenzt Speicherdruck durch die WAL
    ergebnisse: list[ImportKontoErgebnis] = []

    for konto_id, transaktionen in nach_konto.items():
        hashes = _vorhandene_hashes(db, konto_id)

        bank_import = BankImport(
            konto_id=konto_id,
            template_id=data.template_id,
            dateiname=data.dateiname,
            anzahl_zeilen=len(transaktionen),
        )
        db.add(bank_import)
        db.flush()

        erfolg = duplikate = fehler = 0
        for i, tx in enumerate(transaktionen, start=1):
            if tx.dedupe_hash in hashes:
                duplikate += 1
                continue
            try:
                bt = BankTransaktion(
                    konto_id=konto_id,
                    import_id=bank_import.id,
                    datum=tx.datum,
                    valuta=tx.valuta,
                    buchungstext=tx.buchungstext,
                    verwendungszweck=tx.verwendungszweck,
                    partner_name=tx.partner_name,
                    partner_iban=tx.partner_iban,
                    betrag=tx.betrag,
                    waehrung=tx.waehrung,
                    saldo=tx.saldo,
                    dedupe_hash=tx.dedupe_hash,
                )
                db.add(bt)
                db.flush()
                # Migration 242: Auszahlung einer gebuchten Mollie-Abrechnung → als Umbuchung vorbelegen
                from utils.mollie_abrechnung import bank_tx_vorbelegen
                bank_tx_vorbelegen(db, bt)
                hashes.add(tx.dedupe_hash)
                erfolg += 1
            except Exception:
                db.rollback()
                fehler += 1

            if i % BATCH_GROESSE == 0:
                db.commit()

        bank_import.erfolg = erfolg
        bank_import.duplikate = duplikate
        bank_import.fehler = fehler
        db.commit()
        ergebnisse.append(ImportKontoErgebnis(
            konto_id=konto_id,
            import_id=bank_import.id,
            erfolg=erfolg,
            duplikate=duplikate,
            fehler=fehler,
        ))

    return ImportiereResponse(
        import_id=ergebnisse[0].import_id,
        erfolg=sum(e.erfolg for e in ergebnisse),
        duplikate=sum(e.duplikate for e in ergebnisse),
        fehler=sum(e.fehler for e in ergebnisse),
        konten=ergebnisse,
        nicht_gespeichert=nicht_gespeichert,
    )


@router.post("/{konto_id}/auto-buchen", response_model=AutoBuchenResult)
def auto_buchen(konto_id: int, import_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Batch: pending Transaktionen des aktuellen Imports abgleichen und eindeutige Treffer buchen."""
    if not db.query(Konto).filter(Konto.id == konto_id).first():
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")

    q = (
        db.query(BankTransaktion)
        .filter(
            BankTransaktion.konto_id == konto_id,
            BankTransaktion.ist_geschaeftlich == True,
            BankTransaktion.ist_privatentnahme == False,
            BankTransaktion.ist_einlage == False,
            BankTransaktion.ignoriert == False,
            BankTransaktion.journal_id == None,
        )
    )
    if import_id is not None:
        q = q.filter(BankTransaktion.import_id == import_id)
    pending = q.order_by(BankTransaktion.datum.asc()).all()

    unternehmen = db.query(Unternehmen).first()
    gebucht = offen = forderungen = fehler = 0
    hinweis = None

    from utils.mollie_abrechnung import abrechnung_zur_bank_tx

    for tx in pending:
        try:
            # Migration 242: Auszahlung einer gebuchten Mollie-Abrechnung → Umbuchung (Geldtransit).
            # Bewusst ohne gruppe_id zur Mollie-Seite: „Umbuchung rückgängig“ storniert so nur die
            # Bankseite, die gebuchte Abrechnung bleibt.
            if abrechnung_zur_bank_tx(db, tx) is not None and (
                    tx.kategorie_id is None or tx.kategorie_id == _geldtransit_kategorie(db).id):
                _als_umbuchung_buchen(db, tx, _geldtransit_kategorie(db))
                gebucht += 1
                continue

            # Mahnungsnummer im Verwendungszweck erkannt? Geht VOR die normale 1:1-Rechnungs-
            # Zuordnung, da eine (ggf. konsolidierte) Mahnung mehrere Rechnungen gleichzeitig
            # abdecken kann - verteile_mahnung_zahlung() übernimmt Rechnungen, Mahngebühr/
            # Verzugszinsen und Kundenguthaben in einem Rutsch (Abschnitt E).
            mahnung_treffer = _match_mahnung(db, tx)
            if mahnung_treffer:
                from api.mahnwesen import verteile_mahnung_zahlung
                ergebnis = verteile_mahnung_zahlung(db, mahnung_treffer, tx.betrag, tx.datum, "Bank", konto_id=tx.konto_id)
                if ergebnis["journal_ids"]:
                    tx.journal_id = ergebnis["journal_ids"][0]
                gebucht += 1
                if ergebnis["kundenguthaben"] > Decimal("0.004"):
                    forderungen += 1
                    logger.info("auto_buchen: Mahnung %s → Kundenguthaben %s", mahnung_treffer.mahnnummer, ergebnis["kundenguthaben"])
                continue

            # Rückerstattung erkennen: ausgehend an einen Kunden, eingehend von einem Lieferanten
            guthaben = _match_kundenguthaben(db, tx) or _match_lieferantenguthaben(db, tx)
            if guthaben:
                _rueckerstattung_buchen(db, tx, guthaben)
                gebucht += 1
                continue

            offene = _offene_rechnungen_fuer_tx(db, tx)

            score3_treffer = [r for r in offene if _abgleich_score(r, tx)[0] == 3]

            logger.info(
                "auto_buchen tx=%s betrag=%s score3_count=%d",
                tx.id, tx.betrag, len(score3_treffer),
            )

            # Issue #546: Eingangsrechnung ohne jede Kategorie nicht automatisch buchen -
            # _buche_pfad_a() bräche ab und der Rollback verwürfe alle bisherigen Buchungen
            # dieses Laufs; die Transaktion bleibt offen, beim manuellen Abgleich wird die
            # Kategorie abgefragt
            if (
                len(score3_treffer) == 1
                and score3_treffer[0].typ == "eingang"
                and not (unternehmen and unternehmen.ist_kleinunternehmer)
                and _eingangs_kategorie_id(score3_treffer[0]) is None
            ):
                offen += 1
            elif len(score3_treffer) == 1:
                _, forderung = _buche_pfad_a(db, tx, score3_treffer[0], unternehmen=unternehmen)
                gebucht += 1
                if forderung:
                    forderungen += 1
                    logger.info("auto_buchen: Forderung angelegt id=%s betrag=%s", forderung.id, forderung.betrag)
                else:
                    logger.info("auto_buchen: kein Surplus → keine Forderung")
            elif tx.kategorie_id:
                eintrag_b = _buche_pfad_b(db, tx)
                hinweis = hinweis or hinweis_freie_ig_buchung(eintrag_b)
                gebucht += 1
            else:
                offen += 1
        except Exception:
            logger.exception("auto_buchen tx=%s Fehler", tx.id if tx else "?")
            db.rollback()
            hinweis = None  # Rollback verwirft auch die bisher gebuchten Transaktionen
            fehler += 1

    db.commit()
    return AutoBuchenResult(gebucht=gebucht, offen=offen, forderungen=forderungen, fehler=fehler, import_id=import_id,
                            hinweis=hinweis)


@router.get("/{konto_id}/jahre")
def transaktionsjahre(konto_id: int, db: Session = Depends(get_db)) -> list[int]:
    """Issue #565: Jahre mit Transaktionen dieses Kontos (absteigend) für die Jahresauswahl."""
    from sqlalchemy import extract
    jahre = (
        db.query(extract("year", BankTransaktion.datum))
        .filter(BankTransaktion.konto_id == konto_id)
        .distinct()
        .all()
    )
    return sorted({int(j[0]) for j in jahre if j[0] is not None}, reverse=True)


@router.get("/{konto_id}", response_model=BankTransaktionenListResponse)
def get_transaktionen(
    konto_id: int,
    limit: int = 200,
    offset: int = 0,
    von: Optional[date] = None,
    bis: Optional[date] = None,
    db: Session = Depends(get_db),
):
    if not db.query(Konto).filter(Konto.id == konto_id).first():
        raise HTTPException(status_code=404, detail="Konto nicht gefunden.")

    q = db.query(BankTransaktion).filter(BankTransaktion.konto_id == konto_id)
    if von is not None:
        q = q.filter(BankTransaktion.datum >= von)
    if bis is not None:
        q = q.filter(BankTransaktion.datum <= bis)

    total = q.count()
    txs = q.order_by(BankTransaktion.datum.desc()).offset(offset).limit(limit).all()

    rechnung_ids = [tx.rechnung_id for tx in txs if tx.rechnung_id]
    journal_ids = [tx.journal_id for tx in txs if tx.journal_id and tx.rechnung_id]

    rechnungen_map = {r.id: r for r in db.query(Rechnung).filter(Rechnung.id.in_(rechnung_ids)).all()} if rechnung_ids else {}
    journale_map = {j.id: j for j in db.query(Journaleintrag).filter(Journaleintrag.id.in_(journal_ids)).all()} if journal_ids else {}

    weitere = _weitere_rechnungen(db, [tx.id for tx in txs if tx.journal_id])
    antworten = []
    for tx in txs:
        resp = _enriche_tx(tx, rechnungen_map, journale_map)
        if tx.id in weitere and resp.rechnung_info:
            resp.weitere_rechnungen = [nr for nr in weitere[tx.id] if nr != resp.rechnung_info.rechnungsnummer]
        antworten.append(resp)
    return BankTransaktionenListResponse(total=total, transaktionen=antworten)


@router.patch("/transaktion/{tx_id}", response_model=BankTransaktionResponse)
def klassifiziere_transaktion(
    tx_id: int,
    data: TransaktionKlassifizierung,
    db: Session = Depends(get_db),
):
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    gesetzt = data.model_fields_set
    if "ist_geschaeftlich" in gesetzt:
        tx.ist_geschaeftlich = data.ist_geschaeftlich
    if "ist_privatentnahme" in gesetzt:
        tx.ist_privatentnahme = data.ist_privatentnahme
    if "ist_einlage" in gesetzt:
        tx.ist_einlage = data.ist_einlage
    if "ignoriert" in gesetzt:
        tx.ignoriert = data.ignoriert
    if "kategorie_id" in gesetzt:
        tx.kategorie_id = data.kategorie_id
    # Notiz nur anfassen, wenn sie mitgeschickt wurde – sonst würde jede Klassifizierung sie leeren
    if "notiz" in gesetzt:
        tx.notiz = (data.notiz or "").strip() or None
    if gesetzt & {"ist_geschaeftlich", "ist_privatentnahme", "ist_einlage", "ignoriert", "kategorie_id"}:
        tx.user_ueberschrieben = True
    db.commit()
    db.refresh(tx)
    return _enriche_tx(tx, {}, {})


@router.delete("/import/{import_id}", status_code=204)
def loesche_import(import_id: int, db: Session = Depends(get_db)):
    bank_import = db.query(BankImport).filter(BankImport.id == import_id).first()
    if not bank_import:
        raise HTTPException(status_code=404, detail="Import nicht gefunden.")
    db.query(BankTransaktion).filter(BankTransaktion.import_id == import_id).delete()
    db.delete(bank_import)
    db.commit()


@router.get("/transaktion/{tx_id}/abgleich", response_model=list[AbgleichVorschlag])
def abgleich_transaktion(tx_id: int, db: Session = Depends(get_db)):
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")

    offene = _offene_rechnungen_fuer_tx(db, tx)

    vorschlaege = []
    for rechnung in offene:
        score, bm, nm, nam = _abgleich_score(rechnung, tx)
        if score >= 1:
            restbetrag = rechnung.brutto_gesamt - rechnung.bezahlt_betrag
            skonto = _sammel_skonto(rechnung, tx.datum, abs(restbetrag))
            vorschlaege.append(AbgleichVorschlag(
                rechnung_id=rechnung.id,
                typ=rechnung.typ,
                dokument_typ=rechnung.dokument_typ or "Rechnung",
                rechnungsnummer=rechnung.rechnungsnummer or "?",
                externe_belegnr=rechnung.externe_belegnr or None,
                partner=_partner_name(rechnung),
                datum=rechnung.datum,
                brutto_gesamt=rechnung.brutto_gesamt,
                restbetrag=restbetrag,
                score=score,
                betrag_match=bm,
                nummer_match=nm,
                name_match=nam,
                skonto_betrag=skonto,
                skonto_bis=rechnung.datum + timedelta(days=rechnung.skonto_tage) if skonto is not None else None,
                sammel_moeglich=_sammel_moeglich(rechnung),
            ))

    vorschlaege.sort(key=lambda v: v.score, reverse=True)
    return vorschlaege


def _buchbar(tx: Optional[BankTransaktion]) -> BankTransaktion:
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    if not tx.ist_geschaeftlich:
        raise HTTPException(status_code=409, detail="nicht_geschaeftlich")
    if tx.ignoriert:
        raise HTTPException(status_code=409, detail="ignoriert")
    if tx.journal_id:
        raise HTTPException(status_code=409, detail="bereits_gebucht")
    return tx


@router.post("/transaktion/{tx_id}/sammel-vorschau", response_model=SammelVorschau)
def sammel_vorschau(tx_id: int, data: SammelRequest = Body(...), db: Session = Depends(get_db)):
    """Issue #686: wie würde die Zahlung auf die ausgewählten Rechnungen verteilt?"""
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    return _sammel_verteilung(_sammel_rechnungen(db, tx, data.rechnung_ids), abs(tx.betrag), tx.datum)


@router.post("/transaktion/{tx_id}/buchen-sammel", response_model=BankTransaktionResponse, status_code=201)
def buche_sammel(tx_id: int, data: SammelRequest = Body(...), db: Session = Depends(get_db)):
    """Issue #686: eine Transaktion auf mehrere Rechnungen buchen (Verteilung wie die Vorschau)."""
    from database.models import BankTransaktionRechnung

    tx = _buchbar(db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first())
    rechnungen = {r.id: r for r in _sammel_rechnungen(db, tx, data.rechnung_ids)}
    verteilung = _sammel_verteilung(list(rechnungen.values()), abs(tx.betrag), tx.datum)
    zu_buchen = [p for p in verteilung.positionen if p.betrag > 0]
    erste: Optional[tuple[int, int]] = None
    forderung = None
    for n, pos in enumerate(zu_buchen):
        rechnung = rechnungen[pos.rechnung_id]
        letzte = n == len(zu_buchen) - 1
        try:
            eintrag, f = _buche_pfad_a(
                db, tx, rechnung, pos.betrag,
                verfuegbar=pos.betrag + (verteilung.ueberschuss if letzte else Decimal("0")),
            )
        except HTTPException as e:
            if e.detail == "keine_kategorie":
                raise HTTPException(
                    status_code=422,
                    detail=f"{rechnung.rechnungsnummer} hat keine Kategorie. Gleiche diese Rechnung bitte einzeln ab.",
                ) from e
            raise
        forderung = forderung or f
        db.add(BankTransaktionRechnung(transaktion_id=tx.id, rechnung_id=rechnung.id, journal_id=eintrag.id,
                                       betrag=pos.betrag, skonto=pos.skonto))
        if erste is None:
            erste = (rechnung.id, eintrag.id)
    if erste is None:
        raise HTTPException(status_code=422, detail="Keine Rechnung zu buchen.")
    tx.rechnung_id, tx.journal_id = erste   # _buche_pfad_a setzt jeweils die letzte
    db.commit()
    db.refresh(tx)

    resp = _antwort_mit_rechnung(db, tx)
    if forderung:
        resp.forderung_id = forderung.id
    return resp


def _weitere_rechnungen(db: Session, tx_ids: list[int]) -> dict[int, list[str]]:
    """Issue #686: Nummern der weiteren Rechnungen je Sammelzahlung (ohne die erste in rechnung_id)."""
    from database.models import BankTransaktionRechnung
    if not tx_ids:
        return {}
    zeilen = (
        db.query(BankTransaktionRechnung.transaktion_id, BankTransaktionRechnung.rechnung_id, Rechnung.rechnungsnummer)
        .join(Rechnung, Rechnung.id == BankTransaktionRechnung.rechnung_id)
        .filter(BankTransaktionRechnung.transaktion_id.in_(tx_ids), BankTransaktionRechnung.journal_id.isnot(None))
        .order_by(BankTransaktionRechnung.id)
        .all()
    )
    ergebnis: dict[int, list[tuple[int, str]]] = {}
    for tx_id, rid, nr in zeilen:
        ergebnis.setdefault(tx_id, []).append((rid, nr or "?"))
    return {tx_id: [nr for rid, nr in liste] for tx_id, liste in ergebnis.items()}


def _antwort_mit_rechnung(db: Session, tx: BankTransaktion) -> BankTransaktionResponse:
    resp = _enriche_tx(tx, {}, {})
    if tx.rechnung_id:
        r = db.query(Rechnung).filter(Rechnung.id == tx.rechnung_id).first()
        j = db.query(Journaleintrag).filter(Journaleintrag.id == tx.journal_id).first() if tx.journal_id else None
        if r:
            resp.rechnung_info = RechnungKurzinfo(
                rechnungsnummer=r.rechnungsnummer or "?",
                partner=_partner_name(r),
                brutto_gesamt=r.brutto_gesamt,
                gebuchter_betrag=j.brutto_betrag if j else abs(tx.betrag),
            )
            resp.weitere_rechnungen = [nr for nr in _weitere_rechnungen(db, [tx.id]).get(tx.id, [])
                                       if nr != (r.rechnungsnummer or "?")]
    return resp


@router.post("/transaktion/{tx_id}/buchen", response_model=BankTransaktionResponse, status_code=201)
def buche_transaktion(
    tx_id: int,
    data: BuchungsRequest = Body(...),
    db: Session = Depends(get_db),
):
    """Einzelne Transaktion manuell buchen."""
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    if not tx.ist_geschaeftlich:
        raise HTTPException(status_code=409, detail="nicht_geschaeftlich")
    if tx.ignoriert:
        raise HTTPException(status_code=409, detail="ignoriert")
    if tx.journal_id:
        raise HTTPException(status_code=409, detail="bereits_gebucht")

    forderung = None
    hinweis = None
    if data.rechnung_id:
        rechnung = db.query(Rechnung).filter(Rechnung.id == data.rechnung_id).first()
        if not rechnung:
            raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
        if rechnung.ist_entwurf:
            raise HTTPException(status_code=409, detail="Entwürfe können nicht kassiert werden.")
        if rechnung.storniert:
            raise HTTPException(status_code=409, detail="Stornierte Rechnungen können nicht bezahlt werden.")
        restbetrag = abs(rechnung.brutto_gesamt - rechnung.bezahlt_betrag)
        if restbetrag <= Decimal("0.004"):
            raise HTTPException(status_code=409, detail="Rechnung ist bereits vollständig bezahlt.")
        if data.rest_privat:
            if rechnung.typ != "eingang" or rechnung.dokument_typ == "Gutschrift" or tx.betrag >= 0:
                raise HTTPException(
                    status_code=422,
                    detail="Ein privater Anteil ist nur bei Abbuchungen für Eingangsrechnungen möglich.",
                )
            if not _privatentnahme_kategorie(db):
                raise HTTPException(status_code=422, detail="Kategorie „Privatentnahme“ nicht gefunden.")

        _, forderung = _buche_pfad_a(
            db, tx, rechnung, data.betrag_zu_buchen, rest_privat=data.rest_privat,
            kategorie_id=data.kategorie_id,
        )
    else:
        if not tx.kategorie_id:
            raise HTTPException(status_code=422, detail="keine_kategorie")
        hinweis = hinweis_freie_ig_buchung(_buche_pfad_b(db, tx))

    db.commit()
    db.refresh(tx)

    resp = _enriche_tx(tx, {}, {})
    if tx.rechnung_id:
        r = db.query(Rechnung).filter(Rechnung.id == tx.rechnung_id).first()
        j = db.query(Journaleintrag).filter(Journaleintrag.id == tx.journal_id).first() if tx.journal_id else None
        if r:
            resp.rechnung_info = RechnungKurzinfo(
                rechnungsnummer=r.rechnungsnummer or "?",
                partner=_partner_name(r),
                brutto_gesamt=r.brutto_gesamt,
                gebuchter_betrag=j.brutto_betrag if j else abs(tx.betrag),
            )
    if forderung:
        resp.forderung_id = forderung.id
    resp.hinweis = hinweis

    return resp


# ---------------------------------------------------------------------------
# Umbuchung zwischen eigenen Konten (Geldtransit) – Community-Frage Pascal
# ---------------------------------------------------------------------------
# Bisher wurden Umbuchungen nur „ignoriert“ (#379): erfolgsneutral, aber ohne Buchung - im
# DATEV-Export wichen die Salden beider Konten vom Kontoauszug ab. Jetzt bucht jede Seite auf
# „Geldtransit“ (Kontenart Neutral: weder EÜR noch UStVA), das Transitkonto gleicht sich aus.

UMBUCHUNG_TAGE = 5


class UmbuchungGegenstueck(BaseModel):
    tx_id: int
    konto_id: int
    konto_name: str
    datum: date
    betrag: Decimal
    partner_name: Optional[str] = None
    verwendungszweck: Optional[str] = None


class UmbuchungVorschlag(BaseModel):
    gegenstuecke: list[UmbuchungGegenstueck]
    kassenstand: Decimal


class UmbuchungRequest(BaseModel):
    # transaktion = Gegenstück aus einem anderen importierten Konto (gegen_tx_id),
    # kasse = Gegenseite als Bar-Buchung (Abhebung/Einzahlung), keine = nur diese Seite
    gegenseite: str = "keine"
    gegen_tx_id: Optional[int] = None


def _geldtransit_kategorie(db: Session) -> Kategorie:
    from database.seed import GELDTRANSIT_NAME
    kat = (db.query(Kategorie)
           .filter(Kategorie.name == GELDTRANSIT_NAME, Kategorie.kontenart == "Neutral")
           .first())
    if not kat:
        raise HTTPException(status_code=422, detail="Kategorie „Geldtransit“ nicht gefunden.")
    return kat


def _umbuchung_buchbar(tx: Optional[BankTransaktion]) -> BankTransaktion:
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    if tx.journal_id:
        raise HTTPException(status_code=409, detail="bereits_gebucht")
    return tx


def _gegenstuecke(db: Session, tx: BankTransaktion) -> list[BankTransaktion]:
    """Gegenstück auf einem anderen eigenen Konto: gleicher Betrag mit umgekehrtem Vorzeichen,
    höchstens UMBUCHUNG_TAGE Tage entfernt, noch nicht gebucht. Bereits ignorierte zählen mit -
    so wurden Umbuchungen bisher behandelt. Nächstes Datum zuerst."""
    kandidaten = (
        db.query(BankTransaktion)
        .filter(BankTransaktion.konto_id != tx.konto_id,
                BankTransaktion.betrag == -tx.betrag,
                BankTransaktion.journal_id.is_(None),
                BankTransaktion.datum >= tx.datum - timedelta(days=UMBUCHUNG_TAGE),
                BankTransaktion.datum <= tx.datum + timedelta(days=UMBUCHUNG_TAGE))
        .all()
    )
    return sorted(kandidaten, key=lambda k: (abs((k.datum - tx.datum).days), k.id))


@router.get("/transaktion/{tx_id}/umbuchung", response_model=UmbuchungVorschlag)
def umbuchung_vorschlag(tx_id: int, db: Session = Depends(get_db)):
    from .journal import _get_bar_kassenstand
    tx = _umbuchung_buchbar(db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first())
    konten = {k.id: k.name for k in db.query(Konto).all()}
    return UmbuchungVorschlag(
        gegenstuecke=[UmbuchungGegenstueck(
            tx_id=g.id, konto_id=g.konto_id, konto_name=konten.get(g.konto_id, "?"), datum=g.datum,
            betrag=g.betrag, partner_name=g.partner_name, verwendungszweck=g.verwendungszweck,
        ) for g in _gegenstuecke(db, tx)],
        kassenstand=_get_bar_kassenstand(db),
    )


def _als_umbuchung_buchen(db: Session, tx: BankTransaktion, kat: Kategorie,
                          gruppe_id: Optional[int] = None) -> Journaleintrag:
    tx.kategorie_id = kat.id
    tx.ignoriert = False
    tx.ist_geschaeftlich = True
    tx.user_ueberschrieben = True
    return _buche_pfad_b(db, tx, gruppe_id=gruppe_id)


@router.post("/transaktion/{tx_id}/umbuchung", response_model=list[BankTransaktionResponse], status_code=201)
def umbuchung_buchen(tx_id: int, data: UmbuchungRequest = Body(...), db: Session = Depends(get_db)):
    """Bucht eine Transaktion als Umbuchung auf Geldtransit, auf Wunsch zusammen mit der
    Gegenseite (Gegenstück aus einem anderen Konto oder Bar-Buchung in der Kasse)."""
    from .journal import _get_bar_kassenstand
    if data.gegenseite not in ("transaktion", "kasse", "keine"):
        raise HTTPException(status_code=422, detail="gegenseite muss transaktion, kasse oder keine sein")
    tx = _umbuchung_buchbar(db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first())
    kat = _geldtransit_kategorie(db)

    gegen: Optional[BankTransaktion] = None
    if data.gegenseite == "transaktion":
        gegen = _umbuchung_buchbar(db.query(BankTransaktion).filter(BankTransaktion.id == data.gegen_tx_id).first())
        if gegen.id not in {g.id for g in _gegenstuecke(db, tx)}:
            raise HTTPException(status_code=409, detail="Die Transaktion passt nicht als Gegenstück "
                                "(anderes Konto, gleicher Betrag mit umgekehrtem Vorzeichen, höchstens "
                                f"{UMBUCHUNG_TAGE} Tage Abstand).")
    elif data.gegenseite == "kasse" and tx.betrag > 0:
        # Einzahlung aufs Konto: das Geld kommt aus der Kasse - Kassenbestand prüfen wie im Journal
        kassenstand = _get_bar_kassenstand(db)
        if tx.betrag > kassenstand:
            raise HTTPException(
                status_code=409,
                detail=f"Kassenstand nicht ausreichend. Aktueller Kassenstand: {kassenstand:.2f} €, "
                       f"Einzahlung: {tx.betrag:.2f} €.",
            )

    eigene = _als_umbuchung_buchen(db, tx, kat)
    # Beide Seiten (und eine evtl. Bar-Gegenbuchung) hängen an derselben Buchungsgruppe,
    # damit das Rückgängigmachen genau diese Buchungen trifft statt nach Betrag und Datum zu suchen.
    wurzel = eigene.gruppe_id or eigene.id
    if gegen is not None:
        _als_umbuchung_buchen(db, gegen, kat, gruppe_id=wurzel)
    elif data.gegenseite == "kasse":
        konto = db.query(Konto).filter(Konto.id == tx.konto_id).first()
        kontoname = konto.name if konto else "Bankkonto"
        felder = _felder_aus_data(JournalEintragCreate(
            datum=tx.datum,
            beschreibung=(f"Abhebung von {kontoname}" if tx.betrag < 0 else f"Einzahlung auf {kontoname}")[:255],
            kategorie_id=kat.id,
            zahlungsart="Bar",
            art="Einnahme" if tx.betrag < 0 else "Ausgabe",
            brutto_betrag=abs(tx.betrag),
            ust_satz=Decimal("0"),
            vorsteuerabzug=False,
        ), db)
        bar = Journaleintrag(belegnr=_naechste_belegnr(db, tx.datum), gruppe_id=wurzel,
                             immutable=False, **felder)
        bar.signatur = signatur_journaleintrag(bar)
        db.add(bar)

    db.commit()
    ergebnis = [tx] + ([gegen] if gegen is not None else [])
    for t in ergebnis:
        db.refresh(t)
    return [_enriche_tx(t, {}, {}) for t in ergebnis]


def _umbuchung_seiten(db: Session, eintrag: Journaleintrag) -> list[Journaleintrag]:
    """Die noch gültigen Buchungen der Umbuchungsgruppe: eigene Seite, Gegenseite und eine
    evtl. Bar-Gegenbuchung. Verknüpft über gruppe_id beim Buchen - nicht über Betrag und Datum,
    sonst kann eine gleich hohe, unbeteiligte Umbuchung mit storniert werden."""
    from utils.storno_kette import ist_storno, storno_zu
    wurzel = eintrag.gruppe_id or eintrag.id
    eintraege = (
        db.query(Journaleintrag)
        .filter((Journaleintrag.id == wurzel) | (Journaleintrag.gruppe_id == wurzel))
        .order_by(Journaleintrag.id)
        .all()
    )
    return [e for e in eintraege if not ist_storno(e) and storno_zu(db, e) is None]


@router.post("/transaktion/{tx_id}/umbuchung-rueckgaengig", response_model=list[BankTransaktionResponse], status_code=201)
def umbuchung_rueckgaengig(tx_id: int, db: Session = Depends(get_db)):
    """Macht eine Umbuchung rückgängig: GoBD-konforme Stornobuchung der eigenen Seite und - falls
    mitgebucht - der Gegenseite (Gegenstück aus einem anderen Konto oder Bar-Buchung in der Kasse).
    Storniert wird ausschließlich die Buchungsgruppe dieser Umbuchung. Die Transaktionen werden
    wieder frei und können neu klassifiziert oder gebucht werden."""
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    if not tx.journal_id:
        raise HTTPException(status_code=409, detail="Transaktion ist nicht gebucht.")

    kat = _geldtransit_kategorie(db)
    eintrag = db.query(Journaleintrag).filter(Journaleintrag.id == tx.journal_id).first()
    if not eintrag or eintrag.kategorie_id != kat.id:
        raise HTTPException(status_code=409, detail="Die Buchung ist keine Umbuchung.")

    seiten = _umbuchung_seiten(db, eintrag)
    journal_ids = [s.id for s in seiten]
    transaktionen = (
        db.query(BankTransaktion)
        .filter(BankTransaktion.journal_id.in_(journal_ids))
        .order_by(BankTransaktion.id)
        .all()
        if journal_ids else []
    )

    grund = "Umbuchung im Bank-Import rückgängig gemacht"
    for journal_id in journal_ids:
        storno_eintrag(journal_id, StornoRequest(grund=grund), db)
    for t in transaktionen:
        t.journal_id = None
        t.kategorie_id = None
    db.commit()
    for t in transaktionen:
        db.refresh(t)
    return [_enriche_tx(t, {}, {}) for t in transaktionen]


class JournalVerknuepfenRequest(BaseModel):
    journal_id: int


@router.post("/transaktion/{tx_id}/journal-verknuepfen", response_model=BankTransaktionResponse)
def journal_verknuepfen(
    tx_id: int,
    data: JournalVerknuepfenRequest = Body(...),
    db: Session = Depends(get_db),
):
    """Verknüpft eine Bank-Transaktion mit einem bereits erstellten Journaleintrag.
    Wird genutzt wenn der Nutzer via BuchungForm direkt bucht (ohne buche_transaktion-Endpoint).
    """
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    if tx.journal_id:
        # Umhaengen erlauben, wenn die aktuell verknuepfte Buchung inzwischen storniert wurde
        # (Issue #322) - sonst bleibt die Bank-Zeile dauerhaft an einer toten Buchung haengen,
        # ohne Weg zurueck ueber die API (die gueltige Neubuchung landet i.d.R. bereits ueber
        # update_eintrag() automatisch hier, das deckt aber nicht storno_eintrag()/
        # storno_rechnung(), wo es keine automatische Nachfolgebuchung gibt).
        alt = db.query(Journaleintrag).filter(Journaleintrag.id == tx.journal_id).first()
        from utils.storno_kette import storno_zu
        alt_ist_storniert = alt is not None and storno_zu(db, alt) is not None  # Issue #601
        if not alt_ist_storniert:
            raise HTTPException(status_code=409, detail="bereits_verknuepft")

    eintrag = db.query(Journaleintrag).filter(Journaleintrag.id == data.journal_id).first()
    if not eintrag:
        raise HTTPException(status_code=404, detail="Journaleintrag nicht gefunden.")

    tx.journal_id = data.journal_id
    db.commit()
    db.refresh(tx)
    return _enriche_tx(tx, {}, {})


@router.delete("/transaktion/{tx_id}", status_code=204)
def loesche_transaktion(tx_id: int, db: Session = Depends(get_db)):
    tx = db.query(BankTransaktion).filter(BankTransaktion.id == tx_id).first()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaktion nicht gefunden.")
    db.delete(tx)
    db.commit()


@router.delete("/{konto_id}/gebuchte", status_code=204)
def loesche_gebuchte(konto_id: int, db: Session = Depends(get_db)):
    """Löscht alle gebuchten Transaktionen eines Kontos (Bereinigung)."""
    db.query(BankTransaktion).filter(
        BankTransaktion.konto_id == konto_id,
        BankTransaktion.journal_id.isnot(None),
    ).delete()
    db.commit()


@router.delete("/{konto_id}/ungebuchte", status_code=204)
def loesche_ungebuchte(konto_id: int, db: Session = Depends(get_db)):
    """Löscht alle ungebuchten Transaktionen eines Kontos (Import-Abbruch)."""
    db.query(BankTransaktion).filter(
        BankTransaktion.konto_id == konto_id,
        BankTransaktion.journal_id.is_(None),
    ).delete()
    db.commit()
