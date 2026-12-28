"""
GoBD-Export für Betriebsprüfung (Z3-Datenträgerüberlassung).

Erzeugt ein ZIP-Archiv mit:
  - journal.csv                  IDEA-kompatibles Journal
  - tagesabschluesse.csv         Alle Tagesabschlüsse
  - kategorien.csv               Kategorie-Stammdaten
  - kunden.csv                   Kunden-Stammdaten
  - lieferanten.csv              Lieferanten-Stammdaten
  - integritaetspruefung.csv     SHA-256-Signaturprüfung
  - aenderungsprotokoll.csv      Nachträgliche Software-Eingriffe auf versiegelte Zeilen
  - index.xml                    GDPdU-Beschreibungsdatei
  - gobd_pruefbericht.pdf        Zusammenfassender Prüfbericht

CSV-Format: UTF-8 mit BOM, Semikolon-getrennt, Dezimalkomma, Datum DD.MM.YYYY
"""

import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from database.connection import APP_DATA_DIR
from database.models import (
    AenderungsProtokoll,
    Beleg,
    Journaleintrag,
    Kategorie,
    Kunde,
    Lieferant,
    Rechnung,
    Tagesabschluss,
    Unternehmen,
)
from utils.app_version import app_version
from utils.signatur import signatur_journaleintrag, signatur_tagesabschluss


# ---------------------------------------------------------------------------
# Hilfs-Formatierungen (IDEA-kompatibel)
# ---------------------------------------------------------------------------

def _fmt_decimal(val: Any) -> str:
    """Dezimalzahl mit Dezimalkomma, 2 Nachkommastellen."""
    try:
        n = Decimal(str(val))
        formatted = f"{abs(n):.2f}".replace(".", ",")
        return f"-{formatted}" if n < 0 else formatted
    except Exception:
        return "0,00"


def _fmt_date(val: Any) -> str:
    """date/str → DD.MM.YYYY."""
    if isinstance(val, date):
        return val.strftime("%d.%m.%Y")
    try:
        s = str(val)[:10]
        y, m, d_str = s.split("-")
        return f"{d_str}.{m}.{y}"
    except Exception:
        return str(val)


def _fmt_datetime(val: Any) -> str:
    """datetime/str → DD.MM.YYYY HH:MM:SS."""
    if isinstance(val, datetime):
        return val.strftime("%d.%m.%Y %H:%M:%S")
    try:
        s = str(val)
        date_part = s[:10]
        time_part = s[11:19] if len(s) > 10 else "00:00:00"
        y, m, d_str = date_part.split("-")
        return f"{d_str}.{m}.{y} {time_part}"
    except Exception:
        return str(val)


def _fmt_bool(val: Any) -> str:
    """bool → Ja/Nein."""
    return "Ja" if val else "Nein"


def _csv_zelle(wert: str) -> str:
    """Wert semikolon-sicher machen (bei Bedarf in Anführungszeichen)."""
    s = str(wert) if wert is not None else ""
    if ";" in s or '"' in s or "\n" in s:
        s = '"' + s.replace('"', '""') + '"'
    return s


def _make_csv(header: list[str], rows: list[list[str]]) -> bytes:
    """
    Erzeugt CSV-Bytes: UTF-8 mit BOM, Semikolon-getrennt.
    IDEA-kompatibel (Dezimalkomma bereits in den Werten enthalten).
    """
    lines = []
    lines.append(";".join(_csv_zelle(h) for h in header))
    for row in rows:
        lines.append(";".join(_csv_zelle(c) for c in row))
    content = "\n".join(lines) + "\n"
    # UTF-8 BOM für Excel/IDEA-Kompatibilität
    return b"\xef\xbb\xbf" + content.encode("utf-8")


# ---------------------------------------------------------------------------
# Einzelne CSV-Exporte
# ---------------------------------------------------------------------------

