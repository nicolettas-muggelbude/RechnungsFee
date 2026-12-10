"""
DATEV EXTF Buchungsstapel Export.
Format: Version 700 / Buchungsstapel v9
Modus: EÜR/Zuflussprinzip (eine Zeile pro Journaleintrag)

Sonderfälle:
  ust_sonderfall=ig_erwerb     → BU 19 (19 %) oder 18 (7 %)
  ust_sonderfall=13b_abs2      → BU 94 (19 %) oder 91 (7 %); 13b_abs1 → BU 94
  marge_25a_brutto != NULL     → kein BU-Schlüssel (Automatikkonto 8199/4134), Umsatz = Marge (§25a)
  zahlungsart='Keine'          → übersprungen (kein Gegenkonto)
  fehlendes Sachkonto          → wird exportiert (leer) → DATEV-Importfehler gewollt
  Stornobuchung (STORNO-Prefix) → BU-Schlüssel des Originals (art invertiert, vorsteuerabzug erhalten)
"""

import io
import os
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from database.connection import APP_DATA_DIR, get_db
from database.models import Beleg, Journaleintrag, Kategorie, Konto, Kunde, Lieferant, Rechnung, Unternehmen

router = APIRouter(prefix="/api/datev", tags=["DATEV"])

# Buchungsstapel v9 – alle 49 Spaltennamen (Zeile 2 des EXTF)
_COLS = [
    "Umsatz (ohne Soll/Haben-Kz)",
    "Soll/Haben-Kennzeichen",
    "WKZ Umsatz",
    "Kurs",
    "Basisumsatz",
    "WKZ Basisumsatz",
    "Konto",
    "Gegenkonto (ohne BU-Schlüssel)",
    "BU-Schlüssel",
    "Belegdatum",
    "Belegfeld 1",
    "Belegfeld 2",
    "Skonto",
    "Buchungstext",
    "Postensperre",
    "Diverse Adressnummer",
    "Geschäftspartnerbank",
    "Sachverhalt",
    "Zinssperre",
    "Beleglink",
    "Beleginfo - Art 1",
    "Beleginfo - Inhalt 1",
    "Beleginfo - Art 2",
    "Beleginfo - Inhalt 2",
    "Beleginfo - Art 3",
    "Beleginfo - Inhalt 3",
    "Beleginfo - Art 4",
    "Beleginfo - Inhalt 4",
    "Beleginfo - Art 5",
    "Beleginfo - Inhalt 5",
    "Beleginfo - Art 6",
    "Beleginfo - Inhalt 6",
    "Beleginfo - Art 7",
    "Beleginfo - Inhalt 7",
    "Beleginfo - Art 8",
    "Beleginfo - Inhalt 8",
    "KOST1 - Kostenstelle",
    "KOST2 - Kostenstelle",
    "Kost-Menge",
    "EU-Mitgliedsstaat u. UStIdNr.",
    "EU-Steuersatz",
    "Abw. Versteuerungsart",
    "L+L-Identifikation",
    "Buchungslink",
    "Bestellnummer",
    "Belegdatum 2",
    "Relevant§13b UStG",
    "Kreditoren-/Debitorennummer",
    "Technische Identifikation",
]

# Standard-Gegenkonten wenn datev_konto_* nicht konfiguriert
_DEFAULTS: dict[str, dict[str, str]] = {
    "SKR03": {"Bar": "1000", "Bank": "1200", "Karte": "1200", "PayPal": "1361", "Kasse": "1010"},
    "SKR04": {"Bar": "1600", "Bank": "1800", "Karte": "1800", "PayPal": "1460", "Kasse": "1610"},
    "SKR49": {"Bar": "1000", "Bank": "1800", "Karte": "1800", "PayPal": "1460", "Kasse": "1610"},
}

# DATEV-Automatikkonten (Zusatzfunktion AM): kennen ihren Steuersatz eingebaut.
# BU-Schlüssel wäre doppelt → REW00306. Alle anderen Erlöskonten brauchen BU 3/2.
# SKR03 8920–8925: Eigenverbrauch-AM-Konten (Kfz, Licht/Wasser, Waren, Telefon …)
_AM_KONTEN: dict[str, set[str]] = {
    "SKR03": {
        "8100", "8300", "8301", "8400", "8401", "8736", "8850", "8851", "8852",
        "8920", "8921", "8922", "8923", "8924", "8925",
        "8199",  # §25a Differenzbesteuerung (Issue #303)
    },
    "SKR04": {"4100", "4300", "4301", "4400", "4401", "4736", "4134"},
}