def export_journal_csv(db: Session, jahr: int, kontenrahmen: str = "SKR03") -> tuple[bytes, int]:
    """Journal als CSV. Gibt (bytes, anzahl_datensaetze) zurück."""
    eintraege = (
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.immutable == True,
        )
        .order_by(Journaleintrag.datum.asc(), Journaleintrag.id.asc())
        .all()
    )
    # Auf Jahr filtern
    eintraege = [e for e in eintraege if e.datum.year == jahr]

    konto_spalte = f"SKR-Konto ({kontenrahmen})"
    header = [
        "Lfd. Nr.", "Datum", "Belegnummer", "Ext. Belegnummer", "Beschreibung",
        "Art", "Zahlungsart", "Kategorie", konto_spalte,
        "Netto-Betrag (EUR)", "USt-Satz (%)", "USt-Betrag (EUR)", "Vorsteuer-Betrag (EUR)", "Brutto-Betrag (EUR)",
        "Vorsteuerabzug", "Steuerbefreiung", "Sonderfall", "Kunde/Lieferant",
        "Signatur (SHA-256)", "Erstellt am",
    ]
    rows = []
    for lfd, e in enumerate(eintraege, 1):
        kat_name = e.kategorie.name if e.kategorie else ""
        konto = ""
        if e.kategorie:
            if kontenrahmen == "SKR04":
                konto = e.kategorie.konto_skr04 or ""
            elif kontenrahmen == "SKR49":
                konto = e.kategorie.konto_skr49 or ""
            else:
                konto = e.kategorie.konto_skr03 or ""

        kunde_name = ""
        if e.kunde:
            teile = []
            if e.kunde.firmenname:
                teile.append(e.kunde.firmenname)
            if e.kunde.vorname or e.kunde.nachname:
                teile.append(f"{e.kunde.vorname or ''} {e.kunde.nachname or ''}".strip())
            kunde_name = ", ".join(t for t in teile if t)

        # USt-Betrag: bei Einnahmen = vereinnahmte USt; bei Ausgaben mit Reverse Charge = selbst
        # geschuldete USt (ig_erwerb/§13b); bei normalen Ausgaben = 0 (die gezahlte USt ist Vorsteuer)
        ist_reverse_charge = e.ust_sonderfall in ("ig_erwerb", "13b_abs1", "13b_abs2")
        if e.art == "Einnahme" or ist_reverse_charge:
            ust_betrag_csv = e.ust_betrag
        else:
            ust_betrag_csv = Decimal(0)

        # Vorsteuer-Betrag: tatsächlich abziehbarer Anteil (berücksichtigt vorsteuer_prozent der
        # Kategorie, z.B. nur 70% bei Bewirtungskosten); bei Einnahmen immer 0
        vorsteuer_betrag_csv = e.vorsteuer_betrag if e.art == "Ausgabe" else Decimal(0)

        rows.append([
            str(lfd),
            _fmt_date(e.datum),
            e.belegnr,
            e.externe_belegnr or "",
            e.beschreibung,
            e.art,
            e.zahlungsart,
            kat_name,
            konto,
            _fmt_decimal(e.netto_betrag),
            _fmt_decimal(e.ust_satz),
            _fmt_decimal(ust_betrag_csv),
            _fmt_decimal(vorsteuer_betrag_csv),
            _fmt_decimal(e.brutto_betrag),
            _fmt_bool(e.vorsteuerabzug),
            e.steuerbefreiung_grund or "",
            e.ust_sonderfall or "",
            kunde_name,
            e.signatur or "",
            _fmt_datetime(e.erstellt_am),
        ])

    return _make_csv(header, rows), len(rows)


def export_tagesabschluesse_csv(db: Session, jahr: int) -> tuple[bytes, int]:
    """Tagesabschlüsse als CSV. Gibt (bytes, anzahl_datensaetze) zurück."""
    abschluesse = (
        db.query(Tagesabschluss)
        .filter(Tagesabschluss.immutable == True)
        .order_by(Tagesabschluss.datum.asc())
        .all()
    )
    abschluesse = [a for a in abschluesse if a.datum.year == jahr]

    header = [
        "Datum", "Uhrzeit", "Anfangsbestand (EUR)", "Einnahmen Bar (EUR)",
        "Ausgaben Bar (EUR)", "Soll-Endbestand (EUR)", "Ist-Endbestand (EUR)",
        "Differenz (EUR)", "Differenz-Buchungsart", "Differenz-Begründung",
        "Kassenbewegungen Anzahl", "Signatur (SHA-256)", "Erstellt am",
    ]
    rows = []
    for a in abschluesse:
        rows.append([
            _fmt_date(a.datum),
            str(a.uhrzeit)[:8],
            _fmt_decimal(a.anfangsbestand),
            _fmt_decimal(a.einnahmen_bar),
            _fmt_decimal(a.ausgaben_bar),
            _fmt_decimal(a.soll_endbestand),
            _fmt_decimal(a.ist_endbestand),
            _fmt_decimal(a.differenz),
            a.differenz_buchungsart or "",
            a.differenz_begruendung or "",
            str(a.kassenbewegungen_anzahl),
            a.signatur or "",
            _fmt_datetime(a.erstellt_am),
        ])

    return _make_csv(header, rows), len(rows)