def _fmt(betrag: Decimal) -> str:
    """Betrag im deutschen Format: '1234,56' (Komma, kein Tausender)."""
    return str(abs(betrag).quantize(Decimal("0.01"))).replace(".", ",")


def _bu(j: Journaleintrag, skr: str, konto: Optional[str], db: Optional[Session] = None) -> str:
    sf = j.ust_sonderfall
    from utils.aufteilung import ist_privater_13b_teil
    if ist_privater_13b_teil(j):
        # Issue #503: privater Teil einer §13b-Buchung - BU 95 = „Konto ohne Vorsteuerabzug“
        # (DATEV-Kontenrahmen 2026, Fußnote 21, Vorschlag Peter1061): DATEV bucht die geschuldete
        # Steuer selbst, ohne Vorsteuer, auf die Privatentnahme. Für 7 % ist kein entsprechender
        # Schlüssel belegt - dort ohne BU-Schlüssel, der Export meldet die Steuer.
        return "95" if int(j.ust_satz or 0) >= 19 else ""
    if sf == "ig_erwerb":
        # Innergemeinschaftlicher Erwerb §1a UStG (Issue #302)
        return "19" if int(j.ust_satz or 0) >= 19 else "18"
    if sf == "13b_abs2":
        # Bauleistungen §13b Abs. 2 Nr. 4 UStG (Issue #302)
        return "94" if int(j.ust_satz or 0) >= 19 else "91"
    if sf == "13b_abs1":
        return "94"
    if sf == "einfuhr_ust":
        # Entstandene Einfuhrumsatzsteuer (Konto 1588/1433) ist bereits ein reines
        # Vorsteuer-Konto - kein BU-Schlüssel nötig, DATEV bucht den vollen Betrag direkt.
        return ""
    if j.marge_25a_brutto is not None:
        # §25a Differenzbesteuerung hat keinen zweistelligen BU-Schlüssel - DATEV erkennt
        # das am Sachkonto (Automatikkonto 8199 SKR03 / 4134 SKR04, siehe Issue #303).
        return ""
    satz = int(j.ust_satz or 0)
    # Stornobuchungen haben art=Gegenteil des Originals (art invertiert).
    # BU-Schlüssel richtet sich nach dem Original → art für BU-Berechnung zurückdrehen.
    is_storno = j.beschreibung.startswith("STORNO ")
    art = ("Ausgabe" if j.art == "Einnahme" else "Einnahme") if is_storno else j.art
    # vorsteuerabzug für BU-Berechnung bestimmen.
    # Alte Stornos (vor v0.3.24) wurden mit vorsteuerabzug=False erstellt; in diesem Fall
    # Original-Buchung per Belegnummer nachschlagen und dessen vorsteuerabzug übernehmen.
    vorsteuerabzug = j.vorsteuerabzug
    if is_storno and not vorsteuerabzug and art == "Ausgabe" and satz > 0 and db:
        m = re.match(r"^STORNO ([^:]+):", j.beschreibung)
        if m:
            orig = db.query(Journaleintrag).filter(Journaleintrag.belegnr == m.group(1)).first()
            if orig:
                vorsteuerabzug = orig.vorsteuerabzug
    if art == "Einnahme":
        if konto in _AM_KONTEN.get(skr, set()):
            # Automatikkonto (AM): Steuersatz eingebaut – BU wäre REW00306
            return ""
        # Kein AM-Konto (z. B. 8910 Eigenverbrauch, 8900 Wertabgaben):
        # USt muss explizit per BU-Schlüssel gesetzt werden (BU 3 = 19 %, BU 2 = 7 %).
        if satz == 19:
            return "3"
        if satz == 7:
            return "2"
    else:
        # Aufwandskonten: Vorsteuer-Schlüssel (BU 9 = 19 %, BU 8 = 7 %)
        if vorsteuerabzug and satz == 19:
            return "9"
        if vorsteuerabzug and satz == 7:
            return "8"
    return ""