def export_kategorien_csv(db: Session) -> tuple[bytes, int]:
    """Kategorie-Stammdaten als CSV."""
    kategorien = (
        db.query(Kategorie)
        .order_by(Kategorie.id.asc())
        .all()
    )
    header = [
        "ID", "Name", "Kontenart", "SKR03-Konto", "SKR04-Konto", "SKR49-Konto",
        "EKS-Kategorie", "EÜR-Zeile", "Vorsteuer (%)", "Standard-USt-Satz (%)",
        "Systemkategorie", "Erstellt am",
    ]
    rows = []
    for k in kategorien:
        rows.append([
            str(k.id),
            k.name,
            k.kontenart,
            k.konto_skr03 or "",
            k.konto_skr04 or "",
            k.konto_skr49 or "",
            k.eks_kategorie or "",
            str(k.euer_zeile) if k.euer_zeile is not None else "",
            _fmt_decimal(k.vorsteuer_prozent),
            str(k.ust_satz_standard),
            _fmt_bool(k.ist_system),
            _fmt_datetime(k.erstellt_am),
        ])

    return _make_csv(header, rows), len(rows)


def export_aenderungsprotokoll_csv(db: Session) -> tuple[bytes, int]:
    """GoBD-Änderungsprotokoll als CSV (Issue #385) - Nachweis nachträglicher
    Software-Eingriffe (Migrationen) auf bereits versiegelte Zeilen. Nicht jahresgefiltert,
    da ein einzelner Eintrag mehrere Wirtschaftsjahre gleichzeitig betreffen kann."""
    eintraege = (
        db.query(AenderungsProtokoll)
        .order_by(AenderungsProtokoll.id.asc())
        .all()
    )
    header = [
        "ID", "Tabelle", "Datensatz-ID", "Feld", "Alter Wert", "Neuer Wert",
        "Migrations-Version", "Grund", "Erstellt am",
    ]
    rows = []
    for e in eintraege:
        rows.append([
            str(e.id),
            e.tabelle,
            str(e.datensatz_id),
            e.feld,
            e.alter_wert or "",
            e.neuer_wert or "",
            str(e.migration_version),
            e.grund,
            _fmt_datetime(e.erstellt_am),
        ])

    return _make_csv(header, rows), len(rows)


def export_kunden_csv(db: Session) -> tuple[bytes, int]:
    """Kunden-Stammdaten als CSV."""
    kunden = (
        db.query(Kunde)
        .order_by(Kunde.id.asc())
        .all()
    )
    header = [
        "ID", "Kundennummer", "Firmenname", "Vorname", "Nachname",
        "Straße", "Hausnummer", "PLZ", "Ort", "Land",
        "USt-IdNr.", "E-Mail", "Telefon", "Mobil",
        "Ist Verein", "Ist gemeinnützig",
        "Aktiv", "Erstellt am", "Zusatzfelder", "Adresszusatz", "Weitere E-Mail (CC)",
    ]
    from utils.zusatzfelder import lesbare_werte  # Migration 222
    rows = []
    for k in kunden:
        rows.append([
            str(k.id),
            k.kundennummer or "",
            k.firmenname or "",
            k.vorname or "",
            k.nachname or "",
            k.strasse or "",
            k.hausnummer or "",
            k.plz or "",
            k.ort or "",
            k.land,
            k.ust_idnr or "",
            k.email or "",
            k.telefon or "",
            k.mobil or "",
            _fmt_bool(k.ist_verein),
            _fmt_bool(k.ist_gemeinnuetzig),
            _fmt_bool(k.aktiv),
            _fmt_datetime(k.erstellt_am),
            "; ".join(f"{b}: {w}" for b, w in lesbare_werte(db, "kunde", k.zusatzfelder).items()),
            k.adresszusatz or "",  # Issue #720
            k.email_cc or "",
        ])

    return _make_csv(header, rows), len(rows)


def export_lieferanten_csv(db: Session) -> tuple[bytes, int]:
    """Lieferanten-Stammdaten als CSV."""
    lieferanten = (
        db.query(Lieferant)
        .order_by(Lieferant.id.asc())
        .all()
    )
    header = [
        "ID", "Lieferantennummer", "Firmenname", "Vorname", "Nachname",
        "Straße", "Hausnummer", "PLZ", "Ort", "Land",
        "USt-IdNr.", "E-Mail", "Telefon", "Mobil",
        "Aktiv", "Erstellt am",
    ]
    rows = []
    for l in lieferanten:
        rows.append([
            str(l.id),
            l.lieferantennummer or "",
            l.firmenname,
            l.vorname or "",
            l.nachname or "",
            l.strasse or "",
            l.hausnummer or "",
            l.plz or "",
            l.ort or "",
            l.land,
            l.ust_idnr or "",
            l.email or "",
            l.telefon or "",
            l.mobil or "",
            _fmt_bool(l.aktiv),
            _fmt_datetime(l.erstellt_am),
        ])

    return _make_csv(header, rows), len(rows)


def _finde_id_luecken(alle_ids: list[int]) -> list[int]:
    """Findet fehlende IDs innerhalb der kleinsten/größten vorhandenen ID.

    Journaleintrag/Tagesabschluss verwenden ein einfaches INTEGER PRIMARY KEY (SQLite-
    rowid-Alias, kein AUTOINCREMENT) - eine zurückgerollte, nie committete Transaktion
    hinterlässt dadurch KEINE Lücke. Da kein Anwendungscode jemals eine Zeile dieser
    Tabellen löscht (weder Entwurf noch versiegelt), beweist eine Lücke in der ID-Folge,
    dass eine Zeile außerhalb der App entfernt wurde (Issue #385 - einfachere Alternative
    zur vollen Signaturverkettung, siehe Diskussion in Issue #385/#32).

    BEKANNTE EINSCHRÄNKUNG: Diese min/max-basierte Prüfung erkennt nur Lücken INNERHALB
    der vorhandenen ID-Spanne. Wird ausgerechnet der älteste oder neueste Datensatz
    gelöscht, verschiebt sich einfach die sichtbare Grenze - keine Lücke erkennbar. Genau
    diesen Fall (inkl. der stärkeren Angriffsfläche bei mehreren Nutzern) würde erst eine
    echte Signaturverkettung mit externem Zeitstempel abdecken (zurückgestellt, siehe #385).
    """
    if not alle_ids:
        return []
    vorhanden = set(alle_ids)
    return [i for i in range(min(alle_ids), max(alle_ids) + 1) if i not in vorhanden]


def export_integritaet_csv(db: Session, jahr: int) -> tuple[bytes, dict]:
    """
    Prüft alle SHA-256-Signaturen und erzeugt Integritäts-CSV.
    Gibt (bytes, stats_dict) zurück.
    stats = {gesamt, gueltig, ungueltig, ohne_signatur, journal_id_luecken, tagesabschluss_id_luecken}

    Die ID-Lücken-Prüfung läuft bewusst global über ALLE Journaleintrag-/Tagesabschluss-
    Zeilen (nicht nur immutable, nicht jahresgefiltert) - die ID-Folge ist global
    fortlaufend, ein Datensatz eines anderen Jahres oder ein noch offener Entwurf zwischen
    zwei geprüften Zeilen ist kein Fehler, sondern normal.
    """
    alle_journal_ids = [i for (i,) in db.query(Journaleintrag.id).all()]
    journal_id_luecken = _finde_id_luecken(alle_journal_ids)

    alle_ta_ids = [i for (i,) in db.query(Tagesabschluss.id).all()]
    tagesabschluss_id_luecken = _finde_id_luecken(alle_ta_ids)
    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.immutable == True)
        .order_by(Journaleintrag.datum.asc(), Journaleintrag.id.asc())
        .all()
    )
    eintraege = [e for e in eintraege if e.datum.year == jahr]

    abschluesse = (
        db.query(Tagesabschluss)
        .filter(Tagesabschluss.immutable == True)
        .order_by(Tagesabschluss.datum.asc())
        .all()
    )
    abschluesse = [a for a in abschluesse if a.datum.year == jahr]

    header = [
        "Datensatz-Typ", "ID", "Datum", "Referenz",
        "Gespeicherte Signatur", "Berechnete Signatur", "Status",
    ]
    rows = []
    gesamt = gueltig = ungueltig = ohne = 0

    for e in eintraege:
        gesamt += 1
        berechnet = signatur_journaleintrag(e)
        if not e.signatur:
            status = "OHNE SIGNATUR"
            ohne += 1
        elif e.signatur == berechnet:
            status = "GÜLTIG"
            gueltig += 1
        else:
            status = "UNGÜLTIG"
            ungueltig += 1
        rows.append([
            "Journaleintrag",
            str(e.id),
            _fmt_date(e.datum),
            e.belegnr,
            e.signatur or "",
            berechnet,
            status,
        ])

    for a in abschluesse:
        gesamt += 1
        berechnet = signatur_tagesabschluss(a)
        if not a.signatur:
            status = "OHNE SIGNATUR"
            ohne += 1
        elif a.signatur == berechnet:
            status = "GÜLTIG"
            gueltig += 1
        else:
            status = "UNGÜLTIG"
            ungueltig += 1
        rows.append([
            "Tagesabschluss",
            str(a.id),
            _fmt_date(a.datum),
            str(a.datum),
            a.signatur or "",
            berechnet,
            status,
        ])

    for luecken_id in journal_id_luecken:
        rows.append([
            "Journaleintrag", str(luecken_id), "", "", "", "", "ID-LÜCKE (Datensatz fehlt)",
        ])
    for luecken_id in tagesabschluss_id_luecken:
        rows.append([
            "Tagesabschluss", str(luecken_id), "", "", "", "", "ID-LÜCKE (Datensatz fehlt)",
        ])

    stats = {
        "gesamt": gesamt,
        "gueltig": gueltig,
        "ungueltig": ungueltig,
        "ohne_signatur": ohne,
        "journal_id_luecken": journal_id_luecken,
        "tagesabschluss_id_luecken": tagesabschluss_id_luecken,
    }
    return _make_csv(header, rows), stats