def _privateinlage_konto(kontenrahmen: str, db: Optional[Session]) -> str:
    if db is not None:
        kat = (
            db.query(Kategorie)
            .filter(Kategorie.kontenart == "Privat", Kategorie.euer_zeile == 107)
            .order_by((Kategorie.name != "Privateinlage"), Kategorie.id)
            .first()
        )
        if kat:
            konto = kat.konto_skr03 if kontenrahmen == "SKR03" else kat.konto_skr04
            if konto:
                return konto
    return "1890" if kontenrahmen == "SKR03" else "2180"


def _gegenkonto(j: Journaleintrag, unt: Unternehmen, db: Optional[Session] = None) -> Optional[str]:
    za = j.zahlungsart
    if za == "Keine":
        return None
    if za == "Skonto":
        # Ein Skonto-Journaleintrag ist keine eigene Zahlung, sondern eine Umbuchung zwischen
        # Erlöskonto/Aufwandskonto und dem Erlösschmälerungs-/Skontokonto - es fliesst dabei kein
        # zusätzliches Geld über die Bank. Gegenkonto muss deshalb das Erlös-/Aufwandskonto der
        # zugehörigen Rechnung sein, nicht die Bank - sonst zieht DATEV das Skonto zusätzlich von
        # der Bank ab (der tatsächliche Zahlungsbetrag nach Skonto ist bereits vollständig in der
        # Hauptbuchung verbucht), und das Erlöskonto kommt nur mit dem bereits geminderten Betrag
        # an statt mit dem vollen Rechnungsbetrag (Issue #343).
        if db is not None and j.rechnung_id:
            ziel_art = "Ausgabe" if j.art == "Einnahme" else "Einnahme"
            sibling = (
                db.query(Journaleintrag)
                .filter(
                    Journaleintrag.rechnung_id == j.rechnung_id,
                    Journaleintrag.art == ziel_art,
                    Journaleintrag.ust_satz == j.ust_satz,
                    Journaleintrag.zahlungsart != "Skonto",
                    ~Journaleintrag.beschreibung.like("STORNO %"),
                )
                .order_by(Journaleintrag.id)
                .first()
            )
            if sibling:
                konto = sibling.konto_skr03 if unt.kontenrahmen == "SKR03" else sibling.konto_skr04
                if konto:
                    return konto
        za = "Bank"  # Fallback falls keine passende Hauptbuchung gefunden wird

    if za == "Privat":
        # Issue #470: Betriebsausgabe aus privaten Mitteln - Gegenkonto ist das Privateinlage-Konto
        # (aus der Kategorie „Privateinlage“, damit eigene Kontenanpassungen greifen)
        return _privateinlage_konto(unt.kontenrahmen, db)

    # Konto an der Buchung mit eigener DATEV-Kontonummer hat Vorrang vor der globalen Einstellung.
    # Bis zur Geldtransit-Umsetzung nur bei "Bank" - eine PayPal-Buchung mit PayPal-Konto (z. B.
    # aus einer Buchungsvorlage) übersprang die Nummer des Kontos.
    # Issue #647: „Kasse“ = Kassensystem (POS) mit eigenem Konto, getrennt von der Barkasse „Bar“
    if za in ("Bank", "Karte", "PayPal", "Kasse") and j.konto_id and db is not None:
        konto = db.query(Konto).filter(Konto.id == j.konto_id).first()
        if konto and konto.datev_kontonummer:
            return konto.datev_kontonummer

    konfig = {
        "Bar":    unt.datev_konto_bar,
        "Bank":   unt.datev_konto_bank,
        "Karte":  unt.datev_konto_karte,
        "PayPal": unt.datev_konto_paypal,
    }
    if konfig.get(za):
        return konfig[za]
    # Ohne globale Einstellung: das passende Konto aus Einstellungen → Konten (Journal und
    # „Zahlung erfassen“ kennen nur die Zahlungsart, nicht das Konto - Konto je Zahlung: #162)
    if db is not None and za in ("Bank", "Karte", "PayPal"):
        nummer = _nummer_aus_konten(db, "zahlungsdienstleister" if za == "PayPal" else "bank")
        if nummer:
            return nummer
    d = _DEFAULTS.get(unt.kontenrahmen, _DEFAULTS["SKR04"])
    return d.get(za)