# ---------------------------------------------------------------------------
# Belege
# ---------------------------------------------------------------------------

def export_belege_csv(db: Session, jahr: int) -> tuple[bytes, list[dict]]:
    """
    Belege-Index als CSV für alle immutablen Journal-Einträge des Jahres.

    Belege werden auf drei Wegen gefunden:
      1. journal.beleg_id  – Beleg direkt am Journaleintrag
      2. journal.rechnung_id → rechnung.beleg_id  – Beleg an der Rechnung,
         die diesem Journaleintrag zugrunde liegt (Normalfall bei Eingangsrechnungen)
      3. journal.rechnung_id → rechnung.original_pdf_pfad – archiviertes Original-PDF
         einer Ausgangsrechnung (kein Beleg-Datensatz, siehe pdf_kopie.py; Issue #306)

    Gibt (bytes, liste_von_beleg_infos) zurück.
    """
    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.immutable == True)
        .all()
    )
    eintraege = [e for e in eintraege if e.datum.year == jahr]

    header = [
        "Beleg-ID", "Originaldateiname", "MIME-Typ", "Dateigröße (Bytes)", "SHA256",
        "Journal-Belegnr.", "Rechnung-ID", "Hochgeladen am", "PDF/A verfügbar",
    ]
    rows = []
    beleg_infos: list[dict] = []
    seen: set[int] = set()
    seen_rechnungen: set[int] = set()

    for e in eintraege:
        # Weg 1: Belege direkt am Journaleintrag (Issue #568 Stufe 2: alle Anhänge)
        beleg_ids = [a.beleg_id for a in (e.anhaenge or [])] or ([e.beleg_id] if e.beleg_id else [])

        # Weg 2: Beleg an der verknüpften Rechnung
        rechnung_obj = None
        if e.rechnung_id:
            rechnung_obj = db.query(Rechnung).filter(Rechnung.id == e.rechnung_id).first()
            if not beleg_ids and rechnung_obj and rechnung_obj.beleg_id:
                beleg_ids = [rechnung_obj.beleg_id]

        neu_gesehen = False
        if beleg_ids:
            for beleg_id in beleg_ids:
                if beleg_id in seen:
                    continue
                seen.add(beleg_id)
                neu_gesehen = True
                beleg = db.query(Beleg).filter(Beleg.id == beleg_id).first()
                if not beleg:
                    continue
                rechnung = db.query(Rechnung).filter(Rechnung.beleg_id == beleg.id).first()
                rechnung_id = str(rechnung.id) if rechnung else ""

                rows.append([
                    str(beleg.id),
                    beleg.original_name,
                    beleg.mime_type or "",
                    str(beleg.dateigroesse or ""),
                    beleg.sha256 or "",
                    e.belegnr,
                    rechnung_id,
                    _fmt_datetime(beleg.hochgeladen_am),
                    _fmt_bool(bool(beleg.beleg_pdfa_pfad)),
                ])
                beleg_infos.append({"art": "beleg", "beleg": beleg, "journal_belegnr": e.belegnr})
        if neu_gesehen:
            continue

        # Weg 3: Ausgangsrechnung – eigenes archiviertes Original-PDF, kein Beleg-Datensatz
        if rechnung_obj:
            _originale_aufnehmen(rechnung_obj, e.belegnr, rows, beleg_infos, seen_rechnungen)

    # Weg 4 (Issue #662): finalisierte Rechnungen des Jahres ohne (versiegelte) Zahlung – ein
    # gedrucktes oder versandtes Original ist ein Beleg, auch solange die Rechnung offen ist.
    # Bisher fehlten unbezahlte Ausgangsrechnungen und Eingangsrechnungen ganz im Export.
    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.ist_entwurf == False,
            Rechnung.dokument_typ.in_(BELEG_DOKUMENTTYPEN),
            Rechnung.datum >= date(jahr, 1, 1),
            Rechnung.datum <= date(jahr, 12, 31),
        )
        .order_by(Rechnung.datum, Rechnung.id)
        .all()
    )
    for r in rechnungen:
        if r.beleg_id:
            if r.beleg_id in seen:
                continue
            seen.add(r.beleg_id)
            beleg = db.query(Beleg).filter(Beleg.id == r.beleg_id).first()
            if not beleg:
                continue
            rows.append([
                str(beleg.id),
                beleg.original_name,
                beleg.mime_type or "",
                str(beleg.dateigroesse or ""),
                beleg.sha256 or "",
                "",
                str(r.id),
                _fmt_datetime(beleg.hochgeladen_am),
                _fmt_bool(bool(beleg.beleg_pdfa_pfad)),
            ])
            beleg_infos.append({"art": "beleg", "beleg": beleg, "journal_belegnr": ""})
        else:
            _originale_aufnehmen(r, "", rows, beleg_infos, seen_rechnungen)

    return _make_csv(header, rows), beleg_infos