def _nummer_aus_konten(db: Session, kontoart: str) -> Optional[str]:
    """DATEV-Nummer des eindeutig passenden Kontos: bei Bank das Standardkonto (sonst das einzige
    Bankkonto), bei PayPal der einzige Zahlungsdienstleister. Mehrdeutig → None (Standard)."""
    konten = (db.query(Konto)
              .filter(Konto.aktiv == True, Konto.kontoart == kontoart,  # noqa: E712
                      Konto.datev_kontonummer.isnot(None), Konto.datev_kontonummer != "")
              .all())
    if kontoart == "bank":
        standard = [k for k in konten if k.ist_standard]
        if standard:
            return standard[0].datev_kontonummer
    return konten[0].datev_kontonummer if len(konten) == 1 else None


def _sachkonto(j: Journaleintrag, skr: str, db: Optional[Session] = None) -> Optional[str]:
    # 1. Snapshot auf dem Journaleintrag
    konto = (j.konto_skr03 if skr == "SKR03" else j.konto_skr04) or None
    if konto:
        return konto
    # 2. Aktuelles Konto aus der verknüpften Kategorie (ältere Einträge ohne Snapshot)
    if j.kategorie:
        k = (j.kategorie.konto_skr03 if skr == "SKR03" else j.kategorie.konto_skr04) or None
        if k:
            return k
    # 3. Fallback für RE-Zahlungen mit fehlender Kategorie-Kontonummer:
    #    Erlöskonto aus den Positionen der verknüpften Rechnung ermitteln.
    #    Betrifft Einträge deren Erlös-Kategorie kein SKR-Konto eingetragen hat
    #    (z. B. selbst angelegte „Erlöse 19%"-Kategorie ohne DATEV-Zuordnung).
    if db and j.rechnung_id and j.art == "Einnahme":
        re = db.query(Rechnung).filter(Rechnung.id == j.rechnung_id).first()
        if re and re.typ == "ausgang" and re.positionen:
            # pos.netto ist der reine Stückpreis (seit Migration 139) - brutto - ust_betrag
            # liefert die tatsächliche Positionssumme (Menge x Einzelpreis, nach Rabatt),
            # sonst würde bei gemischten Mengen der falsche Satz als "dominant" ausgewählt
            # (Issue #389, Nebenfund, analog zu _erloes_kategorie() in api/rechnungen.py).
            satz_summen: dict[int, Decimal] = {}
            for pos in re.positionen:
                satz = int(pos.ust_satz or 0)
                netto_gesamt = (pos.brutto or Decimal("0")) - (pos.ust_betrag or Decimal("0"))
                satz_summen[satz] = satz_summen.get(satz, Decimal("0")) + netto_gesamt
            dom_satz = max(satz_summen, key=lambda s: satz_summen[s]) if satz_summen else 19
            namen = {19: "Betriebseinnahmen", 7: "Betriebseinnahmen (7%)", 0: "Betriebseinnahmen (0%)"}
            kat = db.query(Kategorie).filter(
                Kategorie.name == namen.get(dom_satz, "Betriebseinnahmen"),
                Kategorie.aktiv == True,  # noqa: E712
            ).first()
            if kat:
                k = (kat.konto_skr03 if skr == "SKR03" else kat.konto_skr04) or None
                if k:
                    return k
    return None


def _zeile1(unt: Unternehmen, von: date, bis: date) -> str:
    """EXTF-Verwaltungssatz (Zeile 1) – 31 Felder gemäß DATEV EXTF-Spezifikation v700."""
    ts = datetime.now()
    jetzt = ts.strftime("%Y%m%d%H%M%S") + f"{ts.microsecond // 1000:03d}"  # 17 Stellen
    wj_start = date(von.year, unt.geschaeftsjahr_beginn, 1)
    teile = [
        '"EXTF"',                               # 1:  Kennzeichen
        "700",                                  # 2:  Versionsnummer
        "21",                                   # 3:  Datenkategorie (21 = Buchungsstapel)
        '"Buchungsstapel"',                     # 4:  Formatname
        "9",                                    # 5:  Formatversion
        jetzt,                                  # 6:  Erzeugt am (17 Stellen YYYYMMDDHHmmssSSS)
        "",                                     # 7:  Importiert am (leer, wird von DATEV gefüllt)
        '"RE"',                                 # 8:  Herkunft (2 Zeichen)
        "",                                     # 9:  Exportiert von
        "",                                     # 10: Importiert von (leer beim Export)
        unt.datev_beraternummer or "1001",      # 11: Beraternummer
        unt.datev_mandantennummer or "1",       # 12: Mandantennummer
        wj_start.strftime("%Y%m%d"),            # 13: WJ-Beginn (YYYYMMDD)
        "4",                                    # 14: Sachkontonummernlänge
        von.strftime("%Y%m%d"),                 # 15: Datum von
        bis.strftime("%Y%m%d"),                 # 16: Datum bis
        "",                                     # 17: Bezeichnung (max 30 Zeichen)
        "",                                     # 18: Diktat-Kürzel (max 2 Zeichen)
        "1",                                    # 19: Buchungstyp (1 = Finanzbuchhaltung)
        "",                                     # 20: Rechnungslegungszweck (leer)
        "0",                                    # 21: Festschreibung (0 = nicht festschreiben)
        '"EUR"',                                # 22: WKZ (ISO 4217)
        "",                                     # 23: Reserviert
        "",                                     # 24: Derivatskennzeichen
        "",                                     # 25: Reserviert
        "",                                     # 26: Reserviert
        "",                                     # 27: SKR (optional)
        "",                                     # 28: Branchenlösungs-ID
        "",                                     # 29: Reserviert
        "",                                     # 30: Reserviert
        "",                                     # 31: Anwendungsinformation
    ]
    return ";".join(teile)