# Dokumente, die Buchungsbelege sind (nicht Angebot, Auftrag, Proforma, Lieferschein)
BELEG_DOKUMENTTYPEN = ("Rechnung", "Gutschrift", "Abschlagsrechnung")


def _originale_aufnehmen(rechnung_obj: Rechnung, journal_belegnr: str, rows: list,
                         beleg_infos: list, seen_rechnungen: set) -> None:
    """Archiviertes Original-PDF (Issue #306) und ggf. XRechnung-XML (Issue #530) einer
    Ausgangsrechnung aufnehmen, je Rechnung höchstens einmal."""
    if rechnung_obj.id in seen_rechnungen:
        return
    originale = [(p, endung, mime) for p, endung, mime in (
        (rechnung_obj.original_pdf_pfad, "pdf", "application/pdf"),
        (getattr(rechnung_obj, "original_xml_pfad", None), "xml", "application/xml"),
    ) if p]
    if originale:
        seen_rechnungen.add(rechnung_obj.id)
    nummer = re.sub(r"[^\w.-]", "_", rechnung_obj.rechnungsnummer or "")
    for pfad, endung, mime in originale:
        # Name im Belegverzeichnis = Dateiname im ZIP (belege/…), damit die Zuordnung eindeutig ist
        zip_name = f"ausgangsrechnung_{rechnung_obj.id}{'_' + nummer if nummer else ''}.{endung}"
        rows.append([
            "",
            zip_name,
            mime,
            "",
            "",
            journal_belegnr,
            str(rechnung_obj.id),
            "",
            _fmt_bool(False),
        ])
        beleg_infos.append({
            "art": "ausgang",
            "pfad": APP_DATA_DIR / pfad,
            "zip_name": zip_name,
        })


# ---------------------------------------------------------------------------
# Statistiken sammeln
# ---------------------------------------------------------------------------