@router.get("/buchungsstapel")
def datev_buchungsstapel(
    von: date = Query(..., description="Startdatum YYYY-MM-DD"),
    bis: date = Query(..., description="Enddatum YYYY-MM-DD"),
    mit_belegen: bool = Query(True, description="Belege als ZIP mitexportieren (flach im ZIP-Root, benannt nach Belegnummer)"),
    db: Session = Depends(get_db),
):
    """DATEV EXTF Buchungsstapel für den angegebenen Zeitraum als CSV (mit_belegen=false)
    oder als ZIP mit CSV + zugehörigen Belegen, alle Dateien flach im ZIP-Root (Standard) –
    DATEV lehnt Unterordner im ZIP beim Belegtransfer ab (Issue #306)."""
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(status_code=404, detail="Keine Unternehmensdaten")

    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.datum >= von, Journaleintrag.datum <= bis)
        .order_by(Journaleintrag.datum, Journaleintrag.id)
        .all()
    )

    # Lookup-Maps für Spalte 48: Kreditoren-/Debitorennummer.
    # Issue #566 (v0.7.14): Partner zuerst über die Rechnung (Ausgangsrechnung → Debitor des
    # Kunden, Eingangsrechnung → Kreditor des Lieferanten, unabhängig von der Buchungsrichtung -
    # Rechnungszahlungen tragen selbst kein kunde_id, #577), sonst Kunde bzw. Lieferant der
    # direkten Buchung. Storno-Gegenbuchungen übernehmen Kunde/Lieferant nicht (#566) - sie
    # bekommen das Personenkonto ihrer Originalbuchung (gruppe_id), damit sich beide im
    # Personenkonto aufheben.
    rechnung_ids_set = {j.rechnung_id for j in eintraege if j.rechnung_id}
    eintrag_ids = {j.id for j in eintraege}
    original_map: dict[int, Journaleintrag] = {j.id: j for j in eintraege}
    fehlende_originale = {j.gruppe_id for j in eintraege if j.gruppe_id and j.gruppe_id not in eintrag_ids}
    if fehlende_originale:
        for o in db.query(Journaleintrag).filter(Journaleintrag.id.in_(fehlende_originale)).all():
            original_map[o.id] = o
            if o.rechnung_id:
                rechnung_ids_set.add(o.rechnung_id)
    rechnung_map: dict[int, Rechnung] = {
        r.id: r for r in db.query(Rechnung).filter(Rechnung.id.in_(rechnung_ids_set)).all()
    }
    kunde_ids = {j.kunde_id for j in original_map.values() if j.kunde_id} | {
        r.kunde_id for r in rechnung_map.values() if r.typ == "ausgang" and r.kunde_id
    }
    lieferant_ids = {j.lieferant_id for j in original_map.values() if j.lieferant_id} | {
        r.lieferant_id for r in rechnung_map.values() if r.typ == "eingang" and r.lieferant_id
    }
    debitor_map: dict[int, str] = {
        k.id: k.debitor_nr
        for k in db.query(Kunde).filter(Kunde.id.in_(kunde_ids)).all()
        if k.debitor_nr
    }
    kreditor_map: dict[int, str] = {
        lf.id: lf.kreditor_nr
        for lf in db.query(Lieferant).filter(Lieferant.id.in_(lieferant_ids)).all()
        if lf.kreditor_nr
    }

    def _personenkonto_direkt(e: Journaleintrag) -> str:
        r = rechnung_map.get(e.rechnung_id) if e.rechnung_id else None
        if r is not None:
            if r.typ == "ausgang":
                return debitor_map.get(r.kunde_id, "") if r.kunde_id else ""
            return kreditor_map.get(r.lieferant_id, "") if r.lieferant_id else ""
        if e.kunde_id:
            return debitor_map.get(e.kunde_id, "")
        if e.lieferant_id:
            return kreditor_map.get(e.lieferant_id, "")
        return ""

    def _personenkonto(e: Journaleintrag) -> str:
        nr = _personenkonto_direkt(e)
        if not nr and e.gruppe_id and e.gruppe_id in original_map:
            nr = _personenkonto_direkt(original_map[e.gruppe_id])
        return nr

    # Belege je Journaleintrag einmalig ermitteln (journal.beleg_id oder ueber die
    # verknuepfte Rechnung rechnung.beleg_id). dateiname (mit Endung) wird fuer die
    # Datei im ZIP verwendet; die Beleglink-Spalte (20) der CSV bekommt separat nur
    # j.belegnr ohne Endung (Issue #306 - Testkandidat, voller Dateiname verknuepfte
    # beim direkten DATEV-Import nichts).
    # Bei Ausgangsrechnungen gibt es keinen Beleg-Datensatz, sondern das archivierte
    # Original-PDF (rechnung.original_pdf_pfad, siehe pdf_kopie.py) - auf Peters
    # Wunsch (Issue #306) werden auch diese mitexportiert.
    beleg_info: dict[int, tuple[Beleg | Path | bytes, str]] = {}
    if mit_belegen:
        from utils.belege_zusammenfuehren import belege_als_ein_pdf
        for j in eintraege:
            rechnung_obj = rechnung_map.get(j.rechnung_id) if j.rechnung_id else None

            # Issue #568 Stufe 2: mehrere Belege an der Buchung - DATEV kennt nur einen
            # Beleglink je Buchung, deshalb zu einem PDF zusammengeführt
            anhaenge = [a.beleg for a in (j.anhaenge or []) if a.beleg is not None]
            if len(anhaenge) > 1:
                zusammen = belege_als_ein_pdf(anhaenge, APP_DATA_DIR / "uploads")
                if zusammen:
                    beleg_info[j.id] = (zusammen, f"{j.belegnr}.pdf")
                    continue

            beleg_id = j.beleg_id or (rechnung_obj.beleg_id if rechnung_obj else None)
            if beleg_id:
                beleg = db.query(Beleg).filter(Beleg.id == beleg_id).first()
                if beleg:
                    # Dateiname = Belegnummer (Belegfeld 1) - muss nicht sein (DATEV
                    # verknuepft ueber den Beleglink-Wert, nicht den Dateinamen), ist
                    # aber fuer Menschen nachvollziehbar und eindeutig in diesem Export.
                    if beleg.beleg_pdfa_pfad:
                        dateiname = f"{j.belegnr}.pdf"
                    else:
                        extension = os.path.splitext(beleg.original_name)[1] or ".pdf"
                        dateiname = f"{j.belegnr}{extension}"
                    beleg_info[j.id] = (beleg, dateiname)
                    continue

            if rechnung_obj and rechnung_obj.original_pdf_pfad:
                beleg_info[j.id] = (APP_DATA_DIR / rechnung_obj.original_pdf_pfad, f"{j.belegnr}.pdf")

    skr = unt.kontenrahmen
    zeilen: list[str] = [_zeile1(unt, von, bis), ";".join(_COLS)]
    uebersprungen = 0
    leer_konto = 0
    verrechnung_belege: list[str] = []
    # Zahlungen, deren Zahlungskonto das Geldtransit-Konto ist (PayPal ohne eigene Nummer: SKR04-
    # Standard 1460) - vermischt sich beim Steuerbüro mit echten Umbuchungen
    from utils.datev_konten import geldtransit_konto
    transit = geldtransit_konto(skr)
    geldtransit_kollision = 0
    # Nebenfund Issue #502: Verrechnung/Ausbuchen eines Guthabens, das beim Entstehen aufs
    # Verrechnungskonto gebucht wurde - Gegenkonto ist das Verrechnungskonto (Altbestand ohne
    # Entstehungsbuchung bleibt ohne Gegenkonto und wird weiter gemeldet)
    from utils.verrechnungskonto import altbestand_verrechnungen, aufloesungs_buchungen, verrechnungskonto_nummer
    vk_buchungen = aufloesungs_buchungen(db)
    vk_konto = verrechnungskonto_nummer(db, skr)
    # Verrechnung eines alten Guthabens (ab dem Umbau gebucht): ebenfalls gegen das
    # Verrechnungskonto, die damalige Überzahlung muss das Steuerbüro nachbuchen
    vk_altbestand = altbestand_verrechnungen(db)
    nachbuchen: list[str] = []
    # Issue #503: privater Teil einer §13b-Buchung mit 7 % - kein BU-Schlüssel, Steuer nicht im Export
    from utils.aufteilung import ist_privater_13b_teil
    privat_13b: list[str] = []

    for j in eintraege:
        konto = _sachkonto(j, skr, db)
        gegenkonto = _gegenkonto(j, unt, db)
        if not gegenkonto and j.zahlungsart == "Verrechnung" and (
            j.id in vk_buchungen
            # Storno einer solchen Buchung (Journal-Storno übernimmt die Zahlungsart)
            or (j.gruppe_id in vk_buchungen and (j.beschreibung or "").startswith("STORNO "))
        ):
            gegenkonto = vk_konto
        elif not gegenkonto and j.zahlungsart == "Verrechnung" and j.id in vk_altbestand:
            gegenkonto = vk_konto
            zahlung, nb_betrag = vk_altbestand[j.id]
            nb_text = f"{_fmt(nb_betrag)} € (Verrechnung {j.belegnr}"
            if zahlung:
                nb_text += f", Überzahlung mit Zahlung {zahlung.belegnr} vom {zahlung.datum.strftime('%d.%m.%Y')}"
            nachbuchen.append(nb_text + ")")
        if gegenkonto == transit:
            geldtransit_kollision += 1

        if not gegenkonto:
            # zahlungsart='Keine' → kein Zahlungskonto, Buchung nicht exportierbar.
            # 'Verrechnung' (Guthaben mit einer Rechnung verrechnet) hat ebenfalls kein
            # Gegenkonto - dort fehlt aber echter Aufwand/Erlös samt Steuer im Export, deshalb
            # einzeln melden, bis es ein Verrechnungskonto gibt (Roadmap, Nebenfund Issue #502)
            uebersprungen += 1
            if j.zahlungsart == "Verrechnung":
                verrechnung_belege.append(j.belegnr)
            continue
        if ist_privater_13b_teil(j) and j.ust_betrag and int(j.ust_satz or 0) < 19:
            vz = "" if j.art == "Ausgabe" else "−"
            privat_13b.append(f"{vz}{_fmt(j.ust_betrag)} € ({j.belegnr} vom {j.datum.strftime('%d.%m.%Y')})")
        if not konto:
            # Kein Sachkonto ermittelbar → leeres Konto exportieren.
            # DATEV gibt einen Importfehler, der Steuerberater kann die Buchung sehen und korrigieren.
            konto = ""
            leer_konto += 1

        betrag = j.marge_25a_brutto if j.marge_25a_brutto is not None else j.brutto_betrag
        sh = "H" if j.art == "Einnahme" else "S"
        belegfeld1 = (j.externe_belegnr or j.belegnr)[:12]
        buchungstext = j.beschreibung[:60]

        # Spalte 48: Kreditoren-/Debitorennummer
        personenkonto = _personenkonto(j)

        leere_felder = [""] * 35    # Felder 15–49
        if j.id in beleg_info:
            # Feld 20: Beleglink (Index 20-15=5) - bewusst OHNE Dateiendung (nur die
            # Belegnummer als eindeutige ID), die Datei im ZIP behaelt ihre echte
            # Endung. Peters Test mit vollem Dateinamen (inkl. ".pdf") verknuepfte
            # beim direkten DATEV-Import nichts (Issue #306) - Testkandidat.
            leere_felder[5] = j.belegnr
        leere_felder[33] = personenkonto              # Feld 48 (Index 47-14=33)

        row = [
            _fmt(betrag),       # 1: Umsatz
            sh,                  # 2: S/H
            "EUR",               # 3: WKZ
            "", "", "",          # 4-6: leer
            konto,               # 7: Konto
            gegenkonto,          # 8: Gegenkonto
            _bu(j, skr, konto, db),  # 9: BU-Schlüssel
            j.datum.strftime("%d%m"),  # 10: Belegdatum DDMM
            belegfeld1,          # 11: Belegfeld 1
            "",                  # 12: Belegfeld 2
            "",                  # 13: Skonto
            buchungstext,        # 14: Buchungstext
        ] + leere_felder        # 15-49

        zeilen.append(";".join(row))

    inhalt = "\r\n".join(zeilen)
    bom = b"\xef\xbb\xbf"
    data = bom + inhalt.encode("utf-8")

    zeitraum_suffix = f"{von.strftime('%Y%m%d')}_{bis.strftime('%Y%m%d')}"
    zaehl_headers = {
        "X-Datev-Eintraege": str(len(eintraege) - uebersprungen),
        "X-Datev-Uebersprungen": str(uebersprungen),
        "X-Datev-LeerKonto": str(leer_konto),
        "X-Datev-Verrechnung": str(len(verrechnung_belege)),
        # Belegnummern können Nicht-ASCII enthalten (frei wählbares Nummernkreis-Format)
        "X-Datev-Verrechnung-Belege": quote(",".join(verrechnung_belege[:50])),
        "X-Datev-Geldtransit-Kollision": str(geldtransit_kollision),
        "X-Datev-Verrechnung-Nachbuchen": str(len(nachbuchen)),
        "X-Datev-Verrechnung-Nachbuchen-Belege": quote("|".join(nachbuchen[:50])),
        "X-Datev-13b-Privat": quote("|".join(privat_13b[:50])),
    }

    if not mit_belegen:
        headers = {"Content-Disposition": 'attachment; filename="EXTF_Buchungsstapel.csv"', **zaehl_headers}
        return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8", headers=headers)

    # ZIP schreiben: CSV + Belege-Dateien FLACH im Root, kein Unterordner - DATEV lehnt
    # ZIPs mit Ordnern beim Belegtransfer (Unternehmen online) explizit ab ("Ungültiges
    # Zip-Archiv: Ordner im Zip-Archiv sind nicht erlaubt") und auch der direkte Import
    # ins Rechnungswesen-Programm verknuepft Belege nur, wenn sie im selben Verzeichnis
    # wie die CSV liegen (Issue #306). Exakt dieselbe Zuordnung wie in beleg_info
    # (Spalte 20 der CSV) - Dateiname und Beleglink stimmen dadurch garantiert ueberein.
    belege_gefunden = 0
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("EXTF_Buchungsstapel.csv", data)

        geschrieben: set[str] = set()
        for quelle, dateiname in beleg_info.values():
            if dateiname in geschrieben:
                continue

            if isinstance(quelle, bytes):
                # zusammengeführte Belege (Issue #568)
                zf.writestr(dateiname, quelle)
                geschrieben.add(dateiname)
                belege_gefunden += 1
            elif isinstance(quelle, Beleg):
                beleg = quelle
                if beleg.beleg_pdfa_pfad:
                    pdfa_pfad = APP_DATA_DIR / "uploads" / beleg.beleg_pdfa_pfad
                    if pdfa_pfad.exists():
                        zf.write(str(pdfa_pfad), dateiname)
                        geschrieben.add(dateiname)
                        belege_gefunden += 1
                        continue

                orig_pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
                if orig_pfad.exists():
                    zf.write(str(orig_pfad), dateiname)
                    geschrieben.add(dateiname)
                    belege_gefunden += 1
            else:
                # Ausgangsrechnung: archiviertes Original-PDF (kein Beleg-Datensatz)
                if quelle.exists():
                    zf.write(str(quelle), dateiname)
                    geschrieben.add(dateiname)
                    belege_gefunden += 1

    dateiname = f"DATEV_Buchungsstapel_{zeitraum_suffix}.zip"
    headers = {
        "Content-Disposition": f'attachment; filename="{dateiname}"',
        "X-Datev-Belege": str(belege_gefunden),
        **zaehl_headers,
    }
    return StreamingResponse(iter([zip_buffer.getvalue()]), media_type="application/zip", headers=headers)