def _sammle_statistiken(db: Session, jahr: int) -> dict:
    """Sammelt alle Kennzahlen für den PDF-Bericht."""
    from sqlalchemy import extract, func

    # Journal
    eintraege = (
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.immutable == True,
            extract("year", Journaleintrag.datum) == jahr,
        )
        .all()
    )

    anzahl_buchungen = len(eintraege)
    einnahmen_gesamt = sum(
        Decimal(str(e.brutto_betrag)) for e in eintraege if e.art == "Einnahme"
    )
    ausgaben_gesamt = sum(
        Decimal(str(e.brutto_betrag)) for e in eintraege if e.art == "Ausgabe"
    )
    stornos = sum(1 for e in eintraege if e.beschreibung.startswith("STORNO:"))
    saldo = einnahmen_gesamt - ausgaben_gesamt

    # USt-Aufschlüsselung
    ust_19 = sum(
        Decimal(str(e.ust_betrag))
        for e in eintraege
        if e.art == "Einnahme" and int(float(str(e.ust_satz))) == 19
    )
    ust_7 = sum(
        Decimal(str(e.ust_betrag))
        for e in eintraege
        if e.art == "Einnahme" and int(float(str(e.ust_satz))) == 7
    )
    netto_19 = sum(
        Decimal(str(e.netto_betrag))
        for e in eintraege
        if e.art == "Einnahme" and int(float(str(e.ust_satz))) == 19
    )
    netto_7 = sum(
        Decimal(str(e.netto_betrag))
        for e in eintraege
        if e.art == "Einnahme" and int(float(str(e.ust_satz))) == 7
    )
    steuerfrei = sum(
        Decimal(str(e.brutto_betrag))
        for e in eintraege
        if e.art == "Einnahme" and int(float(str(e.ust_satz))) == 0
    )
    vorsteuer = sum(
        Decimal(str(e.vorsteuer_betrag))
        for e in eintraege
        if e.art == "Ausgabe"
    )

    # Tagesabschlüsse
    abschluesse = (
        db.query(Tagesabschluss)
        .filter(
            Tagesabschluss.immutable == True,
            extract("year", Tagesabschluss.datum) == jahr,
        )
        .all()
    )
    anzahl_abschluesse = len(abschluesse)
    abschluesse_mit_differenz = sum(
        1 for a in abschluesse if abs(float(str(a.differenz))) > 0.005
    )
    gesamtdifferenz = sum(Decimal(str(a.differenz)) for a in abschluesse)

    return {
        "jahr": jahr,
        "exportdatum": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
        # Buchungen
        "anzahl_buchungen": anzahl_buchungen,
        "einnahmen_gesamt": einnahmen_gesamt,
        "ausgaben_gesamt": ausgaben_gesamt,
        "stornos": stornos,
        "saldo": saldo,
        # USt
        "ust_19": ust_19,
        "ust_7": ust_7,
        "netto_19": netto_19,
        "netto_7": netto_7,
        "steuerfrei": steuerfrei,
        "vorsteuer": vorsteuer,
        # Tagesabschlüsse
        "anzahl_abschluesse": anzahl_abschluesse,
        "abschluesse_mit_differenz": abschluesse_mit_differenz,
        "gesamtdifferenz": gesamtdifferenz,
    }


# ---------------------------------------------------------------------------
# GDPdU index.xml
# ---------------------------------------------------------------------------

def _generate_index_xml(unternehmen: dict, jahr: int, stats: dict, datei_infos: list[dict]) -> bytes:
    """
    GDPdU-angelehnte Beschreibungsdatei (index.xml).
    Listet alle CSV-Dateien mit ihrer Struktur auf.
    """
    exportdatum = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    firmenname = unternehmen.get("firmenname", "")
    steuernr = unternehmen.get("steuernummer") or unternehmen.get("ust_idnr") or ""

    datei_elemente = ""
    for info in datei_infos:
        datei_elemente += f"""
    <Datei>
      <Name>{info['name']}</Name>
      <Beschreibung>{info['beschreibung']}</Beschreibung>
      <Datensaetze>{info['anzahl']}</Datensaetze>
      <Format>CSV;UTF-8-BOM;Semikolon</Format>
    </Datei>"""

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<GoBD-Export xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <Version>1.0</Version>
  <Exportdatum>{exportdatum}</Exportdatum>
  <Zeitraum>
    <Von>{jahr}-01-01</Von>
    <Bis>{jahr}-12-31</Bis>
  </Zeitraum>
  <Unternehmen>
    <Name>{firmenname}</Name>
    <Steuernummer>{steuernr}</Steuernummer>
  </Unternehmen>
  <Software>
    <Name>RechnungsFee</Name>
    <Version>{app_version()}</Version>
  </Software>
  <Dateien>{datei_elemente}
  </Dateien>
  <Pruefwerte>
    <AnzahlBuchungen>{stats.get('anzahl_buchungen', 0)}</AnzahlBuchungen>
    <AnzahlTagesabschluesse>{stats.get('anzahl_abschluesse', 0)}</AnzahlTagesabschluesse>
  </Pruefwerte>
</GoBD-Export>
"""
    return xml.encode("utf-8")


# ---------------------------------------------------------------------------
# Haupt-Funktion: ZIP zusammenstellen
# ---------------------------------------------------------------------------

def generate_gobd_zip(db: Session, jahr: int) -> bytes:
    """
    Erzeugt das vollständige GoBD-Export-ZIP für das angegebene Jahr.
    Gibt ZIP-Bytes zurück.
    """
    # Unternehmensdaten
    unt = db.query(Unternehmen).first()
    unt_dict: dict = {}
    if unt:
        unt_dict = {
            "firmenname": unt.firmenname,
            "vorname": unt.vorname or "",
            "nachname": unt.nachname or "",
            "strasse": unt.strasse,
            "hausnummer": unt.hausnummer,
            "plz": unt.plz,
            "ort": unt.ort,
            "steuernummer": unt.steuernummer or "",
            "ust_idnr": unt.ust_idnr or "",
            "finanzamt": unt.finanzamt or "",
            "ist_kleinunternehmer": unt.ist_kleinunternehmer,
            "kontenrahmen": unt.kontenrahmen,
        }
    kontenrahmen = unt_dict.get("kontenrahmen", "SKR03")

    # CSVs erzeugen
    kb_csv, kb_anzahl = export_journal_csv(db, jahr, kontenrahmen)
    ta_csv, ta_anzahl = export_tagesabschluesse_csv(db, jahr)
    kat_csv, kat_anzahl = export_kategorien_csv(db)
    kd_csv, kd_anzahl = export_kunden_csv(db)
    lf_csv, lf_anzahl = export_lieferanten_csv(db)
    integ_csv, integ_stats = export_integritaet_csv(db, jahr)
    belege_csv, beleg_infos = export_belege_csv(db, jahr)
    aenderungen_csv, aenderungen_anzahl = export_aenderungsprotokoll_csv(db)

    # Statistiken
    stats = _sammle_statistiken(db, jahr)
    stats["integritaet"] = integ_stats

    datei_infos = [
        {"name": "journal.csv",              "beschreibung": "Journal (alle immutable Einträge)",           "anzahl": kb_anzahl},
        {"name": "tagesabschluesse.csv",     "beschreibung": "Tagesabschlüsse",                              "anzahl": ta_anzahl},
        {"name": "kategorien.csv",           "beschreibung": "Kategorie-Stammdaten",                         "anzahl": kat_anzahl},
        {"name": "kunden.csv",               "beschreibung": "Kunden-Stammdaten",                            "anzahl": kd_anzahl},
        {"name": "lieferanten.csv",          "beschreibung": "Lieferanten-Stammdaten",                       "anzahl": lf_anzahl},
        {"name": "integritaetspruefung.csv", "beschreibung": "SHA-256-Signaturprüfung aller Datensätze",     "anzahl": integ_stats["gesamt"]},
        {"name": "belege.csv",               "beschreibung": "Belegindex (SHA256, Rechnung-Verknüpfung)",    "anzahl": len(beleg_infos)},
        {"name": "aenderungsprotokoll.csv",  "beschreibung": "Nachträgliche Software-Eingriffe auf versiegelte Zeilen", "anzahl": aenderungen_anzahl},
    ]

    index_xml = _generate_index_xml(unt_dict, jahr, stats, datei_infos)

    # PDF
    from utils.pdf_gobd_bericht import generate_gobd_bericht_pdf
    pdf_bytes = generate_gobd_bericht_pdf(unt_dict, jahr, stats, datei_infos)

    # ZIP zusammenstellen
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.xml",                  index_xml)
        zf.writestr("journal.csv",                kb_csv)
        zf.writestr("tagesabschluesse.csv",       ta_csv)
        zf.writestr("kategorien.csv",             kat_csv)
        zf.writestr("kunden.csv",                 kd_csv)
        zf.writestr("lieferanten.csv",            lf_csv)
        zf.writestr("integritaetspruefung.csv",   integ_csv)
        zf.writestr("belege.csv",                 belege_csv)
        zf.writestr("aenderungsprotokoll.csv",    aenderungen_csv)
        zf.writestr("gobd_pruefbericht.pdf",      pdf_bytes)

        # Beleg-Dateien in belege/-Unterordner (PDF/A bevorzugt, Fallback Original)
        for info in beleg_infos:
            if info.get("art") == "ausgang":
                # Ausgangsrechnung: archiviertes Original-PDF (kein Beleg-Datensatz)
                pfad = info["pfad"]
                if pfad.exists():
                    zf.write(str(pfad), f"belege/{info['zip_name']}")
                continue

            beleg: Beleg = info["beleg"]
            zip_name = f"belege/{beleg.id}_{beleg.original_name}"

            # PDF/A-Version bevorzugen
            if beleg.beleg_pdfa_pfad:
                pdfa_pfad = APP_DATA_DIR / "uploads" / beleg.beleg_pdfa_pfad
                if pdfa_pfad.exists():
                    zf.write(str(pdfa_pfad), zip_name.rsplit(".", 1)[0] + "_pdfa.pdf")
                    continue

            # Original als Fallback
            orig_pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
            if orig_pfad.exists():
                zf.write(str(orig_pfad), zip_name)

    return zip_buffer.getvalue()
