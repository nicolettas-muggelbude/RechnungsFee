"""
Rechnungen-API (Eingang + Ausgang) mit Journal-Verknüpfung.
"""

import difflib
import hashlib
import html
import json
import logging
import re
import shutil
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Annotated, List, Literal, Optional
from types import SimpleNamespace

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from utils.pdfa_konverter import konvertiere_zu_pdfa
from utils.kontoinhaber import kontoinhaber_von
from utils.kontostaende import zahlungskonto_pruefen
from pydantic import BaseModel
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy import extract, func, or_
from sqlalchemy.orm import Session

from collections import defaultdict

from database.connection import get_db, APP_DATA_DIR
from database.seed import RC_INLAND_KATEGORIE
from database.models import (
    BankTransaktion, Beleg, Forderung, Kunde, Lieferant, Rechnung, RechnungZugferdAnhang, Rechnungsposition,
    Journaleintrag, Kategorie, Unternehmen, Nummernkreis, Artikel, VorsteuerAnspruch, Lagerbewegung,
)
from utils.signatur import signatur_journaleintrag, signatur_vorsteueranspruch
from utils.vorsteuer_soll import CUTOVER_DATUM as CUTOVER_DATUM_VORSTEUER
from utils.mahngebuehr_verrechnung import offene_mahngebuehr_summe, verrechne_mahngebuehren
from utils import verrechnungskonto
from utils.aufteilung import (
    aufteilung_abspalten, aufteilung_normalisieren, aufteilung_ziel_pruefen, partner_buchung,
    vorsteuer_nach_aufteilung,
)
from utils.dokument_adressen import EMPFAENGER_DOKUMENTE, LIEFERADRESSE_DOKUMENTE
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1
from utils.zugferd import generate_zugferd_pdf, ist_oeffentlicher_auftraggeber
from utils.rechnungs_parser import analysiere_datei
from utils import sitzungstoken
from utils.pdf_kopie import speichere_original_pdf, lade_original_mit_kopie_stempel
from .schemas_rechnungen import (
    BelegResponse, GutschriftZiel, LieferantVorschlag, RechnungCreate, RechnungUpdate, RechnungResponse,
    BarZahlungCreate, BarZahlungResult, ZahlungKompakt, AnalyseResponse, ZahlungSplitPosition,
    RechnungVorschauRequest, RechnungVorschauResponse, RechnungVorschauPosition, RechnungspositionCreate,
    ZahlungsGruppe,
)
from .schemas import StornoRequest
from .nummernkreise import naechste_nummer

BELEG_DIR = APP_DATA_DIR / "uploads" / "belege"
TEMP_DIR = APP_DATA_DIR / "uploads" / "tmp"
ERLAUBTE_MIME_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/tiff"}
XML_MIME_TYPES = {"application/xml", "text/xml"}  # nur als Beleg einer E-Rechnung (Issue #610)
# Dokumenttypen, die als E-Rechnung (ZUGFeRD/XRechnung) ausgegeben werden
XRECHNUNG_DOKUMENTTYPEN = ("Rechnung", "Abschlagsrechnung")

router = APIRouter(prefix="/api/rechnungen", tags=["Rechnungen"])


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

from utils.belegnummer import belegnr_aus_format as _belegnr_aus_format


def _fmt_menge(n: Decimal) -> str:
    """Dezimal als ganze Zahl oder mit Komma (deutsch) formatieren."""
    d = Decimal(str(n)).normalize()
    if d == d.to_integral_value():
        return str(int(d))
    return str(d).replace(".", ",")


def _lager_buchen(rechnung: "Rechnung", db: Session, faktor: Decimal) -> None:
    """Bestand aller Artikel in den Rechnungspositionen anpassen.

    faktor=-1: Finalisierung (Abgang), faktor=+1: Storno/Rückbuchung.
    pos.menge ist bei Gutschriften bereits negativ → Rückbuchung automatisch.
    Minusbestand-Prüfung nur beim Abgang (faktor=-1) und nur wenn nicht erlaubt.
    Eingangsrechnungen lösen keinen Lagerabgang aus.
    """
    if rechnung.typ == "eingang":
        return
    for pos in rechnung.positionen:
        if not pos.artikel_id:
            continue
        art = db.query(Artikel).filter(Artikel.id == pos.artikel_id).first()
        if not art or not art.lager_aktiv:
            continue
        delta = faktor * pos.menge
        neuer_bestand = art.bestand_aktuell + delta
        if faktor < 0 and not art.minusbestand_erlaubt and neuer_bestand < 0:
            raise HTTPException(
                status_code=409,
                detail=(
                    f'Artikel "{art.bezeichnung}" hat nicht genug Bestand '
                    f"(verfügbar: {_fmt_menge(art.bestand_aktuell)} {art.einheit}, "
                    f"benötigt: {_fmt_menge(pos.menge)} {art.einheit}). "
                    f"Minusbestand ist für diesen Artikel nicht erlaubt."
                ),
            )
        art.bestand_aktuell = neuer_bestand


# ── Lagerregel je Dokumenttyp (Issue #505) ─────────────────────────────────────
# Nur diese Dokumente bewegen Ware. Angebot, Proforma, Auftrag und Abschlagsrechnung (Anzahlung)
# nie. Lieferschein und Rechnung bewegen zusammen genau einmal: jedes bucht nur die Menge, die das
# verknüpfte Gegenstück (lieferschein_zu_rechnung_id) nicht schon abgebucht hat – in beiden
# Reihenfolgen (Lieferschein → Rechnung wie Vorkasse Rechnung → Lieferschein).
LAGER_DOKUMENTTYPEN = ("Rechnung", "Gutschrift", "Lieferschein")


def _lager_mengen(rechnung: "Rechnung", db: Session) -> dict[int, Decimal]:
    """Menge je lagergeführtem Artikel im Dokument (Gutschrift: negativ)."""
    mengen: dict[int, Decimal] = {}
    for pos in rechnung.positionen:
        if not pos.artikel_id:
            continue
        art = db.query(Artikel).filter(Artikel.id == pos.artikel_id).first()
        if art and art.lager_aktiv:
            mengen[art.id] = mengen.get(art.id, Decimal("0")) + Decimal(pos.menge)
    return mengen


def _lager_gegenstuecke(rechnung: "Rechnung", db: Session) -> list["Rechnung"]:
    """Finalisierte, nicht stornierte Gegenstücke: Lieferschein ↔ Rechnung."""
    if rechnung.dokument_typ == "Lieferschein":
        if not rechnung.lieferschein_zu_rechnung_id:
            return []
        q = db.query(Rechnung).filter(Rechnung.id == rechnung.lieferschein_zu_rechnung_id)
    else:
        q = db.query(Rechnung).filter(
            Rechnung.lieferschein_zu_rechnung_id == rechnung.id,
            Rechnung.dokument_typ == "Lieferschein",
        )
    return [d for d in q.all() if d.id != rechnung.id and not d.ist_entwurf and not d.storniert]


def _abgegangen(dok: "Rechnung", db: Session) -> dict[int, Decimal]:
    """Wie viel ein Dokument je Artikel bereits abgebucht hat (positiv = Abgang)."""
    if dok.lager_erfasst:
        summe: dict[int, Decimal] = {}
        for b in db.query(Lagerbewegung).filter(Lagerbewegung.rechnung_id == dok.id).all():
            summe[b.artikel_id] = summe.get(b.artikel_id, Decimal("0")) - Decimal(b.menge)
        return summe
    # Altdokument (vor dem Stichtag, Plan #505): Rechnungen haben nach der alten Regel abgebucht,
    # Lieferscheine gelten als „nicht abgebucht“ – exakt rekonstruierbar ist das nicht
    if dok.dokument_typ in ("Rechnung", "Gutschrift"):
        return {a: m for a, m in _lager_mengen(dok, db).items() if m > 0}
    return {}


def _lager_bestand_aendern(art: "Artikel", abgang: Decimal, menge_text: Decimal) -> None:
    # gleiche Prüfung und Meldung wie der manuelle Abzug (PR #649)
    from utils.lager import bestand_aendern
    bestand_aendern(art, -abgang, menge_text)


def _lager_finalisieren(rechnung: "Rechnung", db: Session) -> None:
    """Lagerabgang beim Finalisieren nach der Regel oben; jede Bewegung wird protokolliert."""
    if rechnung.typ == "ausgang" and rechnung.dokument_typ in LAGER_DOKUMENTTYPEN:
        schon: dict[int, Decimal] = {}
        for gs in _lager_gegenstuecke(rechnung, db):
            for art_id, m in _abgegangen(gs, db).items():
                schon[art_id] = schon.get(art_id, Decimal("0")) + m
        for art_id, menge in _lager_mengen(rechnung, db).items():
            abgang = max(menge - schon.get(art_id, Decimal("0")), Decimal("0")) if menge > 0 else menge
            if abgang == 0:
                continue
            art = db.query(Artikel).filter(Artikel.id == art_id).first()
            _lager_bestand_aendern(art, abgang, menge)
            db.add(Lagerbewegung(artikel_id=art_id, rechnung_id=rechnung.id, menge=-abgang, art="abgang"))
    rechnung.lager_erfasst = True


def _lager_storno(rechnung: "Rechnung", db: Session) -> None:
    """Storno bucht genau zurück, was dieses Dokument bewegt hat. Altdokumente wie bisher."""
    if not rechnung.lager_erfasst:
        _lager_buchen(rechnung, db, faktor=Decimal("1"))
        return
    for art_id, abgang in _abgegangen(rechnung, db).items():
        if abgang == 0:
            continue
        art = db.query(Artikel).filter(Artikel.id == art_id).first()
        if art:
            art.bestand_aktuell = art.bestand_aktuell + abgang
        db.add(Lagerbewegung(artikel_id=art_id, rechnung_id=rechnung.id, menge=abgang, art="storno"))


def _naechste_belegnr_journal(db: Session, datum: date) -> str:
    """Journal-Belegnummer (analog zu journal.py)."""
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "journal").first()
    if not nk:
        count = db.query(Journaleintrag).count()
        return f"{str(datum.year)[-2:]}{count + 1:04d}"
    # Jahreswechsel-Reset nur vorwärts (Rückdatierung darf Counter nicht zurücksetzen)
    if nk.reset_jaehrlich and nk.letztes_jahr and datum.year > nk.letztes_jahr:
        nk.naechste_nr = 1
    if not nk.letztes_jahr or datum.year > nk.letztes_jahr:
        nk.letztes_jahr = datum.year
    nr = nk.naechste_nr
    nk.naechste_nr += 1
    candidate = _belegnr_aus_format(nk.format, datum, nr)
    # Kollisions-Schutz: belegnr überspringen wenn durch Rückdatierung bereits vergeben
    while db.query(Journaleintrag).filter(Journaleintrag.belegnr == candidate).first():
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        candidate = _belegnr_aus_format(nk.format, datum, nr)
    return candidate


def _erloes_kategorie(db: Session, rechnung: "Rechnung") -> tuple[int | None, "Kategorie | None"]:
    """Ermittelt die Erlös-Kategorie für Ausgangsrechnungen anhand des dominanten USt-Satzes.

    Ausnahme §25a Differenzbesteuerung (Issue #303): enthält die Rechnung mindestens eine
    §25a-Position, wird die eigene Kategorie mit DATEV-Automatikkonto 8199/4134 verwendet,
    unabhängig vom USt-Satz. Betrifft nur NEUE Rechnungen ab diesem Release - bereits
    gebuchte §25a-Journaleinträge laufen weiterhin über das alte Erlöskonto (Datenfix
    für Bestandsdaten ist ein separater, späterer Schritt).

    Ausnahme innergemeinschaftliche Lieferung (Issue #316): ist rechnung.ist_eu_lieferung
    gesetzt, wird die Kategorie "Innergemeinschaftliche Lieferungen" (Konto 8125/4125)
    verwendet statt der generischen 0%-USt-Satz-Kategorie "Betriebseinnahmen (0%)" - sonst
    würde die Lieferung zwar korrekt mit 0% USt gebucht, aber mit falschem Konto und in der
    falschen EÜR-Zeile (12 statt 16) auftauchen.

    Ausnahme Drittland-Dienstleistung (Issue #315): ist rechnung.ist_drittland_leistung
    gesetzt, wird die Kategorie "Nicht steuerbare Auslandsumsätze (Drittland)"
    (Konto 8338/4338) verwendet - aus demselben Grund wie bei der ig. Lieferung.

    Ausnahme Ausfuhrlieferung (Issue #323): ist rechnung.ist_ausfuhrlieferung gesetzt,
    wird die Kategorie "Steuerfreie Ausfuhrlieferungen (Drittland)" (Konto 8120/4120)
    verwendet - aus demselben Grund.
    """
    if not rechnung.positionen:
        return None, None
    # Issue #492: steuerfreie Leistung nach § 4 UStG (Heilberufe, Unterricht) → „Betriebseinnahmen
    # (0%)“ (8100/4100, EÜR-Basiszeile 16) - auch bei Kleinunternehmern: dort schlüsselt die EÜR
    # auf Zeile 12 um und weist den Betrag nachrichtlich in Zeile 13 aus (nicht Teil des
    # Gesamtumsatzes nach § 19 Abs. 2 UStG).
    if getattr(rechnung, "steuerfrei_4", False):
        kat_frei = db.query(Kategorie).filter(
            Kategorie.name == "Betriebseinnahmen (0%)", Kategorie.aktiv == True  # noqa: E712
        ).first()
        if kat_frei:
            return kat_frei.id, kat_frei
    # Issue #480: Kleinunternehmer (§ 19 UStG) - eigene Kategorie mit DATEV-Konto 8192/4184
    # („Steuerfreie Erlöse Kleinunternehmer“) statt „Betriebseinnahmen (0%)“ (8100/4100 =
    # steuerfreie Umsätze § 4 Nr. 8 ff.); Kleinunternehmer haben keine ig. Lieferung/Ausfuhr.
    unternehmen = db.query(Unternehmen).first()
    if unternehmen and unternehmen.ist_kleinunternehmer:
        kat_ku = db.query(Kategorie).filter(
            Kategorie.name == "Betriebseinnahmen (Kleinunternehmer)", Kategorie.aktiv == True
        ).first()
        if kat_ku:
            return kat_ku.id, kat_ku
    if getattr(rechnung, "ist_eu_lieferung", False):
        kat_eu = db.query(Kategorie).filter(
            Kategorie.name == "Innergemeinschaftliche Lieferungen", Kategorie.aktiv == True
        ).first()
        if kat_eu:
            return kat_eu.id, kat_eu
    if getattr(rechnung, "ist_drittland_leistung", False):
        kat_drittland = db.query(Kategorie).filter(
            Kategorie.name == "Nicht steuerbare Auslandsumsätze (Drittland)", Kategorie.aktiv == True
        ).first()
        if kat_drittland:
            return kat_drittland.id, kat_drittland
    if getattr(rechnung, "ist_rc_inland", False):
        # Migration 221: § 13b im Inland - Erlöskonto 8337/4337, EÜR Zeile 16, UStVA KZ 60
        kat_rc = db.query(Kategorie).filter(
            Kategorie.name == RC_INLAND_KATEGORIE["name"], Kategorie.aktiv == True  # noqa: E712
        ).first()
        if kat_rc:
            return kat_rc.id, kat_rc
    if getattr(rechnung, "ist_ausfuhrlieferung", False):
        kat_ausfuhr = db.query(Kategorie).filter(
            Kategorie.name == "Steuerfreie Ausfuhrlieferungen (Drittland)", Kategorie.aktiv == True
        ).first()
        if kat_ausfuhr:
            return kat_ausfuhr.id, kat_ausfuhr
    if any(pos.differenzbesteuerung for pos in rechnung.positionen):
        kat_25a = db.query(Kategorie).filter(
            Kategorie.name == "Differenzbesteuerung (§25a)", Kategorie.aktiv == True
        ).first()
        if kat_25a:
            return kat_25a.id, kat_25a
    # Dominanter USt-Satz = Satz mit höchstem Netto-Anteil. pos.netto ist der reine
    # Stückpreis (seit Migration 139) - brutto - ust_betrag liefert die tatsächliche
    # Positionssumme (Menge x Einzelpreis, nach Rabatt), sonst würde bei gemischten
    # Mengen der falsche Satz als "dominant" ausgewählt (Issue #389, Nebenfund).
    satz_summen: dict[int, Decimal] = {}
    for pos in rechnung.positionen:
        satz = int(pos.ust_satz)
        netto_gesamt = (pos.brutto or Decimal("0")) - (pos.ust_betrag or Decimal("0"))
        satz_summen[satz] = satz_summen.get(satz, Decimal("0")) + netto_gesamt
    dom_satz = max(satz_summen, key=lambda s: satz_summen[s])
    namen = {19: "Betriebseinnahmen", 7: "Betriebseinnahmen (7%)", 0: "Betriebseinnahmen (0%)"}
    name = namen.get(dom_satz, "Betriebseinnahmen")
    kat = db.query(Kategorie).filter(Kategorie.name == name, Kategorie.aktiv == True).first()
    return (kat.id if kat else None, kat)


def _ust_konto(art: str, ust_satz: Decimal) -> tuple[str | None, str | None]:
    """Gibt (konto_skr03, konto_skr04) für den USt-Anteil zurück."""
    satz = int(ust_satz)
    if art == "Einnahme":
        skr03 = {19: "1776", 7: "1771"}.get(satz)
        skr04 = {19: "3806", 7: "3801"}.get(satz)
    else:
        skr03 = {19: "1575", 7: "1570"}.get(satz)
        skr04 = {19: "1406", 7: "1401"}.get(satz)
    return skr03, skr04


def _berechne_vorsteuer(ust_betrag: Decimal, vorsteuerabzug: bool, kat, ist_reverse_charge: bool = False) -> Decimal:
    """Tatsächlich abziehbarer Vorsteuer-Betrag (berücksichtigt kat.vorsteuer_prozent).
    Bei ist_reverse_charge=True (ig. Erwerb/§13b/Einfuhrumsatzsteuer) greift §15 Abs. 1 Nr. 3/4
    UStG unabhängig vom Kategorie-Wert - eine 0%-Kategorie beschreibt nur den inländischen
    Normalfall, nicht den Reverse-Charge-Sonderfall (Issue #339)."""
    if not vorsteuerabzug or ust_betrag == 0:
        return Decimal("0.00")
    if ist_reverse_charge:
        return ust_betrag
    if kat is not None and int(kat.vorsteuer_prozent) < 100:
        return (ust_betrag * kat.vorsteuer_prozent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return ust_betrag


def _klassifiziere_sonderfall(
    kat: "Kategorie | None",
    ist_reverse_charge: bool,
    satz: Decimal,
    ust03_default: str | None,
    ust04_default: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Leitet ust_sonderfall (ig_erwerb|13b_abs1|13b_abs2|einfuhr_ust|None) aus der Kategorie ab
    und liefert ggf. abweichende USt-Sonderkonten. Ausgelagert aus _erstelle_eintrag()
    (Zahlungsbuchung), damit Zahlungspfad und Finalisierungspfad (vorsteuer_ansprueche,
    Issue #338) garantiert identisch klassifizieren - siehe Issue #315/#326 im Code, wie leicht
    das bei dupliziertem Code auseinanderläuft.

    Reihenfolge (Issue #375): kat.ust_sonderfall (persistente Kategorie-Kennung) hat Vorrang -
    sie bleibt korrekt, auch wenn das SKR-Konto der Kategorie per user_modified_skr03/04 später
    auf einen anderen Wert geändert wird. Die Konto-Heuristik darunter ist nur noch der Fallback
    für Kategorien ohne gesetztes ust_sonderfall (z.B. selbst angelegte).

    WICHTIG: SKR03- und SKR04-Konto GETRENNT prüfen (nicht als gemeinsames Tupel) - Kontonummern
    sind zwischen den beiden Kontenrahmen nicht eindeutig (Issue #326).
    """
    skr03_kat = kat.konto_skr03 if kat else None
    skr04_kat = kat.konto_skr04 if kat else None
    if kat and kat.ust_sonderfall:
        sonderfall = kat.ust_sonderfall
    elif skr03_kat == "3425" or skr04_kat == "5425":
        sonderfall = "ig_erwerb"
    elif skr03_kat == "3123" or skr04_kat == "5923":
        sonderfall = "13b_abs1"
    elif skr03_kat in ("3120", "3125") or skr04_kat in ("5920", "5925"):
        # 3120/5920 (Bauleistungen) UND 3125/5925 (Drittland-Dienstleistungen) sind beides
        # §13b Abs. 2 Nr. 1-Faelle (Empfaenger im Ausland ansaessig, nicht im uebrigen
        # Gemeinschaftsgebiet) -> KZ 84/85, nicht KZ 46/47 (Issue #375: 3125/5925 liefen
        # bisher faelschlich im 13b_abs1-Zweig mit).
        sonderfall = "13b_abs2"
    elif skr03_kat == "1588" or skr04_kat == "1433":
        sonderfall = "einfuhr_ust"
    else:
        sonderfall = "13b_abs1" if ist_reverse_charge else None

    ust03, ust04 = ust03_default, ust04_default
    if sonderfall and sonderfall != "einfuhr_ust" and satz > 0:
        satz_i = int(satz)
        if sonderfall == "ig_erwerb":
            ust03 = {19: "1780", 7: "1781"}.get(satz_i, ust03)
            ust04 = {19: "3802", 7: "3803"}.get(satz_i, ust04)
        elif sonderfall in ("13b_abs1", "13b_abs2"):
            ust03 = {19: "1787", 7: "1787"}.get(satz_i, ust03)
            ust04 = {19: "3803", 7: "3803"}.get(satz_i, ust04)
    return sonderfall, ust03, ust04


# Issue #459: Reverse-Charge-Fälle auf Eingangsrechnungen - der ausländische Lieferant weist keine
# deutsche USt aus, der Rechnungs- und Zahlbetrag IST der Nettobetrag. Die USt (§13b/ig. Erwerb)
# schuldet der Leistungsempfänger selbst; sie läuft nur nebenher für die UStVA (Vorsteuer-Anspruch
# bzw. Journal) und darf den Rechnungsbetrag nicht erhöhen - sonst stand eine 100-€-Provision mit
# 119 € als offener Posten da, und die Zahlungsbuchung schlug auf die 119 € noch einmal 19 % auf.
_ADDITIVE_SONDERFAELLE = ("ig_erwerb", "13b_abs1", "13b_abs2")


def _ist_additive_position(pos) -> bool:
    """Gespeicherte Position mit USt nur nebenher (Issue #459): pos.brutto ist dann der Netto-/
    Zahlbetrag und die USt wurde aus genau diesem Betrag berechnet. Normale Positionen
    (brutto = netto + USt) und Entwürfe von vor dem Fix erfüllen das nicht."""
    satz = pos.ust_satz or Decimal("0")
    return bool(
        satz > 0 and pos.ust_betrag
        and pos.ust_betrag == (pos.brutto * satz / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    )


def _reverse_charge_positionen(db: Session, typ: str, positionen, rechnung_kategorie_id: int | None):
    """Gibt (positionen, additiv) zurück: additiv[i] = True, wenn Position i auf einer
    Eingangsrechnung zu einer §13b-/ig.-Erwerb-Kategorie gehört (Kategorie der Position, sonst der
    Rechnung). Steht eine §13b-Position auf 0 % (so wie auf der Rechnung des Lieferanten), wird der
    Standardsatz der Kategorie übernommen - die Steuer entsteht trotzdem. Beim ig. Erwerb bleibt
    0 % erlaubt (eigene KZ 90). additiv ist None, wenn keine Position betroffen ist."""
    if typ != "eingang" or not positionen:
        return positionen, None
    kategorien: dict[int, Kategorie | None] = {}
    neu, additiv = [], []
    for pos in positionen:
        kat_id = getattr(pos, "kategorie_id", None) or rechnung_kategorie_id
        if kat_id and kat_id not in kategorien:
            kategorien[kat_id] = db.query(Kategorie).filter(Kategorie.id == kat_id).first()
        kat = kategorien.get(kat_id) if kat_id else None
        sonderfall = _klassifiziere_sonderfall(kat, False, pos.ust_satz, None, None)[0] if kat else None
        ist_additiv = sonderfall in _ADDITIVE_SONDERFAELLE
        if ist_additiv and sonderfall != "ig_erwerb" and not pos.ust_satz and kat.ust_satz_standard:
            pos = pos.model_copy(update={"ust_satz": Decimal(str(kat.ust_satz_standard))})
        neu.append(pos)
        additiv.append(ist_additiv)
    return neu, (additiv if any(additiv) else None)


def _hauptkategorie_angleichen(rechnung: "Rechnung") -> None:
    """Issue #724: veraltete Hauptkategorie einer Eingangsrechnung auflösen. Das Formular ändert nur
    die Kategorie der Positionen, die Hauptkategorie ist dort nicht sichtbar. „Korrigierte Rechnung
    erfassen“ übernimmt sie aber aus dem Original - Zahlung und Erfassungsblatt nahmen dann weiter
    die alte Kategorie (z. B. ohne § 13b). Hat jede Position eine eigene Kategorie und kommt die
    Hauptkategorie darunter nicht mehr vor, gilt die gemeinsame Kategorie der Positionen, bei
    verschiedenen keine."""
    if rechnung.typ != "eingang" or rechnung.kategorie_id is None or not rechnung.positionen:
        return
    ids = {p.kategorie_id for p in rechnung.positionen}
    if None in ids or rechnung.kategorie_id in ids:
        return
    rechnung.kategorie_id = ids.pop() if len(ids) == 1 else None


def _vorsteuer_kategorie_fehlt(rechnung: "Rechnung") -> bool:
    """Prüft ob für mind. eine Position keine Kategorie ermittelbar ist (Position eigene
    kategorie_id ODER rechnung.kategorie_id als Fallback) - Vorsteuer-Klassifikation
    (Satz/Sonderfall/reduzierte Quote) braucht ab CUTOVER_DATUM_VORSTEUER bereits bei
    Finalisierung eine Kategorie, nicht erst bei Zahlung (Issue #338)."""
    if not rechnung.positionen:
        return True
    return any(pos.kategorie_id is None and rechnung.kategorie_id is None for pos in rechnung.positionen)


def _erzeuge_vorsteuer_ansprueche(rechnung: "Rechnung", db: Session) -> None:
    """Erzeugt Vorsteuer-Anspruch-Zeilen (Soll-Prinzip §15 UStG, Issue #338) bei Finalisierung
    einer Eingangsrechnung mit rechnung.datum >= CUTOVER_DATUM_VORSTEUER - eine Zeile je
    (Kategorie, USt-Satz)-Gruppe, analog zur Kategorie-Gruppierung im Gutschrift-Zahlungspfad
    (pos.kategorie_id mit rechnung.kategorie_id als Fallback). datum wird aus rechnung.datum
    eingefroren (Snapshot) - eine spätere Änderung der Kategorie darf eine bereits gemeldete
    Periode nicht rückwirkend verändern.

    Muss nach _vorsteuer_kategorie_fehlt()-Prüfung aufgerufen werden (jede Position hat dann
    eine ermittelbare Kategorie)."""
    unternehmen = db.query(Unternehmen).first()
    ist_kleinunternehmer = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    netto_gruppen: dict[tuple[int | None, int], Decimal] = defaultdict(lambda: Decimal("0"))
    ust_gruppen: dict[tuple[int | None, int], Decimal] = defaultdict(lambda: Decimal("0"))
    for pos in rechnung.positionen:
        satz = int(pos.ust_satz)
        kat_id = pos.kategorie_id or rechnung.kategorie_id
        key = (kat_id, satz)
        # Issue #459: bei Reverse Charge ist pos.brutto bereits der Nettobetrag (USt nur nebenher)
        netto_pos = pos.brutto if _ist_additive_position(pos) else pos.brutto - pos.ust_betrag
        netto_gruppen[key] += netto_pos
        ust_gruppen[key] += pos.ust_betrag

    for key, ust_betrag in ust_gruppen.items():
        kat_id, satz = key
        netto_betrag = netto_gruppen[key]
        if netto_betrag == 0 and ust_betrag == 0:
            continue
        kat = db.query(Kategorie).filter(Kategorie.id == kat_id).first() if kat_id else None
        satz_d = Decimal(str(satz))
        ust03_default, ust04_default = _ust_konto("Ausgabe", satz_d) if satz > 0 else (None, None)
        sonderfall, ust03, ust04 = _klassifiziere_sonderfall(
            kat, rechnung.ist_reverse_charge, satz_d, ust03_default, ust04_default
        )
        # Kleinunternehmer §19 UStG: nie Vorsteuerabzug, unabhaengig vom (jetzt realen,
        # Issue #397) USt-Satz der Position - der Satz spiegelt nur den tatsaechlich vom
        # Lieferanten ausgewiesenen Betrag, begruendet aber keinen eigenen Abzug.
        vst_abzug = (satz > 0 or sonderfall == "einfuhr_ust") and not ist_kleinunternehmer
        vorsteuer = _berechne_vorsteuer(ust_betrag, vst_abzug, kat, bool(sonderfall))
        # Issue #503/#617: Aufteilung - Steuer bleibt voll (bei §13b nach § 13b Abs. 5 UStG),
        # Vorsteuer für den abgespaltenen Teil nach der Zielkategorie (Privat: keine)
        vorsteuer = vorsteuer_nach_aufteilung(
            db, vorsteuer, ust_betrag, vst_abzug, kat, sonderfall,
            rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id,
        )
        va = VorsteuerAnspruch(
            rechnung_id=rechnung.id,
            datum=rechnung.datum,
            kategorie_id=kat_id,
            konto_skr03=kat.konto_skr03 if kat else None,
            konto_skr04=kat.konto_skr04 if kat else None,
            konto_ust_skr03=ust03,
            konto_ust_skr04=ust04,
            netto_betrag=netto_betrag,
            ust_satz=satz_d,
            ust_betrag=ust_betrag,
            vorsteuer_betrag=vorsteuer,
            ust_sonderfall=sonderfall,
            typ="anspruch",
            immutable=True,
        )
        va.signatur = signatur_vorsteueranspruch(va)
        db.add(va)


def _pruefe_und_erzeuge_vorsteuer_soll(rechnung: "Rechnung", db: Session) -> None:
    """Kategorie-Pflicht-Check + Vorsteuer-Anspruch-Erzeugung (Soll-Prinzip §15 UStG,
    Issue #338) - EINZIGER Aufrufpunkt für alle drei Wege, wie eine Eingangsrechnung von
    Entwurf zu finalisiert wechseln kann: create_rechnung() (direkt mit ist_entwurf=False
    angelegt), update_rechnung() (Entwurf bearbeiten + "Speichern & Finalisieren") und
    finalisiere_rechnung() (dedizierter Endpunkt, Button "Finalisieren" bei bereits
    gespeichertem Entwurf). Ursprünglich nur in finalisiere_rechnung() verankert - eine
    direkt als final angelegte oder aus dem Bearbeiten-Dialog finalisierte Eingangsrechnung
    bekam dadurch nie einen Vorsteuer-Anspruch, ohne dass irgendwo ein Fehler auftrat
    (Issue #343-Folgefund, von Peter1061 aufgedeckt)."""
    if not (rechnung.typ == "eingang" and rechnung.datum >= CUTOVER_DATUM_VORSTEUER):
        return
    if _vorsteuer_kategorie_fehlt(rechnung):
        raise HTTPException(
            status_code=422,
            detail=(
                "Bitte eine Kategorie auswählen (je Position oder als Hauptkategorie). "
                "Die Vorsteuer wird bereits mit dem Rechnungsdatum geltend gemacht und braucht "
                "dafür eine Kategorie."
            ),
        )
    _erzeuge_vorsteuer_ansprueche(rechnung, db)


def _skonto_konto(rechnung_typ: str, ust_satz: Decimal) -> tuple[str | None, str | None]:
    """Gibt (konto_skr03, konto_skr04) für die Skonto-Gegenbuchung zurück."""
    # Konten gegengeprüft am DATEV-Kontenrahmen 2026 (Issue #470-Folgeprüfung) - vorher lagen
    # hier u. a. Erlöskonten (SKR04 4300/4310/4320) und Forderungsverluste (SKR03 2400/2401)
    satz = int(ust_satz)
    if rechnung_typ == "ausgang":
        # Gewährte Skonti
        skr03 = {19: "8736", 7: "8731", 0: "8734"}.get(satz)
        skr04 = {19: "4736", 7: "4731", 0: "4734"}.get(satz)
    else:
        # Erhaltene Skonti (Eingangsrechnung)
        skr03 = {19: "3736", 7: "3731", 0: "3730"}.get(satz)
        skr04 = {19: "5736", 7: "5731", 0: "5730"}.get(satz)
    return skr03, skr04


_Q2 = Decimal("0.01")
_Q4 = Decimal("0.0001")


def _absender_snapshot(db: Session) -> str:
    """JSON-Snapshot der aktuellen Unternehmensdaten – wird beim Finalisieren in rechnungen gespeichert.
    Stellt sicher dass nachträgliche Stammdaten-Änderungen finalisierte Dokumente nicht verändern (GoBD)."""
    unt = db.query(Unternehmen).first()
    if not unt:
        return ""
    return json.dumps({
        "firmenname":              unt.firmenname or "",
        "vorname":                 unt.vorname or "",
        "nachname":                unt.nachname or "",
        "strasse":                 unt.strasse or "",
        "hausnummer":              unt.hausnummer or "",
        "plz":                     unt.plz or "",
        "ort":                     unt.ort or "",
        "land":                    unt.land or "DE",
        "steuernummer":            unt.steuernummer or "",
        "ust_idnr":                unt.ust_idnr or "",
        "finanzamt":               unt.finanzamt or "",
        "handelsregister_nr":      unt.handelsregister_nr or "",
        "handelsregister_gericht": unt.handelsregister_gericht or "",
        "telefon":                 unt.telefon or "",
        "email":                   unt.email or "",
        "webseite":                unt.webseite or "",
        "iban":                    unt.iban or "",
        "kontoinhaber":            kontoinhaber_von(unt),  # Issue #604
        "bic":                     unt.bic or "",
        "bank_name":               unt.bank_name or "",
        "logo_pfad":               unt.logo_pfad or "",
        "berufsbezeichnung":       unt.berufsbezeichnung or "",
        "kammer_mitgliedschaft":   unt.kammer_mitgliedschaft or "",
        "ist_kleinunternehmer":    bool(unt.ist_kleinunternehmer),
        "steuerbefreiung_4":       unt.steuerbefreiung_4 or "",  # Issue #492: Hinweistext der Rechnung
        "zahlungshinweis_aktiv":   bool(unt.zahlungshinweis_aktiv),
        "zahlungshinweis_text":    unt.zahlungshinweis_text or "",
        "anrede_text":             unt.anrede_text or "",
        "anrede_fallback":         unt.anrede_fallback or "",
        "pdf_vorlage":             int(unt.pdf_vorlage or 0),
        "pdf_positionsnummern":            bool(unt.pdf_positionsnummern),
        "pdf_artikelnummer":            bool(unt.pdf_artikelnummer),
        "pdf_positionsdatum":           bool(unt.pdf_positionsdatum),
        "pdf_falzmarken":       bool(unt.pdf_falzmarken),  # Issue #667
        "rabatt_spalte":        True,  # Issue #713: Rabatt als Spalte (Snapshots ohne Schlüssel: alte Unterzeile)
        "unterschrift_bild":       unt.unterschrift_bild or "",
        "unterschrift_auf_rechnung": bool(unt.unterschrift_auf_rechnung),
        "qr_zahlung_aktiv":        bool(unt.qr_zahlung_aktiv),
        "einleitungstext":         unt.einleitungstext or "",
        "schlusstext":             unt.schlusstext or "",
        "einleitungstext_angebot":      unt.einleitungstext_angebot or "",
        "schlusstext_angebot":          unt.schlusstext_angebot or "",
        "einleitungstext_auftrag":      unt.einleitungstext_auftrag or "",
        "schlusstext_auftrag":          unt.schlusstext_auftrag or "",
        "einleitungstext_proforma":     unt.einleitungstext_proforma or "",
        "schlusstext_proforma":         unt.schlusstext_proforma or "",
        "einleitungstext_lieferschein": unt.einleitungstext_lieferschein or "",
        "schlusstext_lieferschein":     unt.schlusstext_lieferschein or "",
        "einleitungstext_abschlag": unt.einleitungstext_abschlag or "",
        "schlusstext_abschlag":     unt.schlusstext_abschlag or "",
    }, ensure_ascii=False)


class _PositionsErgebnis:
    """Fertig berechnete Werte EINER POSITIONSZEILE (Einzelpreis × Menge, nach Positionsrabatt) –
    schon auf Cent gerundet, bereit zum Speichern. KEINE Stückpreise mehr (siehe _berechne_rechnung)."""
    __slots__ = ("ust_satz", "ust_betrag", "brutto", "netto_eff")

    def __init__(self, ust_satz: Decimal, ust_betrag: Decimal, brutto: Decimal, netto_eff: Decimal):
        self.ust_satz = ust_satz
        self.ust_betrag = ust_betrag
        self.brutto = brutto
        self.netto_eff = netto_eff  # Positionssumme nach Positionsrabatt (Einzelpreis x Menge)


class RechnungSummen:
    """Ergebnis von `_berechne_rechnung()` – Positionswerte + Kopfsummen in einem Rechenweg."""
    __slots__ = ("positionen", "netto_gesamt", "ust_gesamt", "brutto_gesamt")

    def __init__(self, positionen: list[_PositionsErgebnis], netto_gesamt: Decimal, ust_gesamt: Decimal, brutto_gesamt: Decimal):
        self.positionen = positionen
        self.netto_gesamt = netto_gesamt
        self.ust_gesamt = ust_gesamt
        self.brutto_gesamt = brutto_gesamt


def _overrides_plausibel(data, summen: "RechnungSummen") -> bool:
    """Issue #450: Kopfsummen aus PDF/XML (netto/ust/brutto_gesamt_override) nur übernehmen,
    wenn sie in sich stimmig sind und zu den Positionen passen - sonst konnten z.B. nach dem
    Löschen einer Position Netto 100 / USt −40 / Brutto 60 gespeichert werden, nur weil Brutto
    noch passte. Toleranz für Netto/USt: 1 Cent je Position (Rundung des Lieferanten auf
    Rechnungsebene statt je Position), mind. 2 Cent; Brutto wie bisher 1 Cent.
    Gleiche Regel im Frontend (RechnungenPage.tsx: overridePasst)."""
    n, u, b = data.netto_gesamt_override, data.ust_gesamt_override, data.brutto_gesamt_override
    if n is None or u is None or b is None:
        return False
    cent = Decimal("0.01")
    if abs(n + u - b) > cent:
        return False
    if u != 0 and (u < 0) != (b < 0):
        return False
    toleranz = max(Decimal("0.02"), cent * len(data.positionen))
    return (
        abs(summen.brutto_gesamt - b) <= cent
        and abs(summen.netto_gesamt - n) <= toleranz
        and abs(summen.ust_gesamt - u) <= toleranz
    )


def _berechne_rechnung(
    positionen_data,
    eingabemodus: str,
    rabatt_prozent: Decimal,
    rabatt_betrag: Decimal | None,
    ist_kleinunternehmer: bool,
    ist_steuerfrei_ausland: bool,
    ust_additiv: list[bool] | None = None,
) -> RechnungSummen:
    """EINE Berechnung für Positionswerte + Rechnungssummen (Issue #332).

    Vorher gab es für dieselbe Rechnung mehrere unabhängige Rundungswege (Formular-Vorschau,
    Speichern, PDF), die bei Menge>1/Rabatt/gemischten USt-Sätzen leicht unterschiedliche
    Cent-Beträge lieferten. Jetzt: intern wird mit 4 Nachkommastellen gerechnet, aber JEDE
    Position wird sofort am Ende ihrer eigenen Berechnung auf Cent gerundet (nicht erst die
    Rechnungssumme) - Rechnungsdetails/PDF übernehmen diese Werte danach nur noch unverändert,
    ohne eigene Berechnung.

    WICHTIG: gerundet wird auf POSITIONSEBENE (Einzelpreis × Menge), nicht pro Stück. Würde man
    stattdessen den USt-Betrag für ein einzelnes Stück runden und danach mit der Menge
    multiplizieren, vervielfacht sich der Rundungsfehler mit der Menge - bei z.B. 30 Stück kann
    das mehrere Cent Abweichung von "Netto-Summe × Satz" ergeben (Issue #332, Folgefehler aus dem
    ersten Fix-Durchgang: 30×2,94€ + 30×0,84€ ergab 21,60€ USt statt korrekt 21,55€, weil
    2,94€×19%=0,5586€ pro Stück auf 0,56€ gerundet und erst dann ×30 gerechnet wurde). Deshalb
    liefert diese Funktion pro Position bereits FERTIGE POSITIONSSUMMEN (inkl. Menge) zurück -
    KEINE Stückpreise mehr. `Rechnungsposition.ust_betrag`/`.brutto` speichern entsprechend die
    Positionssumme, nicht den Stückpreis (nur `netto` bleibt der eingegebene Einzelpreis).

    Zwei Richtungen, je nach `eingabemodus`:
    - "netto": Netto-Positionssumme (Einzelpreis × Menge, nach Positionsrabatt) ist der Anker, auf
      Cent gerundet. USt wird UNABHÄNGIG DAVON aus derselben ungerundeten Positionssumme berechnet
      und gerundet (nicht aus dem bereits gerundeten Netto-Anker - sonst würde die zweite Rundung
      den Fehler der ersten verstärken/"Doppelrundung"). Brutto = Netto + USt (reine Summe, kein
      eigener Rundungsschritt) - Netto+USt=Brutto ist dadurch trotzdem exakt.
    - "brutto": Brutto-Positionssumme (Einzelpreis × Menge, nach Positionsrabatt) ist der Anker,
      auf Cent gerundet. Netto wird ebenso unabhängig aus der ungerundeten Positionssumme
      zurückgerechnet und gerundet (nicht aus dem gerundeten Brutto-Anker). USt = Brutto − Netto
      (Rest, kein eigener Rundungsschritt) - dieselbe Exaktheit, nur umgekehrt aufgezäumt.
      Ohne diese Trennung (z.B. bei einem aus einem Brutto-Artikelpreis abgeleiteten Netto-
      Einzelpreis) könnte eine Netto-Rechnung um einen Cent von der rechnerisch gleichwertigen
      Brutto-Rechnung abweichen, obwohl beide von exakt denselben Ausgangspreisen ausgehen.

    Bei Differenzbesteuerung (§25a), Kleinunternehmer (§19) oder steuerfreiem Auslandsgeschäft:
    kein USt-Ausweis, Netto=Brutto, unabhängig vom eingabemodus.

    ust_additiv (Issue #459, siehe _reverse_charge_positionen()): Reverse-Charge-Positionen auf
    Eingangsrechnungen - Positionsbetrag = Netto = Zahlbetrag, die USt wird je Position
    berechnet (für Vorsteuer-Anspruch/UStVA), fließt aber weder in brutto noch in ust_gesamt ein.

    Rechnungsrabatt (Kopf-Ebene) wird als Faktor auf die bereits gerundeten Positionssummen
    angewendet - bei Brutto-Richtung wird USt danach wieder als Rest (Brutto−Netto) gebildet,
    damit die Exaktheit erhalten bleibt.
    """
    positionen: list[_PositionsErgebnis] = []
    netto_sum = Decimal("0.00")
    ust_sum = Decimal("0.00")
    brutto_sum = Decimal("0.00")
    abzug_netto = abzug_ust = abzug_brutto = Decimal("0.00")  # Abschlags-Abzüge (#597)

    for idx, pos_data in enumerate(positionen_data):
        ist_diff = getattr(pos_data, "differenzbesteuerung", False)
        ust_satz = Decimal("0") if (ist_kleinunternehmer or ist_diff or ist_steuerfrei_ausland) else pos_data.ust_satz

        einzelpreis = pos_data.netto.quantize(_Q4, ROUND_HALF_UP)  # Original-Einzelpreis, Bedeutung je nach eingabemodus
        rabatt_eur = getattr(pos_data, "rabatt_betrag", None)
        rabatt_pos = Decimal("0") if rabatt_eur else (getattr(pos_data, "rabatt_prozent", Decimal("0")) or Decimal("0"))
        if rabatt_pos:
            einzelpreis = (einzelpreis * (1 - rabatt_pos / 100)).quantize(_Q4, ROUND_HALF_UP)

        # Positionssumme (Einzelpreis x Menge) VOR der Cent-Rundung bilden - sonst vervielfacht
        # sich ein Rundungsfehler beim Aufsummieren mit der Menge (siehe Docstring oben).
        positionssumme = (einzelpreis * pos_data.menge).quantize(_Q4, ROUND_HALF_UP)
        if rabatt_eur:
            # Issue #713: fester Abzug auf die ganze Position, immer Richtung null
            # (Gutschrift mit negativer Menge übernimmt den Rabatt positiv)
            positionssumme -= abs(Decimal(str(rabatt_eur))).copy_sign(positionssumme or Decimal("1"))

        if ust_additiv and ust_additiv[idx] and ust_satz > 0:
            # Reverse Charge (Issue #459): Betrag = Netto, USt nur nebenher (nicht in den Summen)
            netto_pos = positionssumme.quantize(_Q2, ROUND_HALF_UP)
            ust_pos = (positionssumme * ust_satz / 100).quantize(_Q2, ROUND_HALF_UP)
            positionen.append(_PositionsErgebnis(ust_satz, ust_pos, netto_pos, netto_pos))
            netto_sum += netto_pos
            brutto_sum += netto_pos
            continue
        if ust_satz == 0:
            # §25a / Kleinunternehmer / steuerfreies Ausland: kein USt-Ausweis
            netto_pos = positionssumme.quantize(_Q2, ROUND_HALF_UP)
            ust_pos = Decimal("0.00")
            brutto_pos = netto_pos
        elif eingabemodus == "brutto":
            # Sowohl der gerundete Anker (brutto_pos) als auch die abgeleitete Gegenseite (netto_pos)
            # werden aus der noch UNGERUNDETEN Positionssumme berechnet, nicht aus dem bereits auf
            # Cent gerundeten Anker - sonst würde die zweite Rundung den Rundungsfehler der ersten
            # verstärken (Doppelrundung). Brutto=Netto+USt bleibt trotzdem exakt, weil beide Werte
            # unabhängig voneinander berechnet und erst danach addiert/subtrahiert werden.
            brutto_pos = positionssumme.quantize(_Q2, ROUND_HALF_UP)
            netto_pos = (positionssumme * 100 / (100 + ust_satz)).quantize(_Q2, ROUND_HALF_UP)
            ust_pos = brutto_pos - netto_pos
        else:
            netto_pos = positionssumme.quantize(_Q2, ROUND_HALF_UP)
            ust_pos = (positionssumme * ust_satz / 100).quantize(_Q2, ROUND_HALF_UP)
            brutto_pos = netto_pos + ust_pos

        positionen.append(_PositionsErgebnis(ust_satz, ust_pos, brutto_pos, netto_pos))
        if getattr(pos_data, "abschlag_rechnung_id", None):
            # Abzug einer verrechneten Abschlagsrechnung: fester, bereits gezahlter Betrag -
            # der Rechnungsrabatt gilt nur für die Leistung, nicht für den Abzug (Issue #597)
            abzug_netto += netto_pos
            abzug_ust += ust_pos
            abzug_brutto += brutto_pos
            continue
        netto_sum += netto_pos
        ust_sum += ust_pos
        brutto_sum += brutto_pos

    if rabatt_betrag:
        gesamt_brutto = netto_sum + ust_sum
        # Betrag immer Richtung null mindern - auch bei einer Gutschrift (negative Summe), die
        # den Euro-Rabatt der Rechnung positiv übernimmt
        faktor = (1 - abs(rabatt_betrag) / abs(gesamt_brutto)) if gesamt_brutto else Decimal("1")
    elif rabatt_prozent:
        faktor = 1 - rabatt_prozent / 100
    else:
        faktor = Decimal("1")

    if eingabemodus == "brutto":
        brutto_gesamt = (brutto_sum * faktor).quantize(_Q2, ROUND_HALF_UP) + abzug_brutto
        netto_gesamt = (netto_sum * faktor).quantize(_Q2, ROUND_HALF_UP) + abzug_netto
        ust_gesamt = brutto_gesamt - netto_gesamt
    else:
        netto_gesamt = (netto_sum * faktor).quantize(_Q2, ROUND_HALF_UP) + abzug_netto
        ust_gesamt = (ust_sum * faktor).quantize(_Q2, ROUND_HALF_UP) + abzug_ust
        brutto_gesamt = netto_gesamt + ust_gesamt

    return RechnungSummen(positionen, netto_gesamt, ust_gesamt, brutto_gesamt)


def _aktualisiere_zahlungsstatus(rechnung: Rechnung) -> None:
    """Berechnet bezahlt_betrag aus verknüpften Journaleinträgen und setzt zahlungsstatus.
    Unterstützt negative Beträge (Gutschriften): Vergleich über abs()."""
    bezahlt = sum(e.brutto_betrag for e in rechnung.journaleintraege)
    rechnung.bezahlt_betrag = bezahlt.quantize(Decimal("0.01"), ROUND_HALF_UP) if bezahlt else Decimal("0.00")

    abs_bezahlt = abs(rechnung.bezahlt_betrag)
    abs_gesamt  = abs(rechnung.brutto_gesamt)

    if abs_bezahlt >= abs_gesamt:
        rechnung.zahlungsstatus = "bezahlt"
        rechnung.bezahlt = True
        # Datum der (letzten) tatsächlichen Zahlungsbuchung – nicht "heute" (Issue #261:
        # sonst überschreibt jede spätere Korrektur/Statusneuberechnung ein bewusst
        # rückdatiertes Zahlungsdatum wieder mit dem aktuellen Tagesdatum). Storno-Gegen-
        # buchungen UND die dadurch stornierten Original-Einträge zählen nicht mehr mit.
        gruppen_ids = {e.gruppe_id for e in rechnung.journaleintraege if e.gruppe_id is not None}
        echte_eintraege = [
            e for e in rechnung.journaleintraege
            if not e.beschreibung.startswith("STORNO ") and e.id not in gruppen_ids
        ]
        rechnung.zahlungsdatum = max((e.datum for e in echte_eintraege), default=date.today())

        # Verzugszinsen einer offenen (nicht konsolidierten) Mahnung dieser Rechnung auf den
        # tatsächlichen Zahlungstag einfrieren, statt auf dem Tag der Mahnungs-Erstellung stehen
        # zu bleiben - §288 BGB: Zinsen laufen bis zur tatsächlichen Zahlung (Nutzer-Vorgabe).
        try:
            from sqlalchemy import inspect as _sa_inspect2
            _session2 = _sa_inspect2(rechnung).session
            if _session2:
                from api.mahnwesen import finalisiere_verzugszinsen_bei_zahlung
                finalisiere_verzugszinsen_bei_zahlung(_session2, rechnung, rechnung.zahlungsdatum)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Verzugszinsen-Einfrierung fehlgeschlagen")

        # Automatisch: verknüpfter Auftrag → abgeschlossen
        # Pfad 1: Rechnung direkt aus Auftrag (rechnung_zu_auftrag_id)
        # Pfad 2: Auftrag → Proforma → Rechnung (proforma_zu_auftrag_id + rechnung_zu_proforma_id)
        # Pfad 3: Auftrag → Lieferschein → Rechnung (lieferschein_zu_auftrag_id + lieferschein_zu_rechnung_id)
        try:
            from sqlalchemy import inspect as _sa_inspect
            _session = _sa_inspect(rechnung).session
            if _session:
                _auftrag = _session.query(rechnung.__class__).filter(
                    rechnung.__class__.rechnung_zu_auftrag_id == rechnung.id,
                    rechnung.__class__.dokument_typ == "Auftrag",
                ).first()
                if not _auftrag:
                    _proforma = _session.query(rechnung.__class__).filter(
                        rechnung.__class__.rechnung_zu_proforma_id == rechnung.id,
                        rechnung.__class__.dokument_typ == "Proforma",
                    ).first()
                    if _proforma:
                        _auftrag = _session.query(rechnung.__class__).filter(
                            rechnung.__class__.proforma_zu_auftrag_id == _proforma.id,
                            rechnung.__class__.dokument_typ == "Auftrag",
                        ).first()
                if not _auftrag:
                    _lieferschein = _session.query(rechnung.__class__).filter(
                        rechnung.__class__.lieferschein_zu_rechnung_id == rechnung.id,
                        rechnung.__class__.dokument_typ == "Lieferschein",
                    ).first()
                    if _lieferschein:
                        _auftrag = _session.query(rechnung.__class__).filter(
                            rechnung.__class__.lieferschein_zu_auftrag_id == _lieferschein.id,
                            rechnung.__class__.dokument_typ == "Auftrag",
                        ).first()
                if _auftrag and _auftrag.auftrag_status not in ("abgeschlossen", "storniert"):
                    _auftrag.auftrag_status = "abgeschlossen"
        except Exception:
            pass
    elif rechnung.ausfall_datum is not None:
        # Zahlung nach Forderungsausfall (§17 Abs. 2 Nr. 1 Satz 2 UStG): bleibt ausgebucht, bis
        # vollständig bezahlt - sonst ließe sich die Forderung ein zweites Mal ausbuchen und der
        # Ausfall stünde doppelt in ZM und KZ 41/21 (Issue #497)
        rechnung.zahlungsstatus = "uneinbringlich"
        rechnung.bezahlt = False
    elif abs_bezahlt > Decimal("0.004"):
        rechnung.zahlungsstatus = "teilweise"
        rechnung.bezahlt = False
    else:
        rechnung.zahlungsstatus = "offen"
        rechnung.bezahlt = False
        rechnung.zahlungsdatum = None


def _partner_name(rechnung: Rechnung) -> str:
    """Lesbare Bezeichnung des Rechnungspartners."""
    if rechnung.partner_freitext:
        return rechnung.partner_freitext
    if rechnung.typ == "ausgang" and rechnung.kunde:
        parts = [rechnung.kunde.firmenname or "", rechnung.kunde.vorname or "", rechnung.kunde.nachname or ""]
        return " ".join(p for p in parts if p)
    if rechnung.typ == "eingang" and rechnung.lieferant:
        parts = [rechnung.lieferant.firmenname or "", rechnung.lieferant.vorname or "", rechnung.lieferant.nachname or ""]
        return " ".join(p for p in parts if p)
    return "Unbekannt"


# ---------------------------------------------------------------------------
# Endpunkte
# ---------------------------------------------------------------------------

def _temp_dateiendung(dateiname: str, content_type: str | None) -> str | None:
    """Dateiendung für die Temp-Datei nach der Analyse - nur für Formate, die später entweder
    als Vorschau geöffnet (PDF) oder als Beleg-Anhang weiterverwendet werden (Issue #384:
    Drag&Drop einer reinen XML-Rechnung ließ "Rechnung erstellen" wirkungslos stehen, weil für
    sie nie eine Temp-Datei/temp_url angelegt wurde - datei blieb im Frontend dauerhaft null)."""
    name = dateiname.lower()
    if content_type == "application/pdf" or name.endswith(".pdf"):
        return ".pdf"
    if name.endswith(".xml"):
        return ".xml"
    return None


def _entferne_eigene_adresse(ergebnis, db: Session) -> None:
    """Issue #438: Die PDF-Text-Heuristik kann statt der Lieferanten- die eigene Empfängeradresse
    treffen – stimmt die erkannte Adresse mit den Stammdaten überein, verwerfen.
    E-Rechnungen (ZUGFeRD/XRechnung) bleiben unangetastet, dort ist der Verkäufer eindeutig."""
    felder = ergebnis.felder
    plz = felder.get("lieferant_plz")
    if ergebnis.format != "pdf" or not plz:
        return
    unt = db.query(Unternehmen).first()
    if not unt or plz != (unt.plz or "").strip():
        return
    def _norm(s: str | None) -> str:
        return re.sub(r"[\s.\-]", "", (s or "").lower()).replace("straße", "str")
    erkannte_strasse = felder.get("lieferant_strasse")
    eigene_strasse = f"{unt.strasse or ''}{unt.hausnummer or ''}"
    # Ohne erkannte Straße reicht PLZ+Ort, mit Straße muss auch die übereinstimmen
    # (sonst würde ein Lieferant aus demselben Ort fälschlich verworfen)
    if erkannte_strasse:
        gleich = _norm(erkannte_strasse) == _norm(eigene_strasse)
    else:
        gleich = _norm(felder.get("lieferant_ort")) == _norm(unt.ort)
    if gleich:
        for k in ("lieferant_strasse", "lieferant_plz", "lieferant_ort"):
            felder.pop(k, None)


@router.post("/analysieren", response_model=AnalyseResponse)
async def analysiere_rechnung(datei: UploadFile = File(...), db: Session = Depends(get_db)):
    """ZUGFeRD / XRechnung aus PDF oder XML extrahieren (keine DB-Änderung)."""
    inhalt = await datei.read()
    ergebnis = analysiere_datei(datei.filename or "", inhalt)
    _entferne_eigene_adresse(ergebnis, db)

    temp_url = None
    _temp_ext = _temp_dateiendung(datei.filename or "", datei.content_type)
    if _temp_ext:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        _bereinige_temp_dir()
        token = str(uuid.uuid4())
        temp_file = TEMP_DIR / f"{token}{_temp_ext}"
        temp_file.write_bytes(inhalt)
        temp_url = f"/rechnungen/temp/{token}"

    # Lieferanten-Vorschläge per Fuzzy-Matching
    lieferant_vorschlaege: list[LieferantVorschlag] = []
    erkannter_name = ergebnis.felder.get("lieferant_name", "")
    erkannte_ust_id = ergebnis.felder.get("lieferant_ust_id", "")
    if erkannter_name or erkannte_ust_id:
        alle_lieferanten = db.query(Lieferant).filter(Lieferant.aktiv == True).all()
        scored: list[tuple[float, Lieferant]] = []
        # Rechtsformkürzel entfernen, Trennzeichen normalisieren → besserer Textvergleich
        # "Penny-Markt GmbH" → "penny markt"  |  "PENNY" → "penny"
        _re_rechtsform = re.compile(
            r"\b(?:GmbH|UG|AG|e\.?K\.?|KG|OHG|GbR|e\.?V\.?|Ltd|Inc|Co\.?|SE|GbR)\b",
            re.IGNORECASE,
        )
        def _norm(name: str) -> str:
            n = _re_rechtsform.sub("", name)
            n = re.sub(r"[-_/\\|]", " ", n)
            return re.sub(r"\s+", " ", n).strip().lower()

        norm_erkannt = _norm(erkannter_name)
        for lief in alle_lieferanten:
            score = 0.0
            if erkannte_ust_id and lief.ust_idnr and erkannte_ust_id.replace(" ", "") == lief.ust_idnr.replace(" ", ""):
                score = 1.0
            elif erkannter_name and lief.firmenname:
                norm_lief = _norm(lief.firmenname)
                # Teilstring-Check: "penny" ⊂ "penny markt" → hoher Score
                if len(norm_erkannt) >= 4 and (norm_erkannt in norm_lief or norm_lief in norm_erkannt):
                    score = 0.8
                else:
                    score = difflib.SequenceMatcher(None, norm_erkannt, norm_lief).ratio()
            if score > 0.4:
                scored.append((score, lief))
        scored.sort(key=lambda x: x[0], reverse=True)
        lieferant_vorschlaege = [
            LieferantVorschlag(id=lief.id, name=lief.firmenname, score=round(score, 2))
            for score, lief in scored[:3]
        ]

    # Issue #663: Empfänger der E-Rechnung gegen die eigenen Stammdaten
    from utils.erechnung_pflichtangaben import empfaenger_passt
    if ergebnis.empfaenger_name and not empfaenger_passt(ergebnis.empfaenger_name, db.query(Unternehmen).first()):
        ergebnis.warnungen.append(
            f"Die E-Rechnung ist an „{ergebnis.empfaenger_name}“ adressiert, nicht an dich. "
            "Für den Vorsteuerabzug muss die Rechnung auf dein Unternehmen ausgestellt sein.")

    # Issue #658: passende Eingangsrechnungen zur Gutschrift (nur sicher erkannte Lieferanten)
    gutschrift_ziele = []
    if ergebnis.ist_gutschrift and ergebnis.positionen:
        gutschrift_ziele = _gutschrift_ziele(
            ergebnis, [v.id for v in lieferant_vorschlaege if v.score >= 0.8], db)

    from .schemas_rechnungen import AnalyseFelder, AnalysePositionResponse
    return AnalyseResponse(
        format=ergebnis.format,
        felder=AnalyseFelder(**ergebnis.felder, konfidenz=ergebnis.konfidenz),
        positionen=[AnalysePositionResponse(**p.__dict__) for p in ergebnis.positionen],
        positionen_modus=ergebnis.positionen_modus,
        warnungen=ergebnis.warnungen,
        temp_url=temp_url,
        lieferant_vorschlaege=lieferant_vorschlaege,
        ist_gutschrift=ergebnis.ist_gutschrift,
        gutschrift_bezug=ergebnis.gutschrift_bezug,
        gutschrift_ziele=gutschrift_ziele,
    )


@router.get("/temp/{token}")
def get_temp_pdf(token: str):
    """Temporäre Datei (PDF-Vorschau oder XML-Rohdatei) nach Import-Analyse."""
    import re
    if not re.fullmatch(r"[0-9a-f\-]{36}", token):
        raise HTTPException(status_code=404)
    # XML als text/plain (Security-Audit F2): als application/xml würde das Webview-Fenster
    # eingebettete XHTML-Skripte (<h:script>) einer fremden E-Rechnung im API-Ursprung ausführen.
    for ext, media_type in ((".pdf", "application/pdf"), (".xml", "text/plain; charset=utf-8")):
        pfad = TEMP_DIR / f"{token}{ext}"
        if pfad.exists():
            return FileResponse(pfad, media_type=media_type, content_disposition_type="inline")
    raise HTTPException(status_code=404)


def _bereinige_temp_dir():
    """Temp-Dateien (PDF/XML) die älter als 2h sind löschen."""
    import time
    jetzt = time.time()
    if not TEMP_DIR.exists():
        return
    for muster in ("*.pdf", "*.xml"):
        for f in TEMP_DIR.glob(muster):
            try:
                if jetzt - f.stat().st_mtime > 7200:
                    f.unlink()
            except OSError:
                pass


@router.get("/faellig", response_model=list[RechnungResponse])
def get_faellige_rechnungen(tage: int = Query(7, ge=0, le=365), db: Session = Depends(get_db)):
    """Überfällige + in den nächsten N Tagen fällige, unbezahlte Rechnungen."""
    from datetime import date, timedelta
    bis = date.today() + timedelta(days=tage)
    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.faellig_am != None)
        .filter(Rechnung.faellig_am <= bis)
        .filter(Rechnung.zahlungsstatus.in_(["offen", "teilweise"]))
        .filter(Rechnung.storniert == False)
        .filter(Rechnung.ist_entwurf == False)
        # Issue #419 Phase 2b: eine verrechnete Abschlagsrechnung hat keinen eigenen offenen
        # Anspruch mehr - ihr tatsächlicher Zahlungsstand ist jetzt vollständig in der
        # Schlussrechnung abgebildet, sie darf nicht separat als fällig erscheinen.
        .filter(Rechnung.verrechnet_in_rechnung_id.is_(None))
        .order_by(Rechnung.faellig_am.asc())
        .all()
    )
    return [RechnungResponse.from_orm_extended(r) for r in rechnungen]


@router.get("/ueberzahlungen", response_model=list[RechnungResponse])
def get_ueberzahlungen(db: Session = Depends(get_db)):
    """Ausgangsrechnungen bei denen bezahlt_betrag > brutto_gesamt, keine Gutschrift vorhanden und nicht anerkannt."""
    from sqlalchemy import exists as _exists, alias as _alias
    GutschriftAlias = _alias(Rechnung.__table__, "gs")
    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.typ == "ausgang")
        .filter(Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung"]))
        .filter(Rechnung.storniert == False)
        .filter(Rechnung.ist_entwurf == False)
        # Issue #419 Phase 2b: brutto_gesamt > 0 verhindert einen Fehlalarm bei einer durch
        # Abschlags-Verrechnung negativen Schlussrechnung (0 > -200 wäre sonst immer wahr,
        # obwohl de facto nichts "überzahlt" wurde).
        .filter(Rechnung.brutto_gesamt > 0)
        .filter(Rechnung.bezahlt_betrag > Rechnung.brutto_gesamt + Decimal("0.01"))
        .filter(Rechnung.ueberzahlung_anerkannt == False)
        .filter(
            ~_exists().where(
                (GutschriftAlias.c.gutschrift_zu_rechnung_id == Rechnung.id) &
                (GutschriftAlias.c.dokument_typ == "Gutschrift")
            )
        )
        .order_by(Rechnung.datum.desc())
        .all()
    )
    return [RechnungResponse.from_orm_extended(r) for r in rechnungen]


@router.patch("/{rechnung_id}/ueberzahlung-anerkannt", response_model=RechnungResponse)
def ueberzahlung_anerkennen(rechnung_id: int, db: Session = Depends(get_db)):
    """Markiert eine Überzahlung als 'kein Handlungsbedarf' – entfernt sie aus dem Dashboard-Widget."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    rechnung.ueberzahlung_anerkannt = True
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.get("/offene", response_model=list[RechnungResponse])
def get_offene_rechnungen(db: Session = Depends(get_db)):
    """Offene und teilweise bezahlte Rechnungen (für Zahlungs-Vorschläge)."""
    rechnungen = (
        db.query(Rechnung)
        .filter(Rechnung.zahlungsstatus.in_(["offen", "teilweise"]))
        .filter(Rechnung.storniert == False)
        # Issue #419 Phase 2b: siehe get_faellige_rechnungen() - verrechnete Abschlagsrechnung
        # hat keinen eigenen offenen Anspruch mehr.
        .filter(Rechnung.verrechnet_in_rechnung_id.is_(None))
        .order_by(Rechnung.datum.desc())
        .all()
    )
    return [RechnungResponse.from_orm_extended(r) for r in rechnungen]


def _rechnungen_gefiltert(
    db: Session,
    typ: Optional[str] = None,
    zahlungsstatus: Optional[List[str]] = None,
    monat: Optional[str] = None,
    datum_von: Optional[date] = None,
    datum_bis: Optional[date] = None,
    kunde_id: Optional[int] = None,
    lieferant_id: Optional[int] = None,
    dokument_typ: Optional[str] = None,
) -> list[Rechnung]:
    q = db.query(Rechnung)
    if dokument_typ:
        q = q.filter(Rechnung.dokument_typ == dokument_typ)
    else:
        # Lieferscheine, Angebote, Proformas und Aufträge nur auf explizite Anfrage
        q = q.filter(Rechnung.dokument_typ != "Lieferschein")
        q = q.filter(Rechnung.dokument_typ != "Angebot")
        q = q.filter(Rechnung.dokument_typ != "Proforma")
        q = q.filter(Rechnung.dokument_typ != "Auftrag")
        q = q.filter(Rechnung.dokument_typ != "Abschlagsrechnung")
    if typ:
        if typ not in ("eingang", "ausgang"):
            raise HTTPException(status_code=422, detail="typ muss 'eingang' oder 'ausgang' sein")
        q = q.filter(Rechnung.typ == typ)
    if zahlungsstatus:
        # entwurf/storniert sind keine echten zahlungsstatus-Werte, sondern eigene Flags -
        # deshalb pro gewähltem Status eine eigene Bedingung, dann per OR verknüpft (Issue #351:
        # mehrere Status gleichzeitig auswählbar, z.B. "offen" + "teilweise bezahlt").
        bedingungen = []
        echte_stati = [s for s in zahlungsstatus if s not in ("entwurf", "storniert")]
        if "entwurf" in zahlungsstatus:
            bedingungen.append(Rechnung.ist_entwurf == True)
        if "storniert" in zahlungsstatus:
            bedingungen.append(Rechnung.storniert == True)
        if echte_stati:
            bedingungen.append(
                (Rechnung.zahlungsstatus.in_(echte_stati))
                & (Rechnung.storniert == False)
                & (Rechnung.ist_entwurf == False)
            )
        if bedingungen:
            q = q.filter(or_(*bedingungen))
    if monat:
        try:
            jahr, mon = monat.split("-")
            q = q.filter(
                extract("year", Rechnung.datum) == int(jahr),
                extract("month", Rechnung.datum) == int(mon),
            )
        except (ValueError, AttributeError):
            raise HTTPException(status_code=422, detail="monat muss im Format YYYY-MM sein")
    if datum_von:
        q = q.filter(Rechnung.datum >= datum_von)
    if datum_bis:
        q = q.filter(Rechnung.datum <= datum_bis)
    if kunde_id is not None:
        q = q.filter(Rechnung.kunde_id == kunde_id)
    if lieferant_id is not None:
        q = q.filter(Rechnung.lieferant_id == lieferant_id)
    return q.order_by(Rechnung.datum.desc(), Rechnung.id.desc()).all()


def _ersatzrechnungs_kette_ids(db: Session, start_id: int) -> list[int]:
    """Alle Dokument-IDs der Ersatzrechnungs-Kette (Original -> Storno -> Ersatzrechnung -> ...),
    ausgehend von einem beliebigen Mitglied der Kette (Issue #304)."""
    start = db.query(Rechnung).filter(Rechnung.id == start_id).first()
    if not start:
        return [start_id]
    wurzel = start
    rueckwaerts_besucht = {wurzel.id}
    while wurzel.ersatz_fuer_rechnung_id and wurzel.ersatz_fuer_rechnung_id not in rueckwaerts_besucht:
        vor = db.query(Rechnung).filter(Rechnung.id == wurzel.ersatz_fuer_rechnung_id).first()
        if not vor:
            break
        wurzel = vor
        rueckwaerts_besucht.add(wurzel.id)
    # Eigene besucht-Menge fuer den Vorwaertslauf (nicht mit start.id vorbelegt, sonst
    # wuerde start uebersprungen wenn start != wurzel ist).
    ids = [wurzel.id]
    vorwaerts_besucht = {wurzel.id}
    cur = wurzel
    while cur.ersatzrechnung_id and cur.ersatzrechnung_id not in vorwaerts_besucht:
        nxt = db.query(Rechnung).filter(Rechnung.id == cur.ersatzrechnung_id).first()
        if not nxt:
            break
        ids.append(nxt.id)
        vorwaerts_besucht.add(nxt.id)
        cur = nxt
    return ids


def angebote_ablaufen_lassen(db: Session) -> int:
    """Issue #701: offene Angebote mit überschrittener Frist auf „abgelaufen“ setzen, je Frist nur
    einmal (angebot_ablauf_geprueft) - von Hand wieder geöffnete bleiben offen. Nicht, wenn daraus
    schon eine Rechnung oder Abschlagsrechnung entstanden ist."""
    from sqlalchemy.orm import aliased
    abschlag = aliased(Rechnung)
    faellig = (
        db.query(Rechnung)
        .filter(
            Rechnung.dokument_typ == "Angebot",
            Rechnung.ist_entwurf == False,  # noqa: E712
            Rechnung.storniert == False,  # noqa: E712
            or_(Rechnung.angebot_status == "offen", Rechnung.angebot_status.is_(None)),
            Rechnung.gueltig_bis < date.today(),
            or_(Rechnung.angebot_ablauf_geprueft.is_(None),
                Rechnung.angebot_ablauf_geprueft != Rechnung.gueltig_bis),
            Rechnung.rechnung_zu_angebot_id.is_(None),
            ~db.query(abschlag.id).filter(abschlag.abschlag_zu_dokument_id == Rechnung.id).exists(),
        )
        .all()
    )
    for a in faellig:
        a.angebot_status = "abgelaufen"
        a.angebot_ablauf_geprueft = a.gueltig_bis
    if faellig:
        db.commit()
    return len(faellig)


@router.get("", response_model=list[RechnungResponse])
def list_rechnungen(
    typ: Optional[str] = Query(None, description="eingang|ausgang"),
    zahlungsstatus: Optional[List[str]] = Query(None, description="offen|teilweise|bezahlt|entwurf|storniert (mehrfach möglich)"),
    monat: Optional[str] = Query(None, description="YYYY-MM"),
    datum_von: Optional[date] = Query(None, description="YYYY-MM-DD"),
    datum_bis: Optional[date] = Query(None, description="YYYY-MM-DD"),
    kunde_id: Optional[int] = Query(None),
    lieferant_id: Optional[int] = Query(None),
    dokument_typ: Optional[str] = Query(None, description="Rechnung|Gutschrift|Lieferschein"),
    kette_von_id: Optional[int] = Query(None, description="Zeigt nur die Ersatzrechnungs-Kette dieser Rechnung, ignoriert alle anderen Filter"),
    db: Session = Depends(get_db),
):
    if dokument_typ == "Angebot":
        angebote_ablaufen_lassen(db)  # beim Lesen statt nur beim Start: die App läuft oft über Nacht
    if kette_von_id is not None:
        ids = _ersatzrechnungs_kette_ids(db, kette_von_id)
        rechnungen = (
            db.query(Rechnung).filter(Rechnung.id.in_(ids))
            .order_by(Rechnung.datum, Rechnung.id).all()
        )
    else:
        rechnungen = _rechnungen_gefiltert(
            db, typ, zahlungsstatus, monat, datum_von, datum_bis, kunde_id, lieferant_id, dokument_typ,
        )
    return [RechnungResponse.from_orm_extended(r) for r in rechnungen]


def _status_anzeige(r: "RechnungResponse") -> str:
    """Anzeige-Status für den Rechnungslisten-Export (PDF/CSV). r.zahlungsstatus bleibt nach
    einem Storno auf dem Stand vor dem Storno stehen - storniert ist ein eigenes Flag, keine
    zahlungsstatus-Ausprägung -, sonst würde eine stornierte Rechnung dort fälschlich weiterhin
    als "offen" auftauchen (Issue #352). Entwurf ebenso, da zahlungsstatus bei der Erstellung
    bereits auf "offen" gesetzt wird."""
    if r.storniert:
        return "storniert"
    if r.ist_entwurf:
        return "entwurf"
    return r.zahlungsstatus


def _offen_betrag(r: "RechnungResponse") -> Decimal:
    if r.storniert or r.ist_entwurf or r.zahlungsstatus not in ("offen", "teilweise"):
        return Decimal("0")
    return r.brutto_gesamt - r.bezahlt_betrag


@router.get("/export")
def rechnungen_export(
    typ: Optional[str] = Query(None, description="eingang|ausgang"),
    zahlungsstatus: Optional[List[str]] = Query(None, description="offen|teilweise|bezahlt|entwurf|storniert (mehrfach möglich)"),
    monat: Optional[str] = Query(None, description="YYYY-MM"),
    datum_von: Optional[date] = Query(None, description="YYYY-MM-DD"),
    datum_bis: Optional[date] = Query(None, description="YYYY-MM-DD"),
    kunde_id: Optional[int] = Query(None),
    lieferant_id: Optional[int] = Query(None),
    dokument_typ: Optional[str] = Query(None, description="Rechnung|Gutschrift|Lieferschein"),
    format: str = Query("pdf", description="pdf oder csv"),
    db: Session = Depends(get_db),
):
    """Export der (gefilterten) Rechnungsliste als PDF oder CSV – z.B. Offene-Posten-Liste."""
    rechnungen = _rechnungen_gefiltert(
        db, typ, zahlungsstatus, monat, datum_von, datum_bis, kunde_id, lieferant_id, dokument_typ,
    )
    zeilen = []
    for r in rechnungen:
        resp = RechnungResponse.from_orm_extended(r)
        partner_nr = (r.kunde.debitor_nr if r.kunde else None) or (r.lieferant.kreditor_nr if r.lieferant else None)
        zeilen.append({
            "resp": resp, "partner_nr": partner_nr or "",
            "status_anzeige": _status_anzeige(resp), "offen_betrag": _offen_betrag(resp),
        })

    filter_teile = []
    if typ:
        filter_teile.append("Eingangsrechnungen" if typ == "eingang" else "Ausgangsrechnungen")
    if zahlungsstatus:
        filter_teile.append(f"Status: {', '.join(s.capitalize() for s in zahlungsstatus)}")
    if kunde_id is not None:
        kunde = db.query(Kunde).filter(Kunde.id == kunde_id).first()
        filter_teile.append(f"Kunde: {kunde.firmenname if kunde else kunde_id}")
    if lieferant_id is not None:
        lieferant = db.query(Lieferant).filter(Lieferant.id == lieferant_id).first()
        filter_teile.append(f"Lieferant: {lieferant.firmenname if lieferant else lieferant_id}")
    filter_zeile = " · ".join(filter_teile) if filter_teile else "Alle Rechnungen"

    if monat:
        datei_suffix = monat
    elif datum_von and datum_bis:
        datei_suffix = f"{datum_von}_{datum_bis}"
    elif datum_von:
        datei_suffix = f"ab_{datum_von}"
    elif datum_bis:
        datei_suffix = f"bis_{datum_bis}"
    else:
        datei_suffix = "gesamt"

    if format == "csv":
        import csv
        import io
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Filter:", filter_zeile])
        writer.writerow([])
        writer.writerow(["Rechnungsnr.", "Datum", "Fällig bis", "Debitor-/Kreditor-Nr.", "Partner", "Status", "Betrag (EUR)", "Offen (EUR)"])
        for z in zeilen:
            r = z["resp"]
            partner = r.kunde_name or r.lieferant_name or r.partner_freitext or "—"
            writer.writerow([
                r.rechnungsnummer or "", str(r.datum), str(r.faellig_am) if r.faellig_am else "",
                z["partner_nr"], partner, z["status_anzeige"],
                f"{r.brutto_gesamt:.2f}".replace(".", ","), f"{z['offen_betrag']:.2f}".replace(".", ","),
            ])
        csv_bytes = ("﻿" + out.getvalue()).encode("utf-8")
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="Rechnungen_{datei_suffix}.csv"'},
        )

    unt = db.query(Unternehmen).filter(Unternehmen.id == 1).first()
    unt_dict = {
        "firmenname": unt.firmenname if unt else "",
        "vorname": unt.vorname if unt else "",
        "nachname": unt.nachname if unt else "",
        "strasse": unt.strasse if unt else "",
        "hausnummer": unt.hausnummer if unt else "",
        "plz": unt.plz if unt else "",
        "ort": unt.ort if unt else "",
        "steuernummer": unt.steuernummer if unt else "",
    }

    from utils.pdf_rechnungsliste import erstelle_rechnungsliste_pdf
    pdf_bytes = erstelle_rechnungsliste_pdf(unt_dict, zeilen, filter_zeile)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="Rechnungen_{datei_suffix}.pdf"'},
    )


@router.get("/auftraege", response_model=list[RechnungResponse])
def liste_auftraege(db: Session = Depends(get_db)):
    """Alle Aufträge zurückgeben."""
    auftraege = db.query(Rechnung).filter(
        Rechnung.dokument_typ == "Auftrag"
    ).order_by(Rechnung.datum.desc(), Rechnung.id.desc()).all()
    return [RechnungResponse.from_orm_extended(a) for a in auftraege]


@router.post("/auftraege", response_model=RechnungResponse, status_code=201)
def auftrag_erstellen(data: "RechnungCreate", db: Session = Depends(get_db)):
    """Erstellt einen neuen Auftrag ohne Angebot-Quelle."""
    from api.mahnwesen import pruefe_kundensperre
    pruefe_kundensperre(db, data.kunde_id, "ausgang")

    heute = date.today()
    auftragsnummer = _naechste_auftragsnummer(heute, db)
    auftrag = Rechnung(
        typ="ausgang",
        rechnungsnummer=auftragsnummer,
        datum=data.datum or heute,
        leistung_von=data.leistung_von,
        leistung_bis=data.leistung_bis,
        kunde_id=data.kunde_id,
        partner_freitext=data.partner_freitext,
        partner_strasse=data.partner_strasse,
        partner_hausnummer=data.partner_hausnummer,
        partner_plz=data.partner_plz,
        partner_ort=data.partner_ort,
        partner_land=data.partner_land,
        notizen=data.notizen,
        # Issue #368: fehlten hier komplett - Auftrag hat als einziger Dokumenttyp einen
        # eigenen Erstellen-Endpunkt (statt create_rechnung()) und übernahm einleitungstext
        # bislang gar nicht aus dem Request.
        einleitungstext=data.einleitungstext,
        schlusstext=data.schlusstext,
        kunden_bestellnummer=data.kunden_bestellnummer,
        bemerkung_erechnung=(data.bemerkung_erechnung or "").strip() or None,
        empfaenger_adresse_id=_pruefe_empfaenger_adresse(db, data.empfaenger_adresse_id, data.kunde_id),  # Issue #495
        lieferadresse_id=_pruefe_kundenadresse(db, data.lieferadresse_id, data.kunde_id, "Die Lieferadresse"),
        ist_entwurf=data.ist_entwurf,
        dokument_typ="Auftrag",
        auftrag_status="offen",
        netto_gesamt=Decimal("0.00"),
        ust_gesamt=Decimal("0.00"),
        brutto_gesamt=Decimal("0.00"),
        skonto_prozent=data.skonto_prozent,
        skonto_tage=data.skonto_tage,
        dokumentenpaket_id=data.dokumentenpaket_id,
    )
    db.add(auftrag)
    db.flush()

    unternehmen = db.query(Unternehmen).first()
    ist_kleinunternehmer = unternehmen.ist_kleinunternehmer if unternehmen else False
    ist_steuerfrei_ausland = (
        data.ist_reverse_charge or data.ist_eu_lieferung
        or data.ist_drittland_leistung or data.ist_ausfuhrlieferung
        or data.steuerfrei_4  # Issue #492: steuerfrei nach § 4 UStG - ebenfalls 0 %
        or data.ist_rc_inland  # Migration 221: § 13b im Inland, Kunde schuldet die Steuer
    )
    auftrag.eingabemodus = data.eingabemodus
    auftrag.rabatt_prozent = getattr(data, "rabatt_prozent", Decimal("0")) or Decimal("0")
    auftrag.rabatt_betrag  = getattr(data, "rabatt_betrag", None) or None
    summen = _berechne_rechnung(
        data.positionen or [], data.eingabemodus, auftrag.rabatt_prozent, auftrag.rabatt_betrag,
        ist_kleinunternehmer, ist_steuerfrei_ausland,
    )
    auftrag.netto_gesamt  = summen.netto_gesamt
    auftrag.ust_gesamt    = summen.ust_gesamt
    auftrag.brutto_gesamt = summen.brutto_gesamt

    for i, (pos_data, erg) in enumerate(zip(data.positionen or [], summen.positionen), start=1):
        pos = Rechnungsposition(
            rechnung_id=auftrag.id,
            position_nr=i,
            beschreibung=pos_data.beschreibung,
            menge=pos_data.menge,
            einheit=pos_data.einheit or "Stk.",
            netto=pos_data.netto,      # Original-Einzelpreis (Bedeutung je nach eingabemodus)
            rabatt_prozent=getattr(pos_data, "rabatt_prozent", Decimal("0")) or Decimal("0"),
            rabatt_betrag=getattr(pos_data, "rabatt_betrag", None) or None,  # Issue #713
            ust_satz=erg.ust_satz,
            ust_betrag=erg.ust_betrag,
            brutto=erg.brutto,
            differenzbesteuerung=getattr(pos_data, "differenzbesteuerung", False),
            artikel_id=pos_data.artikel_id,
            kategorie_id=pos_data.kategorie_id,
            leistungsdatum=getattr(pos_data, "leistungsdatum", None),
        )
        db.add(pos)
    leistungszeitraum_aus_positionen(auftrag, data.positionen)  # Issue #594
    db.flush()
    db.expire(auftrag, ["positionen"])
    _pruefe_ausgangs_positionskategorien(auftrag, db)  # Issue #567
    if not data.ist_entwurf:
        auftrag.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(auftrag)
    return RechnungResponse.from_orm_extended(auftrag)


class SatzBetrag(BaseModel):
    ust_satz: Decimal
    brutto: Decimal


class OffenerAbschlagResponse(RechnungResponse):
    # Issue #419 Phase 2b: tatsächlich gezahlter Betrag je USt-Satz - Grundlage für den Abzug
    # in der Schlussrechnung, NICHT der Rechnungsbetrag (brutto_gesamt) dieser Abschlagsrechnung.
    bezahlt_je_satz: list[SatzBetrag] = []


@router.get("/offene-abschlaege", response_model=list[OffenerAbschlagResponse])
def offene_abschlaege(
    kunde_id: int,
    leistung_von: date | None = None,
    leistung_bis: date | None = None,
    db: Session = Depends(get_db),
):
    """Issue #419 Phase 2: Abschlagsrechnungen eines Kunden, die noch in keiner Schlussrechnung
    verrechnet sind - für den Auswahl-Picker beim Anlegen einer Rechnung.

    Wird ein Leistungszeitraum übergeben (die Schlussrechnung hat selbst einen gesetzt - nicht
    nur den Default "= Rechnungsdatum"), werden nur Abschlagsrechnungen angezeigt, deren eigener
    Leistungszeitraum sich damit überschneidet. Ein Kunde kann mehrere parallele Projekte mit je
    eigenem Abschlag/Schlussrechnung-Zyklus haben - ohne diese Einschränkung würde der Picker
    Abschläge aus einem völlig anderen Projekt zur Auswahl anbieten."""
    query = db.query(Rechnung).filter(
        Rechnung.kunde_id == kunde_id,
        Rechnung.dokument_typ == "Abschlagsrechnung",
        Rechnung.storniert == False,
        Rechnung.ist_entwurf == False,
        Rechnung.verrechnet_in_rechnung_id.is_(None),
    )
    if leistung_von:
        schluss_bis = leistung_bis or leistung_von
        abschlag_start = func.coalesce(Rechnung.leistung_von, Rechnung.datum)
        abschlag_ende = func.coalesce(Rechnung.leistung_bis, abschlag_start)
        query = query.filter(abschlag_start <= schluss_bis, abschlag_ende >= leistung_von)
    rechnungen = query.order_by(Rechnung.datum).all()
    ergebnis = []
    for r in rechnungen:
        basis = RechnungResponse.from_orm_extended(r)
        je_satz = _bezahlte_betraege_je_satz(db, r)
        ergebnis.append(OffenerAbschlagResponse(
            **basis.model_dump(),
            bezahlt_je_satz=[SatzBetrag(ust_satz=s, brutto=b) for s, b in je_satz],
        ))
    return ergebnis


class LetzterSteuerfall(BaseModel):
    ist_reverse_charge: bool = False
    ist_eu_lieferung: bool = False
    ist_drittland_leistung: bool = False
    ist_ausfuhrlieferung: bool = False


@router.get("/letzter-steuerfall", response_model=LetzterSteuerfall)
def letzter_steuerfall(kunde_id: int = Query(...), db: Session = Depends(get_db)):
    """Issue #464: Steuerfall (Reverse Charge, ig. Lieferung, Drittland, Ausfuhr) der letzten
    Ausgangsrechnung dieses Kunden - das Formular übernimmt ihn bei neuen Rechnungen, statt dass
    man ihn jedes Mal neu anhaken muss (bewusst ohne eigenes Kundenfeld). Muss vor
    /{rechnung_id} registriert sein, sonst greift dort die int-Validierung."""
    r = (
        db.query(Rechnung)
        .filter(
            Rechnung.kunde_id == kunde_id,
            Rechnung.typ == "ausgang",
            Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung"]),
            Rechnung.storniert == False,  # noqa: E712
        )
        .order_by(Rechnung.datum.desc(), Rechnung.id.desc())
        .first()
    )
    if not r:
        return LetzterSteuerfall()
    return LetzterSteuerfall(
        ist_reverse_charge=bool(r.ist_reverse_charge),
        ist_eu_lieferung=bool(r.ist_eu_lieferung),
        ist_drittland_leistung=bool(r.ist_drittland_leistung),
        ist_ausfuhrlieferung=bool(r.ist_ausfuhrlieferung),
    )


@router.get("/{rechnung_id}", response_model=RechnungResponse)
def get_rechnung(rechnung_id: int, db: Session = Depends(get_db)):
    r = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    return RechnungResponse.from_orm_extended(r)


@router.post("/vorschau", response_model=RechnungVorschauResponse)
def rechnung_vorschau(data: RechnungVorschauRequest, db: Session = Depends(get_db)):
    """Berechnet Positions-/Rechnungssummen OHNE zu speichern - nutzt exakt dieselbe Funktion
    wie create_rechnung()/update_rechnung() (Issue #332: Formular-Vorschau darf nicht mehr selbst
    rechnen, sondern muss dieselbe, einzige Berechnung wie beim Speichern abfragen)."""
    unternehmen = db.query(Unternehmen).first()
    # §19 UStG betrifft nur Ausgangsdokumente (Issue #397) - siehe create_rechnung()
    ist_kleinunternehmer = bool(unternehmen and unternehmen.ist_kleinunternehmer and data.typ == "ausgang")
    ist_steuerfrei_ausland = (
        data.ist_reverse_charge or data.ist_eu_lieferung
        or data.ist_drittland_leistung or data.ist_ausfuhrlieferung
        or data.steuerfrei_4  # Issue #492: steuerfrei nach § 4 UStG - ebenfalls 0 %
        or data.ist_rc_inland  # Migration 221
    )
    positionen, ust_additiv = _reverse_charge_positionen(db, data.typ, data.positionen, data.kategorie_id)
    summen = _berechne_rechnung(
        positionen, data.eingabemodus, data.rabatt_prozent, data.rabatt_betrag,
        ist_kleinunternehmer, ist_steuerfrei_ausland, ust_additiv,
    )
    return RechnungVorschauResponse(
        positionen=[
            RechnungVorschauPosition(
                ust_satz=erg.ust_satz, ust_betrag=erg.ust_betrag,
                brutto=erg.brutto, netto_eff=erg.netto_eff,
            )
            for erg in summen.positionen
        ],
        netto_gesamt=summen.netto_gesamt,
        ust_gesamt=summen.ust_gesamt,
        brutto_gesamt=summen.brutto_gesamt,
    )


@router.post("", response_model=RechnungResponse, status_code=201)
def create_rechnung(data: RechnungCreate, db: Session = Depends(get_db)):
    if data.extern_erstellt:
        if data.typ != "ausgang" or (data.dokument_typ or "Rechnung") != "Rechnung":
            raise HTTPException(status_code=422, detail="Nur Ausgangsrechnungen können als extern erstellt erfasst werden.")
        unternehmen = db.query(Unternehmen).first()
        if not (unternehmen and unternehmen.datenmigration_aktiv):
            raise HTTPException(
                status_code=422,
                detail="Extern erstellte Rechnungen lassen sich nur erfassen, wenn unter Einstellungen → Unternehmen → Funktionen die Datenübernahme aktiv ist.",
            )
        return _create_rechnung(data, db, import_quelle="extern")
    return _create_rechnung(data, db)


def _create_rechnung(data: RechnungCreate, db: Session, import_quelle: str | None = None):
    """Rechnung mit Positionen anlegen. Summen werden automatisch berechnet."""
    # Kundensperrung (Abschnitt E): deckt Rechnung/Angebot/Lieferschein/Proforma ab (alle
    # laufen über diesen Endpunkt, unterschieden per dokument_typ) - Gutschrift und Storno
    # bewusst ausgenommen, die mindern eine Forderung statt neue zu schaffen.
    if data.dokument_typ not in ("Gutschrift",):
        from api.mahnwesen import pruefe_kundensperre
        pruefe_kundensperre(db, data.kunde_id, data.typ)

    if not data.ist_entwurf and data.datum > date.today():
        raise HTTPException(
            status_code=409,
            detail=(
                f"Finalisierung verweigert: Das Rechnungsdatum ({data.datum.strftime('%d.%m.%Y')}) "
                f"liegt in der Zukunft. Nach § 14 Abs. 4 UStG muss das Ausstellungsdatum dem tatsächlichen "
                f"Tag der Rechnungsstellung entsprechen. Bitte das Datum korrigieren oder die Rechnung "
                f"als Entwurf speichern und am tatsächlichen Rechnungstag finalisieren."
            ),
        )

    unternehmen = db.query(Unternehmen).first()
    # §19 UStG betrifft nur die eigenen Ausgangsrechnungen (keine USt auf eigene Umsätze) -
    # bei Eingangsrechnungen ist der USt-Satz des Lieferanten real und wird nur nicht als
    # Vorsteuer abgezogen (Issue #397). ist_kleinunternehmer hier NUR fuer _berechne_rechnung().
    ist_kleinunternehmer = bool(unternehmen and unternehmen.ist_kleinunternehmer and data.typ == "ausgang")

    # Rechnungsnummer: aus Nummernkreis wenn nicht angegeben
    rechnungsnummer = (data.rechnungsnummer or "").strip() or None
    if rechnungsnummer:
        _pruefe_rechnungsnummer_frei(data.typ, rechnungsnummer, db)  # Issue #554
    # Issue #465/#551: Entwürfe von Rechnung/Abschlag/Gutschrift erst beim Finalisieren nummerieren
    if not rechnungsnummer and not nummer_erst_beim_finalisieren(data.dokument_typ, data.ist_entwurf):
        if data.dokument_typ == "Lieferschein":
            nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "lieferschein").first()
            if nk:
                # Jahreswechsel-Reset nur vorwärts (Issue #426) - siehe ausführlicher
                # Kommentar in api/nummernkreise.py::naechste_nummer().
                if nk.reset_jaehrlich and nk.letztes_jahr and data.datum.year > nk.letztes_jahr:
                    nk.naechste_nr = 1
                if not nk.letztes_jahr or data.datum.year > nk.letztes_jahr:
                    nk.letztes_jahr = data.datum.year
                nr = nk.naechste_nr
                nk.naechste_nr += 1
                rechnungsnummer = _belegnr_aus_format(nk.format, data.datum, nr)
            else:
                count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Lieferschein").count()
                rechnungsnummer = f"LS-{str(data.datum.year)[-2:]}{count + 1:04d}"
        elif data.dokument_typ == "Angebot":
            nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "angebot").first()
            if nk:
                if nk.reset_jaehrlich and nk.letztes_jahr and data.datum.year > nk.letztes_jahr:
                    nk.naechste_nr = 1
                if not nk.letztes_jahr or data.datum.year > nk.letztes_jahr:
                    nk.letztes_jahr = data.datum.year
                nr = nk.naechste_nr
                nk.naechste_nr += 1
                rechnungsnummer = _belegnr_aus_format(nk.format, data.datum, nr)
            else:
                count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Angebot").count()
                rechnungsnummer = f"ANG-{str(data.datum.year)[-2:]}{count + 1:04d}"
        elif data.dokument_typ == "Abschlagsrechnung":
            rechnungsnummer = naechste_nummer("abschlagsrechnung", db, data.datum)
            if not rechnungsnummer:
                count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Abschlagsrechnung").count()
                rechnungsnummer = f"AR-{str(data.datum.year)[-2:]}{count + 1:04d}"
        elif data.dokument_typ == "Proforma":
            if not data.ist_entwurf:
                rechnungsnummer = _naechste_proformanummer(data.datum, db)
            # else: Entwurf-Proforma ohne Nummer (wie Angebot-Entwurf)
        else:
            # Kein hartcodierter "RE-"/"ER-"-Präfix mehr - das am Nummernkreis hinterlegte
            # Format bestimmt die Nummer vollständig (Issue #399, Wunsch 1). Bestandsinstallationen
            # werden per Migration von "YY####" auf "RE-YY####"/"ER-YY####" gehoben, damit sich
            # am sichtbaren Ergebnis nichts ändert, bis jemand das Format bewusst anpasst.
            nk_typ = "rechnung_ausgang" if data.typ == "ausgang" else "rechnung_eingang"
            rechnungsnummer = naechste_nummer(nk_typ, db, data.datum)
            if not rechnungsnummer:
                count = db.query(Rechnung).filter(Rechnung.typ == data.typ).count()
                rechnungsnummer = f"{str(data.datum.year)[-2:]}{count + 1:04d}"

    # Proforma: faellig_am aus Unternehmens-Standard wenn nicht übergeben; kein Skonto
    proforma_faellig_am = data.faellig_am
    if data.dokument_typ == "Proforma" and proforma_faellig_am is None:
        _unt = db.query(Unternehmen).first()
        if _unt:
            from datetime import timedelta as _td
            _zt = kunden_zahlungsziel(db, data.kunde_id)  # Issue #633
            if _zt is None:
                _zt = int(getattr(_unt, "standard_zahlungsziel", 14) or 14)
            proforma_faellig_am = data.datum + _td(days=_zt)

    rechnung = Rechnung(
        typ=data.typ,
        rechnungsnummer=rechnungsnummer,
        datum=data.datum,
        leistung_von=data.leistung_von, leistung_bis=data.leistung_bis,
        faellig_am=proforma_faellig_am if data.dokument_typ == "Proforma" else data.faellig_am,
        kunde_id=data.kunde_id,
        lieferant_id=data.lieferant_id,
        partner_freitext=data.partner_freitext,
        partner_strasse=data.partner_strasse,
        partner_hausnummer=data.partner_hausnummer,
        partner_plz=data.partner_plz,
        partner_ort=data.partner_ort,
        partner_land=data.partner_land,
        kategorie_id=data.kategorie_id,
        notizen=data.notizen,
        einleitungstext=data.einleitungstext,
        schlusstext=data.schlusstext,
        externe_belegnr=data.externe_belegnr,
        import_quelle=import_quelle,
        # Issue #503/#617: Aufteilung auf eine zweite Kategorie (leer = Privatentnahme)
        aufteilung_prozent=aufteilung_normalisieren(data.typ, data.aufteilung_prozent),
        aufteilung_kategorie_id=(
            aufteilung_ziel_pruefen(db, data.aufteilung_kategorie_id)
            if aufteilung_normalisieren(data.typ, data.aufteilung_prozent) else None
        ),
        kunden_bestellnummer=data.kunden_bestellnummer,
        bemerkung_erechnung=(data.bemerkung_erechnung or "").strip() or None,
        ist_entwurf=data.ist_entwurf,
        skonto_prozent=None if data.dokument_typ == "Proforma" else data.skonto_prozent,
        skonto_tage=None if data.dokument_typ == "Proforma" else data.skonto_tage,
        dokument_typ=data.dokument_typ,
        lieferadresse_id=(
            _pruefe_kundenadresse(db, data.lieferadresse_id, data.kunde_id, "Die Lieferadresse")
            if data.typ == "ausgang" and data.dokument_typ in LIEFERADRESSE_DOKUMENTE else None
        ),
        empfaenger_adresse_id=(
            _pruefe_empfaenger_adresse(db, data.empfaenger_adresse_id, data.kunde_id)
            if data.typ == "ausgang" and data.dokument_typ in EMPFAENGER_DOKUMENTE else None
        ),
        gueltig_bis=data.gueltig_bis if data.dokument_typ == "Angebot" else None,
        # Issue #477: Pakete auch für Rechnungen und Proforma (Lieferschein/Gutschrift/Eingang nicht)
        dokumentenpaket_id=(
            data.dokumentenpaket_id
            if data.typ == "ausgang" and data.dokument_typ in ("Angebot", "Rechnung", "Abschlagsrechnung", "Proforma")
            else None
        ),
        angebot_status="offen" if data.dokument_typ == "Angebot" else None,
        ist_reverse_charge=data.ist_reverse_charge,
        ist_eu_lieferung=data.ist_eu_lieferung,
        ist_drittland_leistung=data.ist_drittland_leistung,
        ist_ausfuhrlieferung=data.ist_ausfuhrlieferung,
        steuerfrei_4=bool(data.steuerfrei_4) and data.typ == "ausgang",
        # Migration 221: § 13b im Inland - nie bei Kleinunternehmern (§ 13b Abs. 5 letzter Satz UStG)
        ist_rc_inland=bool(data.ist_rc_inland) and data.typ == "ausgang" and not ist_kleinunternehmer,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        netto_gesamt=Decimal("0.00"),
        ust_gesamt=Decimal("0.00"),
        brutto_gesamt=Decimal("0.00"),
    )
    db.add(rechnung)
    db.flush()  # ID erzeugen

    rechnung.eingabemodus = data.eingabemodus
    rechnung.rabatt_prozent = getattr(data, "rabatt_prozent", Decimal("0")) or Decimal("0")
    rechnung.rabatt_betrag  = getattr(data, "rabatt_betrag", None) or None

    ist_steuerfrei_ausland = (
        data.ist_reverse_charge or data.ist_eu_lieferung
        or data.ist_drittland_leistung or data.ist_ausfuhrlieferung
        or data.steuerfrei_4  # Issue #492: steuerfrei nach § 4 UStG - ebenfalls 0 %
        or rechnung.ist_rc_inland  # Migration 221
    )
    rc_positionen, ust_additiv = _reverse_charge_positionen(db, data.typ, data.positionen, data.kategorie_id)  # Issue #459
    override_summen = None
    if data.netto_gesamt_override is not None:
        override_summen = _berechne_rechnung(
            rc_positionen, data.eingabemodus, Decimal("0"), None,
            ist_kleinunternehmer, ist_steuerfrei_ausland, ust_additiv,
        )
        if not _overrides_plausibel(data, override_summen):
            # Issue #450: widersprüchliche PDF-Kopfsummen nicht still übernehmen - dann gelten
            # die Positionen (normaler Rechenweg unten), statt den Nutzer beim Speichern zu blockieren.
            logging.getLogger(__name__).warning(
                "Rechnung %s: PDF-Gesamtbeträge (netto %s / USt %s / brutto %s) passen nicht zu den "
                "Positionen (netto %s / USt %s / brutto %s) - Positionen sind maßgeblich",
                rechnung.id, data.netto_gesamt_override, data.ust_gesamt_override,
                data.brutto_gesamt_override, override_summen.netto_gesamt,
                override_summen.ust_gesamt, override_summen.brutto_gesamt,
            )
            override_summen = None

    if override_summen is not None:
        # XML-Import: Positionswerte trotzdem über die gemeinsame Berechnung ermitteln (für
        # konsistente Positions-/PDF-Darstellung), nur die Kopfsummen werden überschrieben.
        Q = Decimal("0.01")
        summen = override_summen
        rechnung.netto_gesamt  = data.netto_gesamt_override.quantize(Q, ROUND_HALF_UP)
        rechnung.ust_gesamt    = (data.ust_gesamt_override or Decimal("0")).quantize(Q, ROUND_HALF_UP)
        rechnung.brutto_gesamt = (data.brutto_gesamt_override or rechnung.netto_gesamt + rechnung.ust_gesamt).quantize(Q, ROUND_HALF_UP)
    else:
        summen = _berechne_rechnung(
            rc_positionen, data.eingabemodus, rechnung.rabatt_prozent, rechnung.rabatt_betrag,
            ist_kleinunternehmer, ist_steuerfrei_ausland, ust_additiv,
        )
        rechnung.netto_gesamt  = summen.netto_gesamt
        rechnung.ust_gesamt    = summen.ust_gesamt
        rechnung.brutto_gesamt = summen.brutto_gesamt

    for i, (pos_data, erg) in enumerate(zip(data.positionen, summen.positionen), start=1):
        ist_diff = getattr(pos_data, "differenzbesteuerung", False)

        # §25a: EK + nominalen USt-Satz zum Buchungszeitpunkt speichern
        ek_netto_25a = None
        ust_satz_25a = pos_data.ust_satz if ist_diff else None  # Original-Satz vor §25a-Override
        if ist_diff:
            a_id = getattr(pos_data, "artikel_id", None)
            if a_id:
                from database.models import Artikel
                art_obj = db.query(Artikel).filter(Artikel.id == a_id).first()
                if art_obj:
                    ek_netto_25a = art_obj.ek_netto

        pos = Rechnungsposition(
            rechnung_id=rechnung.id,
            artikel_id=getattr(pos_data, "artikel_id", None),
            kategorie_id=getattr(pos_data, "kategorie_id", None),
            position_nr=i,
            beschreibung=pos_data.beschreibung,
            menge=pos_data.menge,
            einheit=pos_data.einheit,
            netto=pos_data.netto,          # Original-Einzelpreis (vor Positionsrabatt, Bedeutung je nach eingabemodus)
            rabatt_prozent=getattr(pos_data, "rabatt_prozent", Decimal("0")) or Decimal("0"),
            rabatt_betrag=getattr(pos_data, "rabatt_betrag", None) or None,  # Issue #713
            ust_satz=erg.ust_satz,
            ust_betrag=erg.ust_betrag,
            brutto=erg.brutto,
            differenzbesteuerung=ist_diff,
            ek_netto_25a=ek_netto_25a,
            ust_satz_25a=ust_satz_25a,
            abschlag_rechnung_id=getattr(pos_data, "abschlag_rechnung_id", None),
            leistungsdatum=getattr(pos_data, "leistungsdatum", None),
        )
        db.add(pos)

    leistungszeitraum_aus_positionen(rechnung, data.positionen)  # Issue #594
    db.flush()  # Positionen in DB schreiben (autoflush=False in Session)
    db.expire(rechnung, ["positionen"])  # Relationship-Cache invalidieren → fresh load
    _synchronisiere_abschlagsverrechnung(rechnung, set(), db)
    _pruefe_ausgangs_positionskategorien(rechnung, db)  # Issue #567

    # Lagerführung: direkt finalisierte Dokumente buchen sofort (Regel je Dokumenttyp, #505).
    # Entwürfe holen den Abgang über /finalisieren nach.
    if not data.ist_entwurf:
        _lager_finalisieren(rechnung, db)
        rechnung.absender_snapshot = _absender_snapshot(db)
        _pruefe_und_erzeuge_vorsteuer_soll(rechnung, db)
        _abschlag_ueberschuss_buchen(rechnung, db)

    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.put("/{rechnung_id}", response_model=RechnungResponse)
def update_rechnung(rechnung_id: int, data: RechnungUpdate, db: Session = Depends(get_db)):
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if not rechnung.ist_entwurf and rechnung.dokument_typ not in ("Angebot", "Auftrag", "Proforma"):
        raise HTTPException(status_code=409, detail="Nur Entwürfe können bearbeitet werden.")
    auftrag_lieferschein = None
    if rechnung.dokument_typ == "Auftrag":
        auftrag_lieferschein = auftrag_bearbeitbar(rechnung, db)

    unternehmen = db.query(Unternehmen).first()
    # §19 UStG betrifft nur Ausgangsrechnungen (Issue #397) - siehe create_rechnung()
    ist_kleinunternehmer = bool(unternehmen and unternehmen.ist_kleinunternehmer and rechnung.typ == "ausgang")

    # Issue #554: geänderte Nummer darf nicht schon vergeben sein
    if data.rechnungsnummer is not None:
        data.rechnungsnummer = data.rechnungsnummer.strip() or None
        if data.rechnungsnummer and data.rechnungsnummer != rechnung.rechnungsnummer:
            _pruefe_rechnungsnummer_frei(rechnung.typ, data.rechnungsnummer, db, ausser_id=rechnung.id)

    for field in ("rechnungsnummer", "datum", "leistung_von", "leistung_bis", "faellig_am", "kunde_id",
                  "lieferant_id", "partner_freitext", "partner_strasse", "partner_hausnummer",
                  "partner_plz", "partner_ort", "partner_land",
                  "kategorie_id", "externe_belegnr", "kunden_bestellnummer",
                  "skonto_prozent", "skonto_tage", "gueltig_bis",
                  "ist_reverse_charge", "ist_eu_lieferung", "ist_drittland_leistung", "ist_ausfuhrlieferung", "steuerfrei_4",
                  "ist_rc_inland", "eingabemodus"):
        val = getattr(data, field, None)
        if val is not None:
            setattr(rechnung, field, val)
    # Issue #697: bewusst geleerte Fälligkeit übernehmen (null im Request), fehlendes Feld lässt sie stehen
    if "faellig_am" in data.model_fields_set and data.faellig_am is None:
        rechnung.faellig_am = None
    if rechnung.ist_rc_inland and (rechnung.typ != "ausgang" or ist_kleinunternehmer):
        rechnung.ist_rc_inland = False  # Migration 221: nur Ausgang, nie bei § 19 UStG
    if data.aufteilung_prozent is not None:  # Issue #503/#617 (0 = entfernen)
        rechnung.aufteilung_prozent = aufteilung_normalisieren(rechnung.typ, data.aufteilung_prozent)
        rechnung.aufteilung_kategorie_id = (
            aufteilung_ziel_pruefen(db, data.aufteilung_kategorie_id) if rechnung.aufteilung_prozent else None
        )

    # Issue #495: Lieferadresse am Lieferschein-Entwurf ändern - fehlte bisher in der Feldliste
    # oben, eine im Formular gewählte Adresse ging beim Speichern verloren. Über model_fields_set,
    # damit „keine Lieferadresse“ (null) die Auswahl auch wieder entfernen kann.
    if "lieferadresse_id" in data.model_fields_set and rechnung.dokument_typ in LIEFERADRESSE_DOKUMENTE:
        rechnung.lieferadresse_id = _pruefe_kundenadresse(
            db, data.lieferadresse_id, data.kunde_id or rechnung.kunde_id, "Die Lieferadresse",
        )

    # Issue #478: Wechsel von einem Kunden/Lieferanten aus den Stammdaten auf einen frei
    # eingetippten Empfänger - das Formular schickt dann keine kunde_id/lieferant_id mehr mit,
    # und das "val is not None"-Muster oben ließ die alte ID stehen; da kunde_name überall
    # Vorrang vor partner_freitext hat, war der neue Empfänger nach dem Speichern wieder weg.
    # Nur bei gesetztem Freitext ohne ID - reine Teil-Updates (z. B. nur notizen) bleiben unberührt.
    if data.partner_freitext and not data.kunde_id and not data.lieferant_id:
        rechnung.kunde_id = None
        rechnung.lieferant_id = None
        rechnung.lieferadresse_id = None  # gehörte zum bisherigen Kunden

    # Issue #495: Empfänger-Standort setzen/entfernen (null = wieder an den Kunden selbst)
    if "empfaenger_adresse_id" in data.model_fields_set and rechnung.dokument_typ in EMPFAENGER_DOKUMENTE:
        rechnung.empfaenger_adresse_id = _pruefe_empfaenger_adresse(
            db, data.empfaenger_adresse_id, rechnung.kunde_id,
        )
    elif rechnung.empfaenger_adresse_id:
        try:
            _pruefe_empfaenger_adresse(db, rechnung.empfaenger_adresse_id, rechnung.kunde_id)
        except HTTPException:
            rechnung.empfaenger_adresse_id = None  # Kunde gewechselt – Standort gehörte zum bisherigen
    if rechnung.lieferadresse_id and "lieferadresse_id" not in data.model_fields_set:
        try:
            _pruefe_kundenadresse(db, rechnung.lieferadresse_id, rechnung.kunde_id)
        except HTTPException:
            rechnung.lieferadresse_id = None  # dito

    # Issue #368: einleitungstext/schlusstext bewusst NICHT im obigen "val is not None"-
    # Muster - das würde ein absichtliches Leeren (Frontend schickt explizit null) nicht von
    # "gar nicht mitgeschickt" unterscheiden können. Über model_fields_set wird nur dann
    # geschrieben, wenn das Feld im Request tatsächlich vorkam - so lässt sich der Text auch
    # wieder auf leer zurücksetzen. Behebt zugleich den Bestandsfehler, dass ein bearbeiteter
    # Einleitungstext an einem gespeicherten Entwurf bisher nie persistiert wurde.
    if "einleitungstext" in data.model_fields_set:
        rechnung.einleitungstext = data.einleitungstext
    if "schlusstext" in data.model_fields_set:
        rechnung.schlusstext = data.schlusstext
    # Issue #522: Notiz muss sich wieder entfernen lassen (Frontend schickt dann null) -
    # im "val is not None"-Muster blieb die alte Notiz stehen
    if "notizen" in data.model_fields_set:
        rechnung.notizen = (data.notizen or "").strip() or None
    if "bemerkung_erechnung" in data.model_fields_set:
        rechnung.bemerkung_erechnung = (data.bemerkung_erechnung or "").strip() or None
    # Issue #477: Paket muss sich auch wieder abwählen lassen (Frontend schickt dann null)
    if "dokumentenpaket_id" in data.model_fields_set and rechnung.typ == "ausgang":
        rechnung.dokumentenpaket_id = data.dokumentenpaket_id

    if sum([
        rechnung.ist_reverse_charge, rechnung.ist_eu_lieferung,
        rechnung.ist_drittland_leistung, rechnung.ist_ausfuhrlieferung, rechnung.steuerfrei_4,
        rechnung.ist_rc_inland,
    ]) > 1:
        raise HTTPException(status_code=422, detail=(
            "Reverse Charge (EU-Dienstleistung), innergemeinschaftliche Lieferung (EU-Ware), "
            "Drittland-Dienstleistung, Ausfuhrlieferung (Drittland-Ware), § 13b im Inland und "
            "steuerfreie Leistung nach § 4 UStG schließen sich gegenseitig aus - bei gemischten "
            "Rechnungen bitte zwei Rechnungen erstellen."
        ))

    ist_steuerfrei_ausland = (
        rechnung.ist_reverse_charge or rechnung.ist_eu_lieferung
        or rechnung.ist_drittland_leistung or rechnung.ist_ausfuhrlieferung
        or rechnung.steuerfrei_4  # Issue #492
        or rechnung.ist_rc_inland  # Migration 221
    )

    if data.positionen is not None:
        # Issue #419 Phase 2: welche Abschlagsrechnungen VOR dem Löschen verrechnet waren -
        # wird nach dem Neuanlegen gebraucht, um nicht mehr referenzierte wieder freizugeben.
        alte_abschlag_ids = {p.abschlag_rechnung_id for p in rechnung.positionen if p.abschlag_rechnung_id}
        # Bestehende Positionen löschen und neu anlegen
        for pos in rechnung.positionen:
            db.delete(pos)
        db.flush()

        rechnung.rabatt_prozent = getattr(data, "rabatt_prozent", Decimal("0")) or Decimal("0")
        rechnung.rabatt_betrag  = getattr(data, "rabatt_betrag", None) or None
        rc_positionen, ust_additiv = _reverse_charge_positionen(  # Issue #459
            db, rechnung.typ, data.positionen, getattr(data, "kategorie_id", None) or rechnung.kategorie_id,
        )
        summen = _berechne_rechnung(
            rc_positionen, rechnung.eingabemodus, rechnung.rabatt_prozent, rechnung.rabatt_betrag,
            ist_kleinunternehmer, ist_steuerfrei_ausland, ust_additiv,
        )
        rechnung.netto_gesamt  = summen.netto_gesamt
        rechnung.ust_gesamt    = summen.ust_gesamt
        rechnung.brutto_gesamt = summen.brutto_gesamt

        for i, (pos_data, erg) in enumerate(zip(data.positionen, summen.positionen), start=1):
            ist_diff = getattr(pos_data, "differenzbesteuerung", False)
            pos = Rechnungsposition(
                rechnung_id=rechnung.id,
                position_nr=i,
                artikel_id=getattr(pos_data, "artikel_id", None),
                kategorie_id=getattr(pos_data, "kategorie_id", None),
                beschreibung=pos_data.beschreibung,
                menge=pos_data.menge,
                einheit=pos_data.einheit,
                netto=pos_data.netto,      # Original-Einzelpreis (Bedeutung je nach eingabemodus)
                rabatt_prozent=getattr(pos_data, "rabatt_prozent", Decimal("0")) or Decimal("0"),
                rabatt_betrag=getattr(pos_data, "rabatt_betrag", None) or None,  # Issue #713
                ust_satz=erg.ust_satz,
                ust_betrag=erg.ust_betrag,
                brutto=erg.brutto,
                differenzbesteuerung=ist_diff,
                abschlag_rechnung_id=getattr(pos_data, "abschlag_rechnung_id", None),
                leistungsdatum=getattr(pos_data, "leistungsdatum", None),
            )
            db.add(pos)

        leistungszeitraum_aus_positionen(rechnung, data.positionen)  # Issue #594
        db.flush()
        db.expire(rechnung, ["positionen"])
        _synchronisiere_abschlagsverrechnung(rechnung, alte_abschlag_ids, db)

        # Gutschrift: Betrag darf den noch verbleibenden Restbetrag nicht überschreiten
        if rechnung.dokument_typ == "Gutschrift" and rechnung.gutschrift_zu_rechnung_id:
            original = db.query(Rechnung).filter(Rechnung.id == rechnung.gutschrift_zu_rechnung_id).first()
            if original:
                restbetrag = _gutschrift_restbetrag(original, db, ausgenommen_id=rechnung.id)
                diese_gs = abs(rechnung.brutto_gesamt)
                if diese_gs > restbetrag + Decimal("0.01"):   # 1 Cent Toleranz für Rundung
                    def _euro(v: Decimal) -> str:
                        return f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Gutschrift überschreitet den zulässigen Betrag. "
                            f"Noch gutschreibbar: {_euro(restbetrag)} – "
                            f"diese Gutschrift: {_euro(diese_gs)}."
                        ),
                    )

    # Issue #567: auch ohne neue Positionen (z. B. nur ig.-Lieferung-Kennzeichen umgeschaltet)
    db.flush()
    db.expire(rechnung, ["positionen"])
    _pruefe_ausgangs_positionskategorien(rechnung, db)
    _hauptkategorie_angleichen(rechnung)  # Issue #724

    # Issue #712: Lieferschein-Entwurf aus dem Auftrag übernimmt die geänderten Positionen
    if auftrag_lieferschein is not None and data.positionen is not None:
        _lieferschein_aus_auftrag_abgleichen(rechnung, auftrag_lieferschein, db)

    if data.ist_entwurf is not None:
        war_entwurf = rechnung.ist_entwurf
        if war_entwurf and not data.ist_entwurf and rechnung.datum > date.today():
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Finalisierung verweigert: Das Rechnungsdatum ({rechnung.datum.strftime('%d.%m.%Y')}) "
                    f"liegt in der Zukunft. Nach § 14 Abs. 4 UStG muss das Ausstellungsdatum dem tatsächlichen "
                    f"Tag der Rechnungsstellung entsprechen. Bitte das Datum korrigieren oder die Rechnung "
                f"als Entwurf speichern und am tatsächlichen Rechnungstag finalisieren."
                ),
            )
        rechnung.ist_entwurf = data.ist_entwurf
        if war_entwurf and not data.ist_entwurf:
            _nummer_beim_finalisieren(rechnung, db)  # Issue #465/#551
        # Lagerführung: Entwurf → Finalisiert (nur über diesen Pfad; /finalisieren bucht eigenständig)
        if war_entwurf and not data.ist_entwurf:
            db.flush()  # neue Positionen in DB schreiben bevor Relationship-Cache geleert wird
            db.expire(rechnung, ["positionen"])  # SQLAlchemy-Cache war [] nach delete+flush; fresh load erzwingen
            _lager_finalisieren(rechnung, db)
            rechnung.absender_snapshot = _absender_snapshot(db)
            _pruefe_und_erzeuge_vorsteuer_soll(rechnung, db)
            _abschlag_ueberschuss_buchen(rechnung, db)

    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


AUFTRAG_GESPERRT = ("rechnung_gestellt", "abgeschlossen", "storniert")


def auftrag_bearbeitbar(auftrag: "Rechnung", db: Session) -> "Rechnung | None":
    """Issue #712: ein Auftrag bleibt bearbeitbar, solange daraus keine Rechnung/Proforma
    entstanden ist und ein Lieferschein noch Entwurf ist - auch im Status „In Bearbeitung“ oder
    „Laufend“ (beide lassen sich von Hand setzen). Gibt den Lieferschein-Entwurf zurück, der beim
    Speichern mit angepasst wird, sonst None; nicht bearbeitbar → 409."""
    if auftrag.auftrag_status in AUFTRAG_GESPERRT:
        raise HTTPException(status_code=409, detail="Abgerechnete, abgeschlossene oder stornierte Aufträge können nicht bearbeitet werden.")
    if auftrag.rechnung_zu_auftrag_id or auftrag.proforma_zu_auftrag_id:
        raise HTTPException(status_code=409, detail="Aus diesem Auftrag wurde bereits eine Rechnung oder Proforma erstellt.")
    if not auftrag.lieferschein_zu_auftrag_id:
        return None
    ls = db.query(Rechnung).filter(Rechnung.id == auftrag.lieferschein_zu_auftrag_id).first()
    if ls is None:
        return None
    if not ls.ist_entwurf:
        raise HTTPException(status_code=409, detail=(
            f"Der Lieferschein {ls.rechnungsnummer or ''} ist bereits finalisiert. "
            "Der Auftrag kann nur bearbeitet werden, solange der Lieferschein ein Entwurf ist."
        ))
    return ls


def _lieferschein_aus_auftrag_abgleichen(auftrag: "Rechnung", ls: "Rechnung", db: Session) -> None:
    """Issue #712: Positionen, Summen, Eingabemodus und Rabatt des Lieferschein-Entwurfs wie im
    Auftrag. Adressen und Texte des Lieferscheins bleiben (dort eigens gewählt)."""
    for pos in list(ls.positionen):
        db.delete(pos)
    db.flush()
    _kopiere_positionen(auftrag, ls, db)
    ls.eingabemodus = auftrag.eingabemodus
    ls.rabatt_prozent = auftrag.rabatt_prozent
    ls.rabatt_betrag = auftrag.rabatt_betrag
    ls.netto_gesamt = auftrag.netto_gesamt
    ls.ust_gesamt = auftrag.ust_gesamt
    ls.brutto_gesamt = auftrag.brutto_gesamt
    ls.leistung_von = auftrag.leistung_von
    ls.leistung_bis = auftrag.leistung_bis
    db.flush()
    db.expire(ls, ["positionen"])


def _gutschrift_restbetrag(original: "Rechnung", db: Session, ausgenommen_id: int | None = None) -> Decimal:
    """Gibt zurück wie viel vom Original noch gutgeschrieben werden darf (positiver Betrag).

    original.brutto_gesamt ist positiv (Ausgangs- oder Eingangsrechnung, Issue #364).
    Gutschriften haben negatives brutto_gesamt.
    Stornierte und Entwurf-Gutschriften zählen nicht mit.
    ausgenommen_id: ID der aktuellen Gutschrift, die nicht mitgezählt werden soll (beim Finalisieren).
    """
    existing = (
        db.query(Rechnung)
        .filter(
            Rechnung.gutschrift_zu_rechnung_id == original.id,
            Rechnung.dokument_typ == "Gutschrift",
            Rechnung.storniert == False,        # noqa: E712
            Rechnung.ist_entwurf == False,      # noqa: E712
        )
        .all()
    )
    bereits = sum(
        (abs(g.brutto_gesamt) for g in existing if ausgenommen_id is None or g.id != ausgenommen_id),
        Decimal("0.00"),
    )
    return abs(original.brutto_gesamt) - bereits


def _synchronisiere_abschlagsverrechnung(
    rechnung: "Rechnung", alte_abschlag_ids: set[int], db: Session
) -> None:
    """Issue #419 Phase 2: haelt Abschlagsrechnung.verrechnet_in_rechnung_id konsistent mit den
    tatsaechlich in rechnung.positionen vorhandenen Abzugszeilen (abschlag_rechnung_id). Muss
    NACH dem Anlegen/Ersetzen der Positionen aufgerufen werden.

    alte_abschlag_ids: welche Abschlagsrechnungen VOR dieser Änderung verrechnet waren (bei
    create_rechnung() ein leeres Set, bei update_rechnung() die Menge vor dem Löschen der alten
    Positionen) - wird benutzt um nicht mehr referenzierte Abschlagsrechnungen wieder freizugeben.
    """
    neue_abschlag_ids = {p.abschlag_rechnung_id for p in rechnung.positionen if p.abschlag_rechnung_id}

    # Issue #419 Phase 2b: eine überdeckte Schlussrechnung (Summe der tatsächlich gezahlten
    # Abschläge > Gesamtleistung) ist ein legitimer Fall - der Kunde hat dann de facto ein
    # Guthaben, die Schlussrechnung bekommt einen negativen Gesamtbetrag statt wie bisher mit
    # 409 blockiert zu werden (Community-/Nutzer-Feedback im Issue).
    for alt_id in alte_abschlag_ids - neue_abschlag_ids:
        abschlag = db.query(Rechnung).filter(Rechnung.id == alt_id).first()
        if abschlag and abschlag.verrechnet_in_rechnung_id == rechnung.id:
            abschlag.verrechnet_in_rechnung_id = None
            # Durch die Verrechnung geschlossenes Kundenguthaben (Phase 2b Punkt 5) wieder
            # öffnen - ausgleich_journal_id IS NULL unterscheidet das von einer echten,
            # bereits anderweitig verbrauchten Zahlungs-Verrechnung.
            db.query(Forderung).filter(
                Forderung.typ == "kundenguthaben",
                Forderung.rechnung_id == alt_id,
                Forderung.status == "ausgeglichen",
                Forderung.ausgleich_journal_id.is_(None),
            ).update({"status": "offen"})

    if not neue_abschlag_ids:
        return

    for abschlag_id in neue_abschlag_ids:
        abschlag = db.query(Rechnung).filter(Rechnung.id == abschlag_id).first()
        if not abschlag:
            raise HTTPException(status_code=404, detail=f"Abschlagsrechnung #{abschlag_id} nicht gefunden.")
        if abschlag.dokument_typ != "Abschlagsrechnung":
            raise HTTPException(status_code=409, detail=f"{abschlag.rechnungsnummer or abschlag_id} ist keine Abschlagsrechnung.")
        if abschlag.storniert:
            raise HTTPException(status_code=409, detail=f"Abschlagsrechnung {abschlag.rechnungsnummer} ist storniert und kann nicht verrechnet werden.")
        if abschlag.ist_entwurf:
            raise HTTPException(status_code=409, detail=f"Abschlagsrechnung {abschlag.rechnungsnummer} ist noch Entwurf und kann nicht verrechnet werden.")
        if abschlag.verrechnet_in_rechnung_id and abschlag.verrechnet_in_rechnung_id != rechnung.id:
            raise HTTPException(status_code=409, detail=f"Abschlagsrechnung {abschlag.rechnungsnummer} ist bereits in einer anderen Rechnung verrechnet.")
        if abschlag.kunde_id != rechnung.kunde_id:
            raise HTTPException(status_code=409, detail=f"Abschlagsrechnung {abschlag.rechnungsnummer} gehört zu einem anderen Kunden.")
        abschlag.verrechnet_in_rechnung_id = rechnung.id
        # Issue #419 Phase 2b: eine Überzahlung auf dieser Abschlagsrechnung fließt jetzt über
        # den tatsächlich gezahlten Betrag (siehe _bezahlte_betraege_je_satz) in den Abzug der
        # Schlussrechnung ein - das separate Kundenguthaben dafür schließen, sonst würde dieselbe
        # Überzahlung doppelt verwendet (einmal hier, einmal über die bestehende
        # "Kundenguthaben verrechnen"-Funktion).
        db.query(Forderung).filter(
            Forderung.typ == "kundenguthaben",
            Forderung.rechnung_id == abschlag_id,
            Forderung.status == "offen",
        ).update({"status": "ausgeglichen"})


def _abschlag_ueberschuss_buchen(rechnung: "Rechnung", db: Session) -> None:
    """Nebenfund Issue #502: Überzahlung einer Abschlagsrechnung beim Finalisieren der
    Schlussrechnung als Einnahme buchen.

    Die Schlussrechnung zieht den tatsächlich gezahlten Abschlag ab, also auch den Überschuss -
    der stand bisher nur als Kundenguthaben da und erschien nie als Einnahme (Abschlag 1.000 €,
    gezahlt 1.200 €: in der EÜR fehlten 200 €). Jetzt: vom Verrechnungskonto auf die Erlöse,
    USt anteilig nach den Sätzen der Abschlagsrechnung. Bewusst ohne rechnung_id (sonst zählte die
    Buchung als Zahlung auf die Schlussrechnung). Nur für Guthaben, die beim Entstehen aufs
    Verrechnungskonto gebucht wurden; Altbestand bleibt wie bisher."""
    from database.models import ForderungBuchung
    abschlaege = db.query(Rechnung).filter(Rechnung.verrechnet_in_rechnung_id == rechnung.id).all()
    if not abschlaege:
        return
    unternehmen = db.query(Unternehmen).first()
    ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    heute = date.today()
    for abschlag in abschlaege:
        guthaben = db.query(Forderung).filter(
            Forderung.typ == "kundenguthaben",
            Forderung.rechnung_id == abschlag.id,
            Forderung.status == "ausgeglichen",
            Forderung.ausgleich_journal_id.is_(None),
        ).all()
        for f in guthaben:
            if not verrechnungskonto.ueber_verrechnungskonto(db, f):
                continue
            satz_ratios, _, _, _, _, _, _ = _ausgangs_buchungsgruppen(db, abschlag, ist_ku)
            if ausgangs_positionskategorien_aktiv(abschlag):
                satz_ratios = _satz_ratios_je_satz(satz_ratios)
            kat_id, kat = _erloes_kategorie(db, abschlag)
            erster = None
            for satz, betrag, ust03, ust04 in _verteile_nach_satz(f.betrag, satz_ratios, "Einnahme"):
                if betrag == 0:
                    continue
                if satz > 0:
                    netto = (betrag * 100 / (100 + satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
                    ust = (betrag - netto).quantize(Decimal("0.01"), ROUND_HALF_UP)
                else:
                    netto, ust = betrag, Decimal("0.00")
                e = Journaleintrag(
                    datum=heute,
                    belegnr=_naechste_belegnr_journal(db, heute),
                    beschreibung=(
                        f"Überzahlung Abschlagsrechnung {abschlag.rechnungsnummer} "
                        f"in Schlussrechnung {rechnung.rechnungsnummer}: {_partner_name(abschlag)}"
                    )[:255],
                    kategorie_id=kat_id,
                    konto_skr03=kat.konto_skr03 if kat else None,
                    konto_skr04=kat.konto_skr04 if kat else None,
                    konto_ust_skr03=ust03, konto_ust_skr04=ust04,
                    zahlungsart="Verrechnung", art="Einnahme",
                    netto_betrag=netto, ust_satz=satz, ust_betrag=ust,
                    vorsteuer_betrag=Decimal("0"), brutto_betrag=betrag, vorsteuerabzug=False,
                    steuerbefreiung_grund="§19 UStG" if ist_ku else None,
                    immutable=True,
                )
                e.signatur = signatur_journaleintrag(e)
                db.add(e)
                db.flush()
                db.add(ForderungBuchung(forderung_id=f.id, journal_id=e.id, art="abschlag", betrag=betrag))
                erster = erster or e
            if erster:
                f.ausgleich_journal_id = erster.id
    db.flush()


def _abschlag_ueberschuss_stornieren(rechnung: "Rechnung", db: Session, grund: str) -> None:
    """Gegenstück zu _abschlag_ueberschuss_buchen() beim Storno der Schlussrechnung: Einnahme
    zurückbuchen und das Guthaben wieder öffnen (der Aufrufer öffnet Guthaben mit
    ausgleich_journal_id IS NULL)."""
    from database.models import ForderungBuchung
    abschlag_ids = [a.id for a in db.query(Rechnung).filter(Rechnung.verrechnet_in_rechnung_id == rechnung.id).all()]
    if not abschlag_ids:
        return
    heute = date.today()
    guthaben = db.query(Forderung).filter(
        Forderung.typ == "kundenguthaben",
        Forderung.rechnung_id.in_(abschlag_ids),
        Forderung.status == "ausgeglichen",
    ).all()
    for f in guthaben:
        buchungen = db.query(ForderungBuchung).filter(
            ForderungBuchung.forderung_id == f.id, ForderungBuchung.art == "abschlag",
        ).all()
        if not buchungen or f.ausgleich_journal_id not in {b.journal_id for b in buchungen}:
            continue
        for b in buchungen:
            o = db.query(Journaleintrag).filter(Journaleintrag.id == b.journal_id).first()
            # nur die Einnahmen dieser Verrechnung (ab ausgleich_journal_id), nicht die einer
            # früheren, bereits stornierten Schlussrechnung und nicht deren Stornos
            if not o or o.art != "Einnahme" or o.id < f.ausgleich_journal_id:
                continue
            gb = Journaleintrag(
                datum=heute,
                belegnr=_naechste_belegnr_journal(db, heute),
                beschreibung=f"STORNO {o.belegnr}: {rechnung.rechnungsnummer} – {grund.strip()}"[:255],
                kategorie_id=o.kategorie_id, konto_skr03=o.konto_skr03, konto_skr04=o.konto_skr04,
                konto_ust_skr03=o.konto_ust_skr03, konto_ust_skr04=o.konto_ust_skr04,
                zahlungsart="Verrechnung", art="Ausgabe",
                netto_betrag=o.netto_betrag, ust_satz=o.ust_satz, ust_betrag=o.ust_betrag,
                vorsteuer_betrag=Decimal("0"), brutto_betrag=o.brutto_betrag, vorsteuerabzug=False,
                steuerbefreiung_grund=None, gruppe_id=o.gruppe_id or o.id, immutable=True,
            )
            gb.signatur = signatur_journaleintrag(gb)
            db.add(gb)
            db.flush()
            db.add(ForderungBuchung(forderung_id=f.id, journal_id=gb.id, art="abschlag", betrag=-o.brutto_betrag))
        f.ausgleich_journal_id = None
    db.flush()


@router.post("/{rechnung_id}/finalisieren", response_model=RechnungResponse)
def finalisiere_rechnung(
    rechnung_id: int,
    db: Session = Depends(get_db),
    # Annotated statt "= Query(False)": bei direkten Funktionsaufrufen (Tests, interne Aufrufer)
    # wäre der Default sonst das Query-Objekt selbst und damit truthy
    datum_heute: Annotated[bool, Query()] = False,
):
    """Entwurf finalisieren – danach nicht mehr bearbeitbar.

    datum_heute (Issue #485): Rechnungsdatum eines älteren Entwurfs auf den Finalisierungstag
    setzen – auf Nachfrage im Frontend, nie stillschweigend (bewusst rückdatiert nacherfasste
    Rechnungen behalten ihr Datum). Die Fälligkeit verschiebt sich um dieselben Tage, das
    Zahlungsziel bleibt also gleich. Nur eigene Ausgangsrechnungen – bei Eingangsrechnungen gilt
    das Datum des Lieferanten, bei importierten/extern erstellten das Original."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if not rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Rechnung ist bereits finalisiert.")

    heute = date.today()
    if (datum_heute and rechnung.typ == "ausgang" and not rechnung.import_quelle
            and rechnung.dokument_typ != "Lieferschein" and rechnung.datum < heute):
        verschiebung = heute - rechnung.datum
        rechnung.datum = heute
        if rechnung.faellig_am:
            rechnung.faellig_am = rechnung.faellig_am + verschiebung

    if rechnung.datum > date.today():
        raise HTTPException(
            status_code=409,
            detail=(
                f"Finalisierung verweigert: Das Rechnungsdatum ({rechnung.datum.strftime('%d.%m.%Y')}) "
                f"liegt in der Zukunft. Nach § 14 Abs. 4 UStG muss das Ausstellungsdatum dem tatsächlichen "
                f"Tag der Rechnungsstellung entsprechen. Bitte das Datum korrigieren oder die Rechnung "
                f"als Entwurf speichern und am tatsächlichen Rechnungstag finalisieren."
            ),
        )

    # Gutschrift: Summen-Check – darf den Original-Bruttobetrag nicht überschreiten
    if rechnung.dokument_typ == "Gutschrift" and rechnung.gutschrift_zu_rechnung_id:
        original = db.query(Rechnung).filter(Rechnung.id == rechnung.gutschrift_zu_rechnung_id).first()
        if original:
            restbetrag = _gutschrift_restbetrag(original, db, ausgenommen_id=rechnung.id)
            diese_gs = abs(rechnung.brutto_gesamt)
            if diese_gs > restbetrag + Decimal("0.01"):   # 1 Cent Toleranz für Rundung
                def _euro(v: Decimal) -> str:
                    return f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Gutschrift überschreitet den zulässigen Betrag. "
                        f"Noch gutschreibbar: {_euro(restbetrag)} – "
                        f"diese Gutschrift: {_euro(diese_gs)}."
                    ),
                )

    # Issue #530: Rechnung an öffentlichen Auftraggeber – ohne diese Angaben lehnt das Portal die
    # XRechnung ab, also hier melden statt erst beim Empfänger
    if rechnung.typ == "ausgang" and rechnung.dokument_typ in XRECHNUNG_DOKUMENTTYPEN:
        from utils.zugferd import xrechnung_pflicht_fehler
        _u = db.query(Unternehmen).first()
        _u_dict = {c.name: getattr(_u, c.name) for c in _u.__table__.columns} if _u else {}
        fehlend = xrechnung_pflicht_fehler(rechnung, _u_dict)
        if fehlend:
            raise HTTPException(
                status_code=422,
                detail="Für die XRechnung an einen öffentlichen Auftraggeber fehlt: "
                       + ", ".join(fehlend) + ". Bitte ergänzen und dann finalisieren.",
            )

    _nummer_beim_finalisieren(rechnung, db)  # Issue #465/#551: erst jetzt aus dem Kreis
    _hauptkategorie_angleichen(rechnung)  # Issue #724: Entwürfe von vor dem Fix
    rechnung.ist_entwurf = False
    rechnung.absender_snapshot = _absender_snapshot(db)

    # Auftrag-Status auf rechnung_gestellt setzen sobald Rechnung finalisiert
    if rechnung.dokument_typ == "Rechnung":
        _auftrag = db.query(Rechnung).filter(
            Rechnung.rechnung_zu_auftrag_id == rechnung.id,
            Rechnung.dokument_typ == "Auftrag",
        ).first()
        if _auftrag and _auftrag.auftrag_status not in ("abgeschlossen", "storniert"):
            _auftrag.auftrag_status = "rechnung_gestellt"

    # Lagerführung: Regel je Dokumenttyp (Issue #505) – Lieferscheine aus Angebot/Auftrag buchen
    # jetzt beim Finalisieren ab, die spätere Rechnung nur noch den Rest (vorher #495-Ausnahme)
    _lager_finalisieren(rechnung, db)
    _pruefe_und_erzeuge_vorsteuer_soll(rechnung, db)
    _abschlag_ueberschuss_buchen(rechnung, db)

    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.post("/{rechnung_id}/ausgegeben", response_model=RechnungResponse)
def markiere_ausgegeben(rechnung_id: int, db: Session = Depends(get_db)):
    """Markiert eine finalisierte Rechnung als ausgegeben (gedruckt/versendet).
    Folgedrucke/-versände werden damit als KOPIE gekennzeichnet."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Entwürfe werden nicht als ausgegeben markiert.")
    if rechnung.import_quelle:
        raise HTTPException(status_code=409, detail="Extern erstellte bzw. importierte Rechnung kann nicht als neu ausgegeben markiert werden – maßgeblich ist das Original.")
    rechnung.ausgegeben = True
    if not rechnung.ausgegeben_am:
        rechnung.ausgegeben_am = datetime.now()
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


class ExternErstelltRequest(BaseModel):
    extern_erstellt: bool


@router.post("/{rechnung_id}/extern-erstellt", response_model=RechnungResponse)
def setze_extern_erstellt(rechnung_id: int, data: ExternErstelltRequest, db: Session = Depends(get_db)):
    """Kennzeichnung „extern erstellt" nachträglich setzen/entfernen (Datenübernahme) - nur solange
    RechnungsFee noch kein eigenes Original ausgegeben hat, sonst existiert das zweite PDF bereits.
    CSV-importierte Rechnungen (andere import_quelle) bleiben unangetastet."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.typ != "ausgang" or (rechnung.dokument_typ or "Rechnung") != "Rechnung":
        raise HTTPException(status_code=422, detail="Nur Ausgangsrechnungen können als extern erstellt gekennzeichnet werden.")
    unternehmen = db.query(Unternehmen).first()
    if not (unternehmen and unternehmen.datenmigration_aktiv):
        raise HTTPException(
            status_code=422,
            detail="Extern erstellte Rechnungen lassen sich nur kennzeichnen, wenn unter Einstellungen → Unternehmen → Funktionen die Datenübernahme aktiv ist.",
        )
    if rechnung.import_quelle not in (None, "extern"):
        raise HTTPException(status_code=409, detail="Importierte Rechnung – die Kennzeichnung stammt aus dem CSV-Import und lässt sich nicht ändern.")
    if rechnung.storniert:
        raise HTTPException(status_code=409, detail="Stornierte Rechnungen lassen sich nicht mehr umkennzeichnen.")
    if rechnung.ausgegeben or rechnung.ausgegeben_am or rechnung.original_pdf_pfad:
        raise HTTPException(
            status_code=409,
            detail="Diese Rechnung wurde aus RechnungsFee bereits gedruckt oder versendet – die Kennzeichnung lässt sich nicht mehr ändern.",
        )
    rechnung.import_quelle = "extern" if data.extern_erstellt else None
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


def kopien_kennzeichnen(unternehmen: "Unternehmen | None") -> bool:
    """Issue #682: erneute Ausgabe mit KOPIE-Wasserzeichen? Standard an (bisheriges Verhalten)."""
    wert = getattr(unternehmen, "kopien_kennzeichnen", None)
    return True if wert is None else bool(wert)


@router.get("/{rechnung_id}/pdf")
def rechnung_als_pdf(rechnung_id: int, vorlage: int = -1, download: bool = False, kopie: bool = False, nur_ansehen: bool = False, stornorechnung: bool = False, original: bool = False, db: Session = Depends(get_db)):
    """PDF der Rechnung generieren und zurückgeben.
    Beim ersten Abruf wird die Rechnung automatisch als 'ausgegeben' markiert.
    Folge-Abrufe erhalten ein KOPIE-Banner.
    original=true: bereits archiviertes Original unverändert (erneuter Mailversand, Issue #682).
    kopie=true: Frontend erzwingt Kopie-Markierung unabhängig vom DB-Zustand.
    nur_ansehen=true: Frisches PDF ohne Archivierung und ohne Status-Änderung."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.import_quelle:
        if nur_ansehen and rechnung.original_pdf_pfad:
            original = APP_DATA_DIR / rechnung.original_pdf_pfad
            if original.is_file():
                return Response(
                    content=original.read_bytes(), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{rechnung.rechnungsnummer or rechnung_id}_Original.pdf"', "Cache-Control": "no-store"},
                )
        raise HTTPException(status_code=409, detail="Extern erstellte bzw. importierte Rechnung: PDF-Erzeugung ist gesperrt – maßgeblich ist das Original. Ein vorhandenes Original-PDF kann als Beleg angehängt werden.")

    # Issue #591: Eingangsrechnung/Lieferantengutschrift - das Original ist das Dokument des
    # Lieferanten. Statt einer Rechnungsvorlage (eigene Firma als Absender, eigene Bankdaten)
    # ein internes Erfassungsblatt - ohne Archivierung, ohne „ausgegeben“, ohne KOPIE-Stempel.
    # Ist ein Originalbeleg angehängt, zeigt die App diesen statt des Blatts.
    if rechnung.typ == "eingang":
        from utils.pdf_eingangsrechnung import erstelle_eingangsrechnung_erfassung
        unt_obj = db.query(Unternehmen).first()
        unt_daten = {c.name: getattr(unt_obj, c.name) for c in unt_obj.__table__.columns} if unt_obj else {}
        nr = (rechnung.externe_belegnr or rechnung.rechnungsnummer or str(rechnung_id)).replace("/", "-").replace(" ", "_")
        return Response(
            content=erstelle_eingangsrechnung_erfassung(rechnung, unt_daten), media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="Erfassung_{nr}.pdf"', "Cache-Control": "no-store"},
        )

    # Absenderdaten: Snapshot hat Vorrang vor aktuellen Stammdaten (GoBD – finalisierte Dokumente sind unveränderlich)
    unternehmen = db.query(Unternehmen).first()
    if rechnung.absender_snapshot:
        try:
            unt_dict = json.loads(rechnung.absender_snapshot)
        except (json.JSONDecodeError, ValueError):
            unt_dict = {}
    else:
        unt_dict = {}
        if unternehmen:
            unt_dict = {
                "firmenname":              unternehmen.firmenname or "",
                "vorname":                 unternehmen.vorname or "",
                "nachname":               unternehmen.nachname or "",
                "strasse":                 unternehmen.strasse or "",
                "hausnummer":              unternehmen.hausnummer or "",
                "plz":                     unternehmen.plz or "",
                "ort":                     unternehmen.ort or "",
                "land":                    unternehmen.land or "DE",
                "steuernummer":            unternehmen.steuernummer or "",
                "ust_idnr":                unternehmen.ust_idnr or "",
                "finanzamt":               unternehmen.finanzamt or "",
                "handelsregister_nr":      unternehmen.handelsregister_nr or "",
                "handelsregister_gericht": unternehmen.handelsregister_gericht or "",
                "telefon":                 unternehmen.telefon or "",
                "email":                   unternehmen.email or "",
                "webseite":                unternehmen.webseite or "",
                "iban":                    unternehmen.iban or "",
                "kontoinhaber":            kontoinhaber_von(unternehmen),  # Issue #604
                "bic":                     unternehmen.bic or "",
                "bank_name":               unternehmen.bank_name or "",
                "logo_pfad":               unternehmen.logo_pfad or "",
                "berufsbezeichnung":       unternehmen.berufsbezeichnung or "",
                "kammer_mitgliedschaft":   unternehmen.kammer_mitgliedschaft or "",
                "ist_kleinunternehmer":    unternehmen.ist_kleinunternehmer or False,
                "zahlungshinweis_aktiv":      unternehmen.zahlungshinweis_aktiv,
                "zahlungshinweis_text":       unternehmen.zahlungshinweis_text or "",
                "anrede_text":                unternehmen.anrede_text or "",
                "anrede_fallback":            unternehmen.anrede_fallback or "",
                "pdf_vorlage":                unternehmen.pdf_vorlage if unternehmen else 0,
                "pdf_positionsnummern":               bool(unternehmen.pdf_positionsnummern),
                "pdf_artikelnummer":               bool(unternehmen.pdf_artikelnummer),
                "pdf_positionsdatum":              bool(unternehmen.pdf_positionsdatum),
                "pdf_falzmarken":          bool(unternehmen.pdf_falzmarken),  # Issue #667
                "rabatt_spalte":           True,  # Issue #713
                "unterschrift_bild":          unternehmen.unterschrift_bild or "",
                "unterschrift_auf_rechnung":  unternehmen.unterschrift_auf_rechnung or False,
                "qr_zahlung_aktiv":           unternehmen.qr_zahlung_aktiv or False,
                "einleitungstext":            unternehmen.einleitungstext or "",
                "schlusstext":                unternehmen.schlusstext or "",
                "einleitungstext_angebot":      unternehmen.einleitungstext_angebot or "",
                "schlusstext_angebot":          unternehmen.schlusstext_angebot or "",
                "einleitungstext_auftrag":      unternehmen.einleitungstext_auftrag or "",
                "schlusstext_auftrag":          unternehmen.schlusstext_auftrag or "",
                "einleitungstext_proforma":     unternehmen.einleitungstext_proforma or "",
                "schlusstext_proforma":         unternehmen.schlusstext_proforma or "",
                "einleitungstext_lieferschein": unternehmen.einleitungstext_lieferschein or "",
                "schlusstext_lieferschein":     unternehmen.schlusstext_lieferschein or "",
                "einleitungstext_abschlag": unternehmen.einleitungstext_abschlag or "",
                "schlusstext_abschlag":     unternehmen.schlusstext_abschlag or "",
            }

    # Gutschrift: Originalrechnungsnummer am Objekt hinterlegen (für PDF-Titel)
    if rechnung.gutschrift_zu_rechnung_id:
        original = db.query(Rechnung).filter(Rechnung.id == rechnung.gutschrift_zu_rechnung_id).first()
        rechnung._gutschrift_original_nr = original.rechnungsnummer if original else None

    # Bezugsdokumente für PDF-Titel ermitteln
    _dok = getattr(rechnung, "dokument_typ", "Rechnung") or "Rechnung"
    if _dok in ("Rechnung", "Lieferschein", "Proforma"):
        # Quell-Angebot (direkt)
        _angebot_col = {
            "Rechnung":     Rechnung.rechnung_zu_angebot_id,
            "Lieferschein": Rechnung.lieferschein_zu_angebot_id,
            "Proforma":     Rechnung.proforma_zu_angebot_id,
        }[_dok]
        _quell_angebot = db.query(Rechnung).filter(_angebot_col == rechnung_id).first()
        rechnung._quell_angebot_nr = _quell_angebot.rechnungsnummer if _quell_angebot else None

        # Quell-Auftrag (direkt)
        _auftrag_col = {
            "Rechnung":     Rechnung.rechnung_zu_auftrag_id,
            "Lieferschein": Rechnung.lieferschein_zu_auftrag_id,
            "Proforma":     Rechnung.proforma_zu_auftrag_id,
        }[_dok]
        _quell_auftrag = db.query(Rechnung).filter(_auftrag_col == rechnung_id).first()
        rechnung._quell_auftrag_nr = _quell_auftrag.rechnungsnummer if _quell_auftrag else None

        # Wenn Auftrag direkt gefunden: Eltern-Angebot nachschlagen
        # (auftrag_zu_angebot_id steht auf dem Angebot-Dokument, nicht auf dem Auftrag)
        if _quell_auftrag and not rechnung._quell_angebot_nr:
            _angebot_via_auftrag = db.query(Rechnung).filter(
                Rechnung.auftrag_zu_angebot_id == _quell_auftrag.id,
                Rechnung.dokument_typ == "Angebot",
            ).first()
            rechnung._quell_angebot_nr = _angebot_via_auftrag.rechnungsnummer if _angebot_via_auftrag else None

        # Fallback für Rechnung aus Proforma: Auftrag/Angebot über Proforma-Kette
        if _dok == "Rechnung" and not rechnung._quell_auftrag_nr:
            _via_proforma = db.query(Rechnung).filter(
                Rechnung.rechnung_zu_proforma_id == rechnung_id,
                Rechnung.dokument_typ == "Proforma",
            ).first()
            if _via_proforma:
                _auftrag_via = db.query(Rechnung).filter(
                    Rechnung.proforma_zu_auftrag_id == _via_proforma.id,
                    Rechnung.dokument_typ == "Auftrag",
                ).first()
                if _auftrag_via:
                    rechnung._quell_auftrag_nr = _auftrag_via.rechnungsnummer
                    if not rechnung._quell_angebot_nr:
                        # auftrag_zu_angebot_id steht auf dem Angebot (FK → Auftrag), nicht auf dem Auftrag selbst
                        _angebot_via = db.query(Rechnung).filter(
                            Rechnung.auftrag_zu_angebot_id == _auftrag_via.id,
                            Rechnung.dokument_typ == "Angebot",
                        ).first()
                        rechnung._quell_angebot_nr = _angebot_via.rechnungsnummer if _angebot_via else None
                elif not rechnung._quell_angebot_nr and _via_proforma.proforma_zu_angebot_id:
                    _angebot_via = db.query(Rechnung).filter(
                        Rechnung.id == _via_proforma.proforma_zu_angebot_id,
                    ).first()
                    rechnung._quell_angebot_nr = _angebot_via.rechnungsnummer if _angebot_via else None

        # Fallback für Rechnung aus Lieferschein: Auftrag/Angebot über Lieferschein-Kette
        if _dok == "Rechnung" and not rechnung._quell_auftrag_nr:
            _via_ls = db.query(Rechnung).filter(
                Rechnung.lieferschein_zu_rechnung_id == rechnung_id,
                Rechnung.dokument_typ == "Lieferschein",
            ).first()
            if _via_ls:
                _auftrag_via_ls = db.query(Rechnung).filter(
                    Rechnung.lieferschein_zu_auftrag_id == _via_ls.id,
                    Rechnung.dokument_typ == "Auftrag",
                ).first()
                if _auftrag_via_ls:
                    rechnung._quell_auftrag_nr = _auftrag_via_ls.rechnungsnummer
                    if not rechnung._quell_angebot_nr:
                        _angebot_via = db.query(Rechnung).filter(
                            Rechnung.auftrag_zu_angebot_id == _auftrag_via_ls.id,
                            Rechnung.dokument_typ == "Angebot",
                        ).first()
                        rechnung._quell_angebot_nr = _angebot_via.rechnungsnummer if _angebot_via else None
                elif not rechnung._quell_angebot_nr:
                    # Lieferschein direkt aus Angebot (kein Auftrag dazwischen)
                    _angebot_via = db.query(Rechnung).filter(
                        Rechnung.lieferschein_zu_angebot_id == _via_ls.id,
                        Rechnung.dokument_typ == "Angebot",
                    ).first()
                    rechnung._quell_angebot_nr = _angebot_via.rechnungsnummer if _angebot_via else None


    # Auftrag: Eltern-Angebot über Rückwärts-FK suchen
    # (auftrag_zu_angebot_id steht auf dem Angebot, nicht auf dem Auftrag)
    if _dok == "Auftrag":
        _angebot_des_auftrags = db.query(Rechnung).filter(
            Rechnung.auftrag_zu_angebot_id == rechnung_id,
            Rechnung.dokument_typ == "Angebot",
        ).first()
        rechnung._quell_angebot_nr = _angebot_des_auftrags.rechnungsnummer if _angebot_des_auftrags else None

    ist_entwurf = rechnung.ist_entwurf
    _dok_typ = getattr(rechnung, "dokument_typ", "Rechnung") or "Rechnung"
    _ist_storno_pdf = getattr(rechnung, "storniert", False) and _dok_typ == "Rechnung"

    # Dokumente die kein Original-Archiv brauchen (beliebig oft druckbar, kein Kopie-Stempel)
    # Stornorechnung: immer frisch – das Original-PDF war die ursprüngliche Rechnung
    _kein_archiv = _dok_typ in ("Auftrag", "Angebot", "Proforma") or _ist_storno_pdf

    # Gutschrift: erst ausgeben wenn Rückerstattung gebucht
    ist_gutschrift_pdf = _dok_typ == "Gutschrift"
    gutschrift_erstattet = ist_gutschrift_pdf and str(getattr(rechnung, "zahlungsstatus", "offen")) == "bezahlt"
    darf_archiviert = (
        not ist_entwurf
        and not _kein_archiv
        and (not ist_gutschrift_pdf or gutschrift_erstattet)
    )
    if nur_ansehen:
        darf_archiviert = False  # kein Archiv, kein Kopie-Stempel, kein Status-Touch

    # Stornierte Rechnung: "Ansehen" zeigt das Original vor dem Storno, mit stornorechnung=true
    # die Stornorechnung selbst (Issue #595) - frisch erzeugt wie beim Drucken, ohne Archiv
    if nur_ansehen and _ist_storno_pdf and not stornorechnung:
        if rechnung.original_pdf_pfad:
            orig_pfad = APP_DATA_DIR / rechnung.original_pdf_pfad
            if orig_pfad.exists():
                nr = (rechnung.rechnungsnummer or str(rechnung_id)).replace("/", "-").replace(" ", "_")
                return Response(
                    content=orig_pfad.read_bytes(),
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": f'inline; filename="Rechnung_{nr}_Original.pdf"',
                        "Cache-Control": "no-store",
                    },
                )
        # Kein archiviertes Original (nie gedruckt vor dem Storno) → frisch als Original generieren.
        # rechnung.storniert wird ohne Commit auf False gesetzt, damit die PDF-Generatoren
        # das Original-Format erzeugen (kein Storno-Titel, kein negatives Vorzeichen).
        # Der Session-Rollback beim Request-Ende verwirft die In-Memory-Änderung.
        _ist_storno_pdf = False
        rechnung.storniert = False

    # Ansehen (nicht storniert): das tatsächlich archivierte Original zeigen statt neu zu
    # generieren. "Ansehen" darf nie eine andere Vorlage oder Einstellung zeigen als beim
    # Finalisieren/ersten Drucken tatsächlich verwendet wurde (Nutzer-Feedback: alte Rechnung
    # ohne QR-Code angezeigt, obwohl das archivierte Original mit QR-Code erzeugt wurde) -
    # eine Neuerzeugung aus absender_snapshot/aktuellen Einstellungen kann von der Realität
    # abweichen, z.B. wenn Einstellungen zwischen erstem Druck und heute geändert wurden oder
    # bei rückwirkend befüllten Snapshots (Migration 93 erfasste den Stand zum Zeitpunkt der
    # Migration, nicht zwingend den Stand beim ursprünglichen Druck).
    if nur_ansehen and not _ist_storno_pdf and rechnung.original_pdf_pfad:
        orig_pfad = APP_DATA_DIR / rechnung.original_pdf_pfad
        if orig_pfad.exists():
            nr = (rechnung.rechnungsnummer or str(rechnung_id)).replace("/", "-").replace(" ", "_")
            return Response(
                content=orig_pfad.read_bytes(),
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'inline; filename="Rechnung_{nr}.pdf"',
                    "Cache-Control": "no-store",
                },
            )
        # Kein archiviertes Original mehr auffindbar (Datei gelöscht o.ä.) → wie bisher frisch generieren.

    # Issue #682: erneute Ausgabe ohne Kopie-Kennzeichnung - archiviertes Original Byte für Byte
    # (wie der SMTP-Weg in mail.py::_pdf_bytes_fuer). original=true wählt das im Einzelfall,
    # kopie=true erzwingt den Stempel, sonst entscheidet der Schalter unternehmen.kopien_kennzeichnen.
    if kopie:
        ohne_stempel = False
    elif original:
        ohne_stempel = True
    else:
        ohne_stempel = not kopien_kennzeichnen(unternehmen)
    if ohne_stempel and darf_archiviert and rechnung.original_pdf_pfad:
        orig_pfad = APP_DATA_DIR / rechnung.original_pdf_pfad
        if orig_pfad.exists():
            _prefix = {"Gutschrift": "Gutschrift", "Lieferschein": "Lieferschein",
                       "Abschlagsrechnung": "Abschlagsrechnung"}.get(_dok_typ, "Rechnung")
            nr = (rechnung.rechnungsnummer or str(rechnung_id)).replace("/", "-").replace(" ", "_")
            return Response(
                content=orig_pfad.read_bytes(),
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{_prefix}_{nr}.pdf"',
                    "Cache-Control": "no-store",
                },
            )

    # Kopie: Original bereits gespeichert → gespeichertes PDF + Wasserzeichen zurückgeben
    # Ausnahme (Issue #394): liegt das Archivieren nur Sekunden zurück, ist diese Anfrage mit
    # hoher Wahrscheinlichkeit noch derselbe Druckvorgang, nicht ein echtes zweites Drucken -
    # openInPdfWindow() (client.ts) navigiert das Tauri-Fenster direkt auf diese Backend-URL,
    # und der native PDF-Viewer darin fragt beim Klick auf seinen eigenen Speichern-Button
    # dieselbe URL ein zweites Mal ab. Die erste Anfrage hat das Original da bereits archiviert -
    # ohne diese Gnadenfrist bekäme der allererste Speichervorgang fälschlich den KOPIE-Stempel.
    _gerade_erst_archiviert = (
        rechnung.ausgegeben_am is not None
        and datetime.now() - rechnung.ausgegeben_am < timedelta(seconds=30)
    )
    if darf_archiviert and rechnung.original_pdf_pfad and not _gerade_erst_archiviert:
        kopie_bytes = lade_original_mit_kopie_stempel(APP_DATA_DIR, rechnung.original_pdf_pfad)
        if kopie_bytes:
            _dt_datei = _dok_typ
            _prefix = {
                "Gutschrift":   "Gutschrift",
                "Lieferschein": "Lieferschein",
            }.get(_dt_datei, "Rechnung")
            dateiname = f"{_prefix}_{rechnung.rechnungsnummer or rechnung_id}_Kopie.pdf"
            disposition = "attachment" if download else "inline"
            return Response(
                content=kopie_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'{disposition}; filename="{dateiname}"',
                    "Cache-Control": "no-store",
                },
            )
        # Fallback wenn Datei fehlt: frisch generieren (ohne Kopie-Stempel)

    # Netto- oder Bruttorechnung: entscheidet rechnung.eingabemodus (Issue #332) - NICHT
    # kunde.zugferd_aktiv. Das war vor der eingabemodus-Einführung derselbe Schalter, seitdem
    # kann eine Rechnung unabhängig vom ZUGFeRD-Status des Kunden in Netto oder Brutto erfasst
    # sein; sonst interpretiert das PDF den gespeicherten Einzelpreis falsch (z.B. wird ein
    # bereits brutto erfasster Preis nochmal mit dem USt-Satz hochgerechnet - Nutzer-Feedback
    # 2026-08-04: 3,50€ brutto erschien im PDF als 4,17€).
    ist_netto = rechnung.typ == "ausgang" and rechnung.eingabemodus == "netto"

    # ZUGFeRD: automatisch wenn Kunde zugferd_aktiv – nur für echte Ausgangsrechnungen.
    # Issue #534: Bis dahin stand hier statt des Kunden-Schalters "ist_netto" - vor #332 war
    # das derselbe Wert, seitdem hing ZUGFeRD versehentlich am Erfassungsmodus (Brutto-
    # Rechnung an ZUGFeRD-Kunden: Detailansicht "ZUGFeRD ✓", PDF ohne XML).
    kunde_zugferd = (
        not ist_entwurf
        and rechnung.typ == "ausgang"
        and rechnung.kunde is not None
        and bool(rechnung.kunde.zugferd_aktiv)
        and _dok_typ in XRECHNUNG_DOKUMENTTYPEN
        and (unt_dict.get("steuernummer") or unt_dict.get("ust_idnr"))
        # Issue #530: öffentlicher Auftraggeber – Original ist die getrennte XRechnung-XML,
        # die PDF bleibt reine Sichtkopie (sonst lägen zwei Originale vor)
        and not ist_oeffentlicher_auftraggeber(rechnung)
    )
    vorlage_nr = vorlage if vorlage >= 0 else int(unt_dict.get("pdf_vorlage") or 0)
    if kunde_zugferd:
        try:
            pdf_bytes = generate_zugferd_pdf(rechnung, unt_dict, ist_netto=ist_netto, vorlage=vorlage_nr)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error("ZUGFeRD-Generierung fehlgeschlagen: %s", e, exc_info=True)
            kunde_zugferd = False
    if not kunde_zugferd:
        if vorlage_nr == 1:
            pdf_bytes = generate_rechnung_pdf_vorlage1(rechnung, unt_dict, ist_kopie=False, ist_entwurf=ist_entwurf, ist_netto=ist_netto)
        else:
            pdf_bytes = generate_rechnung_pdf(rechnung, unt_dict, ist_kopie=False, ist_entwurf=ist_entwurf, ist_netto=ist_netto)

    # Original speichern (erstes echtes Drucken/Mailen)
    if darf_archiviert and not rechnung.original_pdf_pfad:
        rel_pfad = speichere_original_pdf(APP_DATA_DIR, rechnung, pdf_bytes)
        rechnung.original_pdf_pfad = rel_pfad
        rechnung.ausgegeben = True
        rechnung.ausgegeben_am = datetime.now()
        db.commit()

    _dt_datei = getattr(rechnung, "dokument_typ", "Rechnung") or "Rechnung"
    if kunde_zugferd:
        firma = (unt_dict.get("firmenname") or "").replace("/", "-")
        dateiname = f"{firma}_Invoice {rechnung.rechnungsnummer or rechnung_id}.pdf"
    else:
        if _ist_storno_pdf:
            _prefix = "Stornorechnung"
        else:
            _prefix = {
                "Gutschrift":   "Gutschrift",
                "Lieferschein": "Lieferschein",
                "Angebot":      "Angebot",
                "Proforma":     "Proforma",
                "Auftrag":      "Auftrag",
            }.get(_dt_datei, "Rechnung")
        dateiname = f"{_prefix}_{rechnung.rechnungsnummer or rechnung_id}.pdf"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{dateiname}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{rechnung_id}/pdf-ansehen", response_class=HTMLResponse)
def rechnung_pdf_ansehen_wrapper(rechnung_id: int, db: Session = Depends(get_db), stornorechnung: bool = False):
    """Liefert die Nur-Ansicht-Hülle (Titelleiste, Drucken/Speichern per Tastenkürzel
    blockiert) als echte HTML-Seite statt der bisherigen blob:-URL im Frontend (Issue #371:
    eine blob:-URL, in einem Fenster erzeugt, kann von einem separaten nativen
    WebviewWindow - insbesondere WebKitGTK unter Linux - nicht aufgelöst werden und zeigte
    dort eine weiße Seite; eine normale URL lädt jedes Fenster eigenständig). Bettet den
    bereits bestehenden PDF-Endpunkt (?nur_ansehen=true) unverändert per <iframe> ein."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    storno = bool(stornorechnung and rechnung.storniert)
    titel = html.escape((rechnung.storno_rechnungsnummer if storno else None) or rechnung.rechnungsnummer or "Dokument")
    query = "nur_ansehen=true&stornorechnung=true" if storno else "nur_ansehen=true"
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<title>{titel} – nur zur Ansicht</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: 100%; height: 100%; overflow: hidden; background: #1e293b; }}
.titelleiste {{
  position: fixed; top: 0; left: 0; right: 0; height: 44px;
  background: #1e293b; display: flex; align-items: center;
  padding: 0 16px; z-index: 9999;
  font-family: system-ui, -apple-system, sans-serif;
  color: #cbd5e1; font-size: 14px; font-weight: 500; user-select: none;
}}
.viewer {{
  position: fixed; top: 44px; left: 0; right: 0; bottom: 0;
  overflow: hidden;
}}
iframe {{
  position: absolute; top: -44px; left: 0;
  width: 100%; height: calc(100% + 44px);
  border: none;
}}
@media print {{ * {{ display: none !important; }} }}
</style>
</head>
<body>
<div class="titelleiste">{titel} – nur zur Ansicht</div>
<div class="viewer"><iframe src="{html.escape(sitzungstoken.signiere(f'/api/rechnungen/{rechnung_id}/pdf', query))}"></iframe></div>
<script>
document.addEventListener('keydown', function(e) {{
  if ((e.ctrlKey || e.metaKey) && (e.key === 'p' || e.key === 's')) {{
    e.preventDefault(); e.stopImmediatePropagation();
  }}
}}, true);
window.print = function() {{}};
</script>
</body>
</html>""")


# ---------------------------------------------------------------------------
# ZUGFeRD-Anhänge (rechnungsbegleitende Dokumente, Issue #383)
# ---------------------------------------------------------------------------

class ZugferdAnhangResponse(BaseModel):
    id: int
    bezeichnung: Optional[str]
    erstellt_am: datetime
    beleg: BelegResponse
    model_config = {"from_attributes": True}


@router.get("/{rechnung_id}/zugferd-anhaenge", response_model=list[ZugferdAnhangResponse])
def list_zugferd_anhaenge(rechnung_id: int, db: Session = Depends(get_db)):
    if not db.query(Rechnung).filter(Rechnung.id == rechnung_id).first():
        raise HTTPException(404, "Rechnung nicht gefunden.")
    return (
        db.query(RechnungZugferdAnhang)
        .filter(RechnungZugferdAnhang.rechnung_id == rechnung_id)
        .order_by(RechnungZugferdAnhang.id)
        .all()
    )


@router.post("/{rechnung_id}/zugferd-anhaenge", response_model=ZugferdAnhangResponse, status_code=201)
async def upload_zugferd_anhang(
    rechnung_id: int,
    datei: UploadFile = File(...),
    bezeichnung: str = Form(""),
    db: Session = Depends(get_db),
):
    unternehmen = db.query(Unternehmen).first()
    if not unternehmen or not unternehmen.zugferd_anhaenge_aktiv:
        raise HTTPException(409, "ZUGFeRD-Anhänge sind nicht aktiviert (Einstellungen → Unternehmen → Funktionen).")
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(404, "Rechnung nicht gefunden.")
    if not rechnung.ist_entwurf:
        raise HTTPException(409, "ZUGFeRD-Anhänge lassen sich nur bei Entwürfen hinzufügen - eine finalisierte Rechnung bleibt reproduzierbar unverändert.")
    mime = datei.content_type or ""
    if mime not in ERLAUBTE_MIME_TYPES:
        raise HTTPException(422, f"Dateityp '{mime}' nicht erlaubt.")

    inhalt = await datei.read()
    sha256 = hashlib.sha256(inhalt).hexdigest()
    jetzt = datetime.now()
    ziel_dir = BELEG_DIR / str(jetzt.year) / jetzt.strftime("%m")
    ziel_dir.mkdir(parents=True, exist_ok=True)

    original = Path(datei.filename or "dokument")
    stem = original.stem[:50]
    suffix = original.suffix.lower() or ".bin"
    dateiname_lokal = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    rel_pfad = f"belege/{jetzt.year}/{jetzt.strftime('%m')}/{dateiname_lokal}"
    (ziel_dir / dateiname_lokal).write_bytes(inhalt)

    beleg = Beleg(
        dateiname=rel_pfad,
        original_name=datei.filename or "dokument",
        mime_type=mime,
        dateigroesse=len(inhalt),
        sha256=sha256,
    )
    db.add(beleg)
    db.flush()

    anhang = RechnungZugferdAnhang(
        rechnung_id=rechnung_id,
        beleg_id=beleg.id,
        bezeichnung=bezeichnung.strip() or None,
    )
    db.add(anhang)
    db.commit()
    db.refresh(anhang)
    return anhang


@router.delete("/{rechnung_id}/zugferd-anhaenge/{anhang_id}", status_code=204)
def delete_zugferd_anhang(rechnung_id: int, anhang_id: int, db: Session = Depends(get_db)):
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(404, "Rechnung nicht gefunden.")
    if not rechnung.ist_entwurf:
        raise HTTPException(409, "ZUGFeRD-Anhänge lassen sich nur bei Entwürfen entfernen.")
    anhang = db.query(RechnungZugferdAnhang).filter(
        RechnungZugferdAnhang.id == anhang_id, RechnungZugferdAnhang.rechnung_id == rechnung_id,
    ).first()
    if not anhang:
        raise HTTPException(404, "Anhang nicht gefunden.")
    beleg_id = anhang.beleg_id
    db.delete(anhang)
    db.flush()
    # inkl. PDF/A-Fassung, die bisher liegen blieb
    dateien = _beleg_loeschen_wenn_unbenutzt(beleg_id, db)
    db.commit()
    _dateien_entfernen(dateien)


@router.get("/{rechnung_id}/zugferd")
def rechnung_als_zugferd(rechnung_id: int, db: Session = Depends(get_db)):
    """ZUGFeRD 2.3 / FacturX EN 16931 (Comfort) – PDF/A-3 mit eingebettetem XML.
    Nur für finalisierte Ausgangsrechnungen."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.import_quelle:
        raise HTTPException(status_code=409, detail="Extern erstellte bzw. importierte Rechnung kann nicht als ZUGFeRD neu ausgegeben werden – maßgeblich ist das Original.")
    if rechnung.typ != "ausgang":
        raise HTTPException(status_code=400, detail="ZUGFeRD ist nur für Ausgangsrechnungen verfügbar.")
    if getattr(rechnung, "dokument_typ", "Rechnung") != "Rechnung":
        raise HTTPException(status_code=400, detail="ZUGFeRD ist nur für Rechnungen verfügbar, nicht für Proforma, Angebote oder Lieferscheine.")
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=400, detail="Entwürfe können nicht als ZUGFeRD exportiert werden.")
    if rechnung.storniert:
        raise HTTPException(status_code=400, detail="Stornierte Rechnungen können nicht als ZUGFeRD exportiert werden.")

    unternehmen = db.query(Unternehmen).first()
    if not unternehmen:
        raise HTTPException(status_code=400, detail="Unternehmensdaten nicht gefunden.")
    if not unternehmen.steuernummer and not unternehmen.ust_idnr:
        raise HTTPException(status_code=400, detail="Für ZUGFeRD wird eine Steuernummer oder USt-IdNr. benötigt.")

    unt_dict = {
        "firmenname":              unternehmen.firmenname or "",
        "vorname":                 unternehmen.vorname or "",
        "nachname":                unternehmen.nachname or "",
        "strasse":                 unternehmen.strasse or "",
        "hausnummer":              unternehmen.hausnummer or "",
        "plz":                     unternehmen.plz or "",
        "ort":                     unternehmen.ort or "",
        "land":                    unternehmen.land or "DE",
        "steuernummer":            unternehmen.steuernummer or "",
        "ust_idnr":                unternehmen.ust_idnr or "",
        "finanzamt":               unternehmen.finanzamt or "",
        "handelsregister_nr":      unternehmen.handelsregister_nr or "",
        "handelsregister_gericht": unternehmen.handelsregister_gericht or "",
        "telefon":                 unternehmen.telefon or "",
        "email":                   unternehmen.email or "",
        "webseite":                unternehmen.webseite or "",
        "iban":                    unternehmen.iban or "",
        "kontoinhaber":            kontoinhaber_von(unternehmen),  # Issue #604
        "bic":                     unternehmen.bic or "",
        "bank_name":               unternehmen.bank_name or "",
        "logo_pfad":               unternehmen.logo_pfad or "",
        "berufsbezeichnung":       unternehmen.berufsbezeichnung or "",
        "kammer_mitgliedschaft":   unternehmen.kammer_mitgliedschaft or "",
        "ist_kleinunternehmer":    unternehmen.ist_kleinunternehmer or False,
        "zahlungshinweis_aktiv":   unternehmen.zahlungshinweis_aktiv,
        "zahlungshinweis_text":    unternehmen.zahlungshinweis_text or "",
        "anrede_text":             unternehmen.anrede_text or "",
        "anrede_fallback":         unternehmen.anrede_fallback or "",
        "pdf_vorlage":             unternehmen.pdf_vorlage if unternehmen else 0,
        "pdf_positionsnummern":            bool(unternehmen.pdf_positionsnummern),
        "pdf_artikelnummer":            bool(unternehmen.pdf_artikelnummer),
        "pdf_positionsdatum":           bool(unternehmen.pdf_positionsdatum),
        "pdf_falzmarken":       bool(unternehmen.pdf_falzmarken),  # Issue #667
        "rabatt_spalte":        True,  # Issue #713
        "unterschrift_bild":       unternehmen.unterschrift_bild or "",
        "unterschrift_auf_rechnung": unternehmen.unterschrift_auf_rechnung or False,
        "qr_zahlung_aktiv":        unternehmen.qr_zahlung_aktiv or False,
        "einleitungstext":         unternehmen.einleitungstext or "",
        "schlusstext":             unternehmen.schlusstext or "",
        "einleitungstext_angebot":      unternehmen.einleitungstext_angebot or "",
        "schlusstext_angebot":          unternehmen.schlusstext_angebot or "",
        "einleitungstext_auftrag":      unternehmen.einleitungstext_auftrag or "",
        "schlusstext_auftrag":          unternehmen.schlusstext_auftrag or "",
        "einleitungstext_proforma":     unternehmen.einleitungstext_proforma or "",
        "schlusstext_proforma":         unternehmen.schlusstext_proforma or "",
        "einleitungstext_lieferschein": unternehmen.einleitungstext_lieferschein or "",
        "schlusstext_lieferschein":     unternehmen.schlusstext_lieferschein or "",
        "einleitungstext_abschlag": unternehmen.einleitungstext_abschlag or "",
        "schlusstext_abschlag":     unternehmen.schlusstext_abschlag or "",
    }

    try:
        pdf_bytes = generate_zugferd_pdf(rechnung, unt_dict, ist_netto=rechnung.eingabemodus == "netto")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ZUGFeRD-Generierung fehlgeschlagen: {e}")

    firma = (unternehmen.firmenname or "").replace("/", "-")
    dateiname = f"{firma}_Invoice {rechnung.rechnungsnummer or rechnung_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{dateiname}"'},
    )


def xrechnung_xml_fuer(rechnung: Rechnung, db: Session) -> tuple[bytes, str, Optional[str]]:
    """Issue #530: XRechnung-XML einer finalisierten Rechnung als (xml_bytes, dateiname,
    frischer_rel_pfad). Ist schon ein Original archiviert, kommt genau dieses zurück (GoBD:
    unverändert). Sonst wird erzeugt und die Datei geschrieben – frischer_rel_pfad ist dann
    gesetzt und wird vom Aufrufer erst nach erfolgreicher Ausgabe in der DB vermerkt (wie
    beim Original-PDF, Issue #410)."""
    if rechnung.import_quelle:
        raise HTTPException(409, "Extern erstellte bzw. importierte Rechnung – maßgeblich ist das Original.")
    if rechnung.typ != "ausgang" or rechnung.dokument_typ not in XRECHNUNG_DOKUMENTTYPEN:
        raise HTTPException(400, "XRechnung gibt es nur für Ausgangs- und Abschlagsrechnungen.")
    if rechnung.ist_entwurf:
        raise HTTPException(400, "Entwürfe können nicht als XRechnung ausgegeben werden – bitte erst finalisieren.")

    nr = (rechnung.rechnungsnummer or str(rechnung.id)).replace("/", "-").replace(" ", "_")
    dateiname = f"XRechnung_{nr}.xml"
    if rechnung.original_xml_pfad:
        original = APP_DATA_DIR / rechnung.original_xml_pfad
        if original.is_file():
            return original.read_bytes(), dateiname, None
    if rechnung.storniert:
        raise HTTPException(400, "Stornierte Rechnungen können nicht mehr als XRechnung ausgegeben werden.")

    if rechnung.absender_snapshot:
        try:
            unt_dict = json.loads(rechnung.absender_snapshot)
        except (json.JSONDecodeError, ValueError):
            unt_dict = {}
    else:
        u = db.query(Unternehmen).first()
        unt_dict = {c.name: getattr(u, c.name) for c in u.__table__.columns} if u else {}
    from utils.zugferd import generate_zugferd_xml, xrechnung_pflicht_fehler
    fehlend = xrechnung_pflicht_fehler(rechnung, unt_dict)
    if fehlend:
        raise HTTPException(422, "Für die XRechnung fehlt: " + ", ".join(fehlend) + ".")
    try:
        xml_bytes = generate_zugferd_xml(rechnung, unt_dict)
    except ValueError as e:
        raise HTTPException(422, str(e))

    ziel_dir = APP_DATA_DIR / "uploads" / "rechnungen"
    ziel_dir.mkdir(parents=True, exist_ok=True)
    datei = f"{nr}_{rechnung.id}.xml"
    (ziel_dir / datei).write_bytes(xml_bytes)
    return xml_bytes, dateiname, f"uploads/rechnungen/{datei}"


def vermerke_xrechnung_original(rechnung: Rechnung, rel_pfad: str) -> None:
    """Archiviertes XML-Original eintragen; erste Ausgabe zählt als „ausgegeben“."""
    rechnung.original_xml_pfad = rel_pfad
    if not rechnung.ausgegeben:
        rechnung.ausgegeben = True
    if not rechnung.ausgegeben_am:
        rechnung.ausgegeben_am = datetime.now()


@router.get("/{rechnung_id}/xrechnung")
def rechnung_als_xrechnung(rechnung_id: int, db: Session = Depends(get_db)):
    """Issue #530: reine XRechnung-XML (CII) zum Hochladen ins Rechnungsportal öffentlicher
    Auftraggeber. Download, keine Anzeige – daher attachment."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    xml_bytes, dateiname, frisch = xrechnung_xml_fuer(rechnung, db)
    if frisch:
        vermerke_xrechnung_original(rechnung, frisch)
        db.commit()
    return Response(
        content=xml_bytes,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{dateiname}"', "Cache-Control": "no-store"},
    )


# ---------------------------------------------------------------------------
# Issue #598: lesbare Ansicht von E-Rechnungen (XRechnung/ZUGFeRD-XML als PDF)
# ---------------------------------------------------------------------------

def einvoice_ansicht_antwort(daten: bytes, dateiname: str, quelle: str = "") -> Response:
    """PDF der lesbaren Ansicht – inline (openUrl → Anzeigefenster, CLAUDE.md)."""
    from utils.einvoice_ansicht import KeineEInvoice, ansicht_pdf
    try:
        pdf = ansicht_pdf(daten, quelle)
    except KeineEInvoice as e:
        raise HTTPException(422, str(e))
    name = re.sub(r"[^\w.\-]+", "_", dateiname) or "E-Rechnung"
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{name}_Ansicht.pdf"', "Cache-Control": "no-store"},
    )


@router.get("/{rechnung_id}/xrechnung/ansicht")
def eigene_einvoice_ansicht(rechnung_id: int, db: Session = Depends(get_db)):
    """Eigene Ausgangsrechnung: was steht in der E-Rechnung? Vorrang hat, was tatsächlich
    verschickt wurde (archivierte XRechnung, sonst die XML im Original-PDF); sonst der aktuelle
    Stand, ohne etwas zu archivieren."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.typ != "ausgang" or rechnung.import_quelle:
        raise HTTPException(400, "Die Ansicht gibt es nur für in RechnungsFee erstellte Ausgangsrechnungen.")
    nr = rechnung.rechnungsnummer or f"Entwurf_{rechnung.id}"
    for rel, quelle in ((rechnung.original_xml_pfad, "archivierte XRechnung (so versendet)"),
                        (rechnung.original_pdf_pfad, "aus dem versendeten PDF")):
        if rel and (APP_DATA_DIR / rel).is_file():
            daten = (APP_DATA_DIR / rel).read_bytes()
            if daten[:4] == b"%PDF":
                try:
                    return einvoice_ansicht_antwort(daten, nr, quelle)
                except HTTPException:
                    continue  # PDF ohne eingebettete XML (z. B. vor ZUGFeRD) → frisch erzeugen
            return einvoice_ansicht_antwort(daten, nr, quelle)
    if rechnung.absender_snapshot:
        try:
            unt_dict = json.loads(rechnung.absender_snapshot)
        except (json.JSONDecodeError, ValueError):
            unt_dict = {}
    else:
        u = db.query(Unternehmen).first()
        unt_dict = {c.name: getattr(u, c.name) for c in u.__table__.columns} if u else {}
    from utils.zugferd import generate_zugferd_xml
    try:
        xml_bytes = generate_zugferd_xml(rechnung, unt_dict)
    except Exception as e:  # noqa: BLE001 – Entwurf mit fehlenden Angaben
        raise HTTPException(422, f"Die E-Rechnung lässt sich noch nicht erzeugen: {e}")
    quelle = "Vorschau des Entwurfs" if rechnung.ist_entwurf else "aktueller Stand (noch nicht versendet)"
    return einvoice_ansicht_antwort(xml_bytes, nr, quelle)


def _pdf_hat_einvoice_xml(pdf_bytes: bytes) -> bool:
    from io import BytesIO
    from pypdf import PdfReader
    from utils.zugferd import _RESERVIERTE_XML_NAMEN
    try:
        namen = PdfReader(BytesIO(pdf_bytes)).attachments.keys()
    except Exception:  # noqa: BLE001 – beschädigte Datei zählt als „ohne XML“
        return False
    return any(n.lower() in _RESERVIERTE_XML_NAMEN for n in namen)


def zugferd_status(rechnung: Rechnung, db: Session) -> dict:
    """Issue #669: Enthält die PDF dieser Rechnung tatsächlich die E-Rechnung (XML)?

    Das Häkchen „ZUGFeRD ✓“ hing nur am Schalter beim Kunden, die PDF-Erzeugung fällt aber
    still auf eine normale PDF zurück, wenn Pflichtangaben fehlen, und ein bereits ohne XML
    archiviertes Original wird danach immer wieder ausgeliefert. Gleiche Bedingungen wie
    `rechnung_als_pdf` (kunde_zugferd), ohne etwas zu archivieren."""
    if (
        rechnung.typ != "ausgang" or rechnung.ist_entwurf or rechnung.import_quelle
        or (rechnung.dokument_typ or "Rechnung") not in XRECHNUNG_DOKUMENTTYPEN
        or rechnung.kunde is None or not rechnung.kunde.zugferd_aktiv
        or ist_oeffentlicher_auftraggeber(rechnung)
    ):
        return {"aktiv": False, "ok": False, "grund": None}

    if rechnung.original_pdf_pfad:
        pfad = APP_DATA_DIR / rechnung.original_pdf_pfad
        if pfad.is_file():
            if _pdf_hat_einvoice_xml(pfad.read_bytes()):
                return {"aktiv": True, "ok": True, "grund": None}
            return {"aktiv": True, "ok": False, "grund": (
                "Das Original dieser Rechnung wurde ohne E-Rechnung (XML) gespeichert. "
                "Jeder weitere Ausdruck und Download ist eine Kopie davon und enthält ebenfalls keine XML."
            )}

    from utils.zugferd import generate_zugferd_xml, zugferd_pflicht_fehlend
    if rechnung.absender_snapshot:
        try:
            unt_dict = json.loads(rechnung.absender_snapshot)
        except (json.JSONDecodeError, ValueError):
            unt_dict = {}
    else:
        u = db.query(Unternehmen).first()
        unt_dict = {c.name: getattr(u, c.name) for c in u.__table__.columns} if u else {}
    fehlend = zugferd_pflicht_fehlend(unt_dict)
    if fehlend:
        grund = "In den Unternehmensdaten fehlt: " + ", ".join(fehlend) + "."
        if rechnung.absender_snapshot:
            grund += (" Die Angaben sind mit dem Finalisieren dieser Rechnung festgeschrieben, "
                      "Nachtragen wirkt erst bei neuen Rechnungen.")
        return {"aktiv": True, "ok": False, "grund": grund}
    try:
        generate_zugferd_xml(rechnung, unt_dict)
    except Exception as e:  # noqa: BLE001 – Grund anzeigen statt still weglassen
        return {"aktiv": True, "ok": False, "grund": f"Die E-Rechnung lässt sich nicht erzeugen: {e}"}
    return {"aktiv": True, "ok": True, "grund": None}


@router.get("/{rechnung_id}/zugferd-status")
def get_zugferd_status(rechnung_id: int, db: Session = Depends(get_db)):
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    return zugferd_status(rechnung, db)


@router.get("/{rechnung_id}/beleg/ansicht")
def beleg_einvoice_ansicht(rechnung_id: int, db: Session = Depends(get_db)):
    """Angehängter Beleg (z. B. XRechnung eines Lieferanten) als lesbare Ansicht."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    beleg = db.query(Beleg).filter(Beleg.id == rechnung.beleg_id).first() if rechnung and rechnung.beleg_id else None
    if not beleg:
        raise HTTPException(status_code=404, detail="Kein Beleg vorhanden.")
    pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
    if not pfad.is_file():
        raise HTTPException(status_code=404, detail="Beleg-Datei nicht gefunden.")
    return einvoice_ansicht_antwort(pfad.read_bytes(), Path(beleg.original_name).stem, beleg.original_name)


@router.get("/temp/{token}/ansicht")
def temp_einvoice_ansicht(token: str):
    """Importdialog: hochgeladene Datei (XML oder ZUGFeRD-PDF) als lesbare Ansicht."""
    if not re.fullmatch(r"[0-9a-f\-]{36}", token):
        raise HTTPException(status_code=404)
    for ext in (".xml", ".pdf"):
        pfad = TEMP_DIR / f"{token}{ext}"
        if pfad.exists():
            return einvoice_ansicht_antwort(pfad.read_bytes(), "Import")
    raise HTTPException(status_code=404)


@router.delete("/{rechnung_id}", status_code=204)
def delete_rechnung(rechnung_id: int, db: Session = Depends(get_db)):
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    ist_proforma = rechnung.dokument_typ == "Proforma"
    ist_angebot  = rechnung.dokument_typ == "Angebot"

    if not rechnung.ist_entwurf and not ist_proforma and not ist_angebot:
        raise HTTPException(status_code=409, detail="Nur Entwürfe können gelöscht werden.")

    if ist_proforma and rechnung.rechnung_zu_proforma_id:
        raise HTTPException(status_code=409, detail="Proforma wurde bereits abgerechnet und kann nicht gelöscht werden.")

    if ist_angebot and (
        rechnung.rechnung_zu_angebot_id
        or rechnung.lieferschein_zu_angebot_id
        or rechnung.proforma_zu_angebot_id
        or rechnung.auftrag_zu_angebot_id
    ):
        raise HTTPException(status_code=409, detail="Angebot kann nicht gelöscht werden, da bereits Dokumente daraus erstellt wurden.")
    ist_auftrag = rechnung.dokument_typ == "Auftrag"
    if ist_auftrag and (
        rechnung.rechnung_zu_auftrag_id
        or rechnung.lieferschein_zu_auftrag_id
        or rechnung.proforma_zu_auftrag_id
    ):
        raise HTTPException(status_code=409, detail="Auftrag kann nicht gelöscht werden, da bereits Dokumente daraus erstellt wurden.")
    if (ist_angebot or ist_auftrag) and db.query(Rechnung.id).filter(
        Rechnung.abschlag_zu_dokument_id == rechnung_id
    ).first():
        raise HTTPException(  # Issue #597
            status_code=409,
            detail=f"{rechnung.dokument_typ} kann nicht gelöscht werden, da bereits Abschlagsrechnungen daraus erstellt wurden.",
        )
    # FK-Rückverweise zurücksetzen
    db.query(Rechnung).filter(Rechnung.lieferschein_zu_rechnung_id == rechnung_id).update(
        {"lieferschein_zu_rechnung_id": None}
    )
    db.query(Rechnung).filter(Rechnung.proforma_zu_angebot_id == rechnung_id).update(
        {"proforma_zu_angebot_id": None}
    )
    db.query(Rechnung).filter(Rechnung.auftrag_zu_angebot_id == rechnung_id).update(
        {"auftrag_zu_angebot_id": None}
    )
    # Issue #548: Ersatzrechnung (Entwurf) und Rechnung aus Angebot (Entwurf) - der Rückverweis
    # am Original/Angebot blockierte das Löschen (FOREIGN KEY constraint failed); danach ist
    # das Original wieder frei für eine neue Ersatzrechnung bzw. das Angebot für eine Rechnung
    db.query(Rechnung).filter(Rechnung.ersatzrechnung_id == rechnung_id).update(
        {"ersatzrechnung_id": None}
    )
    db.query(Rechnung).filter(Rechnung.rechnung_zu_angebot_id == rechnung_id).update(
        {"rechnung_zu_angebot_id": None}
    )
    # Issue #495: Lieferscheine aus Angebot/Auftrag sind jetzt Entwürfe und damit löschbar -
    # der Rückverweis am Angebot muss weg, sonst blockiert er das Angebot dauerhaft
    db.query(Rechnung).filter(Rechnung.lieferschein_zu_angebot_id == rechnung_id).update(
        {"lieferschein_zu_angebot_id": None}
    )
    _auftrag_ls = db.query(Rechnung).filter(
        Rechnung.lieferschein_zu_auftrag_id == rechnung_id,
        Rechnung.dokument_typ == "Auftrag",
    ).first()
    # Auftrag-Rückverweis bereinigen und Status zurücksetzen wenn keine Dokumente mehr
    _auftrag_ref = db.query(Rechnung).filter(
        Rechnung.proforma_zu_auftrag_id == rechnung_id,
        Rechnung.dokument_typ == "Auftrag",
    ).first()
    def _hat_aktive_vorlage(auftrag_id: int) -> bool:
        from database.models import Rechnungsvorlage as _RV
        return bool(db.query(_RV).filter(
            _RV.auftrag_id == auftrag_id, _RV.aktiv == True  # noqa: E712
        ).first())

    if _auftrag_ls:
        _auftrag_ls.lieferschein_zu_auftrag_id = None
        if not _auftrag_ls.rechnung_zu_auftrag_id and not _auftrag_ls.proforma_zu_auftrag_id:
            _auftrag_ls.auftrag_status = "laufend" if _hat_aktive_vorlage(_auftrag_ls.id) else "offen"
    if _auftrag_ref:
        _auftrag_ref.proforma_zu_auftrag_id = None
        if not _auftrag_ref.rechnung_zu_auftrag_id and not _auftrag_ref.lieferschein_zu_auftrag_id:
            _auftrag_ref.auftrag_status = "laufend" if _hat_aktive_vorlage(_auftrag_ref.id) else "offen"
    _auftrag_ref2 = db.query(Rechnung).filter(
        Rechnung.rechnung_zu_auftrag_id == rechnung_id,
        Rechnung.dokument_typ == "Auftrag",
    ).first()
    if _auftrag_ref2:
        _auftrag_ref2.rechnung_zu_auftrag_id = None
        if not _auftrag_ref2.proforma_zu_auftrag_id and not _auftrag_ref2.lieferschein_zu_auftrag_id:
            _auftrag_ref2.auftrag_status = "laufend" if _hat_aktive_vorlage(_auftrag_ref2.id) else "offen"
        elif _auftrag_ref2.auftrag_status == "rechnung_gestellt":
            _auftrag_ref2.auftrag_status = "laufend" if _hat_aktive_vorlage(_auftrag_ref2.id) else "in_bearbeitung"

    # Issue #419 Phase 2b: verrechnete Abschlagsrechnungen wieder freigeben, bevor der Entwurf
    # gelöscht wird - sonst verletzt das Löschen die FK-Referenz verrechnet_in_rechnung_id
    # (PRAGMA foreign_keys=ON) und endet in einem IntegrityError/500.
    verrechnete_abschlaege = db.query(Rechnung).filter(Rechnung.verrechnet_in_rechnung_id == rechnung_id).all()
    for abschlag in verrechnete_abschlaege:
        abschlag.verrechnet_in_rechnung_id = None
        db.query(Forderung).filter(
            Forderung.typ == "kundenguthaben",
            Forderung.rechnung_id == abschlag.id,
            Forderung.status == "ausgeglichen",
            Forderung.ausgleich_journal_id.is_(None),
        ).update({"status": "offen"})

    # Kein Datenmüll: angehängte Belege (Beleganhang + ZUGFeRD-Zusatzanhänge) und ein bereits
    # gespeichertes Original-PDF gehören nur zu diesem Dokument und werden mit entfernt - sofern
    # kein anderer Datensatz denselben Beleg verwendet.
    beleg_ids = {rechnung.beleg_id} | {a.beleg_id for a in rechnung.zugferd_anhaenge}
    beleg_ids.discard(None)
    original_pdf = rechnung.original_pdf_pfad

    db.delete(rechnung)
    db.flush()   # Rechnung + ZUGFeRD-Verknüpfungen weg, damit die Belege als unbenutzt erkannt werden
    zu_loeschende_dateien = [APP_DATA_DIR / original_pdf] if original_pdf else []
    for beleg_id in beleg_ids:
        zu_loeschende_dateien += _beleg_loeschen_wenn_unbenutzt(beleg_id, db)
    db.commit()
    _dateien_entfernen(zu_loeschende_dateien)


def _beleg_loeschen_wenn_unbenutzt(beleg_id: int, db: Session, basis: Path | None = None) -> list[Path]:
    """Löscht den Beleg-Datensatz, wenn ihn nichts mehr verwendet, und liefert seine Dateien
    (Original + PDF/A) zum anschließenden Entfernen. Wird er noch verwendet: leere Liste.
    basis: Verzeichnis, relativ zu dem beleg.dateiname gespeichert ist - Standard uploads/,
    Buchungsvorlagen legen ihre Belege abweichend relativ zu uploads/belege/ ab."""
    from database.models import (
        Buchungsvorlage, DokumentenPaketBeleg, JournalAnhang, KundeBeleg, Rechnungsvorlage, RechnungZugferdAnhang,
    )
    for modell in (Rechnung, Journaleintrag, JournalAnhang, RechnungZugferdAnhang, KundeBeleg,
                   DokumentenPaketBeleg, Rechnungsvorlage, Buchungsvorlage):
        if db.query(modell).filter(modell.beleg_id == beleg_id).first():
            return []
    beleg = db.query(Beleg).filter(Beleg.id == beleg_id).first()
    if not beleg:
        return []
    basis = basis or APP_DATA_DIR / "uploads"
    dateien = [basis / rel for rel in {beleg.dateiname, beleg.beleg_pdfa_pfad} if rel]
    db.delete(beleg)
    return dateien


def _dateien_entfernen(pfade: list[Path]) -> None:
    """Nach erfolgreichem Commit aufrufen - schlägt der Commit fehl, bleiben die Dateien erhalten."""
    for pfad in pfade:
        try:
            if pfad.is_file():
                pfad.unlink()
        except OSError:
            logging.getLogger(__name__).warning("Datei nicht entfernt: %s", pfad)


# ---------------------------------------------------------------------------
# Zahlungs-Endpunkte
# ---------------------------------------------------------------------------

def _verteile_nach_satz(
    gesamt_betrag: Decimal, satz_ratios: list[tuple[int, Decimal]], art: str,
) -> list[tuple[Decimal, Decimal, str | None, str | None]]:
    """Verteilt einen Gesamtbetrag anteilig auf USt-Satz-Gruppen (Restcent auf letzte Gruppe)."""
    ergebnis: list[tuple[Decimal, Decimal, str | None, str | None]] = []
    rest = gesamt_betrag
    for i, (satz, ratio) in enumerate(satz_ratios):
        satz_d = Decimal(str(satz))
        g_ust03, g_ust04 = _ust_konto(art, satz_d) if satz > 0 else (None, None)
        if i == len(satz_ratios) - 1:
            g_betrag = rest
        else:
            g_betrag = (gesamt_betrag * ratio).quantize(Decimal("0.01"), ROUND_HALF_UP)
            rest -= g_betrag
        ergebnis.append((satz_d, g_betrag, g_ust03, g_ust04))
    return ergebnis


def _erstelle_skonto_eintrag(
    db: Session,
    rechnung: "Rechnung",
    rechnung_id: int,
    datum: date,
    skonto_gruppen: list[tuple[Decimal, Decimal, str | None, str | None]],
    steuerbefreiung_grund: str | None,
    zahlung_art: str,
) -> None:
    """Erzeugt die Skonto-Journaleinträge (Erlösschmälerung / erhaltener Skonto), einen je USt-Satz-Gruppe.

    Bei Rechnungen mit gemischten USt-Sätzen (z.B. 7% + 19%) muss die Vorsteuer-/USt-Korrektur
    anteilig je Satz erfolgen statt mit einem einzigen (dominanten) Satz (Issue #295).
    """
    from database.models import Kategorie as _Kategorie
    skonto_art = "Ausgabe" if rechnung.typ == "ausgang" else "Einnahme"
    kat_name = "Gewährte Skonti" if rechnung.typ == "ausgang" else "Erhaltene Skonti"
    kat = db.query(_Kategorie).filter(_Kategorie.name == kat_name).first()
    # Ausgangsrechnung-Skonto mindert Umsatzsteuer (1776/3806), nicht Vorsteuer (1575/1406)
    ust_art_konto = "Einnahme" if rechnung.typ == "ausgang" else "Ausgabe"
    for ust_satz, skonto_betrag, _g_ust03, _g_ust04 in skonto_gruppen:
        if skonto_betrag == 0:
            continue
        sk_netto = (skonto_betrag * 100 / (100 + ust_satz)).quantize(Decimal("0.01"), ROUND_HALF_UP) if ust_satz > 0 else skonto_betrag
        sk_ust = (skonto_betrag - sk_netto).quantize(Decimal("0.01"), ROUND_HALF_UP) if ust_satz > 0 else Decimal("0.00")
        sk_konto_skr03, sk_konto_skr04 = _skonto_konto(rechnung.typ, ust_satz)
        sk_ust_skr03, sk_ust_skr04 = _ust_konto(ust_art_konto, ust_satz) if ust_satz > 0 else (None, None)
        sk_vorsteuerabzug = (rechnung.typ == "eingang" and ust_satz > 0)
        sk = Journaleintrag(
            datum=datum,
            belegnr=_naechste_belegnr_journal(db, datum),
            beschreibung=f"Skonto {rechnung.rechnungsnummer}",
            kategorie_id=kat.id if kat else None,
            konto_skr03=sk_konto_skr03,
            konto_skr04=sk_konto_skr04,
            konto_ust_skr03=sk_ust_skr03,
            konto_ust_skr04=sk_ust_skr04,
            zahlungsart="Skonto",
            art=skonto_art,
            netto_betrag=sk_netto,
            ust_satz=ust_satz,
            ust_betrag=sk_ust,
            vorsteuer_betrag=_berechne_vorsteuer(sk_ust, sk_vorsteuerabzug, kat),
            brutto_betrag=skonto_betrag,
            vorsteuerabzug=sk_vorsteuerabzug,
            steuerbefreiung_grund=steuerbefreiung_grund,
            rechnung_id=rechnung_id,
            gruppe_id=_kette_gruppe_id(rechnung, db),
            immutable=True,
        )
        sk.signatur = signatur_journaleintrag(sk)
        db.add(sk)


def _kette_gruppe_id(rechnung: "Rechnung", db: Session) -> int | None:
    """Ist diese Rechnung eine Ersatzrechnung (ersatz_fuer_rechnung_id gesetzt), wird die
    gruppe_id der letzten Buchung der Original-/Vorgaenger-Rechnung uebernommen. So bilden
    Original-Zahlung, Storno und Ersatzrechnungs-Zahlung eine gemeinsame Buchungsgruppe -
    auch dokumentuebergreifend (Issue #304). Bei Ketten aus mehreren Ersatzrechnungen reicht
    ein einzelner Schritt zurueck: die Vorgaenger-Rechnung hat ihre eigene gruppe_id bereits
    beim eigenen Bezahlen auf die gleiche Weise uebernommen, die Wurzel-gruppe_id wandert so
    transitiv durch die ganze Kette."""
    if not rechnung.ersatz_fuer_rechnung_id:
        return None
    letzter = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.rechnung_id == rechnung.ersatz_fuer_rechnung_id)
        .order_by(Journaleintrag.id.desc())
        .first()
    )
    if not letzter:
        return None
    return letzter.gruppe_id or letzter.id


AUSGANG_FESTE_KATEGORIE_FLAGS = (
    "steuerfrei_4", "ist_eu_lieferung", "ist_drittland_leistung", "ist_ausfuhrlieferung", "ist_reverse_charge",
    "ist_rc_inland",
)

# Issue #567: Erlös-Kategorien, die RechnungsFee selbst wählt (Steuersatz bzw. Steuerfall-Haken)
# oder die nicht aus einer Rechnung entstehen - als Positionskategorie würden sie mit dem
# falschen USt-Satz/Konto gebucht (z. B. „Innergemeinschaftliche Lieferungen“ mit 19 %).
# Gegenstück im Frontend: RechnungenPage.tsx AUSGANG_KATEGORIEN_NICHT_WAEHLBAR.
AUSGANG_KATEGORIEN_NICHT_WAEHLBAR = frozenset({
    "Betriebseinnahmen", "Betriebseinnahmen (7%)", "Betriebseinnahmen (0%)",
    "Betriebseinnahmen (Kleinunternehmer)", "Differenzbesteuerung (§25a)",
    "Innergemeinschaftliche Lieferungen", "Nicht steuerbare Auslandsumsätze (Drittland)",
    "Steuerfreie Ausfuhrlieferungen (Drittland)", RC_INLAND_KATEGORIE["name"],
    "Gewährte Skonti", "Umsatzsteuer-Erstattung FA", "Vorsteuererstattung FA",
})


def erloes_kategorie_waehlbar(kat: "Kategorie | None") -> bool:
    """Issue #567/#678: als Positionskategorie einer Ausgangsrechnung frei wählbar."""
    return bool(kat and kat.kontenart == "Erlös" and not kat.ust_sonderfall
                and kat.name not in AUSGANG_KATEGORIEN_NICHT_WAEHLBAR)


def artikel_kategorie_vorgabe(db: Session, ziel: "Rechnung", pos) -> int | None:
    """Issue #678: Positionskategorie beim Umwandeln in eine Ausgangsrechnung. Eine schon gewählte
    Kategorie bleibt, sonst die Erlös-Kategorie des Artikels - nicht bei Sonderfällen, in denen
    RechnungsFee die Kategorie selbst festlegt (ausgangs_positionskategorie_gesperrt)."""
    if pos.kategorie_id or not pos.artikel_id or ziel.typ != "ausgang":
        return pos.kategorie_id
    if pos.differenzbesteuerung or getattr(pos, "abschlag_rechnung_id", None):
        return None
    if any(getattr(ziel, f, False) for f in AUSGANG_FESTE_KATEGORIE_FLAGS):
        return None
    artikel = db.get(Artikel, pos.artikel_id)
    if not artikel or not artikel.erloes_kategorie_id:
        return None
    kat = db.get(Kategorie, artikel.erloes_kategorie_id)
    return kat.id if erloes_kategorie_waehlbar(kat) else None


def ausgangs_positionskategorie_gesperrt(rechnung: "Rechnung") -> bool:
    """Issue #567: Ausgangsrechnungen, deren Erlös-Kategorie fachlich festgelegt ist (§ 4 UStG,
    ig. Lieferung, Drittland, Ausfuhr, § 3a-Leistung, § 25a, verrechnete Abschläge), nehmen
    keine selbst gewählte Positionskategorie an - dort entscheidet weiter _erloes_kategorie()
    bzw. die §25a-Gruppierung, sonst landeten diese Umsätze in falschen UStVA-/EÜR-Zeilen."""
    if any(getattr(rechnung, f, False) for f in AUSGANG_FESTE_KATEGORIE_FLAGS):
        return True
    return any(p.differenzbesteuerung or p.abschlag_rechnung_id for p in rechnung.positionen)


def ausgangs_positionskategorien_aktiv(rechnung: "Rechnung") -> bool:
    """True, wenn eine Ausgangsrechnung mindestens eine Position mit selbst gewählter
    Erlös-Kategorie hat und kein Sonderfall die Kategorie festlegt (Issue #567)."""
    if rechnung.typ != "ausgang" or not rechnung.positionen:
        return False
    if ausgangs_positionskategorie_gesperrt(rechnung):
        return False
    return any(p.kategorie_id for p in rechnung.positionen)


def _pruefe_rechnungsnummer_frei(
    typ: str, rechnungsnummer: str, db: Session, ausser_id: Optional[int] = None,
) -> None:
    """Issue #554: Eine von Hand eingegebene Nummer darf nicht schon vergeben sein
    (je Richtung ausgang/eingang, wie bei der Dubletten-Bereinigung in Migration 166)."""
    q = db.query(Rechnung.id).filter(
        Rechnung.typ == typ, Rechnung.rechnungsnummer == rechnungsnummer,
    )
    if ausser_id is not None:
        q = q.filter(Rechnung.id != ausser_id)
    if q.first():
        raise HTTPException(
            status_code=409,
            detail=f"Die Nummer {rechnungsnummer} ist bereits vergeben. Bitte wähle eine andere Nummer.",
        )


def _pruefe_ausgangs_positionskategorien(rechnung: "Rechnung", db: Session) -> None:
    """Issue #567: Positionskategorien einer Ausgangsrechnung nach dem Speichern prüfen.
    Nur Erlös-Kategorien (ohne USt-Sonderfall) sind zulässig; bei einem Sonderfall
    (ausgangs_positionskategorie_gesperrt) werden gesetzte Kategorien entfernt, damit
    Gutschrift, Storno und Forderungsausfall nicht mit einer veralteten Auswahl rechnen."""
    if rechnung.typ != "ausgang":
        return
    positionen = [p for p in rechnung.positionen if p.kategorie_id]
    if not positionen:
        return
    if ausgangs_positionskategorie_gesperrt(rechnung):
        for p in positionen:
            p.kategorie_id = None
        db.flush()
        return
    ids = {p.kategorie_id for p in positionen}
    kats = {k.id: k for k in db.query(Kategorie).filter(Kategorie.id.in_(ids)).all()}
    for kid in ids:
        k = kats.get(kid)
        if k is None:
            raise HTTPException(status_code=404, detail="Kategorie nicht gefunden.")
        if k.kontenart != "Erlös" or k.ust_sonderfall:
            raise HTTPException(
                status_code=422,
                detail=f"Kategorie „{k.name}“ passt nicht zu einer Ausgangsrechnung – bitte eine Erlös-Kategorie wählen.",
            )
        if k.name in AUSGANG_KATEGORIEN_NICHT_WAEHLBAR:
            raise HTTPException(
                status_code=422,
                detail=f"Die Kategorie „{k.name}“ legt RechnungsFee selbst fest – bitte „automatisch“ lassen "
                       "(bei ig. Lieferung, Drittland oder Ausfuhr den Haken an der Rechnung setzen).",
            )


def _gebucht_je_kategorie_gruppe(
    db: Session, rechnung: "Rechnung", ist_kleinunternehmer: bool,
) -> dict[tuple, Decimal]:
    """Issue #567-Folgefund: bereits gebuchte Zahlungen je Gruppe (satz, False, kategorie_id) –
    Storno-Gegenbuchungen tragen dieselbe rechnung_id und heben sich dadurch auf. Skonto- und
    Mahngebühr-Buchungen laufen auf eigenen Kategorien und zählen hier nicht mit."""
    gebucht: dict[tuple, Decimal] = {}
    for e in db.query(Journaleintrag).filter(
        Journaleintrag.rechnung_id == rechnung.id, Journaleintrag.art == "Einnahme",
    ):
        s = 0 if ist_kleinunternehmer else int(e.ust_satz or 0)
        key = (s, False, e.kategorie_id)
        gebucht[key] = gebucht.get(key, Decimal("0")) + (e.brutto_betrag or Decimal("0"))
    return gebucht


def _kategorie_buchungsgruppen(
    db: Session, rechnung: "Rechnung", ist_kleinunternehmer: bool, nach_offenem: bool = False,
):
    """Issue #567: Buchungsgruppen je (USt-Satz, Kategorie) für Ausgangsrechnungen mit eigenen
    Positionskategorien. Positionen ohne Kategorie bekommen die automatische Erlös-Kategorie
    (_erloes_kategorie(), bei Kleinunternehmern „Betriebseinnahmen (Kleinunternehmer)“).
    Kleinunternehmer buchen wie bisher immer mit 0 % (§ 19 UStG, Issue #397).

    Rückgabe im Format von _ausgangs_buchungsgruppen() mit ist_gemischt=True, damit beide
    Buchungswege (Zahlung erfassen, Bank-Import) jede Gruppe mit ihrer Kategorie buchen.
    Schlüssel: (satz, False, kategorie_id)."""
    std_id, std_kat = _erloes_kategorie(db, rechnung)
    gruppen_kategorie: dict[tuple, tuple[int | None, "Kategorie | None"]] = {}
    gruppen_brutto: dict[tuple, Decimal] = {}
    for pos in rechnung.positionen:
        s = 0 if ist_kleinunternehmer else int(pos.ust_satz)
        kat_id = pos.kategorie_id or std_id
        key = (s, False, kat_id)
        if key not in gruppen_kategorie:
            if kat_id == std_id:
                gruppen_kategorie[key] = (std_id, std_kat)
            else:
                k = db.query(Kategorie).filter(Kategorie.id == kat_id).first()
                gruppen_kategorie[key] = (kat_id, k)
        gruppen_brutto[key] = gruppen_brutto.get(key, Decimal("0")) + (pos.brutto or Decimal("0"))

    # Gruppen ohne Betrag (z. B. Position + gleich hohe Minusposition) erzeugen keine 0-€-Buchung
    gruppen_brutto = {k: v for k, v in gruppen_brutto.items() if v != 0} or gruppen_brutto
    gruppen_keys = sorted(gruppen_brutto, key=lambda k: (k[0], k[2] or 0))
    satz_summen: dict[int, Decimal] = {}
    for k, v in gruppen_brutto.items():
        satz_summen[k[0]] = satz_summen.get(k[0], Decimal("0")) + v
    ust_satz = Decimal(str(max(satz_summen, key=lambda s: satz_summen[s])))

    # Issue #567-Folgefund (Markus): eine weitere Teilzahlung wird nach dem noch OFFENEN Betrag
    # je Kategorie verteilt, nicht erneut nach dem Rechnungsanteil - sonst bekommt eine bereits
    # voll bezahlte Kategorie wieder einen Anteil und der anderen fehlt er. Nur bei rein
    # positiven Gruppen (Gruppen mit Minusbetrag, z. B. verrechnete Abschläge, behalten die
    # bisherige Verteilung).
    anteile = gruppen_brutto
    if nach_offenem and all(v > 0 for v in gruppen_brutto.values()):
        gebucht = _gebucht_je_kategorie_gruppe(db, rechnung, ist_kleinunternehmer)
        offen = {k: max(v - gebucht.get(k, Decimal("0")), Decimal("0")) for k, v in gruppen_brutto.items()}
        if sum(offen.values()) > 0:
            anteile = offen
    gesamt = sum(anteile.values()) or Decimal("1")
    satz_ratios = [(k[0], anteile[k] / gesamt) for k in gruppen_keys]
    return satz_ratios, ust_satz, True, gruppen_keys, gruppen_kategorie, {}, gruppen_brutto


def _satz_ratios_je_satz(satz_ratios: list[tuple[int, Decimal]]) -> list[tuple[int, Decimal]]:
    """Fasst Anteile mit gleichem USt-Satz zusammen (Issue #567: mehrere Kategorie-Gruppen
    mit demselben Satz) - für Skonto und Abschlagsabzug, die nur je Satz gebucht werden."""
    je_satz: dict[int, Decimal] = {}
    for s, r in satz_ratios:
        je_satz[s] = je_satz.get(s, Decimal("0")) + r
    return sorted(je_satz.items())


def _ausgangs_buchungsgruppen(
    db: Session, rechnung: "Rechnung", ist_kleinunternehmer: bool, nach_offenem: bool = False,
) -> tuple[
    list[tuple[int, Decimal]], Decimal, bool, list[tuple[int, bool]],
    dict[tuple[int, bool], tuple[int | None, "Kategorie | None"]],
    dict[tuple[int, bool], Decimal], dict[tuple[int, bool], Decimal],
]:
    """Ermittelt fuer eine Ausgangsrechnung die USt-Satz-Buchungsgruppen (satz_ratios) sowie,
    bei gemischten Rechnungen (§25a-Position(en) UND reguläre Position(en) auf derselben
    Rechnung, z.B. gebrauchter Artikel + Neuware + Dienstleistung), pro Gruppe die passende
    Kategorie und §25a-Marge - damit beide Anteile nie vermischt werden, auch wenn sie
    zufaellig denselben nominalen Steuersatz haben (Issue #305).

    Gemeinsam genutzt von zahlung_bar_erstellen() und bank_import._buche_pfad_a(), damit
    beide Buchungswege exakt dieselbe Kategorie-/Margen-Logik verwenden.

    Rueckgabe: (satz_ratios, dominanter_ust_satz, ist_gemischt, gruppen_keys,
    gruppen_kategorie, gruppen_marge, gruppen_brutto) - die letzten vier Werte sind bei
    ist_gemischt=False leer; der Aufrufer ermittelt dann die (einzige) Kategorie selbst
    (z.B. ueber _erloes_kategorie()), wie vor Einfuehrung dieser Funktion.
    """
    # Issue #567: eigene Erlös-Kategorie je Position (z. B. Übungsleiter-Einnahmen neben
    # normalen Leistungen) - eigener Gruppierungsweg, alle anderen Rechnungen laufen
    # unverändert durch den Code darunter.
    if ausgangs_positionskategorien_aktiv(rechnung):
        return _kategorie_buchungsgruppen(db, rechnung, ist_kleinunternehmer, nach_offenem)

    satz_ratios: list[tuple[int, Decimal]] = [(0, Decimal("1"))]
    gruppen_keys: list[tuple[int, bool]] = []
    gruppen_kategorie: dict[tuple[int, bool], tuple[int | None, "Kategorie | None"]] = {}
    gruppen_marge: dict[tuple[int, bool], Decimal] = {}
    gruppen_brutto_mixed: dict[tuple[int, bool], Decimal] = {}
    ust_satz = Decimal("0")

    # trotz des Funktionsnamens auch von Eingangsrechnungs-Zahlungen genutzt (siehe Docstring) -
    # §19 UStG zwingt nur die eigenen Ausgangsrechnungen auf 0% (Issue #397); bei einer
    # Eingangsrechnung ist der reale Lieferanten-USt-Satz weiterhin relevant fuer die
    # Netto/USt-Aufteilung der Zahlungsbuchung (nur der Vorsteuerabzug bleibt gesperrt).
    if (ist_kleinunternehmer and rechnung.typ == "ausgang") or not rechnung.positionen:
        return satz_ratios, ust_satz, False, gruppen_keys, gruppen_kategorie, gruppen_marge, gruppen_brutto_mixed

    hat_25a = any(pos.differenzbesteuerung for pos in rechnung.positionen)
    hat_normal = any(not pos.differenzbesteuerung for pos in rechnung.positionen)

    if hat_25a and hat_normal:
        kat_25a_obj = db.query(Kategorie).filter(
            Kategorie.name == "Differenzbesteuerung (§25a)", Kategorie.aktiv == True
        ).first()
        for pos in rechnung.positionen:
            if pos.differenzbesteuerung:
                if pos.ust_satz_25a:
                    s = int(pos.ust_satz_25a)
                else:
                    s = 19
                    if pos.artikel_id:
                        from database.models import Artikel as _ArtM
                        _agm = db.query(_ArtM).filter(_ArtM.id == pos.artikel_id).first()
                        if _agm and _agm.vk_netto and _agm.vk_netto > 0 and _agm.vk_brutto:
                            _ratiom = _agm.vk_brutto / _agm.vk_netto
                            if abs(_ratiom - Decimal("1.07")) < Decimal("0.015"):
                                s = 7
                key = (s, True)
                gruppen_kategorie[key] = (kat_25a_obj.id if kat_25a_obj else None, kat_25a_obj)
                _ek = pos.ek_netto_25a
                if _ek is None and pos.artikel_id:
                    from database.models import Artikel as _ArtM2
                    _agm2 = db.query(_ArtM2).filter(_ArtM2.id == pos.artikel_id).first()
                    _ek = _agm2.ek_netto if _agm2 else None
                if _ek is not None:
                    # pos.brutto ist bereits die Positionssumme (inkl. Menge, Issue #332) - _ek ist
                    # der Einkaufspreis pro Stück und muss dafür erst mit der Menge multipliziert werden.
                    gruppen_marge[key] = gruppen_marge.get(key, Decimal("0")) + (pos.brutto - _ek * pos.menge)
            else:
                s = int(pos.ust_satz)
                key = (s, False)
                if key not in gruppen_kategorie:
                    namen = {19: "Betriebseinnahmen", 7: "Betriebseinnahmen (7%)", 0: "Betriebseinnahmen (0%)"}
                    name = namen.get(s, "Betriebseinnahmen")
                    kat_n = db.query(Kategorie).filter(Kategorie.name == name, Kategorie.aktiv == True).first()
                    gruppen_kategorie[key] = (kat_n.id if kat_n else None, kat_n)
            gruppen_brutto_mixed[key] = gruppen_brutto_mixed.get(key, Decimal("0")) + pos.brutto

        dom_key = max(gruppen_brutto_mixed, key=lambda k: gruppen_brutto_mixed[k])
        ust_satz = Decimal(str(dom_key[0]))
        gesamt_pos_brutto = sum(gruppen_brutto_mixed.values())
        gruppen_keys = sorted(gruppen_brutto_mixed.keys())
        satz_ratios = [(k[0], gruppen_brutto_mixed[k] / gesamt_pos_brutto) for k in gruppen_keys]
        return satz_ratios, ust_satz, True, gruppen_keys, gruppen_kategorie, gruppen_marge, gruppen_brutto_mixed

    # Nicht gemischt (rein §25a oder rein regulaer): eine gemeinsame Satz-Gruppierung.
    gruppen_brutto: dict[int, Decimal] = {}
    for pos in rechnung.positionen:
        if pos.differenzbesteuerung:
            if pos.ust_satz_25a:
                s = int(pos.ust_satz_25a)
            else:
                # Fallback für Positionen ohne ust_satz_25a: aus Artikel ableiten
                s = 19
                if pos.artikel_id:
                    from database.models import Artikel as _ArtG
                    _ag = db.query(_ArtG).filter(_ArtG.id == pos.artikel_id).first()
                    if _ag and _ag.vk_netto and _ag.vk_netto > 0 and _ag.vk_brutto:
                        _ratio = _ag.vk_brutto / _ag.vk_netto
                        if abs(_ratio - Decimal("1.07")) < Decimal("0.015"):
                            s = 7
        else:
            s = int(pos.ust_satz)
        gruppen_brutto[s] = gruppen_brutto.get(s, Decimal("0")) + pos.brutto
    dom_satz = max(gruppen_brutto, key=lambda s: gruppen_brutto[s])
    ust_satz = Decimal(str(dom_satz))
    gesamt_pos_brutto = sum(gruppen_brutto.values())
    satz_ratios = [(s, gruppen_brutto[s] / gesamt_pos_brutto) for s in sorted(gruppen_brutto)]
    # Issue #622: wie #567 eine weitere Teilzahlung nach dem noch OFFENEN Betrag je Satz verteilen -
    # nach einer selbst gewählten Aufteilung bekäme ein bereits bezahlter Satz sonst erneut einen
    # Anteil. Bei rein automatisch gebuchten Zahlungen ist das (bis auf Rundungscent) dasselbe.
    if (nach_offenem and rechnung.typ == "ausgang" and len(gruppen_brutto) > 1
            and not hat_25a and all(v > 0 for v in gruppen_brutto.values())):
        gebucht = _gebucht_je_satz(db, rechnung)
        offen = {s: max(v - gebucht.get(s, Decimal("0")), Decimal("0")) for s, v in gruppen_brutto.items()}
        if sum(offen.values()) > 0:
            gesamt_offen = sum(offen.values())
            satz_ratios = [(s, offen[s] / gesamt_offen) for s in sorted(gruppen_brutto)]
    return satz_ratios, ust_satz, False, gruppen_keys, gruppen_kategorie, gruppen_marge, gruppen_brutto_mixed


def _gebucht_je_satz(db: Session, rechnung: "Rechnung") -> dict[int, Decimal]:
    """Issue #622: bereits gebuchte Zahlungen einer Ausgangsrechnung je USt-Satz auf ihrer
    Erlös-Kategorie (Skonto und Mahngebühren laufen auf eigenen Kategorien und zählen nicht mit,
    Stornos heben sich über dieselbe rechnung_id auf)."""
    std_id, _ = _erloes_kategorie(db, rechnung)
    gebucht: dict[int, Decimal] = {}
    for e in db.query(Journaleintrag).filter(
        Journaleintrag.rechnung_id == rechnung.id, Journaleintrag.art == "Einnahme",
        Journaleintrag.kategorie_id == std_id,
    ):
        s = int(e.ust_satz or 0)
        gebucht[s] = gebucht.get(s, Decimal("0")) + (e.brutto_betrag or Decimal("0"))
    return gebucht


def _bezahlte_betraege_je_satz(db: Session, abschlag: "Rechnung") -> list[tuple[Decimal, Decimal]]:
    """Issue #419 Phase 2b: verteilt den TATSÄCHLICH GEZAHLTEN Betrag einer Abschlagsrechnung
    (nicht ihren Rechnungsbetrag) anteilig auf ihre USt-Sätze - Grundlage für den Abzug in der
    Schlussrechnung. Deckt Unter- UND Überzahlung einheitlich ab, indem die bereits bestehenden
    Bausteine der Zahlungsbuchung wiederverwendet werden (keine neue Berechnungslogik).

    Rückgabe: Liste (ust_satz, brutto_betrag) je Satz-Gruppe mit brutto_betrag != 0 - eine
    komplett unbezahlte Abschlagsrechnung liefert eine leere Liste.

    WICHTIG: rechnung.bezahlt_betrag wird beim Buchen bewusst auf brutto_gesamt gekappt - der
    Überschuss bei einer Überzahlung fließt NICHT dort ein, sondern ausschließlich in eine
    separate Forderung(typ="kundenguthaben"). Ohne diese explizit dazuzurechnen, würde eine
    Überzahlung hier unsichtbar bleiben."""
    unternehmen = db.query(Unternehmen).first()
    ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    offenes_guthaben = db.query(func.sum(Forderung.betrag)).filter(
        Forderung.typ == "kundenguthaben",
        Forderung.rechnung_id == abschlag.id,
        Forderung.status == "offen",
    ).scalar() or Decimal("0")
    gesamt_gezahlt = (abschlag.bezahlt_betrag or Decimal("0")) + offenes_guthaben
    satz_ratios, _, _, _, _, _, _ = _ausgangs_buchungsgruppen(db, abschlag, ist_ku)
    if ausgangs_positionskategorien_aktiv(abschlag):
        satz_ratios = _satz_ratios_je_satz(satz_ratios)
    verteilung = _verteile_nach_satz(gesamt_gezahlt, satz_ratios, "Einnahme")
    return [(satz, betrag) for satz, betrag, _ust03, _ust04 in verteilung if betrag != 0]


def _zahlungsgruppen(
    db: Session, rechnung: "Rechnung", betrag: Decimal,
) -> Optional[list[tuple[ZahlungsGruppe, tuple[Decimal, Decimal, str | None, str | None]]]]:
    """Issue #622: Buchungsgruppen einer Ausgangsrechnung für die eigene Aufteilung einer Zahlung,
    in derselben Reihenfolge wie die automatische Verteilung in zahlung_bar_erstellen() (dort
    ust_gruppen). Je Gruppe: offener Betrag und Vorschlag (= automatische Verteilung von betrag).

    None, wenn es nichts aufzuteilen gibt oder die Aufteilung bewusst automatisch bleibt: nur eine
    Gruppe, Erstattung/Gutschrift, §25a gemischt mit regulären Positionen (Marge je Gruppe) oder
    Gruppen mit Minusbetrag (z. B. verrechnete Abschläge)."""
    if rechnung.typ != "ausgang" or rechnung.dokument_typ == "Gutschrift" or rechnung.brutto_gesamt <= 0:
        return None
    unternehmen = db.query(Unternehmen).first()
    ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    satz_ratios, _, ist_gemischt, gruppen_keys, gruppen_kategorie, _, gruppen_brutto = (
        _ausgangs_buchungsgruppen(db, rechnung, ist_ku, nach_offenem=True)
    )
    if len(satz_ratios) < 2:
        return None
    pos_kat = ausgangs_positionskategorien_aktiv(rechnung)
    if (ist_gemischt and not pos_kat) or any(p.differenzbesteuerung for p in rechnung.positionen):
        return None  # §25a: Marge je Gruppe, bleibt automatisch
    verteilung = _verteile_nach_satz(betrag, satz_ratios, "Einnahme")

    if pos_kat:
        if any(v <= 0 for v in gruppen_brutto.values()):
            return None
        gebucht = _gebucht_je_kategorie_gruppe(db, rechnung, ist_ku)
        ergebnis = []
        for key, g in zip(gruppen_keys, verteilung):
            kat = gruppen_kategorie.get(key, (None, None))[1]
            name = kat.name if kat else "Ohne Kategorie"
            brutto = gruppen_brutto[key]
            ergebnis.append((ZahlungsGruppe(
                schluessel=f"{key[0]}|{key[2] or ''}", bezeichnung=f"{name} ({key[0]} %)", ust_satz=key[0],
                brutto=brutto, offen=max(brutto - gebucht.get(key, Decimal("0")), Decimal("0")),
                vorschlag=g[1],
            ), g))
        return ergebnis

    # Nur USt-Sätze (eine Erlös-Kategorie)
    brutto_je_satz: dict[int, Decimal] = {}
    for pos in rechnung.positionen:
        s = int(pos.ust_satz)
        brutto_je_satz[s] = brutto_je_satz.get(s, Decimal("0")) + (pos.brutto or Decimal("0"))
    if any(v <= 0 for v in brutto_je_satz.values()):
        return None
    gebucht_je_satz = _gebucht_je_satz(db, rechnung)
    ergebnis = []
    for g in verteilung:
        s = int(g[0])
        brutto = brutto_je_satz.get(s, Decimal("0"))
        ergebnis.append((ZahlungsGruppe(
            schluessel=f"{s}|", bezeichnung=f"{s} % USt", ust_satz=s, brutto=brutto,
            offen=max(brutto - gebucht_je_satz.get(s, Decimal("0")), Decimal("0")), vorschlag=g[1],
        ), g))
    return ergebnis


def _eigene_aufteilung(
    db: Session, rechnung: "Rechnung", betrag: Decimal, aufteilung: list,
) -> list[tuple[Decimal, Decimal, str | None, str | None]]:
    """Issue #622: ust_gruppen aus der im Dialog gewählten Aufteilung - gleiche Reihenfolge und
    Konten wie die automatische Verteilung, nur die Beträge kommen vom Nutzer. Je Gruppe höchstens
    ihr offener Betrag, Summe = Zahlungsbetrag (bei Überzahlung der auf den Restbetrag gekappte)."""
    gruppen = _zahlungsgruppen(db, rechnung, betrag)
    if not gruppen:
        raise HTTPException(status_code=422, detail="Für diese Rechnung lässt sich die Zahlung nicht selbst aufteilen.")
    wunsch: dict[str, Decimal] = {}
    for a in aufteilung:
        wunsch[a.schluessel] = wunsch.get(a.schluessel, Decimal("0")) + a.betrag.quantize(Decimal("0.01"), ROUND_HALF_UP)
    bekannt = {g.schluessel for g, _ in gruppen}
    unbekannt = set(wunsch) - bekannt
    if unbekannt:
        raise HTTPException(status_code=422, detail="Die Aufteilung passt nicht mehr zur Rechnung. Bitte öffne den Dialog neu.")
    summe = sum(wunsch.values(), Decimal("0"))
    if summe != betrag.quantize(Decimal("0.01"), ROUND_HALF_UP):
        raise HTTPException(
            status_code=422,
            detail=f"Die Aufteilung ({summe:.2f} €) ergibt nicht den Zahlungsbetrag ({betrag:.2f} €).",
        )
    ergebnis = []
    for g, (satz, _vorschlag, ust03, ust04) in gruppen:
        b = wunsch.get(g.schluessel, Decimal("0"))
        if b > g.offen + Decimal("0.005"):
            raise HTTPException(
                status_code=422,
                detail=f"{g.bezeichnung}: {b:.2f} € ist mehr als dort noch offen ist ({g.offen:.2f} €).",
            )
        ergebnis.append((satz, b, ust03, ust04))
    return ergebnis


@router.get("/{rechnung_id}/zahlung-aufteilung", response_model=list[ZahlungsGruppe])
def zahlung_aufteilung(rechnung_id: int, betrag: Optional[Decimal] = None, db: Session = Depends(get_db)):
    """Issue #622: Gruppen und Vorschlag für die Aufteilung einer Zahlung im Dialog „Zahlung
    kassieren“. Leere Liste = keine eigene Aufteilung möglich (der Dialog blendet sie dann aus)."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    restbetrag = rechnung.brutto_gesamt - rechnung.bezahlt_betrag
    if betrag is None or betrag > restbetrag:
        betrag = restbetrag
    if betrag <= 0:
        return []
    gruppen = _zahlungsgruppen(db, rechnung, betrag.quantize(Decimal("0.01"), ROUND_HALF_UP))
    return [g for g, _ in gruppen] if gruppen else []


@router.post("/{rechnung_id}/zahlung-bar", response_model=BarZahlungResult, status_code=201)
def zahlung_bar_erstellen(rechnung_id: int, data: BarZahlungCreate, db: Session = Depends(get_db)):
    """
    Erstellt eine Journalbuchung für eine Bar-/Kartenzahlung und verknüpft sie mit der Rechnung.
    Bei Eingangsrechnung → Ausgabe, bei Ausgangsrechnung → Einnahme.
    """
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Entwürfe können nicht kassiert werden. Bitte zuerst finalisieren.")
    # Issue #670: gewähltes Zahlungskonto für alle Buchungen dieser Zahlung (auch Mahngebühr/Guthaben)
    zahlung_konto_id = zahlungskonto_pruefen(db, data.zahlungsart, data.konto_id)
    if rechnung.verrechnet_in_rechnung_id:
        raise HTTPException(
            status_code=409,
            detail="Diese Abschlagsrechnung ist bereits in einer Schlussrechnung verrechnet - eine weitere Zahlung würde dort nicht mehr berücksichtigt. Bitte storniere/bearbeite stattdessen die Schlussrechnung.",
        )

    ist_gutschrift = getattr(rechnung, "dokument_typ", "Rechnung") == "Gutschrift"
    # Issue #470: „Privat bezahlt“ nur für die Zahlung einer Eingangsrechnung (Betriebsausgabe aus
    # privaten Mitteln = Einlage), nicht für Ausgangsrechnungen oder Erstattungen
    if data.zahlungsart == "Privat" and (rechnung.typ != "eingang" or ist_gutschrift or rechnung.brutto_gesamt < 0):
        raise HTTPException(status_code=422, detail="„Privat bezahlt“ gibt es nur beim Bezahlen einer Eingangsrechnung.")
    # Issue #419 Phase 2b: eine Schlussrechnung kann durch Abschlags-Verrechnung einen
    # negativen Gesamtbetrag haben (Kunde hat de facto ein Guthaben) - fachlich dieselbe
    # Erstattungs-Situation wie eine Gutschrift (Geld fließt an den Kunden zurück statt
    # eingenommen zu werden), nur mit dokument_typ="Rechnung". Nutzt denselben, bereits
    # bestehenden Erstattungs-Pfad (Kassenstand-Prüfung, positionsweise Verrechnung).
    ist_erstattung = ist_gutschrift or rechnung.brutto_gesamt < 0
    restbetrag = rechnung.brutto_gesamt - rechnung.bezahlt_betrag

    # Normalerweise blockiert eine bereits vollständig bezahlte Rechnung jede weitere Buchung -
    # Ausnahme: die Rechnung selbst ist beglichen, aber aus einer Mahnung dieser (Ausgangs-)
    # Rechnung ist noch Mahngebühr/Verzugszinsen offen. Der Dialog bleibt dann nutzbar, bucht
    # aber ausschließlich gegen die offene Gebühr/Zinsen (kein Rechnungsanteil mehr, restbetrag
    # ist ja bereits 0) - schließt die zuvor dokumentierte Lücke "Rechnung bezahlt, Gebühr nicht
    # separat nachbuchbar".
    offene_mg_bei_bezahlter_rechnung = Decimal("0")
    if abs(restbetrag) <= Decimal("0.004") and not ist_erstattung and rechnung.typ == "ausgang":
        offene_mg_bei_bezahlter_rechnung = offene_mahngebuehr_summe(db, rechnung_id)
    if abs(restbetrag) <= Decimal("0.004") and offene_mg_bei_bezahlter_rechnung <= Decimal("0.004"):
        raise HTTPException(status_code=409, detail="Rechnung ist bereits vollständig bezahlt/verbucht.")

    # -----------------------------------------------------------------------
    # Betrag-Validierung (getrennt je Pfad)
    # -----------------------------------------------------------------------
    betrag_neg: Decimal = Decimal("0")  # nur für Gutschrift-Pfad
    betrag: Decimal = Decimal("0")      # nur für Normal-Pfad
    # Überschuss-Aufteilung (nur Normal-Pfad, siehe Validierung unten) - hier initialisiert,
    # damit alle Response-Pfade (auch Split) typsicher darauf zugreifen können.
    mahngebuehr_ueberschuss: Decimal = Decimal("0")
    kundenguthaben_ueberschuss: Decimal = Decimal("0")

    if ist_erstattung:
        # Frontend schickt positiven Betrag → Backend negiert für EÜR-korrekte Erlösminderung
        betrag_abs = (data.betrag if data.betrag is not None else abs(restbetrag)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if betrag_abs > abs(restbetrag) + Decimal("0.01"):
            raise HTTPException(status_code=422,
                detail=f"Betrag ({betrag_abs}) übersteigt den Restbetrag ({abs(restbetrag)}).")
        betrag_neg = -betrag_abs

        # Barkassen-Prüfung nur für Kundengutschrift (typ=="ausgang"): eine Bar-Erstattung an
        # den Kunden REDUZIERT den Kassenstand, muss also gedeckt sein. Bei einer Lieferanten-
        # gutschrift (typ=="eingang", Issue #364) ist es umgekehrt - der Lieferant erstattet UNS
        # bar, das ERHÖHT den Kassenstand, keine Deckungsprüfung nötig (wie bei jeder normalen
        # Bar-Einnahme, die ebenfalls nicht gegen den Kassenstand geprüft wird).
        if data.zahlungsart == "Bar" and rechnung.typ == "ausgang":
            ein_bar = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Einnahme", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            aus_bar = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            ks_bar = Decimal(str(ein_bar)) - Decimal(str(aus_bar))
            if betrag_abs > ks_bar:
                raise HTTPException(status_code=409,
                    detail=f"Kassenstand nicht ausreichend ({ks_bar:.2f} €) für Rückerstattung ({betrag_abs:.2f} €).")
    else:
        betrag = data.betrag if data.betrag is not None else (
            restbetrag - data.skonto_betrag if data.skonto_betrag else restbetrag
        )
        # Überschuss über den Restbetrag hinaus: bei Ausgangsrechnungen erst gegen offene
        # Mahngebühr/Verzugszinsen verrechnen (Abschnitt E Mahnwesen), der danach verbleibende
        # Rest wird als Kundenguthaben erfasst statt die Buchung zu blockieren - analog zum
        # bereits bestehenden Verhalten beim Bank-Import (_buche_pfad_a). Eingangsrechnungen
        # bleiben unverändert strikt auf den Restbetrag begrenzt (kein Mahnwesen für Lieferanten).
        if betrag > restbetrag:
            if rechnung.typ != "ausgang":
                raise HTTPException(status_code=422,
                    detail=f"Betrag ({betrag}) übersteigt den Restbetrag ({restbetrag}).")
            gesamt_ueberschuss = betrag - restbetrag
            offene_mg = offene_mahngebuehr_summe(db, rechnung_id)
            mahngebuehr_ueberschuss = min(gesamt_ueberschuss, offene_mg)
            kundenguthaben_ueberschuss = gesamt_ueberschuss - mahngebuehr_ueberschuss
            betrag = restbetrag
        if data.skonto_betrag and data.skonto_betrag > 0:
            total = (betrag + data.skonto_betrag).quantize(Decimal("0.01"), ROUND_HALF_UP)
            if total > restbetrag.quantize(Decimal("0.01"), ROUND_HALF_UP) + Decimal("0.01"):
                raise HTTPException(status_code=422,
                    detail=f"Betrag + Skonto ({total}) übersteigt den Restbetrag ({restbetrag}).")

    # art: Gutschrift = "Einnahme" mit negativem Betrag (Erlösminderung in EÜR)
    art = "Einnahme" if rechnung.typ == "ausgang" else "Ausgabe"

    # Barkassen-Prüfung Normal-Pfad (Eingangsrechnung per Bar)
    if not ist_erstattung and art == "Ausgabe" and data.zahlungsart == "Bar":
        einnahmen = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
            Journaleintrag.art == "Einnahme", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
        ausgaben = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
            Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
        kassenstand = Decimal(str(einnahmen)) - Decimal(str(ausgaben))
        if betrag > kassenstand:
            raise HTTPException(status_code=409,
                detail=f"Kassenstand nicht ausreichend. Aktueller Kassenstand: {kassenstand:.2f} €, Ausgabe: {betrag:.2f} €.")

    partner = _partner_name(rechnung)
    beschreibung = data.beschreibung or f"Zahlung {rechnung.rechnungsnummer}: {partner}"

    unternehmen = db.query(Unternehmen).first()
    steuerbefreiung_grund = "§19 UStG" if (unternehmen and unternehmen.ist_kleinunternehmer) else None
    ust_satz = Decimal("0")
    ust_gruppen: list[tuple[Decimal, Decimal, str | None, str | None]] = []
    skonto_gruppen: list[tuple[Decimal, Decimal, str | None, str | None]] = []
    konto_ust_skr03: str | None = None
    konto_ust_skr04: str | None = None

    hat_gemischte_25a = False
    gruppen_kategorie: dict[tuple[int, bool], tuple[int | None, "Kategorie | None"]] = {}
    gruppen_marge: dict[tuple[int, bool], Decimal] = {}
    gruppen_brutto_mixed: dict[tuple[int, bool], Decimal] = {}
    gruppen_keys: list[tuple[int, bool]] = []

    if not ist_erstattung:
        ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
        (
            satz_ratios, ust_satz, hat_gemischte_25a, gruppen_keys,
            gruppen_kategorie, gruppen_marge, gruppen_brutto_mixed,
        ) = _ausgangs_buchungsgruppen(db, rechnung, ist_ku, nach_offenem=True)

        ust_gruppen = _verteile_nach_satz(betrag, satz_ratios, art)
        if data.aufteilung:
            ust_gruppen = _eigene_aufteilung(db, rechnung, betrag, data.aufteilung)
        if data.skonto_betrag and data.skonto_betrag > 0:
            skonto_ratios = (
                _satz_ratios_je_satz(satz_ratios) if ausgangs_positionskategorien_aktiv(rechnung) else satz_ratios
            )
            skonto_gruppen = _verteile_nach_satz(data.skonto_betrag, skonto_ratios, art)
        konto_ust_skr03, konto_ust_skr04 = _ust_konto(art, ust_satz) if ust_satz > 0 else (None, None)

    # §25a Marge vorberechnen (Brutto-Marge = VK_brutto − EK_netto_gesamt für §25a-Positionen)
    _marge_25a_gesamt = Decimal("0")
    for _pos in rechnung.positionen:
        if _pos.differenzbesteuerung:
            _ek = _pos.ek_netto_25a
            if _ek is None and _pos.artikel_id:
                # Fallback für Positionen vor Schema 50: EK direkt aus Artikel lesen
                from database.models import Artikel as _Artikel
                _art = db.query(_Artikel).filter(_Artikel.id == _pos.artikel_id).first()
                _ek = _art.ek_netto if _art else None
            if _ek is not None:
                # _pos.brutto ist bereits die Positionssumme (inkl. Menge, Issue #332)
                _marge_25a_gesamt += (_pos.brutto - _ek * _pos.menge)
    _marge_25a_gesamt = _marge_25a_gesamt.quantize(Decimal("0.01"), ROUND_HALF_UP)
    _gruppe_id_kette = _kette_gruppe_id(rechnung, db)

    def _erstelle_eintrag(
        kat_id: int | None, kat: "Kategorie | None", brutto: Decimal, beschr: str,
        g_satz: Decimal | None = None,
        g_ust_skr03: str | None = None,
        g_ust_skr04: str | None = None,
        marge_25a: Decimal | None = None,
    ) -> Journaleintrag:
        satz = g_satz if g_satz is not None else ust_satz
        ust03_default = g_ust_skr03 if g_satz is not None else konto_ust_skr03
        ust04_default = g_ust_skr04 if g_satz is not None else konto_ust_skr04
        # ust_sonderfall aus der gewaehlten Kategorie ableiten - analog zu journal.py
        # _felder_aus_data() (freie Buchungen). Betrifft Eingangsrechnungen: rechnung.
        # ist_reverse_charge ist dort nie gesetzt (nur fuer Ausgangsrechnungen gedacht),
        # ohne diese Ableitung blieb ust_sonderfall bei einer Eingangsrechnungs-Zahlung
        # auf einer §13b/ig.Erwerb-Kategorie IMMER None - weder USt-Sonderkonto (1780/
        # 1787 statt normalem Vorsteuerkonto) noch UStVA-Zuordnung griffen (Issue #315-
        # Nebenfund, entdeckt beim Pruefen des umgekehrten Falls Eingangsrechnungen).
        # "and art == 'Ausgabe'" (Issue #372-Nebenfund): rechnung.ist_reverse_charge
        # kennzeichnet bei AUSGANGSrechnungen eine im Inland nicht steuerbare
        # EU-Dienstleistung (§3a Abs. 2 UStG, gehoert in KZ 21) - keinesfalls den
        # §13b-Abs.1-Fall (wir als LeistungsEMPFAENGER schulden USt), der nur bei
        # Eingangsrechnungen (art="Ausgabe") ueberhaupt Sinn ergibt. Ohne diese Bedingung
        # griff der Fallback faelschlich auch bei Ausgangsrechnungen und die Buchung wurde
        # von der Sonderfall-Erkennung in _berechne_kz() als §13b Abs.1 vereinnahmt statt
        # (ab jetzt) in KZ 21 zu erscheinen.
        sonderfall, ust03, ust04 = _klassifiziere_sonderfall(
            kat, rechnung.ist_reverse_charge and art == "Ausgabe", satz, ust03_default, ust04_default
        )
        if sonderfall == "einfuhr_ust":
            # Einfuhrumsatzsteuer (DHL/Zoll): der Zahlbetrag IST bereits die Steuer, kein
            # Netto-Anteil - analog zu journal.py _felder_aus_data(). kat.konto_skr03/04
            # (1588/1433) ist bereits das Vorsteuerkonto selbst, kein separates USt-Gegenkonto
            # noetig (ust03/ust04 bleiben unveraendert, siehe Bedingung oben).
            n, u = Decimal("0.00"), brutto
        elif sonderfall and satz > 0:
            # Reverse Charge (ig. Erwerb/§13b): der Zahlbetrag IST bereits der Nettobetrag -
            # der auslaendische Lieferant weist keine deutsche USt aus, es fliesst also nie
            # ein Bruttobetrag inkl. USt. Die USt wird additiv aufgeschlagen statt aus dem
            # Zahlbetrag herausgerechnet zu werden, analog zu journal.py _felder_aus_data()
            # (Issue #339-Folgefund: die Herausrechnung unterschaetzte sowohl Netto- als auch
            # USt-/Vorsteuer-Basis, z.B. 128,38 € → faelschlich 107,88 €/20,50 € statt korrekt
            # 128,38 €/24,39 €). brutto_betrag (unten) bleibt bewusst brutto=n, da real kein
            # zusaetzliches Geld fliesst - die USt ist ein durchlaufender Posten (KZ 46/47 vs.
            # KZ 61/67 gleichen sich aus).
            n = brutto
            u = (n * satz / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        elif satz > 0:
            if marge_25a is not None:
                # §25a: USt nur auf Brutto-Marge, nicht auf vollen VK-Preis. netto_betrag
                # bleibt der volle Zahlbetrag abzueglich dieser margenbasierten USt - der
                # Wareneinkauf wird separat als eigene Betriebsausgabe gebucht (Journal),
                # nicht hier implizit abgezogen. Wuerde man netto_betrag stattdessen auf die
                # reine Marge reduzieren, wuerde der EK bei separater Wareneinkaufsbuchung
                # doppelt gewinnmindernd wirken (einmal hier, einmal in der Ausgabe).
                u = (marge_25a * satz / (100 + satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
                n = (brutto - u).quantize(Decimal("0.01"), ROUND_HALF_UP)
            else:
                n = (brutto * 100 / (100 + satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
                u = (brutto - n).quantize(Decimal("0.01"), ROUND_HALF_UP)
        else:
            n, u = brutto, Decimal("0.00")
        # Kleinunternehmer §19 UStG: nie Vorsteuerabzug, auch wenn satz jetzt den realen
        # Lieferanten-USt-Satz zeigt (Issue #397 - siehe _ausgangs_buchungsgruppen()).
        vst_abzug = (
            art == "Ausgabe" and (satz > 0 or sonderfall == "einfuhr_ust")
            and not (unternehmen and unternehmen.ist_kleinunternehmer)
        )
        e = Journaleintrag(
            datum=data.datum,
            belegnr=_naechste_belegnr_journal(db, data.datum),
            beschreibung=beschr,
            kategorie_id=kat_id,
            konto_skr03=kat.konto_skr03 if kat else None,
            konto_skr04=kat.konto_skr04 if kat else None,
            konto_ust_skr03=ust03,
            konto_ust_skr04=ust04,
            zahlungsart=data.zahlungsart,
            konto_id=zahlung_konto_id,
            art=art,
            netto_betrag=n,
            ust_satz=satz,
            ust_betrag=u,
            vorsteuer_betrag=_berechne_vorsteuer(u, vst_abzug, kat, bool(sonderfall)),
            brutto_betrag=brutto,
            marge_25a_brutto=marge_25a,
            vorsteuerabzug=vst_abzug,
            steuerbefreiung_grund=steuerbefreiung_grund,
            rechnung_id=rechnung_id,
            gruppe_id=_gruppe_id_kette,
            ist_ig_erwerb=(sonderfall == "ig_erwerb"),
            ust_sonderfall=sonderfall,
            immutable=True,
        )
        e.signatur = signatur_journaleintrag(e)
        return e

    # -----------------------------------------------------------------------
    # Gutschrift-Buchung: positionsweise, gleiche Kategorien + USt, negative Einnahme
    # Artikel-IDs bleiben in den Positionen erhalten → Warenbestand-Hook für spätere Warenwirtschaft
    # -----------------------------------------------------------------------
    if ist_erstattung:
        from collections import defaultdict
        beschreibung_gs = data.beschreibung or (
            f"Gutschrift {rechnung.rechnungsnummer}: {partner}" if ist_gutschrift
            else f"Rückerstattung {rechnung.rechnungsnummer}: {partner}"
        )
        pos_gruppen: dict[tuple, Decimal] = defaultdict(Decimal)
        marge_gruppen: dict[tuple, Decimal] = defaultdict(Decimal)
        kat_25a_id_gs: int | None = None
        for pos in rechnung.positionen:
            if pos.differenzbesteuerung:
                # §25a: Gruppierung nach dem nominalen Satz (19/7), nicht nach pos.ust_satz
                # (das ist bei §25a immer 0, da auf der Rechnung kein USt-Ausweis erfolgt) -
                # sonst wuerde die Gutschrift-USt auf §25a-Positionen komplett entfallen.
                # ist_diff explizit im Schluessel (nicht nur kategorie_id!), da Positionen oft
                # gar kein eigenes kategorie_id gesetzt haben - sonst wuerden §25a- und normale
                # Positionen mit gleichem Satz faelschlich in einer Gruppe zusammenlaufen,
                # wenn beide kategorie_id=None haben (Issue #305, gemischte Rechnung).
                if pos.ust_satz_25a:
                    satz_key = int(pos.ust_satz_25a)
                else:
                    satz_key = 19
                    if pos.artikel_id:
                        from database.models import Artikel as _ArtGs
                        _ag = db.query(_ArtGs).filter(_ArtGs.id == pos.artikel_id).first()
                        if _ag and _ag.vk_netto and _ag.vk_netto > 0 and _ag.vk_brutto:
                            _ratio = _ag.vk_brutto / _ag.vk_netto
                            if abs(_ratio - Decimal("1.07")) < Decimal("0.015"):
                                satz_key = 7
                key = (None, satz_key, True)
                if kat_25a_id_gs is None:
                    _kat25a_gs = db.query(Kategorie).filter(
                        Kategorie.name == "Differenzbesteuerung (§25a)", Kategorie.aktiv == True
                    ).first()
                    kat_25a_id_gs = _kat25a_gs.id if _kat25a_gs else None
                _ek = pos.ek_netto_25a
                if _ek is None and pos.artikel_id:
                    from database.models import Artikel as _ArtGs2
                    _ag2 = db.query(_ArtGs2).filter(_ArtGs2.id == pos.artikel_id).first()
                    _ek = _ag2.ek_netto if _ag2 else None
                if _ek is not None:
                    # pos.brutto ist bereits die Positionssumme (inkl. Menge, Issue #332)
                    marge_gruppen[key] += (pos.brutto - _ek * pos.menge)
            else:
                # Normale Positionen behalten ihr eigenes kategorie_id in der Gruppierung
                # (z.B. Wareneinkauf + Versandkosten als getrennte Kategorien in einer
                # Gutschrift) - nur §25a-Positionen werden immer auf die eine §25a-Kategorie
                # zusammengefasst (dort ist die Kategorie ohnehin immer dieselbe).
                key = (pos.kategorie_id, int(pos.ust_satz), False)
            pos_gruppen[key] += pos.brutto  # Gutschrift-Positionen haben bereits negative brutto-Beträge
        gesamt_pos = sum(pos_gruppen.values()) or Decimal("1")  # Division-by-zero Guard

        erster_eintrag_gs = None
        rest_neg = betrag_neg
        # Fallback-Kategorie fuer Gruppen ohne eigenes kategorie_id: pos.kategorie_id und
        # rechnung.kategorie_id werden fuer Ausgangsrechnungen aktuell nie befuellt (keine UI
        # dafuer) - ohne diesen Fallback wuerden solche Gutschriften komplett ohne Kategorie
        # gebucht, insbesondere bei ist_eu_lieferung (Issue #316). _erloes_kategorie() ist eine
        # reine Erlös-/Ausgangsrechnungs-Ermittlung - fuer eine Lieferantengutschrift (typ=
        # "eingang", Issue #364) ergibt sie keinen Sinn; dort muss stattdessen jede Position
        # bereits eine eigene Aufwand-Kategorie haben (analog zur Kategorie-Pflicht bei
        # Eingangsrechnungen), sonst klarer Fehler statt stillschweigend falscher Kategorie.
        fallback_kat_id = _erloes_kategorie(db, rechnung)[0] if rechnung.typ == "ausgang" else None

        gruppen_liste = list(pos_gruppen.items())
        for i, ((kat_id, satz_int, g_ist_diff), g_brutto_pos) in enumerate(gruppen_liste):
            if i < len(gruppen_liste) - 1:
                anteil = (betrag_neg * g_brutto_pos / gesamt_pos).quantize(Decimal("0.01"), ROUND_HALF_UP)
                rest_neg -= anteil
            else:
                anteil = rest_neg  # letzter Eintrag = Rundungsausgleich

            satz_d = Decimal(str(satz_int)) if not steuerbefreiung_grund else Decimal("0")
            g_ust03, g_ust04 = (_ust_konto(art, satz_d) if satz_int > 0 and not steuerbefreiung_grund else (None, None))
            eff_kat_id = kat_25a_id_gs if g_ist_diff else (kat_id or rechnung.kategorie_id or fallback_kat_id)
            if eff_kat_id is None and rechnung.typ == "eingang":
                raise HTTPException(status_code=422, detail=(
                    "Bitte eine Kategorie auswählen (je Position oder als Hauptkategorie) – "
                    "die Lieferantengutschrift kann sonst nicht korrekt verbucht werden."
                ))
            kat_obj_g = db.query(Kategorie).filter(Kategorie.id == eff_kat_id).first() if eff_kat_id else None
            # §25a-Marge dieser Gruppe anteilig auf den tatsaechlich verbuchten Teilbetrag
            # skalieren (bei Teil-Gutschrift ist |anteil| < g_brutto_pos). Skalierungsfaktor
            # als Betrag (0..1) anwenden - g_brutto_pos ist immer positiv (Summe der
            # Original-Bruttopreise), anteil dagegen negativ (Gutschrift-Betrag); ein
            # signed/signed-Verhaeltnis wuerde das Vorzeichen der Marge faelschlich umdrehen.
            g_marge_gesamt = marge_gruppen.get((None, satz_int, g_ist_diff))
            g_marge_anteil = (
                (g_marge_gesamt * abs(anteil) / g_brutto_pos).quantize(Decimal("0.01"), ROUND_HALF_UP)
                if g_marge_gesamt and g_brutto_pos else None
            )
            e = _erstelle_eintrag(eff_kat_id, kat_obj_g, anteil, beschreibung_gs, satz_d, g_ust03, g_ust04,
                                  marge_25a=g_marge_anteil)
            db.add(e)
            if rechnung.typ == "eingang":  # Issue #617-Folgefund: Erstattung wie die Zahlung teilen
                aufteilung_abspalten(db, e, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)
            if i == 0:
                erster_eintrag_gs = e

        if erster_eintrag_gs is None:
            # Fallback: keine Positionen – Rechnung.kategorie_id verwenden
            fb_kat_id = rechnung.kategorie_id
            fb_kat = db.query(Kategorie).filter(Kategorie.id == fb_kat_id).first() if fb_kat_id else None
            e = _erstelle_eintrag(fb_kat_id, fb_kat, betrag_neg, beschreibung_gs)
            db.add(e)
            if rechnung.typ == "eingang":
                aufteilung_abspalten(db, e, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)
            erster_eintrag_gs = e

        db.flush()
        _aktualisiere_zahlungsstatus(rechnung)
        # ausgegeben wird NICHT hier gesetzt – das passiert beim ersten PDF-Öffnen nach Erstattung
        db.commit()
        db.refresh(rechnung)
        db.refresh(erster_eintrag_gs)
        return BarZahlungResult(
            journaleintrag_id=erster_eintrag_gs.id,
            journaleintrag_belegnr=erster_eintrag_gs.belegnr,
            rechnung=RechnungResponse.from_orm_extended(rechnung),
        )

    if data.split:
        # Split-Zahlung: Summe der Split-Beträge muss dem Zahlungsbetrag entsprechen
        split_summe = sum(p.betrag for p in data.split).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if split_summe != betrag.quantize(Decimal("0.01"), ROUND_HALF_UP):
            raise HTTPException(
                status_code=422,
                detail=f"Split-Summe ({split_summe} €) stimmt nicht mit Zahlungsbetrag ({betrag} €) überein.",
            )
        # §25a-Marge nur anwendbar wenn die Zahlung nicht auf mehrere Kategorien aufgeteilt
        # wird - bei echtem Split ist nicht eindeutig, welcher Split-Betrag zur §25a-Position
        # gehoert (Issue #305: nur der Einzel-Split-Fall wird abgedeckt).
        split_marge_25a = _marge_25a_gesamt if (_marge_25a_gesamt > 0 and len(data.split) == 1) else None

        erster_eintrag = None
        for i, sp in enumerate(data.split):
            sp_kat = db.query(Kategorie).filter(Kategorie.id == sp.kategorie_id).first()
            if not sp_kat:
                raise HTTPException(status_code=404, detail=f"Kategorie {sp.kategorie_id} nicht gefunden.")
            # Jede Split-Zeile bekommt den USt-Satz IHRER Position, nicht den dominanten Satz der
            # Gesamtrechnung - genau der Grund für Split-Zahlungen ist ja, Positionen mit
            # unterschiedlichen Sätzen/Kategorien sauber zu trennen. Issue #486-Folgefund: bisher
            # galt der Standardsatz der Kategorie - eine 0-%-Position auf „Wareneinkauf Nicht-EU“
            # (Standard 19 %) bekam dadurch 19 % Vorsteuer herausgerechnet. Ohne position_id
            # (ältere Clients) bleibt es beim Kategorie-Standardsatz.
            sp_pos = next((p for p in rechnung.positionen if p.id == sp.position_id), None) if sp.position_id else None
            if steuerbefreiung_grund:
                sp_satz = Decimal("0")
            elif sp_pos is not None:
                # §25a: pos.ust_satz ist 0 (kein Ausweis), der echte Satz für die Marge steht in ust_satz_25a
                sp_satz = Decimal(str(
                    sp_pos.ust_satz_25a if sp_pos.differenzbesteuerung and sp_pos.ust_satz_25a else sp_pos.ust_satz
                ))
            else:
                sp_satz = Decimal(str(sp_kat.ust_satz_standard))
            sp_ust03, sp_ust04 = (_ust_konto(art, sp_satz) if sp_satz > 0 else (None, None))
            e = _erstelle_eintrag(sp.kategorie_id, sp_kat, sp.betrag, sp.beschreibung,
                                  sp_satz, sp_ust03, sp_ust04, marge_25a=split_marge_25a)
            db.add(e)
            if rechnung.typ == "eingang":  # Issue #503/#617: Aufteilung auf eine zweite Kategorie
                aufteilung_abspalten(db, e, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)
            if i == 0:
                erster_eintrag = e
                # Erste Split-Kategorie an Rechnung zurückschreiben
                if rechnung.kategorie_id is None:
                    rechnung.kategorie_id = sp.kategorie_id
        db.flush()
        _aktualisiere_zahlungsstatus(rechnung)

        if mahngebuehr_ueberschuss > 0:
            verrechne_mahngebuehren(
                db, rechnung_id, mahngebuehr_ueberschuss, data.datum, data.zahlungsart,
                _naechste_belegnr_journal, konto_id=zahlung_konto_id,
            )
        if kundenguthaben_ueberschuss > 0:
            verrechnungskonto.guthaben_anlegen(
                db, typ="kundenguthaben", betrag=kundenguthaben_ueberschuss, partner_typ="kunde",
                partner_id=rechnung.kunde_id, partner_name=partner, rechnung_id=rechnung.id,
                journal_id=erster_eintrag.id,
                notiz=f"Überzahlung: {partner} · {kundenguthaben_ueberschuss:.2f} €",
                datum=data.datum, zahlungsart=data.zahlungsart, konto_id=zahlung_konto_id,
            )

        db.commit()
        db.refresh(rechnung)
        db.refresh(erster_eintrag)
        return BarZahlungResult(
            journaleintrag_id=erster_eintrag.id,
            journaleintrag_belegnr=erster_eintrag.belegnr,
            mahngebuehr_verrechnet=mahngebuehr_ueberschuss,
            kundenguthaben_betrag=kundenguthaben_ueberschuss,
            rechnung=RechnungResponse.from_orm_extended(rechnung),
        )

    # Einfache Zahlung (kein Split)
    if rechnung.typ == "ausgang":
        kategorie_id, kat_obj = _erloes_kategorie(db, rechnung)
    else:
        if data.kategorie_id is None and rechnung.kategorie_id is None:
            raise HTTPException(status_code=422, detail="Bitte eine Kategorie für die Buchung auswählen.")
        if data.kategorie_id is not None:
            kat_obj = db.query(Kategorie).filter(Kategorie.id == data.kategorie_id).first()
            if not kat_obj:
                raise HTTPException(status_code=404, detail="Kategorie nicht gefunden.")
            kategorie_id = data.kategorie_id
            if rechnung.kategorie_id is None:
                rechnung.kategorie_id = kategorie_id
        else:
            kategorie_id = rechnung.kategorie_id
            kat_obj = rechnung.kategorie

    erster_eintrag = None
    marge_25a_arg = _marge_25a_gesamt if _marge_25a_gesamt > 0 else None
    # Restbetrag der Rechnung selbst kann 0 sein, wenn nur noch offene Mahngebühr/Verzugszinsen
    # nachgebucht wird (siehe Lücke oben) - dann keinen sinnlosen 0-€-Journaleintrag erzeugen.
    if betrag > Decimal("0.004"):
        for i, (g_satz, g_betrag, g_ust_skr03, g_ust_skr04) in enumerate(ust_gruppen):
            # Issue #567-Folgefund (Markus): eine bereits voll bezahlte Kategorie bekommt 0 € -
            # dafür keine 0-€-Buchung anlegen (ließ sich danach über „Zahlung korrigieren“ erhöhen)
            if g_betrag == 0 and len(ust_gruppen) > 1:
                continue
            # Bei gemischten Rechnungen (§25a + regulär) bekommt jede Gruppe ihre eigene
            # Kategorie und Marge statt der einen Rechnungs-weiten Kategorie/Marge (Issue #305).
            if hat_gemischte_25a and i < len(gruppen_keys):
                key = gruppen_keys[i]
                g_kat_id, g_kat_obj = gruppen_kategorie.get(key, (kategorie_id, kat_obj))
                g_marge_gesamt = gruppen_marge.get(key)
                g_marge_anteil = (
                    (g_marge_gesamt * g_betrag / gruppen_brutto_mixed[key]).quantize(Decimal("0.01"), ROUND_HALF_UP)
                    if g_marge_gesamt and gruppen_brutto_mixed.get(key) else None
                )
            else:
                g_kat_id, g_kat_obj = kategorie_id, kat_obj
                g_marge_anteil = marge_25a_arg
            e = _erstelle_eintrag(g_kat_id, g_kat_obj, g_betrag, beschreibung, g_satz, g_ust_skr03, g_ust_skr04,
                                  marge_25a=g_marge_anteil)
            db.add(e)
            if rechnung.typ == "eingang":  # Issue #503/#617: Aufteilung auf eine zweite Kategorie
                aufteilung_abspalten(db, e, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)
            if erster_eintrag is None:
                erster_eintrag = e
    eintrag = erster_eintrag

    if data.skonto_betrag and data.skonto_betrag > 0:
        _erstelle_skonto_eintrag(db, rechnung, rechnung_id, data.datum, skonto_gruppen,
                                 steuerbefreiung_grund, art)

    db.flush()
    _aktualisiere_zahlungsstatus(rechnung)

    mahngebuehr_journal_ids: list[int] = []
    if mahngebuehr_ueberschuss > 0:
        _, mahngebuehr_journal_ids = verrechne_mahngebuehren(
            db, rechnung_id, mahngebuehr_ueberschuss, data.datum, data.zahlungsart,
            _naechste_belegnr_journal, konto_id=zahlung_konto_id,
        )
    if kundenguthaben_ueberschuss > 0:
        verrechnungskonto.guthaben_anlegen(
            db, typ="kundenguthaben", betrag=kundenguthaben_ueberschuss, partner_typ="kunde",
            partner_id=rechnung.kunde_id, partner_name=partner, rechnung_id=rechnung.id,
            journal_id=eintrag.id if eintrag else (mahngebuehr_journal_ids[0] if mahngebuehr_journal_ids else None),
            notiz=f"Überzahlung: {partner} · {kundenguthaben_ueberschuss:.2f} €",
            datum=data.datum, zahlungsart=data.zahlungsart, konto_id=zahlung_konto_id,
        )

    # War der Rechnungsanteil 0 (reine Mahngebühr-Nachzahlung), gibt es keinen "eintrag" -
    # dann die erste Mahngebühr-Buchung als Referenz für die Antwort verwenden.
    if eintrag is None and mahngebuehr_journal_ids:
        eintrag = db.query(Journaleintrag).filter(Journaleintrag.id == mahngebuehr_journal_ids[0]).first()

    db.commit()
    db.refresh(rechnung)
    if eintrag:
        db.refresh(eintrag)

    return BarZahlungResult(
        journaleintrag_id=eintrag.id,
        journaleintrag_belegnr=eintrag.belegnr,
        mahngebuehr_verrechnet=mahngebuehr_ueberschuss,
        kundenguthaben_betrag=kundenguthaben_ueberschuss,
        rechnung=RechnungResponse.from_orm_extended(rechnung),
    )


class ZahlungKorrigieren(BaseModel):
    neues_datum: date
    neuer_betrag: Decimal | None = None  # None = Betrag unverändert
    # Issue #576: None = Zahlungsart unverändert
    neue_zahlungsart: Literal["Bar", "Karte", "Bank", "PayPal", "Privat"] | None = None  # Privat: Issue #470


def _zahlung_korrigieren_paar(
    rechnung: "Rechnung", e: Journaleintrag, partner: Journaleintrag, data: "ZahlungKorrigieren", db: Session,
):
    """Issue #503: betrieblicher und privater Teil einer §13b-Zahlung werden nur gemeinsam
    korrigiert. Beide werden storniert; ohne „zurücknehmen“ (Betrag 0) wird die Zahlung als
    Ganzes neu gebucht und wieder nach dem privaten Anteil der Rechnung aufgeteilt. Ein neuer
    Betrag gilt für die ausgewählte Buchung, die Gesamtzahlung ändert sich im selben Verhältnis."""
    betr, priv = (partner, e) if e.privatanteil_zu_id else (e, partner)
    for teil in (betr, priv):
        if db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like(f"STORNO {teil.belegnr}:%")).first():
            raise HTTPException(status_code=409, detail=f"Buchung {teil.belegnr} wurde bereits korrigiert/storniert.")

    q2 = Decimal("0.01")
    nur_storno = data.neuer_betrag is not None and data.neuer_betrag.quantize(q2, ROUND_HALF_UP) == 0
    if nur_storno:
        from utils.bank_zuordnung import pruefe_guthaben_ungenutzt
        pruefe_guthaben_ungenutzt(db, (betr.id, priv.id))
    gesamt_alt = betr.brutto_betrag + priv.brutto_betrag
    gesamt_neu = gesamt_alt
    if not nur_storno and data.neuer_betrag is not None and data.neuer_betrag != abs(e.brutto_betrag):
        neu_abs = data.neuer_betrag.quantize(q2, ROUND_HALF_UP)
        if neu_abs < 0:
            raise HTTPException(status_code=422, detail="Betrag darf nicht negativ sein.")
        # Beträge einer Gutschrift-Erstattung sind negativ und bleiben es
        gesamt_neu = (gesamt_alt * neu_abs / abs(e.brutto_betrag)).quantize(q2, ROUND_HALF_UP) if e.brutto_betrag else neu_abs
        rest = abs(rechnung.brutto_gesamt) - (abs(rechnung.bezahlt_betrag) - abs(gesamt_alt))
        if abs(gesamt_neu) > rest + q2:
            raise HTTPException(
                status_code=422,
                detail=f"Die Zahlung ({abs(gesamt_neu)} € gesamt) übersteigt den verfügbaren Restbetrag ({rest:.2f} €).",
            )

    neue_zahlungsart = betr.zahlungsart if nur_storno else (data.neue_zahlungsart or betr.zahlungsart)
    if neue_zahlungsart != betr.zahlungsart:
        if neue_zahlungsart == "Privat":
            raise HTTPException(status_code=422, detail="Bei einer aufgeteilten Zahlung gibt es „Privat bezahlt“ nicht.")
        if db.query(BankTransaktion).filter(BankTransaktion.journal_id.in_((betr.id, priv.id))).first():
            raise HTTPException(
                status_code=409,
                detail="Diese Zahlung stammt aus dem Bank-Import – die Zahlungsart lässt sich hier nicht ändern. "
                       "Hebe die Verknüpfung im Bank-Import auf, wenn die Zuordnung falsch war.",
            )
    if neue_zahlungsart == "Bar":
        benoetigt = gesamt_neu - (gesamt_alt if betr.zahlungsart == "Bar" else Decimal("0"))
        if benoetigt > 0:
            einnahmen = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Einnahme", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            ausgaben = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            kassenstand = Decimal(str(einnahmen)) - Decimal(str(ausgaben))
            if benoetigt > kassenstand:
                raise HTTPException(status_code=409,
                    detail=f"Kassenstand nicht ausreichend. Aktueller Kassenstand: {kassenstand:.2f} €, zusätzlich benötigt: {benoetigt:.2f} €.")

    for teil in (betr, priv):
        st = Journaleintrag(
            datum=teil.datum,
            belegnr=_naechste_belegnr_journal(db, teil.datum),
            beschreibung=f"STORNO {teil.belegnr}: " + ("Zahlung zurückgenommen" if nur_storno else "Korrektur"),
            kategorie_id=teil.kategorie_id,
            konto_skr03=teil.konto_skr03, konto_skr04=teil.konto_skr04,
            konto_ust_skr03=teil.konto_ust_skr03, konto_ust_skr04=teil.konto_ust_skr04,
            zahlungsart=teil.zahlungsart, art=teil.art,
            netto_betrag=-teil.netto_betrag, ust_satz=teil.ust_satz, ust_betrag=-teil.ust_betrag,
            vorsteuer_betrag=-teil.vorsteuer_betrag, brutto_betrag=-teil.brutto_betrag,
            vorsteuerabzug=teil.vorsteuerabzug,
            ist_ig_erwerb=teil.ist_ig_erwerb, ust_sonderfall=teil.ust_sonderfall,
            rechnung_id=rechnung.id, gruppe_id=teil.gruppe_id or teil.id, immutable=True,
            konto_id=teil.konto_id,  # Issue #670: Storno auf demselben Zahlungskonto
        )
        st.signatur = signatur_journaleintrag(st)
        db.add(st)
        db.flush()

    if nur_storno:
        from utils.bank_zuordnung import zahlung_ruecknehmen  # Issue #686: Sammelzahlung, #724: Guthaben
        zahlung_ruecknehmen(db, rechnung, (betr.id, priv.id))
    else:
        satz = betr.ust_satz or Decimal("0")
        if betr.ust_sonderfall in _ADDITIVE_SONDERFAELLE:
            # Reverse Charge: Zahlbetrag = Netto, Steuer additiv
            netto_neu = gesamt_neu
            ust_neu = (gesamt_neu * satz / 100).quantize(q2, ROUND_HALF_UP)
        else:
            # Issue #617: normale Ausgabe - Steuer im Zahlbetrag enthalten
            ust_neu = (gesamt_neu * satz / (100 + satz)).quantize(q2, ROUND_HALF_UP)
            netto_neu = gesamt_neu - ust_neu
        neu = Journaleintrag(
            datum=data.neues_datum,
            belegnr=_naechste_belegnr_journal(db, data.neues_datum),
            beschreibung=betr.beschreibung,
            kategorie_id=betr.kategorie_id,
            konto_skr03=betr.konto_skr03, konto_skr04=betr.konto_skr04,
            konto_ust_skr03=betr.konto_ust_skr03, konto_ust_skr04=betr.konto_ust_skr04,
            zahlungsart=neue_zahlungsart, art=betr.art,
            netto_betrag=netto_neu, ust_satz=satz, ust_betrag=ust_neu,
            vorsteuer_betrag=_berechne_vorsteuer(ust_neu, betr.vorsteuerabzug, betr.kategorie, bool(betr.ust_sonderfall)),
            brutto_betrag=gesamt_neu,
            vorsteuerabzug=betr.vorsteuerabzug,
            steuerbefreiung_grund=betr.steuerbefreiung_grund,
            ist_ig_erwerb=betr.ist_ig_erwerb, ust_sonderfall=betr.ust_sonderfall,
            rechnung_id=rechnung.id, gruppe_id=betr.gruppe_id or betr.id, immutable=True,
            kunde_id=betr.kunde_id, lieferant_id=betr.lieferant_id,
            konto_id=betr.konto_id if neue_zahlungsart == betr.zahlungsart else None,
        )
        neu.signatur = signatur_journaleintrag(neu)
        db.add(neu)
        # Anteil aus der bisherigen Aufteilung - bleibt auch dann gleich, wenn die Rechnung inzwischen
        # einen anderen Prozentsatz trägt
        anteil = rechnung.aufteilung_prozent or (
            (priv.netto_betrag * 100 / (betr.netto_betrag + priv.netto_betrag)).quantize(q2, ROUND_HALF_UP)
        )
        # Zielkategorie wie bei der bisherigen Aufteilung (Issue #617)
        aufteilung_abspalten(db, neu, anteil, priv.kategorie_id)
        from utils.bank_zuordnung import bank_journal_ersetzen
        bank_journal_ersetzen(db, (betr.id, priv.id), neu.id)

    db.flush()
    db.expire(rechnung, ["journaleintraege"])
    _aktualisiere_zahlungsstatus(rechnung)
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.put("/{rechnung_id}/zahlung/{journal_id}/korrigieren", response_model=RechnungResponse)
def zahlung_korrigieren(
    rechnung_id: int, journal_id: int, data: ZahlungKorrigieren, db: Session = Depends(get_db),
):
    """Korrigiert Datum, Betrag und/oder Zahlungsart einer einzelnen Zahlungsbuchung
    (Issue #261, Zahlungsart Issue #576).

    Zahlungsart: das Storno läuft immer mit der ALTEN Zahlungsart, die Neubuchung mit der
    neuen - eine versehentlich als Bar gebuchte Kartenzahlung nimmt den Betrag dadurch wieder
    aus der Kasse (Ausgabe: gibt ihn zurück), die Neubuchung berührt die Kasse nicht.

    Rechnungsbuchungen sind immer immutable=True (kein Korrekturfenster wie im Journal
    möglich, s. journal.py update_eintrag) – jede Korrektur läuft daher über Storno +
    Neubuchung, unabhängig davon wie kurz die ursprüngliche Buchung zurückliegt.
    Korrigiert wird bewusst nur die eine ausgewählte Buchung – bei Split-Zahlungen oder
    einer Skonto-Zweitbuchung müssen Geschwister-Einträge einzeln korrigiert werden, da
    sich bei einer Betragsänderung nicht automatisch ableiten lässt wie sich das auf
    andere Positionen auswirken soll.
    """
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.storniert:
        raise HTTPException(status_code=409, detail="Zahlungen einer stornierten Rechnung können nicht korrigiert werden.")

    e = db.query(Journaleintrag).filter(
        Journaleintrag.id == journal_id, Journaleintrag.rechnung_id == rechnung_id,
    ).first()
    if not e:
        raise HTTPException(status_code=404, detail="Journalbuchung nicht gefunden.")
    if e.beschreibung.startswith("STORNO "):
        raise HTTPException(status_code=409, detail="Storno-Einträge können nicht korrigiert werden.")
    bereits_storniert = db.query(Journaleintrag).filter(
        Journaleintrag.beschreibung.like(f"STORNO {e.belegnr}:%")
    ).first()
    if bereits_storniert:
        raise HTTPException(status_code=409, detail=f"Buchung {e.belegnr} wurde bereits korrigiert/storniert.")
    if e.marge_25a_brutto:
        raise HTTPException(
            status_code=409,
            detail="§25a-Differenzbesteuerungs-Buchungen können hier nicht korrigiert werden – bitte stornieren und neu buchen.",
        )
    partner = partner_buchung(db, e)
    if partner is not None:
        return _zahlung_korrigieren_paar(rechnung, e, partner, data, db)

    # Betrag 0 = Zahlung zurücknehmen: nur das Storno, keine Neubuchung (Issue #567-Folgefund -
    # eine falsch erfasste Zahlung ließ sich bisher gar nicht zurücknehmen)
    nur_storno = data.neuer_betrag is not None and data.neuer_betrag.quantize(Decimal("0.01"), ROUND_HALF_UP) == 0
    if nur_storno and e.brutto_betrag == 0:
        raise HTTPException(status_code=409, detail="Diese Buchung hat bereits 0 € – da gibt es nichts zurückzunehmen.")
    if nur_storno:
        from utils.bank_zuordnung import pruefe_guthaben_ungenutzt
        pruefe_guthaben_ungenutzt(db, (e.id,))

    if not nur_storno and data.neuer_betrag is not None and data.neuer_betrag != abs(e.brutto_betrag):
        neuer_brutto_abs = data.neuer_betrag.quantize(Decimal("0.01"), ROUND_HALF_UP)
        if neuer_brutto_abs < 0:
            raise HTTPException(status_code=422, detail="Betrag darf nicht negativ sein.")

        # Verfügbarer Restbetrag inkl. des Betrags, der gerade ersetzt wird
        restbetrag_ohne_diese = abs(rechnung.brutto_gesamt) - (abs(rechnung.bezahlt_betrag) - abs(e.brutto_betrag))
        if neuer_brutto_abs > restbetrag_ohne_diese + Decimal("0.01"):
            raise HTTPException(
                status_code=422,
                detail=f"Betrag ({neuer_brutto_abs} €) übersteigt den verfügbaren Restbetrag ({restbetrag_ohne_diese:.2f} €).",
            )
        # Issue #567-Folgefund (Markus): bei Kategorie je Position darf eine Kategorie nicht
        # mehr bekommen als ihre Positionen ausmachen (bisher nur Prüfung der Rechnungssumme).
        if (
            rechnung.typ == "ausgang" and e.art == "Einnahme" and e.brutto_betrag >= 0  # auch 0-€-Altbuchungen
            and neuer_brutto_abs > e.brutto_betrag
            and ausgangs_positionskategorien_aktiv(rechnung)
        ):
            _unt = db.query(Unternehmen).first()
            _ku = bool(_unt and _unt.ist_kleinunternehmer)
            _, _, _, _, _gk, _, _gb = _kategorie_buchungsgruppen(db, rechnung, _ku)
            _key = (0 if _ku else int(e.ust_satz or 0), False, e.kategorie_id)
            if _key in _gb:
                _gebucht = _gebucht_je_kategorie_gruppe(db, rechnung, _ku).get(_key, Decimal("0"))
                _frei = _gb[_key] - (_gebucht - e.brutto_betrag)
                if neuer_brutto_abs > _frei:
                    _kat = _gk[_key][1]
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"Betrag ({neuer_brutto_abs} €) übersteigt den Anteil der Kategorie "
                            f"„{_kat.name if _kat else 'automatisch'}“ auf dieser Rechnung "
                            f"(noch {max(_frei, Decimal('0')):.2f} € möglich)."
                        ),
                    )
        neuer_brutto = neuer_brutto_abs if e.brutto_betrag >= 0 else -neuer_brutto_abs
        if e.ust_sonderfall in ("ig_erwerb", "13b_abs1", "13b_abs2") and e.ust_satz > 0:
            # Nebenfund Issue #503: bei Reverse Charge ist der Zahlbetrag der Nettobetrag, die
            # Steuer kommt obendrauf (wie beim Buchen) - bisher wurde sie herausgerechnet
            neuer_netto = neuer_brutto
            neuer_ust = (neuer_brutto_abs * e.ust_satz / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
            if e.brutto_betrag < 0:
                neuer_ust = -neuer_ust
        elif e.ust_sonderfall == "einfuhr_ust":
            neuer_netto, neuer_ust = Decimal("0.00"), neuer_brutto
        elif e.ust_satz > 0:
            neuer_netto = (neuer_brutto_abs * 100 / (100 + e.ust_satz)).quantize(Decimal("0.01"), ROUND_HALF_UP)
            neuer_ust = (neuer_brutto_abs - neuer_netto).quantize(Decimal("0.01"), ROUND_HALF_UP)
            if e.brutto_betrag < 0:
                neuer_netto, neuer_ust = -neuer_netto, -neuer_ust
        else:
            neuer_netto, neuer_ust = neuer_brutto, Decimal("0.00")
        neue_vorsteuer = _berechne_vorsteuer(neuer_ust, e.vorsteuerabzug, e.kategorie, bool(e.ust_sonderfall))
    else:
        neuer_brutto, neuer_netto, neuer_ust, neue_vorsteuer = e.brutto_betrag, e.netto_betrag, e.ust_betrag, e.vorsteuer_betrag

    # Issue #576: Zahlungsart wechseln
    neue_zahlungsart = e.zahlungsart if nur_storno else (data.neue_zahlungsart or e.zahlungsart)
    if neue_zahlungsart != e.zahlungsart:
        if e.zahlungsart not in ("Bar", "Karte", "Bank", "PayPal", "Privat"):
            raise HTTPException(status_code=409, detail=f"Bei einer Buchung mit Zahlungsart „{e.zahlungsart}“ lässt sich die Zahlungsart nicht ändern.")
        if neue_zahlungsart == "Privat" and e.art != "Ausgabe":
            raise HTTPException(status_code=422, detail="„Privat bezahlt“ gibt es nur bei Ausgaben.")
        if db.query(BankTransaktion).filter(BankTransaktion.journal_id == e.id).first():
            raise HTTPException(
                status_code=409,
                detail="Diese Zahlung stammt aus dem Bank-Import – die Zahlungsart lässt sich hier nicht ändern. "
                       "Hebe die Verknüpfung im Bank-Import auf, wenn die Zuordnung falsch war.",
            )

    # Bar-Ausgabe: Kasse muss den Betrag hergeben - beim Wechsel auf Bar der volle Betrag,
    # sonst nur ein Mehrbetrag. Das Storno der alten Bar-Buchung gibt ihren Betrag zurück.
    if neue_zahlungsart == "Bar" and e.art == "Ausgabe":
        benoetigt = abs(neuer_brutto) - (abs(e.brutto_betrag) if e.zahlungsart == "Bar" else Decimal("0"))
        if benoetigt > 0:
            einnahmen = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Einnahme", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            ausgaben = db.query(func.sum(Journaleintrag.brutto_betrag)).filter(
                Journaleintrag.art == "Ausgabe", Journaleintrag.zahlungsart == "Bar").scalar() or Decimal("0")
            kassenstand = Decimal(str(einnahmen)) - Decimal(str(ausgaben))
            if benoetigt > kassenstand:
                raise HTTPException(status_code=409,
                    detail=f"Kassenstand nicht ausreichend. Aktueller Kassenstand: {kassenstand:.2f} €, zusätzlich benötigt: {benoetigt:.2f} €.")

    # Storno-Datum = Datum der Originalbuchung, nicht heute (wie journal.py, Issue #320):
    # korrigiert wird eine fehlerhafte Erfassung, kein Geldfluss von heute - sonst bliebe der
    # alte Betrag im Ursprungszeitraum (EÜR-Jahr, UStVA) stehen.
    storno_datum = e.datum

    # Art bleibt gleich, alle Beträge werden negiert: _aktualisiere_zahlungsstatus()
    # summiert brutto_betrag über alle verknüpften Einträge OHNE Art-Filter (wie bei
    # Gutschriften) – nur ein echtes Vorzeichen-Gegenstück hebt den Original-Betrag auf.
    storno = Journaleintrag(
        datum=storno_datum,
        belegnr=_naechste_belegnr_journal(db, storno_datum),
        beschreibung=f"STORNO {e.belegnr}: " + ("Zahlung zurückgenommen" if nur_storno else "Korrektur"),
        kategorie_id=e.kategorie_id,
        konto_skr03=e.konto_skr03, konto_skr04=e.konto_skr04,
        konto_ust_skr03=e.konto_ust_skr03, konto_ust_skr04=e.konto_ust_skr04,
        zahlungsart=e.zahlungsart, art=e.art,
        netto_betrag=-e.netto_betrag, ust_satz=e.ust_satz, ust_betrag=-e.ust_betrag,
        vorsteuer_betrag=-e.vorsteuer_betrag, brutto_betrag=-e.brutto_betrag,
        vorsteuerabzug=e.vorsteuerabzug,
        ist_ig_erwerb=e.ist_ig_erwerb, ust_sonderfall=e.ust_sonderfall,
        rechnung_id=rechnung_id, gruppe_id=e.gruppe_id or e.id, immutable=True,
        konto_id=e.konto_id,  # Issue #670: Storno auf demselben Zahlungskonto
    )
    storno.signatur = signatur_journaleintrag(storno)
    db.add(storno)

    if nur_storno:
        db.flush()
        # Bank-Transaktion wird wieder offen und kann neu zugeordnet werden – bei einer
        # Sammelzahlung erst, wenn keine ihrer Rechnungen mehr bezahlt ist (Issue #686)
        # Issue #724: ein Guthaben aus derselben Zahlung wird mit aufgelöst
        from utils.bank_zuordnung import zahlung_ruecknehmen
        zahlung_ruecknehmen(db, rechnung, (e.id,))
        db.expire(rechnung, ["journaleintraege"])
        _aktualisiere_zahlungsstatus(rechnung)
        db.commit()
        db.refresh(rechnung)
        return RechnungResponse.from_orm_extended(rechnung)

    neu = Journaleintrag(
        datum=data.neues_datum,
        belegnr=_naechste_belegnr_journal(db, data.neues_datum),
        beschreibung=e.beschreibung,
        kategorie_id=e.kategorie_id,
        konto_skr03=e.konto_skr03, konto_skr04=e.konto_skr04,
        konto_ust_skr03=e.konto_ust_skr03, konto_ust_skr04=e.konto_ust_skr04,
        zahlungsart=neue_zahlungsart, art=e.art,
        netto_betrag=neuer_netto, ust_satz=e.ust_satz, ust_betrag=neuer_ust,
        vorsteuer_betrag=neue_vorsteuer, brutto_betrag=neuer_brutto,
        vorsteuerabzug=e.vorsteuerabzug,
        steuerbefreiung_grund=e.steuerbefreiung_grund,
        ist_ig_erwerb=e.ist_ig_erwerb, ust_sonderfall=e.ust_sonderfall,
        rechnung_id=rechnung_id, gruppe_id=e.gruppe_id or e.id, immutable=True,
        # Issue #576-Nebenfund: Kunde/Lieferant/Bankkonto gingen bei der Korrektur verloren
        # (DATEV-Gegenkonto bei Zahlungen aus dem Bank-Import); Konto nur bei gleicher Zahlungsart
        kunde_id=e.kunde_id, lieferant_id=e.lieferant_id,
        konto_id=e.konto_id if neue_zahlungsart == e.zahlungsart else None,
    )
    neu.signatur = signatur_journaleintrag(neu)
    db.add(neu)

    db.flush()
    # Bank-Verknüpfung wandert mit auf die Neubuchung (wie journal.py, Issue #322)
    from utils.bank_zuordnung import bank_journal_ersetzen
    bank_journal_ersetzen(db, (e.id,), neu.id)
    db.expire(rechnung, ["journaleintraege"])
    _aktualisiere_zahlungsstatus(rechnung)
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.post("/{rechnung_id}/storno", response_model=RechnungResponse)
def storno_rechnung(rechnung_id: int, data: StornoRequest, db: Session = Depends(get_db)):
    """Rechnung stornieren (irreversibel). Hat die Rechnung verknüpfte Journal-
    Zahlungen, werden automatisch GoBD-konforme Gegenbuchungen erstellt."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Entwürfe können nicht storniert werden. Bitte den Entwurf löschen.")
    if rechnung.storniert:
        raise HTTPException(status_code=409, detail="Rechnung ist bereits storniert.")
    if rechnung.verrechnet_in_rechnung_id:
        raise HTTPException(
            status_code=409,
            detail="Diese Abschlagsrechnung ist bereits in einer Schlussrechnung verrechnet - storniere/bearbeite stattdessen die Schlussrechnung.",
        )
    if not data.grund or not data.grund.strip():
        raise HTTPException(status_code=422, detail="Storno-Begründung darf nicht leer sein.")

    re_nr = rechnung.rechnungsnummer or f"#{rechnung.id}"
    heute = date.today()

    # Issue #419 Phase 2: Wird eine Schlussrechnung storniert, die Abschlagsrechnungen
    # verrechnet hat, werden diese wieder freigegeben (für eine neue Schlussrechnung wählbar).
    # Nebenfund Issue #502: als Einnahme gebuchte Abschlags-Überzahlung zurückbuchen
    _abschlag_ueberschuss_stornieren(rechnung, db, data.grund)
    verrechnete_abschlaege = db.query(Rechnung).filter(Rechnung.verrechnet_in_rechnung_id == rechnung.id).all()
    for abschlag in verrechnete_abschlaege:
        abschlag.verrechnet_in_rechnung_id = None
        # Issue #419 Phase 2b: ein beim Verrechnen geschlossenes Kundenguthaben (siehe
        # _synchronisiere_abschlagsverrechnung) wieder öffnen - sonst bliebe die Überzahlung
        # nach dem Storno dauerhaft unsichtbar/unverrechenbar.
        db.query(Forderung).filter(
            Forderung.typ == "kundenguthaben",
            Forderung.rechnung_id == abschlag.id,
            Forderung.status == "ausgeglichen",
            Forderung.ausgleich_journal_id.is_(None),
        ).update({"status": "offen"})

    # Für jede verknüpfte Zahlung: Gegenbuchung erstellen (wie Journal-Storno)
    zurueckgebucht: list[int] = []
    for eintrag in list(rechnung.journaleintraege):
        # Nicht doppelt stornieren
        bereits = db.query(Journaleintrag).filter(
            Journaleintrag.beschreibung.like(f"STORNO {eintrag.belegnr}:%")
        ).first()
        if bereits:
            continue
        if eintrag.brutto_betrag >= 0:
            storno_art = "Ausgabe" if eintrag.art == "Einnahme" else "Einnahme"
            s_netto  = eintrag.netto_betrag
            s_ust    = eintrag.ust_betrag
            s_brutto = eintrag.brutto_betrag
        else:
            # Negativer Originalbetrag (z. B. Gutschrift-Buchung): gleiche Art, positiver Betrag
            storno_art = eintrag.art
            s_netto  = -eintrag.netto_betrag
            s_ust    = -eintrag.ust_betrag
            s_brutto = -eintrag.brutto_betrag
        # Storno-Buchungsdatum: Vorgabe ist das Datum der jeweiligen Original-Zahlung, nicht
        # heute - bei der EÜR (Zuflussprinzip) zaehlt ausschliesslich das Buchungsjahr; ein
        # Storno im laufenden Jahr wuerde sowohl das Ursprungsjahr unkorrigiert lassen als auch
        # das laufende Jahr um einen wirtschaftlich nicht zugehoerigen Betrag verfaelschen
        # (Issue #320). rechnung.storno_datum (wann die Rechnung storniert wurde) bleibt davon
        # unberuehrt auf "heute". Bei mehreren Zahlungen mit unterschiedlichem Datum bekommt
        # jede Gegenbuchung ihr eigenes Original-Datum.
        gb_datum = data.datum or eintrag.datum
        belegnr = _naechste_belegnr_journal(db, gb_datum)
        gegenbuchung = Journaleintrag(
            datum=gb_datum,
            belegnr=belegnr,
            # Format wird ausgewertet: "bereits storniert"-Prüfung oben und
            # utils/zm_meldezeitraum._ist_storno_gegenbuchung() (Issue #497) - dort mit anpassen
            beschreibung=f"STORNO {eintrag.belegnr}: {re_nr} – {data.grund.strip()}",
            kategorie_id=eintrag.kategorie_id,
            konto_skr03=eintrag.konto_skr03,
            konto_skr04=eintrag.konto_skr04,
            konto_ust_skr03=eintrag.konto_ust_skr03,
            konto_ust_skr04=eintrag.konto_ust_skr04,
            zahlungsart=eintrag.zahlungsart,
            art=storno_art,
            netto_betrag=s_netto,
            ust_satz=eintrag.ust_satz,
            ust_betrag=s_ust,
            vorsteuer_betrag=-eintrag.vorsteuer_betrag,
            brutto_betrag=s_brutto,
            marge_25a_brutto=eintrag.marge_25a_brutto,
            vorsteuerabzug=False,
            steuerbefreiung_grund=None,
            ist_ig_erwerb=eintrag.ist_ig_erwerb,
            ust_sonderfall=eintrag.ust_sonderfall,
            gruppe_id=eintrag.gruppe_id or eintrag.id,
            # rechnung_id setzen, damit die Gegenbuchung ueberhaupt in
            # rechnung.zahlungen_kette auftaucht (Issue #321-Fortsetzung) - vorher nur
            # sichtbar, wenn zusaetzlich der Ersatzrechnungs-Zweig griff. Unbedenklich fuer
            # _aktualisiere_zahlungsstatus(), da storno_rechnung() diese Funktion nie selbst
            # aufruft und alle anderen Aufrufer vorher bereits auf rechnung.storniert prüfen.
            rechnung_id=rechnung_id,
            konto_id=eintrag.konto_id,  # Issue #670: Storno auf demselben Zahlungskonto
            immutable=True,
        )
        gegenbuchung.signatur = signatur_journaleintrag(gegenbuchung)
        db.add(gegenbuchung)
        zurueckgebucht.append(eintrag.id)

    # Issue #724: Guthaben auflösen, Bank-Transaktion wieder freigeben. Nicht bei eigenem
    # Buchungsdatum - das ist eine echte Rückzahlung, die ursprüngliche Zahlung bleibt gültig.
    if data.datum is None:
        from utils.bank_zuordnung import rechnung_storniert
        db.flush()
        rechnung_storniert(db, rechnung, zurueckgebucht)

    # Vorsteuer-Ansprüche (Soll-Prinzip, Issue #338) unabhängig korrigieren - läuft auch für
    # nie bezahlte Rechnungen (dort ist die Journal-Schleife oben leer). Korrektur wird auf
    # HEUTE datiert (nicht rechnung.datum wie beim Original) - §17 Abs. 1 Satz 2 UStG verlangt
    # Berichtigung im Voranmeldungszeitraum der Änderung, nicht rückwirkend. Bewusst unabhängig
    # von der Journal-Gegenbuchung oben (die für EÜR weiterhin am Original-Zahlungsdatum bucht).
    for anspruch in list(rechnung.vorsteuer_ansprueche):
        if anspruch.typ != "anspruch":
            continue
        bereits_korrigiert = db.query(VorsteuerAnspruch).filter(
            VorsteuerAnspruch.bezug_id == anspruch.id
        ).first()
        if bereits_korrigiert:
            continue
        korrektur = VorsteuerAnspruch(
            rechnung_id=rechnung_id,
            datum=heute,
            kategorie_id=anspruch.kategorie_id,
            konto_skr03=anspruch.konto_skr03,
            konto_skr04=anspruch.konto_skr04,
            konto_ust_skr03=anspruch.konto_ust_skr03,
            konto_ust_skr04=anspruch.konto_ust_skr04,
            netto_betrag=-anspruch.netto_betrag,
            ust_satz=anspruch.ust_satz,
            ust_betrag=-anspruch.ust_betrag,
            vorsteuer_betrag=-anspruch.vorsteuer_betrag,
            ust_sonderfall=anspruch.ust_sonderfall,
            typ="korrektur",
            bezug_id=anspruch.id,
            korrektur_grund=data.grund.strip(),
            immutable=True,
        )
        korrektur.signatur = signatur_vorsteueranspruch(korrektur)
        db.add(korrektur)

    # Storno-Nummer aus eigenem Nummernkreis
    nk_storno = db.query(Nummernkreis).filter(Nummernkreis.typ == "stornorechnung").first()
    if nk_storno:
        if nk_storno.reset_jaehrlich and nk_storno.letztes_jahr and heute.year > nk_storno.letztes_jahr:
            nk_storno.naechste_nr = 1
        if not nk_storno.letztes_jahr or heute.year > nk_storno.letztes_jahr:
            nk_storno.letztes_jahr = heute.year
        _snr = nk_storno.naechste_nr
        nk_storno.naechste_nr += 1
        storno_nr = _belegnr_aus_format(nk_storno.format, heute, _snr)
    else:
        _cnt = db.query(Rechnung).filter(Rechnung.storniert == True).count()  # noqa: E712
        storno_nr = f"STORNO-{str(heute.year)[-2:]}{_cnt + 1:04d}"

    rechnung.storniert = True
    rechnung.storno_grund = data.grund.strip()
    rechnung.storno_datum = heute
    rechnung.storno_rechnungsnummer = storno_nr
    rechnung.immutable = True

    # Lagerführung: genau die Bewegungen dieses Dokuments zurückbuchen (Issue #505)
    _lager_storno(rechnung, db)

    # Verknüpfte Lieferscheine wieder auf "Nicht abgerechnet" setzen
    db.query(Rechnung).filter(Rechnung.lieferschein_zu_rechnung_id == rechnung_id).update(
        {"lieferschein_zu_rechnung_id": None}
    )
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.post("/{rechnung_id}/duplizieren", response_model=RechnungResponse, status_code=201)
def rechnung_duplizieren(rechnung_id: int, mit_positionen: bool = True, db: Session = Depends(get_db)):
    """Issue #560: neue Rechnung (Entwurf) nach dem Muster einer bestehenden - für Kunden mit
    unregelmäßig wiederkehrenden Leistungen. Datum/Leistungsdatum heute, Nummer und Fälligkeit
    wie bei einer neuen Rechnung; Kunde, Adressen, Texte, Steuerfall, Skonto, Rabatt und
    Erfassungsmodus übernommen, Positionen auf Wunsch. Nicht übernommen: Bestellnummer,
    E-Rechnungs-Bemerkung, Notizen, Zahlungen, Anhänge (gehören zur alten Rechnung).
    Läuft über create_rechnung() - Berechnung, Kategorieprüfung und Nummernkreis unverändert.
    Issue #712: ebenso für Angebot (gültig bis mit gleichem Abstand), Auftrag (über
    auftrag_erstellen) und Proforma; Leistungsdatum und Fälligkeit dort nicht vorbelegt."""
    quelle = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not quelle:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    dokument_typ = quelle.dokument_typ or "Rechnung"
    # Issue #712: auch Angebot, Auftrag und Proforma - neuer Entwurf, Status offen
    if quelle.typ != "ausgang" or dokument_typ not in DUPLIZIERBAR:
        raise HTTPException(status_code=422, detail="Duplizieren ist nur für Rechnungen, Angebote, Aufträge und Proformas möglich.")

    positionen = []
    if mit_positionen:
        for p in sorted(quelle.positionen, key=lambda p: p.position_nr or 0):
            if p.abschlag_rechnung_id:
                continue  # verrechnete Abschläge gehören zur alten Schlussrechnung
            positionen.append(RechnungspositionCreate(
                beschreibung=p.beschreibung, menge=p.menge, einheit=p.einheit or "Stück",
                netto=p.netto, rabatt_prozent=p.rabatt_prozent or Decimal("0"), rabatt_betrag=p.rabatt_betrag,
                # §25a speichert in ust_satz 0, der echte Satz steht in ust_satz_25a
                ust_satz=(p.ust_satz_25a if p.differenzbesteuerung and p.ust_satz_25a is not None else p.ust_satz),
                artikel_id=p.artikel_id, kategorie_id=p.kategorie_id,
                differenzbesteuerung=bool(p.differenzbesteuerung),
            ))
    if not positionen:
        # Eine Rechnung braucht mindestens eine Position - leere Zeile zum Ausfüllen, Steuersatz
        # wie die erste Position der Vorlage
        erste = next((p for p in quelle.positionen if not p.abschlag_rechnung_id), None)
        positionen = [RechnungspositionCreate(
            beschreibung="", menge=Decimal("1"), netto=Decimal("0"),
            ust_satz=erste.ust_satz if erste is not None else Decimal("19"),
        )]

    heute = date.today()
    ist_rechnung = dokument_typ == "Rechnung"
    gueltig_bis = None
    if dokument_typ == "Angebot":
        # Gültigkeit mit demselben Abstand zum Datum wie beim Original, sonst 30 Tage
        from datetime import timedelta
        tage = (quelle.gueltig_bis - quelle.datum).days if quelle.gueltig_bis and quelle.datum else 30
        gueltig_bis = heute + timedelta(days=max(tage, 0))
    daten = RechnungCreate(
        typ="ausgang", dokument_typ=dokument_typ, ist_entwurf=True,
        datum=heute, leistung_von=heute if ist_rechnung else None,
        # Proforma: Fälligkeit setzt create_rechnung aus dem Zahlungsziel
        faellig_am=_faelligkeit_vorgabe(db, heute, quelle.kunde_id) if ist_rechnung else None,
        gueltig_bis=gueltig_bis,
        kunde_id=quelle.kunde_id,
        partner_freitext=quelle.partner_freitext, partner_strasse=quelle.partner_strasse,
        partner_hausnummer=quelle.partner_hausnummer, partner_plz=quelle.partner_plz,
        partner_ort=quelle.partner_ort, partner_land=quelle.partner_land,
        empfaenger_adresse_id=quelle.empfaenger_adresse_id, lieferadresse_id=quelle.lieferadresse_id,
        einleitungstext=quelle.einleitungstext, schlusstext=quelle.schlusstext,
        eingabemodus=quelle.eingabemodus or "netto",
        ist_reverse_charge=bool(quelle.ist_reverse_charge), ist_eu_lieferung=bool(quelle.ist_eu_lieferung),
        ist_drittland_leistung=bool(quelle.ist_drittland_leistung),
        ist_ausfuhrlieferung=bool(quelle.ist_ausfuhrlieferung), steuerfrei_4=bool(quelle.steuerfrei_4),
        ist_rc_inland=bool(quelle.ist_rc_inland),
        skonto_prozent=quelle.skonto_prozent, skonto_tage=quelle.skonto_tage,
        rabatt_prozent=quelle.rabatt_prozent or Decimal("0"), rabatt_betrag=quelle.rabatt_betrag,
        positionen=positionen,
    )
    if dokument_typ == "Auftrag":
        return auftrag_erstellen(daten, db)  # eigener Erstellen-Weg mit Auftragsnummer
    return create_rechnung(daten, db)


DUPLIZIERBAR = ("Rechnung", "Angebot", "Auftrag", "Proforma")


@router.post("/{rechnung_id}/ersatzrechnung", response_model=RechnungResponse, status_code=201)
def ersatzrechnung_erstellen(rechnung_id: int, db: Session = Depends(get_db)):
    """Erstellt aus einer stornierten Ausgangsrechnung eine neue Ersatzrechnung (Entwurf).
    Kunde, Positionen und Texte werden 1:1 übernommen (Issue #304); Zahlungsstatus und
    Journal-Bezug werden NICHT übernommen – die Ersatzrechnung ist eine eigenständige,
    unbezahlte neue Rechnung mit eigener Nummer. Original und Ersatz werden beidseitig über
    ersatzrechnung_id / ersatz_fuer_rechnung_id verknüpft."""
    original = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not original:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if original.typ == "eingang":
        return _korrigierte_eingangsrechnung(original, db)
    if original.typ != "ausgang":
        raise HTTPException(status_code=409, detail="Ersatzrechnungen sind nur für Ausgangsrechnungen möglich.")
    if original.dokument_typ != "Rechnung":
        raise HTTPException(status_code=409, detail="Ersatzrechnungen sind nur für reguläre Rechnungen möglich.")
    if not original.storniert:
        raise HTTPException(status_code=409, detail="Nur stornierte Rechnungen können durch eine Ersatzrechnung ersetzt werden.")
    if original.ersatzrechnung_id:
        raise HTTPException(status_code=409, detail="Für diese Rechnung wurde bereits eine Ersatzrechnung erstellt.")

    heute = date.today()
    rechnungsnummer = None  # Issue #465/#551: Nummer erst beim Finalisieren
    unternehmen = db.query(Unternehmen).first()
    zahlungsziel = kunden_zahlungsziel(db, original.kunde_id)  # Issue #633
    if zahlungsziel is None:
        zahlungsziel = getattr(unternehmen, "standard_zahlungsziel", 14) or 14
    from datetime import timedelta
    faellig_am = heute + timedelta(days=int(zahlungsziel))

    ersatz = Rechnung(
        typ="ausgang",
        dokument_typ="Rechnung",
        rechnungsnummer=rechnungsnummer,
        datum=heute,
        faellig_am=faellig_am,
        leistung_von=original.leistung_von,
        leistung_bis=original.leistung_bis,
        kunde_id=original.kunde_id,
        partner_freitext=original.partner_freitext,
        partner_strasse=original.partner_strasse,
        partner_hausnummer=original.partner_hausnummer,
        partner_plz=original.partner_plz,
        partner_ort=original.partner_ort,
        partner_land=original.partner_land,
        lieferadresse_id=original.lieferadresse_id,
        kategorie_id=original.kategorie_id,
        notizen=original.notizen,
        einleitungstext=original.einleitungstext,
        schlusstext=original.schlusstext,
        kunden_bestellnummer=original.kunden_bestellnummer,
        empfaenger_adresse_id=original.empfaenger_adresse_id,  # Issue #495
        bemerkung_erechnung=original.bemerkung_erechnung,
        rabatt_prozent=original.rabatt_prozent,
        rabatt_betrag=original.rabatt_betrag,
        skonto_prozent=original.skonto_prozent,
        skonto_tage=original.skonto_tage,
        # Steuerliche Einordnung wie beim Original - sonst fiele eine ersetzte ig. Lieferung
        # oder EU-Dienstleistung aus UStVA KZ 41/21/43/45 und der ZM (Issue #497)
        ist_reverse_charge=original.ist_reverse_charge,
        ist_eu_lieferung=original.ist_eu_lieferung,
        ist_drittland_leistung=original.ist_drittland_leistung,
        ist_ausfuhrlieferung=original.ist_ausfuhrlieferung,
        ist_rc_inland=bool(original.ist_rc_inland),
        ist_entwurf=True,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        ersatz_fuer_rechnung_id=original.id,
        steuerfrei_4=bool(original.steuerfrei_4),  # Issue #492
        netto_gesamt=original.netto_gesamt,
        ust_gesamt=original.ust_gesamt,
        brutto_gesamt=original.brutto_gesamt,
    )
    db.add(ersatz)
    db.flush()

    for pos in sorted(original.positionen, key=lambda p: p.position_nr):
        db.add(Rechnungsposition(
            rechnung_id=ersatz.id,
            artikel_id=pos.artikel_id,
            position_nr=pos.position_nr,
            beschreibung=pos.beschreibung,
            menge=pos.menge,
            einheit=pos.einheit,
            netto=pos.netto,
            rabatt_prozent=pos.rabatt_prozent,
            rabatt_betrag=pos.rabatt_betrag,  # Issue #713
            ust_satz=pos.ust_satz,
            ust_betrag=pos.ust_betrag,
            brutto=pos.brutto,
            differenzbesteuerung=pos.differenzbesteuerung,
            ek_netto_25a=pos.ek_netto_25a,
            ust_satz_25a=pos.ust_satz_25a,
            kategorie_id=pos.kategorie_id,
            leistungsdatum=pos.leistungsdatum,
        ))

    original.ersatzrechnung_id = ersatz.id
    ersatz.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(ersatz)
    return RechnungResponse.from_orm_extended(ersatz)


def _korrigierte_eingangsrechnung(original: Rechnung, db: Session) -> RechnungResponse:
    """Issue #595: Nach dem Storno einer Eingangsrechnung die korrigierte Rechnung des
    Lieferanten als Entwurf erfassen - Lieferant, Positionen und Kategorie aus dem Original,
    Rechnungsnummer des Lieferanten, Datum und Beleg trägt man selbst ein. Verknüpfung wie bei
    der Ersatzrechnung (ersatzrechnung_id / ersatz_fuer_rechnung_id), damit die Kette bleibt."""
    if original.dokument_typ != "Rechnung":
        raise HTTPException(status_code=409, detail="Nur für Eingangsrechnungen möglich, nicht für Lieferantengutschriften.")
    if not original.storniert:
        raise HTTPException(status_code=409, detail="Nur stornierte Eingangsrechnungen können ersetzt werden.")
    if original.ersatzrechnung_id:
        raise HTTPException(status_code=409, detail="Für diese Eingangsrechnung wurde bereits eine korrigierte Rechnung erfasst.")

    ersatz = Rechnung(
        typ="eingang",
        dokument_typ="Rechnung",
        rechnungsnummer=None,          # interne Nummer beim Finalisieren (Issue #465/#551)
        externe_belegnr=None,          # neue Rechnungsnummer des Lieferanten
        datum=date.today(),
        leistung_von=original.leistung_von,
        leistung_bis=original.leistung_bis,
        lieferant_id=original.lieferant_id,
        partner_freitext=original.partner_freitext,
        partner_strasse=original.partner_strasse,
        partner_hausnummer=original.partner_hausnummer,
        partner_plz=original.partner_plz,
        partner_ort=original.partner_ort,
        partner_land=original.partner_land,
        kategorie_id=original.kategorie_id,
        aufteilung_prozent=original.aufteilung_prozent,  # Issue #617-Folgefund
        aufteilung_kategorie_id=original.aufteilung_kategorie_id,
        notizen=original.notizen,
        eingabemodus=original.eingabemodus,
        rabatt_prozent=original.rabatt_prozent,
        rabatt_betrag=original.rabatt_betrag,
        skonto_prozent=original.skonto_prozent,
        skonto_tage=original.skonto_tage,
        ist_reverse_charge=original.ist_reverse_charge,
        ist_entwurf=True,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        ersatz_fuer_rechnung_id=original.id,
        netto_gesamt=original.netto_gesamt,
        ust_gesamt=original.ust_gesamt,
        brutto_gesamt=original.brutto_gesamt,
    )
    db.add(ersatz)
    db.flush()
    for pos in sorted(original.positionen, key=lambda p: p.position_nr):
        db.add(Rechnungsposition(
            rechnung_id=ersatz.id, artikel_id=pos.artikel_id, position_nr=pos.position_nr,
            beschreibung=pos.beschreibung, menge=pos.menge, einheit=pos.einheit, netto=pos.netto,
            rabatt_prozent=pos.rabatt_prozent, rabatt_betrag=pos.rabatt_betrag,
            ust_satz=pos.ust_satz, ust_betrag=pos.ust_betrag,
            brutto=pos.brutto, differenzbesteuerung=pos.differenzbesteuerung,
            ek_netto_25a=pos.ek_netto_25a, ust_satz_25a=pos.ust_satz_25a, kategorie_id=pos.kategorie_id,
            leistungsdatum=pos.leistungsdatum,
        ))
    original.ersatzrechnung_id = ersatz.id
    db.commit()
    db.refresh(ersatz)
    return RechnungResponse.from_orm_extended(ersatz)


@router.post("/{rechnung_id}/forderungsausfall", response_model=RechnungResponse)
def forderungsausfall_buchen(rechnung_id: int, db: Session = Depends(get_db)):
    """Markiert eine offene/teilweise bezahlte Rechnung als uneinbringlich (ausfall_datum = heute).
    Keine Journalbuchung: Unter Ist-Versteuerung (§20 UStG, die einzige von RechnungsFee
    unterstützte Versteuerungsart) entsteht USt erst bei tatsächlichem Zahlungseingang – für den
    nie gezahlten Restbetrag wurde nie USt fällig, KZ 81/86 sind nicht zu korrigieren (Issue #252).
    Anders bei ig. Lieferungen und EU-Dienstleistungen ab dem Stichtag: sie melden in ZM und
    KZ 41/21 nach der Rechnung (Issue #497), der Ausfall mindert die Meldung im Ausfallmonat
    (§17 Abs. 2 Nr. 1 UStG, utils/zm_meldezeitraum.py)."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.typ != "ausgang":
        raise HTTPException(
            status_code=409,
            detail="Uneinbringlich gilt nur für Forderungen (Ausgangsrechnungen). "
                   "Eingangsrechnungen sind Verbindlichkeiten – dafür gibt es keinen Forderungsausfall (Issue #271).",
        )
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Entwürfe können nicht ausgebucht werden.")
    if rechnung.storniert:
        raise HTTPException(status_code=409, detail="Stornierte Rechnungen können nicht ausgebucht werden.")
    if rechnung.zahlungsstatus == "bezahlt":
        raise HTTPException(status_code=409, detail="Vollständig bezahlte Rechnungen können nicht ausgebucht werden.")
    if rechnung.zahlungsstatus == "uneinbringlich":
        raise HTTPException(status_code=409, detail="Forderung ist bereits ausgebucht.")

    rechnung.zahlungsstatus = "uneinbringlich"
    rechnung.ausfall_datum = date.today()
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


def _gutschrift_original(rechnung_id: int, db: Session) -> Rechnung:
    """Rechnung laden und prüfen, ob dazu (noch) eine Gutschrift möglich ist."""
    original = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not original:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if original.dokument_typ == "Gutschrift":
        raise HTTPException(status_code=409, detail="Aus einer Gutschrift kann keine weitere Gutschrift erstellt werden.")
    if original.storniert:
        raise HTTPException(status_code=409, detail="Stornierte Rechnungen können nicht als Vorlage für eine Gutschrift dienen.")
    if original.verrechnet_in_rechnung_id:
        raise HTTPException(
            status_code=409,
            detail="Diese Abschlagsrechnung ist bereits in einer Schlussrechnung verrechnet - storniere/bearbeite stattdessen die Schlussrechnung.",
        )

    # Prüfen ob bereits der volle Betrag durch finalisierte Gutschriften abgedeckt ist
    restbetrag = _gutschrift_restbetrag(original, db)
    if restbetrag <= Decimal("0.01"):   # 1 Cent Toleranz
        def _euro(v: Decimal) -> str:
            return f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
        raise HTTPException(
            status_code=409,
            detail=(
                f"Der Rechnungsbetrag ({_euro(abs(original.brutto_gesamt))}) ist bereits vollständig "
                f"durch bestehende Gutschriften abgedeckt. Storniere eine Gutschrift, um eine neue erstellen zu können."
            ),
        )

    return original


def _gutschrift_kopf(original: Rechnung, datum: date) -> Rechnung:
    """Leerer Gutschrift-Entwurf mit Partner, Kategorie und Steuerkennzeichen des Originals."""
    return Rechnung(
        typ=original.typ,
        dokument_typ="Gutschrift",
        gutschrift_zu_rechnung_id=original.id,
        # Issue #465/#551: Nummer aus dem Gutschrift-Kreis erst beim Finalisieren (_nummer_beim_finalisieren)
        rechnungsnummer=None,
        datum=datum,
        faellig_am=None,
        kunde_id=original.kunde_id,
        lieferant_id=original.lieferant_id,
        partner_freitext=original.partner_freitext,
        partner_strasse=original.partner_strasse,
        partner_hausnummer=original.partner_hausnummer,
        partner_plz=original.partner_plz,
        partner_ort=original.partner_ort,
        partner_land=original.partner_land,
        kategorie_id=original.kategorie_id,
        # Issue #617-Folgefund: privater/nicht abziehbarer Anteil wie auf der Rechnung
        aufteilung_prozent=original.aufteilung_prozent,
        aufteilung_kategorie_id=original.aufteilung_kategorie_id,
        notizen=None,
        kunden_bestellnummer=original.kunden_bestellnummer,
        empfaenger_adresse_id=original.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=original.lieferadresse_id,
        bemerkung_erechnung=original.bemerkung_erechnung,
        skonto_prozent=None,
        skonto_tage=None,
        # Rabatt und Eingabeart wie im Original, damit eine spätere Neuberechnung (Formular)
        # dieselben Beträge ergibt; der Euro-Rabatt bleibt positiv (_berechne_rechnung mindert
        # immer Richtung null)
        eingabemodus=original.eingabemodus,
        rabatt_prozent=original.rabatt_prozent,
        rabatt_betrag=original.rabatt_betrag,
        ist_entwurf=True,
        ist_reverse_charge=original.ist_reverse_charge,
        ist_eu_lieferung=original.ist_eu_lieferung,
        ist_drittland_leistung=original.ist_drittland_leistung,
        ist_ausfuhrlieferung=original.ist_ausfuhrlieferung,
        steuerfrei_4=bool(original.steuerfrei_4),
        ist_rc_inland=bool(original.ist_rc_inland),
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        netto_gesamt=Decimal("0.00"),
        ust_gesamt=Decimal("0.00"),
        brutto_gesamt=Decimal("0.00"),
    )


def _normiere_belegnr(nr: str | None) -> str:
    """Rechnungsnummern vergleichen: Groß-/Kleinschreibung, Leer- und Trennzeichen egal."""
    return re.sub(r"[^0-9a-zäöüß]", "", (nr or "").lower())


def _belegnr_ohne_nullen(nr: str | None) -> list[str]:
    """Wie _normiere_belegnr, zusätzlich ohne führende Nullen: RE-0042 = RE-42. Die Ziffernblöcke
    bleiben getrennt, damit 1-01 nicht als 11 gilt."""
    return [t.lstrip("0") or "0" for t in re.findall(r"\d+|[a-zäöüß]+", (nr or "").lower())]


def _gutschrift_ziele(ergebnis, lieferant_ids: list[int], db: Session) -> list[GutschriftZiel]:
    """Issue #658: Eingangsrechnungen des Lieferanten, zu denen die importierte Gutschrift gehören
    kann. Nennt die E-Rechnung eine davon (BT-25), kommt nur diese zurück, sonst alle zur Auswahl.
    Ist die genannte Rechnung da, aber nicht verwendbar, steht der Grund in der Warnung."""
    bezug = _normiere_belegnr(ergebnis.gutschrift_bezug)
    rechnungen = (
        db.query(Rechnung)
        .filter(
            Rechnung.typ == "eingang", Rechnung.dokument_typ == "Rechnung",
            Rechnung.lieferant_id.in_(lieferant_ids),
        )
        .order_by(Rechnung.datum.desc(), Rechnung.id.desc())
        .all()
    ) if lieferant_ids else []

    genannte = [r for r in rechnungen if bezug and _normiere_belegnr(r.externe_belegnr) == bezug]
    if bezug and not genannte:
        ohne_nullen = _belegnr_ohne_nullen(ergebnis.gutschrift_bezug)
        genannte = [r for r in rechnungen if _belegnr_ohne_nullen(r.externe_belegnr) == ohne_nullen]
        if len({_normiere_belegnr(r.externe_belegnr) for r in genannte}) > 1:
            genannte = []  # nicht eindeutig: auswählen lassen
    # Nach Storno und korrigierter Erfassung gibt es dieselbe Lieferantennummer zweimal
    genannte = [r for r in genannte if not r.storniert] or genannte
    grund = None
    if genannte:
        rechnungen = genannte
        if genannte[0].storniert:
            grund = "ist storniert"
        elif all(r.ist_entwurf for r in genannte):
            grund = "ist noch ein Entwurf. Finalisiere sie zuerst und importiere die Gutschrift dann erneut"

    ziele = []
    for r in rechnungen:
        if r.storniert or r.ist_entwurf:
            continue
        rest = _gutschrift_restbetrag(r, db)
        if rest <= Decimal("0.01"):
            if genannte:
                grund = "ist bereits vollständig gutgeschrieben"
            continue
        ziele.append(GutschriftZiel(
            id=r.id, nummer=r.externe_belegnr or r.rechnungsnummer or f"#{r.id}", datum=r.datum,
            brutto=r.brutto_gesamt, restbetrag=rest, treffer=bool(genannte),
        ))

    zu = f" zu Rechnung {ergebnis.gutschrift_bezug}" if ergebnis.gutschrift_bezug else ""
    if ziele and genannte:
        ergebnis.warnungen[0] = f"Diese E-Rechnung ist eine Gutschrift{zu}."
    elif ziele:
        ergebnis.warnungen[0] = (
            f"Diese E-Rechnung ist eine Gutschrift{zu}. "
            + ("Diese Rechnung ist nicht erfasst. " if zu else "")
            + "Wähle unten die Eingangsrechnung aus, zu der sie gehört."
        )
    elif grund:
        ergebnis.warnungen[0] = f"Diese E-Rechnung ist eine Gutschrift{zu}. Die Rechnung {grund}."
    return ziele


def _gutschrift_kategorie(original: Rechnung, beschreibung: str, ust_satz: Decimal) -> int | None:
    """Kategorie einer importierten Gutschrift-Position aus den Positionen des Originals: gleicher
    Text, sonst gleicher Steuersatz, sonst alle - jeweils die Kategorie mit dem höchsten Betrag."""
    def text(t: str | None) -> str:
        # Der Import stellt die Menge voran („2 Stück × Ware“), sie ist in der Gutschrift oft kleiner
        return re.sub(r"^[\d.,]+[^×]{0,30}×\s*", "", re.sub(r"\s+", " ", (t or "").strip().lower()))

    positionen = [p for p in original.positionen if p.kategorie_id or original.kategorie_id]
    gleicher_text = [p for p in positionen if text(p.beschreibung) == text(beschreibung)]
    gleicher_satz = [p for p in positionen if p.ust_satz == ust_satz]
    summen: dict[int, Decimal] = {}
    for p in gleicher_text or gleicher_satz or positionen:
        kat = p.kategorie_id or original.kategorie_id
        summen[kat] = summen.get(kat, Decimal("0")) + abs(p.brutto or Decimal("0"))
    return max(summen, key=summen.get) if summen else original.kategorie_id


def _iso_datum(wert: str | None) -> date | None:
    try:
        return date.fromisoformat((wert or "")[:10])
    except ValueError:
        return None


@router.post("/{rechnung_id}/gutschrift-import", response_model=RechnungResponse, status_code=201)
def gutschrift_importieren(rechnung_id: int, datei: UploadFile = File(...), db: Session = Depends(get_db)):
    """Issue #658: Gutschrift-Entwurf zu einer Eingangsrechnung aus der E-Rechnung des Lieferanten.
    Positionen, Beträge, Datum und Nummer kommen aus der Datei, Kategorie und Steuerkennzeichen vom
    Original. Die Datei hängt der Import danach wie bei einer Rechnung als Beleg an."""
    original = _gutschrift_original(rechnung_id, db)
    if original.typ != "eingang" or original.dokument_typ != "Rechnung" or original.ist_entwurf:
        raise HTTPException(status_code=409, detail="Die Gutschrift braucht eine finalisierte Eingangsrechnung.")
    ergebnis = analysiere_datei(datei.filename or "", datei.file.read())
    if not ergebnis.ist_gutschrift:
        raise HTTPException(status_code=422, detail="Die Datei ist keine Gutschrift im E-Rechnungs-Format.")
    if not ergebnis.positionen:
        raise HTTPException(status_code=422, detail="In der E-Rechnung wurden keine Positionen gefunden.")

    felder = ergebnis.felder
    nummer = (felder.get("externe_belegnr") or "").strip()[:50] or None
    if nummer:
        vorhandene = db.query(Rechnung).filter(
            Rechnung.typ == "eingang", Rechnung.dokument_typ == "Gutschrift",
            Rechnung.lieferant_id == original.lieferant_id, Rechnung.storniert == False,  # noqa: E712
        ).all()
        if any(_normiere_belegnr(g.externe_belegnr) == _normiere_belegnr(nummer) for g in vorhandene):
            raise HTTPException(status_code=409, detail=f"Die Gutschrift {nummer} dieses Lieferanten ist bereits erfasst.")

    gutschrift = _gutschrift_kopf(original, _iso_datum(felder.get("datum")) or date.today())
    gutschrift.externe_belegnr = nummer
    gutschrift.eingabemodus = ergebnis.positionen_modus
    gutschrift.rabatt_prozent = Decimal("0")
    gutschrift.rabatt_betrag = None
    gutschrift.bemerkung_erechnung = None
    von, bis = _iso_datum(felder.get("leistung_von")), _iso_datum(felder.get("leistung_bis"))
    gutschrift.leistung_von = von
    gutschrift.leistung_bis = bis if von and bis and bis >= von else None

    # Eine E-Rechnung-Gutschrift trägt positive Beträge. Manche Aussteller schreiben sie negativ,
    # dann ist das Vorzeichen schon gedreht. Der Einzelpreis bleibt positiv, die Menge trägt es.
    def zahl(wert) -> Decimal | None:
        try:
            return Decimal(str(wert)) if wert not in (None, "") else None
        except ArithmeticError:
            return None

    roh = [(p, zahl(p.menge) or Decimal("1"), zahl(p.netto) or Decimal("0")) for p in ergebnis.positionen]
    brutto_xml = zahl(felder.get("gesamt_brutto"))
    massgeblich = brutto_xml if brutto_xml else sum((m * n for _, m, n in roh), Decimal("0"))
    drehen = Decimal("-1") if massgeblich > 0 else Decimal("1")
    positionen = [
        RechnungspositionCreate(
            beschreibung=p.beschreibung, einheit=p.einheit,
            menge=menge * drehen * (-1 if netto < 0 else 1), netto=abs(netto),
            ust_satz=zahl(p.ust_satz) or Decimal("0"),
            kategorie_id=_gutschrift_kategorie(original, p.beschreibung, zahl(p.ust_satz) or Decimal("0")),
        )
        for p, menge, netto in roh
    ]
    steuerfrei = bool(
        original.ist_reverse_charge or original.ist_eu_lieferung or original.ist_drittland_leistung
        or original.ist_ausfuhrlieferung or original.steuerfrei_4
    )
    # §13b/ig. Erwerb: 0 % in der XML, die Steuer richtet sich wie beim Original nach der Kategorie (#459)
    positionen, additiv = _reverse_charge_positionen(db, "eingang", positionen, original.kategorie_id)
    summen = _berechne_rechnung(
        positionen, gutschrift.eingabemodus, Decimal("0"), None, False, steuerfrei, additiv)
    kopf = SimpleNamespace(
        positionen=positionen,
        netto_gesamt_override=zahl(felder.get("gesamt_netto")),
        ust_gesamt_override=zahl(felder.get("gesamt_ust")),
        brutto_gesamt_override=brutto_xml,
    )
    for feld in ("netto_gesamt_override", "ust_gesamt_override", "brutto_gesamt_override"):
        if getattr(kopf, feld) is not None:
            setattr(kopf, feld, (getattr(kopf, feld) * drehen).quantize(_Q2, ROUND_HALF_UP))
    if _overrides_plausibel(kopf, summen):  # Cent-Rundung des Lieferanten übernehmen (#450)
        gutschrift.netto_gesamt = kopf.netto_gesamt_override
        gutschrift.ust_gesamt = kopf.ust_gesamt_override
        gutschrift.brutto_gesamt = kopf.brutto_gesamt_override
    else:
        gutschrift.netto_gesamt = summen.netto_gesamt
        gutschrift.ust_gesamt = summen.ust_gesamt
        gutschrift.brutto_gesamt = summen.brutto_gesamt

    db.add(gutschrift)
    db.flush()
    for nr, (pos, erg) in enumerate(zip(positionen, summen.positionen), start=1):
        db.add(Rechnungsposition(
            rechnung_id=gutschrift.id, position_nr=nr, beschreibung=pos.beschreibung, menge=pos.menge,
            einheit=pos.einheit, netto=pos.netto, rabatt_prozent=Decimal("0"), ust_satz=erg.ust_satz,
            ust_betrag=erg.ust_betrag, brutto=erg.brutto, kategorie_id=pos.kategorie_id,
        ))
    db.commit()
    db.refresh(gutschrift)
    resp = RechnungResponse.from_orm_extended(gutschrift)
    resp.gutschrift_zu_rechnung_nr = original.rechnungsnummer or f"#{original.id}"
    return resp


@router.post("/{rechnung_id}/gutschrift", response_model=RechnungResponse, status_code=201)
def create_gutschrift(rechnung_id: int, db: Session = Depends(get_db)):
    """Erstellt eine Gutschrift aus einer bestehenden Rechnung (Ausgang: Kundengutschrift,
    Eingang: Lieferantengutschrift, Issue #364). Alle Positionen werden übernommen
    (Mengen negiert), eigene GS-Nummer (gemeinsamer Nummernkreis für beide Richtungen),
    Entwurf. typ bleibt wie beim Original erhalten."""
    original = _gutschrift_original(rechnung_id, db)
    orig_nr = original.rechnungsnummer or f"#{original.id}"
    gutschrift = _gutschrift_kopf(original, date.today())
    db.add(gutschrift)
    db.flush()

    for nr_pos, pos in enumerate(
        sorted(original.positionen, key=lambda p: p.position_nr), start=1
    ):
        # pos.netto ist der Einzelpreis (bleibt positiv, Menge trägt das Vorzeichen für die
        # PDF-Gesamtspalte netto*menge). pos.ust_betrag/.brutto sind bereits fertige
        # Positionssummen (inkl. Menge, Issue #332) - beim Kopieren auf die Gutschrift-Position
        # (negative Menge) müssen sie mit umgedrehtem Vorzeichen übernommen werden, sonst
        # widersprechen sie der eigenen (negativen) Menge dieser Zeile.
        menge_neg = -(pos.menge)

        neue_pos = Rechnungsposition(
            rechnung_id=gutschrift.id,
            artikel_id=pos.artikel_id,
            position_nr=nr_pos,
            beschreibung=pos.beschreibung,
            menge=menge_neg,
            einheit=pos.einheit,
            netto=pos.netto,
            rabatt_prozent=pos.rabatt_prozent,
            rabatt_betrag=pos.rabatt_betrag,  # Issue #713
            ust_satz=pos.ust_satz,
            ust_betrag=-pos.ust_betrag,
            brutto=-pos.brutto,
            kategorie_id=pos.kategorie_id or original.kategorie_id,
            differenzbesteuerung=pos.differenzbesteuerung,
            ek_netto_25a=pos.ek_netto_25a,
            ust_satz_25a=pos.ust_satz_25a,
            leistungsdatum=pos.leistungsdatum,
        )
        db.add(neue_pos)

    # Summen gespiegelt statt aus netto × Menge nachgerechnet: das ignorierte Rechnungs- und
    # Positionsrabatt und las den Einzelpreis bei Brutto-Eingabe als Netto - die Gutschrift
    # war dann höher als die Rechnung und ließ sich nicht finalisieren. Die gespeicherten
    # Summen des Originals berücksichtigen auch Reverse Charge (#459) und XML-Import-Summen.
    gutschrift.netto_gesamt = -(original.netto_gesamt or Decimal("0"))
    gutschrift.ust_gesamt = -(original.ust_gesamt or Decimal("0"))
    gutschrift.brutto_gesamt = -(original.brutto_gesamt or Decimal("0"))

    db.commit()
    db.refresh(gutschrift)
    resp = RechnungResponse.from_orm_extended(gutschrift)
    resp.gutschrift_zu_rechnung_nr = orig_nr
    return resp


def _dominante_gruppe(rechnung: "Rechnung", db: Session) -> tuple[Decimal, "int | None", "Kategorie | None"]:
    """Ermittelt USt-Satz und Kategorie einer Rechnung/Gutschrift anhand der dominanten
    Positionsgruppe (höchster Betrag) - dieselbe Vereinfachung wie in forderungen.py
    forderung_verrechnen() (keine positionsweise Aufteilung, ein Journal-Eintrag für die
    gesamte Verrechnung). abs() nötig, da Gutschrift-Positionen negative Beträge tragen
    (forderung_verrechnen() operiert nie auf einer Gutschrift, daher dort ohne abs()).
    """
    if not rechnung.positionen:
        kat = rechnung.kategorie
        return Decimal("0"), rechnung.kategorie_id, kat
    satz_gruppen: dict[int, Decimal] = {}
    kat_gruppen: dict[int | None, Decimal] = {}
    for pos in rechnung.positionen:
        s = int(pos.ust_satz_25a if pos.differenzbesteuerung and pos.ust_satz_25a else pos.ust_satz)
        gewicht = abs(pos.brutto)
        satz_gruppen[s] = satz_gruppen.get(s, Decimal("0")) + gewicht
        kat_gruppen[pos.kategorie_id] = kat_gruppen.get(pos.kategorie_id, Decimal("0")) + gewicht
    satz = Decimal(str(max(satz_gruppen, key=lambda s: satz_gruppen[s]))) if satz_gruppen else Decimal("0")
    kat_id = max(kat_gruppen, key=lambda k: kat_gruppen[k]) if kat_gruppen else None
    if kat_id is None:
        kat_id = rechnung.kategorie_id
    if kat_id is None and rechnung.typ == "ausgang":
        # Ausgangsrechnungen/-gutschriften fuehren nie ein eigenes kategorie_id je Position
        # (keine UI dafuer, siehe zahlung_bar_erstellen) - ohne diesen Fallback wuerde die
        # Verrechnung ohne Kategorie/Erloeskonto gebucht (Issue #366, analog zum Fix in
        # forderung_verrechnen() fuer denselben zugrundeliegenden Fall).
        kat_id = _erloes_kategorie(db, rechnung)[0]
    kat = db.query(Kategorie).filter(Kategorie.id == kat_id).first() if kat_id else None
    return satz, kat_id, kat


def verrechnung_steuerfelder(
    rechnung: "Rechnung", kat: "Kategorie | None", satz: Decimal, betrag: Decimal, ist_ku: bool,
) -> dict:
    """Steuerfelder einer Verrechnungsbuchung (Gutschrift oder Guthaben mit einer Rechnung), wie bei
    der normalen Zahlung (_erstelle_eintrag): Reverse Charge ist im Betrag nicht enthalten, sondern
    kommt obendrauf; Einfuhrumsatzsteuer ist der Betrag selbst. betrag ist bei Gutschriften negativ.
    Issue #613: Kleinunternehmer §19 UStG nie mit Vorsteuerabzug."""
    art = "Einnahme" if rechnung.typ == "ausgang" else "Ausgabe"
    ust03, ust04 = _ust_konto(art, satz) if satz > 0 else (None, None)
    sonderfall = None
    if art == "Ausgabe":
        sonderfall, ust03, ust04 = _klassifiziere_sonderfall(kat, rechnung.ist_reverse_charge, satz, ust03, ust04)
    if sonderfall == "einfuhr_ust":
        netto, ust = Decimal("0.00"), betrag
    elif sonderfall and satz > 0:
        netto, ust = betrag, (betrag * satz / 100).quantize(_Q2, ROUND_HALF_UP)
    elif satz > 0:
        netto = (betrag * 100 / (100 + satz)).quantize(_Q2, ROUND_HALF_UP)
        ust = (betrag - netto).quantize(_Q2, ROUND_HALF_UP)
    else:
        netto, ust = betrag, Decimal("0.00")
    vst_abzug = art == "Ausgabe" and (satz > 0 or sonderfall == "einfuhr_ust") and not ist_ku
    return dict(
        konto_ust_skr03=ust03, konto_ust_skr04=ust04, art=art, netto_betrag=netto, ust_satz=satz, ust_betrag=ust,
        vorsteuer_betrag=_berechne_vorsteuer(ust, vst_abzug, kat, bool(sonderfall)), brutto_betrag=betrag,
        vorsteuerabzug=vst_abzug, steuerbefreiung_grund="§19 UStG" if ist_ku else None,
        ist_ig_erwerb=(sonderfall == "ig_erwerb"), ust_sonderfall=sonderfall,
    )


class GutschriftVerrechnenRequest(BaseModel):
    rechnung_id: int


class GutschriftVerrechnenResult(BaseModel):
    gutschrift: RechnungResponse
    rechnung: RechnungResponse
    betrag: Decimal


@router.post("/{gutschrift_id}/verrechnen", response_model=GutschriftVerrechnenResult)
def gutschrift_verrechnen(gutschrift_id: int, data: GutschriftVerrechnenRequest, db: Session = Depends(get_db)):
    """Verrechnet eine offene Gutschrift direkt mit einer offenen Rechnung desselben Partners
    (Issue #366) - ohne Bankbewegung/Kassenvorgang. Bucht zwei Journaleinträge (einen je
    Dokument, jeweils zahlungsart="Verrechnung"), da hier - anders als bei der bestehenden
    Kunden-/Lieferantenguthaben-Verrechnung in forderungen.py - KEINE Seite vorher schon
    gebucht war (beide Dokumente sind bis hierhin unbezahlt/offen). Nutzt dieselbe Kategorie-/
    USt-Vereinfachung (dominante Gruppe statt Positionsaufteilung, siehe _dominante_gruppe())
    wie forderung_verrechnen() - kein §25a in dieser Verrechnung.
    """
    gutschrift = db.query(Rechnung).filter(Rechnung.id == gutschrift_id).first()
    if not gutschrift:
        raise HTTPException(status_code=404, detail="Gutschrift nicht gefunden.")
    if gutschrift.dokument_typ != "Gutschrift":
        raise HTTPException(status_code=400, detail="Nur Gutschriften können auf diesem Weg verrechnet werden.")
    if gutschrift.ist_entwurf:
        raise HTTPException(status_code=409, detail="Entwurf zuerst finalisieren.")
    if gutschrift.storniert:
        raise HTTPException(status_code=409, detail="Stornierte Gutschrift.")

    rechnung = db.query(Rechnung).filter(Rechnung.id == data.rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    if rechnung.id == gutschrift.id:
        raise HTTPException(status_code=400, detail="Gutschrift kann nicht mit sich selbst verrechnet werden.")
    if rechnung.dokument_typ != "Rechnung":
        raise HTTPException(status_code=400, detail="Verrechnung ist nur gegen reguläre Rechnungen möglich.")
    if rechnung.ist_entwurf:
        raise HTTPException(status_code=409, detail="Zielrechnung ist noch Entwurf.")
    if rechnung.storniert:
        raise HTTPException(status_code=409, detail="Zielrechnung ist storniert.")
    if rechnung.typ != gutschrift.typ:
        raise HTTPException(
            status_code=400,
            detail="Gutschrift und Rechnung müssen dieselbe Richtung haben (Ausgang/Eingang).",
        )
    if gutschrift.typ == "ausgang":
        if not gutschrift.kunde_id or rechnung.kunde_id != gutschrift.kunde_id:
            raise HTTPException(status_code=400, detail="Kunde von Gutschrift und Rechnung stimmt nicht überein.")
    else:
        if not gutschrift.lieferant_id or rechnung.lieferant_id != gutschrift.lieferant_id:
            raise HTTPException(status_code=400, detail="Lieferant von Gutschrift und Rechnung stimmt nicht überein.")

    gutschrift_rest = abs(gutschrift.brutto_gesamt - (gutschrift.bezahlt_betrag or Decimal("0")))
    if gutschrift_rest <= Decimal("0.004"):
        raise HTTPException(status_code=409, detail="Gutschrift ist bereits vollständig verrechnet/erstattet.")
    rechnung_rest = rechnung.brutto_gesamt - (rechnung.bezahlt_betrag or Decimal("0"))
    if rechnung_rest <= Decimal("0.004"):
        raise HTTPException(status_code=409, detail="Rechnung ist bereits vollständig bezahlt.")

    betrag = min(gutschrift_rest, rechnung_rest)
    heute = date.today()
    beleg_gs = gutschrift.rechnungsnummer or f"#{gutschrift.id}"
    beleg_re = rechnung.rechnungsnummer or f"#{rechnung.id}"

    gs_satz, gs_kat_id, gs_kat = _dominante_gruppe(gutschrift, db)
    re_satz, re_kat_id, re_kat = _dominante_gruppe(rechnung, db)
    if re_kat_id is None and rechnung.typ == "eingang":
        raise HTTPException(
            status_code=422,
            detail="Bitte zuerst eine Kategorie für die Rechnung hinterlegen – die Verrechnung kann sonst nicht korrekt verbucht werden.",
        )
    if gs_kat_id is None and gutschrift.typ == "eingang":
        raise HTTPException(
            status_code=422,
            detail="Bitte zuerst eine Kategorie für die Gutschrift hinterlegen – die Verrechnung kann sonst nicht korrekt verbucht werden.",
        )

    _unt613 = db.query(Unternehmen).first()
    ist_ku = bool(_unt613 and _unt613.ist_kleinunternehmer)
    gs_eintrag = Journaleintrag(
        datum=heute, belegnr=_naechste_belegnr_journal(db, heute),
        beschreibung=f"Verrechnung Gutschrift {beleg_gs} mit Rechnung {beleg_re}",
        kategorie_id=gs_kat_id,
        konto_skr03=gs_kat.konto_skr03 if gs_kat else None,
        konto_skr04=gs_kat.konto_skr04 if gs_kat else None,
        zahlungsart="Verrechnung",
        rechnung_id=gutschrift.id, immutable=True,
        **verrechnung_steuerfelder(gutschrift, gs_kat, gs_satz, -betrag, ist_ku),
    )
    gs_eintrag.signatur = signatur_journaleintrag(gs_eintrag)
    db.add(gs_eintrag)
    if gutschrift.typ == "eingang":  # Issue #617-Folgefund
        aufteilung_abspalten(db, gs_eintrag, gutschrift.aufteilung_prozent, gutschrift.aufteilung_kategorie_id)

    re_eintrag = Journaleintrag(
        datum=heute, belegnr=_naechste_belegnr_journal(db, heute),
        beschreibung=f"Verrechnung Rechnung {beleg_re} mit Gutschrift {beleg_gs}",
        kategorie_id=re_kat_id,
        konto_skr03=re_kat.konto_skr03 if re_kat else None,
        konto_skr04=re_kat.konto_skr04 if re_kat else None,
        zahlungsart="Verrechnung",
        rechnung_id=rechnung.id, immutable=True,
        **verrechnung_steuerfelder(rechnung, re_kat, re_satz, betrag, ist_ku),
    )
    re_eintrag.signatur = signatur_journaleintrag(re_eintrag)
    db.add(re_eintrag)
    if rechnung.typ == "eingang":
        aufteilung_abspalten(db, re_eintrag, rechnung.aufteilung_prozent, rechnung.aufteilung_kategorie_id)

    db.flush()
    _aktualisiere_zahlungsstatus(gutschrift)
    _aktualisiere_zahlungsstatus(rechnung)

    db.commit()
    db.refresh(gutschrift)
    db.refresh(rechnung)
    return GutschriftVerrechnenResult(
        gutschrift=RechnungResponse.from_orm_extended(gutschrift),
        rechnung=RechnungResponse.from_orm_extended(rechnung),
        betrag=betrag,
    )


@router.get("/{rechnung_id}/zahlungen", response_model=list[ZahlungKompakt])
def get_rechnung_zahlungen(rechnung_id: int, db: Session = Depends(get_db)):
    """Alle verknüpften Journaleinträge für eine Rechnung."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    # Issue #448: eigener ZahlungKompakt-Aufbau vergaß das Pflichtfeld beschreibung (500 bei
    # jeder Rechnung mit Zahlung) und hätte storniert/ist_storno nie gesetzt - stattdessen
    # dieselbe Liste wie RechnungResponse.zahlungen, inkl. Storno-Kennzeichnung.
    return RechnungResponse.from_orm_extended(rechnung).zahlungen


# ---------------------------------------------------------------------------
# Beleg-Upload / Download / Löschen
# ---------------------------------------------------------------------------

# Dokumente ohne GoBD-Bindung - ihr Beleg bleibt jederzeit änderbar (Issue #575)
BELEG_FREI_DOKUMENTTYPEN = ("Angebot", "Auftrag", "Proforma")


def beleg_festgeschrieben(rechnung: Rechnung) -> bool:
    """Issue #575: Der Beleg einer finalisierten Rechnung ist der archivierte Originalbeleg
    (GoBD) - er darf weder gelöscht noch ersetzt werden. Entwürfe bleiben korrigierbar, ein
    fehlender Beleg darf jederzeit nachgereicht werden."""
    return (
        rechnung.beleg_id is not None
        and not rechnung.ist_entwurf
        and rechnung.dokument_typ not in BELEG_FREI_DOKUMENTTYPEN
    )


def _pruefe_beleg_aenderbar(rechnung: Rechnung, aktion: str) -> None:
    if beleg_festgeschrieben(rechnung):
        raise HTTPException(
            status_code=409,
            detail=f"Der Beleg dieser Rechnung ist festgeschrieben (GoBD) und kann nicht mehr {aktion} werden. "
                   "Korrekturen laufen über ein Storno.",
        )


@router.post("/{rechnung_id}/beleg", response_model=BelegResponse, status_code=201)
async def upload_beleg(rechnung_id: int, datei: UploadFile = File(...), db: Session = Depends(get_db)):
    """Dateianhang (PDF/Bild) an eine Rechnung hängen."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    _pruefe_beleg_aenderbar(rechnung, "ersetzt")

    mime = datei.content_type or ""
    inhalt = await datei.read()
    # Issue #610: importierte XRechnung/ZUGFeRD-XML ist selbst das Original des Lieferanten -
    # nur annehmen, wenn sie als E-Rechnung erkannt wird (Typ je nach Quelle unterschiedlich)
    ist_xml = mime in XML_MIME_TYPES or (
        mime in ("", "application/octet-stream") and (datei.filename or "").lower().endswith(".xml")
    )
    if ist_xml:
        if analysiere_datei("beleg.xml", inhalt).format not in ("xrechnung", "zugferd"):
            raise HTTPException(status_code=422, detail="Die XML-Datei ist keine E-Rechnung (XRechnung oder ZUGFeRD).")
        mime = "application/xml"
    elif mime not in ERLAUBTE_MIME_TYPES:
        raise HTTPException(status_code=422, detail=f"Dateityp '{mime}' nicht erlaubt. Erlaubt: PDF, JPEG, PNG, TIFF, E-Rechnung (XML).")

    sha256 = hashlib.sha256(inhalt).hexdigest()

    jetzt = datetime.now()
    ziel_dir = BELEG_DIR / str(jetzt.year) / jetzt.strftime("%m")
    ziel_dir.mkdir(parents=True, exist_ok=True)

    original = Path(datei.filename or "beleg")
    stem = original.stem[:50]
    suffix = ".xml" if ist_xml else (original.suffix.lower() or ".bin")
    dateiname_lokal = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    rel_pfad = f"belege/{jetzt.year}/{jetzt.strftime('%m')}/{dateiname_lokal}"

    (ziel_dir / dateiname_lokal).write_bytes(inhalt)

    # Alten Beleg ersetzen (nur Entwurf, s. o.) - Dateien erst nach dem Commit entfernen und nur,
    # wenn den Beleg nichts anderes mehr verwendet (Issue #575)
    alte_dateien: list[Path] = []
    if rechnung.beleg_id:
        alte_id = rechnung.beleg_id
        rechnung.beleg_id = None
        db.flush()
        alte_dateien = _beleg_loeschen_wenn_unbenutzt(alte_id, db)

    # PDF/A-Konvertierung: ZUGFeRD/XRechnung ist bereits PDF/A-3
    pdfa_pfad_rel: str | None = None
    if mime == "application/pdf":
        try:
            ergebnis = analysiere_datei(datei.filename or "", inhalt)
            if ergebnis.format in ("zugferd", "xrechnung"):
                # Eingebettetes XML → bereits normiertes PDF/A-3
                pdfa_pfad_rel = rel_pfad
        except Exception:
            pass

    beleg = Beleg(
        dateiname=rel_pfad,
        original_name=datei.filename or "beleg",
        mime_type=mime,
        dateigroesse=len(inhalt),
        sha256=sha256,
        beleg_pdfa_pfad=pdfa_pfad_rel,
    )
    db.add(beleg)
    db.flush()
    rechnung.beleg_id = beleg.id
    db.commit()
    _dateien_entfernen(alte_dateien)
    db.refresh(beleg)

    # Konvertierung zu PDF/A (asynchron im Hintergrundthread, blockiert Antwort nicht);
    # eine XML-E-Rechnung bleibt unverändert das Original (Issue #610)
    if pdfa_pfad_rel is None and not ist_xml:
        import threading
        beleg_id = beleg.id
        src_pfad = ziel_dir / dateiname_lokal
        beleg_mime = mime

        def _konvertiere_hintergrund():
            from database.connection import SessionLocal as _Session
            pdfa_path = konvertiere_zu_pdfa(src_pfad, beleg_mime)
            if pdfa_path and pdfa_path.exists():
                pfad_relativ = f"belege/{jetzt.year}/{jetzt.strftime('%m')}/{pdfa_path.name}"
                _db = _Session()
                try:
                    b = _db.query(Beleg).filter(Beleg.id == beleg_id).first()
                    if b:
                        b.beleg_pdfa_pfad = pfad_relativ
                        _db.commit()
                finally:
                    _db.close()

        threading.Thread(target=_konvertiere_hintergrund, daemon=True).start()

    return BelegResponse.from_beleg(beleg)


@router.get("/{rechnung_id}/beleg")
def download_beleg(
    rechnung_id: int,
    version: str = Query("original", description="'original' oder 'pdfa'"),
    db: Session = Depends(get_db),
):
    """Angehängte Datei einer Rechnung herunterladen. Mit ?version=pdfa die PDF/A-Version."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung or not rechnung.beleg_id:
        raise HTTPException(status_code=404, detail="Kein Beleg vorhanden.")
    beleg = db.query(Beleg).filter(Beleg.id == rechnung.beleg_id).first()
    if not beleg:
        raise HTTPException(status_code=404, detail="Beleg-Datensatz nicht gefunden.")

    if version == "pdfa":
        if not beleg.beleg_pdfa_pfad:
            raise HTTPException(status_code=404, detail="Keine PDF/A-Version verfügbar.")
        pfad = APP_DATA_DIR / "uploads" / beleg.beleg_pdfa_pfad
        if not pfad.exists():
            raise HTTPException(status_code=404, detail="PDF/A-Datei nicht gefunden.")
        stem = Path(beleg.original_name).stem
        return FileResponse(
            path=str(pfad),
            media_type="application/pdf",
            filename=f"{stem}_pdfa.pdf",
            content_disposition_type="inline",
        )

    pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
    if not pfad.exists():
        raise HTTPException(status_code=404, detail="Beleg-Datei nicht gefunden.")
    return FileResponse(
        path=str(pfad),
        media_type=beleg.mime_type or "application/octet-stream",
        filename=beleg.original_name,
        content_disposition_type="inline",
    )


@router.delete("/{rechnung_id}/beleg", status_code=204)
def delete_beleg(rechnung_id: int, db: Session = Depends(get_db)):
    """Beleg von einer Rechnung entfernen und Datei löschen (nur Entwürfe, Issue #575)."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung or not rechnung.beleg_id:
        raise HTTPException(status_code=404, detail="Kein Beleg vorhanden.")
    _pruefe_beleg_aenderbar(rechnung, "gelöscht")
    beleg_id = rechnung.beleg_id
    rechnung.beleg_id = None
    db.flush()
    dateien = _beleg_loeschen_wenn_unbenutzt(beleg_id, db)
    db.commit()
    _dateien_entfernen(dateien)


# ---------------------------------------------------------------------------
# Lieferschein → Rechnung
# ---------------------------------------------------------------------------

class SammelrechnungCreate(BaseModel):
    lieferschein_ids: List[int]
    datum: date
    leistung_von: Optional[date] = None
    leistung_bis: Optional[date] = None
    faellig_am: Optional[date] = None
    notizen: Optional[str] = None


def _skonto_vorgabe(db: Session, kunde_id: Optional[int]) -> tuple[Optional[Decimal], Optional[int]]:
    """Issue #563: Skonto wie im Rechnungsformular - Kunde vor Unternehmens-Standard."""
    if kunde_id:
        k = db.query(Kunde).filter(Kunde.id == kunde_id).first()
        if k and k.skonto_prozent is not None:
            return k.skonto_prozent, k.skonto_tage
    unt = db.query(Unternehmen).first()
    if unt and unt.standard_skonto_prozent is not None:
        return unt.standard_skonto_prozent, unt.standard_skonto_tage
    return None, None


def kunden_zahlungsziel(db: Session, kunde_id: Optional[int]) -> Optional[int]:
    """Issue #633: eigenes Zahlungsziel des Kunden in Tagen (0 = sofort fällig), None = es gilt
    das Unternehmens-Standard-Zahlungsziel."""
    if not kunde_id:
        return None
    kunde = db.get(Kunde, kunde_id)
    return kunde.zahlungsziel_tage if kunde is not None else None


def _faelligkeit_vorgabe(db: Session, datum: date, kunde_id: Optional[int] = None) -> Optional[date]:
    """Issue #563: Fälligkeit aus dem Standard-Zahlungsziel (0 = keine Vorgabe, wie Issue #411).
    Issue #633: ein Zahlungsziel beim Kunden hat Vorrang (dort 0 = sofort fällig)."""
    eigenes = kunden_zahlungsziel(db, kunde_id)
    if eigenes is not None:
        from datetime import timedelta
        return datum + timedelta(days=eigenes)
    unt = db.query(Unternehmen).first()
    tage = 14 if unt is None or unt.standard_zahlungsziel is None else int(unt.standard_zahlungsziel)
    if tage == 0:
        return None
    from datetime import timedelta
    return datum + timedelta(days=tage)


def _setze_skonto_vorgabe(rechnung: "Rechnung", db: Session) -> None:
    """Issue #563: bei Umwandlungen zur Rechnung Skonto vorbelegen, wenn die Quelle keins hat."""
    if rechnung.skonto_prozent is None:
        rechnung.skonto_prozent, rechnung.skonto_tage = _skonto_vorgabe(db, rechnung.kunde_id)


def _lieferschein_zu_rechnung_konvertieren(
    lieferscheine: list,
    datum: date,
    rechnungsnummer: Optional[str],
    leistung_von: Optional[date],
    leistung_bis: Optional[date],
    faellig_am: Optional[date],
    notizen: Optional[str],
    db: Session,
) -> Rechnung:
    """Erstellt eine Rechnung aus einem oder mehreren Lieferscheinen (Positionen kopieren)."""
    ls_nummern = ", ".join(ls.rechnungsnummer for ls in lieferscheine if ls.rechnungsnummer)
    merged_notizen = notizen or f"Lieferscheine: {ls_nummern}"

    rechnung = Rechnung(
        typ="ausgang",
        rechnungsnummer=rechnungsnummer,
        datum=datum,
        leistung_von=leistung_von,
        leistung_bis=leistung_bis,
        faellig_am=faellig_am,
        kunde_id=lieferscheine[0].kunde_id,
        partner_freitext=lieferscheine[0].partner_freitext,
        partner_strasse=lieferscheine[0].partner_strasse,
        partner_hausnummer=lieferscheine[0].partner_hausnummer,
        partner_plz=lieferscheine[0].partner_plz,
        partner_ort=lieferscheine[0].partner_ort,
        partner_land=lieferscheine[0].partner_land,
        notizen=merged_notizen,
        kunden_bestellnummer=lieferscheine[0].kunden_bestellnummer,
        # Issue #495: Rechnungsadresse aus Auftrag/Angebot (über den Lieferschein weitergereicht),
        # Lieferadresse nur, wenn alle Lieferscheine dieselbe haben
        empfaenger_adresse_id=lieferscheine[0].empfaenger_adresse_id,
        lieferadresse_id=(lieferscheine[0].lieferadresse_id
                          if len({ls.lieferadresse_id for ls in lieferscheine}) == 1 else None),
        bemerkung_erechnung=lieferscheine[0].bemerkung_erechnung,
        dokument_typ="Rechnung",
        ist_entwurf=True,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=lieferscheine[0].eingabemodus,
        netto_gesamt=Decimal("0.00"),
        ust_gesamt=Decimal("0.00"),
        brutto_gesamt=Decimal("0.00"),
    )
    # Issue #563: Lieferscheine kennen weder Fälligkeit noch Skonto - Vorgaben wie im Formular
    if rechnung.faellig_am is None:
        rechnung.faellig_am = _faelligkeit_vorgabe(db, datum, rechnung.kunde_id)
    _setze_skonto_vorgabe(rechnung, db)
    db.add(rechnung)
    db.flush()

    # Aufsummierung aus den bereits fertig berechneten Positionswerten (brutto - ust_betrag =
    # netto_eff nach Positionsrabatt) - nicht aus pos.netto (Original-Einzelpreis vor Rabatt),
    # sonst würde ein evtl. gewährter Positionsrabatt hier stillschweigend verloren gehen
    # (Issue #332 - dieselbe Konsistenz-Regel wie bei allen anderen Berechnungen).
    netto_sum = Decimal("0.00")
    ust_sum = Decimal("0.00")
    pos_nr = 1
    for ls in lieferscheine:
        for pos in ls.positionen:
            neue_pos = Rechnungsposition(
                rechnung_id=rechnung.id,
                artikel_id=pos.artikel_id,
                kategorie_id=artikel_kategorie_vorgabe(db, rechnung, pos),  # Issue #678
                position_nr=pos_nr,
                beschreibung=pos.beschreibung,
                menge=pos.menge,
                einheit=pos.einheit,
                netto=pos.netto,
                rabatt_prozent=pos.rabatt_prozent,
                rabatt_betrag=pos.rabatt_betrag,  # Issue #713
                ust_satz=pos.ust_satz,
                ust_betrag=pos.ust_betrag,
                brutto=pos.brutto,
                differenzbesteuerung=pos.differenzbesteuerung,
                ek_netto_25a=pos.ek_netto_25a,
                ust_satz_25a=pos.ust_satz_25a,
                leistungsdatum=pos.leistungsdatum,
            )
            db.add(neue_pos)
            # pos.brutto/pos.ust_betrag sind bereits fertige Positionssummen (inkl. Menge, Issue #332)
            netto_eff = pos.brutto - pos.ust_betrag
            netto_sum += netto_eff
            ust_sum += pos.ust_betrag
            pos_nr += 1

    Q = Decimal("0.01")
    rechnung.netto_gesamt = netto_sum.quantize(Q, ROUND_HALF_UP)
    rechnung.ust_gesamt = ust_sum.quantize(Q, ROUND_HALF_UP)
    rechnung.brutto_gesamt = (rechnung.netto_gesamt + rechnung.ust_gesamt).quantize(Q, ROUND_HALF_UP)

    for ls in lieferscheine:
        ls.lieferschein_zu_rechnung_id = rechnung.id
    rechnung.steuerfrei_4 = steuerfrei_4_vorgabe(
        db, False, [pos for ls in lieferscheine for pos in ls.positionen],
    )

    db.commit()
    db.refresh(rechnung)
    return rechnung


def _naechste_proformanummer(datum: date, db: Session) -> str:
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "proforma").first()
    if nk:
        # Jahreswechsel-Reset nur vorwärts (Issue #426).
        if nk.reset_jaehrlich and nk.letztes_jahr and datum.year > nk.letztes_jahr:
            nk.naechste_nr = 1
        if not nk.letztes_jahr or datum.year > nk.letztes_jahr:
            nk.letztes_jahr = datum.year
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        return _belegnr_aus_format(nk.format, datum, nr)
    count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Proforma").count()
    return f"PRF-{str(datum.year)[-2:]}{count + 1:04d}"


def _naechste_lieferscheinnummer(datum: date, db: Session) -> str:
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "lieferschein").first()
    if nk:
        if nk.reset_jaehrlich and nk.letztes_jahr and datum.year > nk.letztes_jahr:
            nk.naechste_nr = 1
        if not nk.letztes_jahr or datum.year > nk.letztes_jahr:
            nk.letztes_jahr = datum.year
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        return _belegnr_aus_format(nk.format, datum, nr)
    count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Lieferschein").count()
    return f"LS-{str(datum.year)[-2:]}{count + 1:04d}"


def _naechste_rechnungsnummer(datum: date, db: Session) -> str:
    """Rechnungsnummer für aus Lieferschein/Angebot/Auftrag/Proforma konvertierte bzw. für
    Ersatzrechnungen. Kein hartcodierter "RE-"-Präfix mehr, das Nummernkreis-Format entscheidet
    vollständig (Issue #399, Wunsch 1)."""
    rechnungsnummer = naechste_nummer("rechnung_ausgang", db, datum)
    if rechnungsnummer:
        return rechnungsnummer
    count = db.query(Rechnung).filter(Rechnung.typ == "ausgang", Rechnung.dokument_typ == "Rechnung").count()
    return f"{str(datum.year)[-2:]}{count + 1:04d}"


# Issue #465/#551: diese Dokumenttypen bekommen ihre Nummer erst beim Finalisieren - Entwürfe
# bleiben ohne Nummer (außer von Hand eingetragen). Gelöschte Entwürfe hinterlassen so keine
# Lücken, und spät finalisierte Entwürfe brechen die Reihenfolge nicht. Angebot, Auftrag und
# Lieferschein behalten ihre Nummer ab Anlage (eigene Kreise, keine Rechnungen), Proforma-Entwürfe
# waren schon immer ohne Nummer.
NUMMER_BEI_FINALISIERUNG = ("Rechnung", "Abschlagsrechnung", "Gutschrift")


def nummer_erst_beim_finalisieren(dokument_typ: Optional[str], ist_entwurf: bool) -> bool:
    return bool(ist_entwurf) and (dokument_typ or "Rechnung") in NUMMER_BEI_FINALISIERUNG


def _nummer_beim_finalisieren(rechnung: "Rechnung", db: Session) -> None:
    """Vergibt die Nummer aus dem passenden Kreis zum Rechnungsdatum, falls noch keine da ist."""
    if rechnung.rechnungsnummer or (rechnung.dokument_typ or "Rechnung") not in NUMMER_BEI_FINALISIERUNG:
        return
    d = rechnung.datum
    if rechnung.dokument_typ == "Gutschrift":
        nr = naechste_nummer("gutschrift", db, d)
        if not nr:
            count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Gutschrift").count()
            nr = f"GS-{str(d.year)[-2:]}{count + 1:04d}"
    elif rechnung.dokument_typ == "Abschlagsrechnung":
        nr = naechste_nummer("abschlagsrechnung", db, d)
        if not nr:
            count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Abschlagsrechnung").count()
            nr = f"AR-{str(d.year)[-2:]}{count + 1:04d}"
    elif rechnung.typ == "eingang":
        nr = naechste_nummer("rechnung_eingang", db, d)
        if not nr:
            count = db.query(Rechnung).filter(Rechnung.typ == "eingang").count()
            nr = f"{str(d.year)[-2:]}{count + 1:04d}"
    elif rechnung.vorlage_id:
        # wiederkehrende Rechnung: eigener Kreis, falls aktiv (Issue #399)
        from api.wiederkehrend import _naechste_rechnungsnr
        nr = _naechste_rechnungsnr(d, db)
    else:
        nr = _naechste_rechnungsnummer(d, db)
    rechnung.rechnungsnummer = nr


@router.post("/{ls_id}/rechnung-erstellen", response_model=RechnungResponse, status_code=201)
def rechnung_aus_lieferschein(ls_id: int, db: Session = Depends(get_db)):
    """Erstellt eine Rechnung aus einem einzelnen Lieferschein."""
    ls = db.query(Rechnung).filter(Rechnung.id == ls_id, Rechnung.dokument_typ == "Lieferschein").first()
    if not ls:
        raise HTTPException(status_code=404, detail="Lieferschein nicht gefunden.")
    if ls.lieferschein_zu_rechnung_id:
        raise HTTPException(status_code=409, detail="Lieferschein wurde bereits abgerechnet.")
    rechnungsnummer = None  # Issue #465/#551: Nummer erst beim Finalisieren
    rechnung = _lieferschein_zu_rechnung_konvertieren(
        lieferscheine=[ls],
        datum=date.today(),
        rechnungsnummer=rechnungsnummer,
        leistung_von=ls.leistung_von,
        leistung_bis=ls.leistung_bis,
        faellig_am=None,
        notizen=None,
        db=db,
    )
    return RechnungResponse.from_orm_extended(rechnung)


@router.post("/{rechnung_id}/lieferschein-erstellen", response_model=RechnungResponse, status_code=201)
def lieferschein_aus_rechnung(rechnung_id: int, db: Session = Depends(get_db)):
    """Erstellt einen Lieferschein aus einer bestehenden Ausgangsrechnung (Vorkasse-Workflow)."""
    r = db.query(Rechnung).filter(
        Rechnung.id == rechnung_id,
        Rechnung.typ == "ausgang",
        Rechnung.dokument_typ == "Rechnung",
        Rechnung.storniert == False,
    ).first()
    if not r:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden.")
    bereits = db.query(Rechnung).filter(
        Rechnung.lieferschein_zu_rechnung_id == rechnung_id,
        Rechnung.dokument_typ == "Lieferschein",
        Rechnung.storniert == False,
    ).first()
    if bereits:
        raise HTTPException(status_code=409, detail="Zu dieser Rechnung existiert bereits ein Lieferschein.")

    ls_nr = _naechste_lieferscheinnummer(date.today(), db)
    ls = Rechnung(
        typ="ausgang",
        rechnungsnummer=ls_nr,
        datum=date.today(),
        kunde_id=r.kunde_id,
        partner_freitext=r.partner_freitext,
        partner_strasse=r.partner_strasse,
        partner_hausnummer=r.partner_hausnummer,
        partner_plz=r.partner_plz,
        partner_ort=r.partner_ort,
        partner_land=r.partner_land,
        notizen=f"Zu Rechnung {r.rechnungsnummer}" if r.rechnungsnummer else None,
        kunden_bestellnummer=r.kunden_bestellnummer,
        empfaenger_adresse_id=r.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=r.lieferadresse_id,
        bemerkung_erechnung=r.bemerkung_erechnung,
        dokument_typ="Lieferschein",
        lieferschein_zu_rechnung_id=rechnung_id,
        ist_entwurf=False,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=r.eingabemodus,
        rabatt_prozent=r.rabatt_prozent,
        rabatt_betrag=r.rabatt_betrag,
        # Werte werden mittransportiert (nicht angezeigt) - der Lieferschein kann später zu einer
        # Rechnung werden und braucht dann die korrekten, bereits berechneten Preise (Issue #332).
        netto_gesamt=r.netto_gesamt,
        ust_gesamt=r.ust_gesamt,
        brutto_gesamt=r.brutto_gesamt,
    )
    db.add(ls)
    db.flush()
    _kopiere_positionen(r, ls, db)
    db.flush()
    db.expire(ls, ["positionen"])
    # Issue #505: bucht nur, was die Rechnung (Vorkasse) nicht schon abgebucht hat – meist nichts
    _lager_finalisieren(ls, db)

    ls.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(ls)
    return RechnungResponse.from_orm_extended(ls)


# ---------------------------------------------------------------------------
# Angebot → Lieferschein
# ---------------------------------------------------------------------------

def _standard_lieferadresse_id(db: Session, kunde_id: Optional[int]) -> Optional[int]:
    """Standard-Lieferadresse des Kunden - dieselbe Vorbelegung wie im Lieferschein-Formular."""
    if not kunde_id:
        return None
    from database.models import KundeLieferadresse
    la = db.query(KundeLieferadresse).filter(
        KundeLieferadresse.kunde_id == kunde_id, KundeLieferadresse.ist_standard == True,  # noqa: E712
    ).first()
    return la.id if la else None


def _pruefe_kundenadresse(db: Session, adresse_id: Optional[int], kunde_id: Optional[int],
                          rolle: str = "Die Adresse") -> Optional[int]:
    """Issue #495: Eine gewählte weitere Adresse (Filiale/Standort) muss genau zu diesem Kunden gehören."""
    if adresse_id is None:
        return None
    from database.models import KundeLieferadresse
    la = db.query(KundeLieferadresse).filter(KundeLieferadresse.id == adresse_id).first()
    if not la or not kunde_id or la.kunde_id != kunde_id:
        raise HTTPException(status_code=422, detail=f"{rolle} gehört nicht zu diesem Kunden.")
    return adresse_id


def _pruefe_empfaenger_adresse(db: Session, adresse_id: Optional[int], kunde_id: Optional[int]) -> Optional[int]:
    return _pruefe_kundenadresse(db, adresse_id, kunde_id, "Die Rechnungs- bzw. Empfängeradresse")


def _lieferadresse_nach_umwandlung(db: Session, quelle: Rechnung) -> Optional[int]:
    """Lieferadresse für einen aus Angebot/Auftrag erzeugten Lieferschein: der gewählte
    Empfänger-Standort (Issue #495 – Lieferung geht dorthin), sonst die Standard-Lieferadresse."""
    return quelle.empfaenger_adresse_id or _standard_lieferadresse_id(db, quelle.kunde_id)


@router.post("/{angebot_id}/lieferschein-aus-angebot", response_model=RechnungResponse, status_code=201)
def lieferschein_aus_angebot(angebot_id: int, db: Session = Depends(get_db)):
    """Erstellt einen Lieferschein aus einem Angebot (Positionen ohne Preise übernommen).

    Issue #495: als Entwurf, damit vor dem Finalisieren noch die Lieferadresse (z. B. der
    Standort eines Filialkunden) gewählt werden kann."""
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")

    ls_nr = _naechste_lieferscheinnummer(date.today(), db)
    ls = Rechnung(
        typ="ausgang",
        rechnungsnummer=ls_nr,
        datum=date.today(),
        kunde_id=angebot.kunde_id,
        partner_freitext=angebot.partner_freitext,
        partner_strasse=angebot.partner_strasse,
        partner_hausnummer=angebot.partner_hausnummer,
        partner_plz=angebot.partner_plz,
        partner_ort=angebot.partner_ort,
        partner_land=angebot.partner_land,
        notizen=f"Zu Angebot {angebot.rechnungsnummer}" if angebot.rechnungsnummer else None,
        kunden_bestellnummer=angebot.kunden_bestellnummer,
        bemerkung_erechnung=angebot.bemerkung_erechnung,
        dokument_typ="Lieferschein",
        ist_entwurf=True,
        lieferadresse_id=_lieferadresse_nach_umwandlung(db, angebot),
        empfaenger_adresse_id=angebot.empfaenger_adresse_id,
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=angebot.eingabemodus,
        rabatt_prozent=angebot.rabatt_prozent,
        rabatt_betrag=angebot.rabatt_betrag,
        # Werte werden mittransportiert (nicht angezeigt) - der Lieferschein kann später zu einer
        # Rechnung werden und braucht dann die korrekten, bereits berechneten Preise (Issue #332).
        netto_gesamt=angebot.netto_gesamt,
        ust_gesamt=angebot.ust_gesamt,
        brutto_gesamt=angebot.brutto_gesamt,
    )
    db.add(ls)
    db.flush()
    _kopiere_positionen(angebot, ls, db)

    angebot.lieferschein_zu_angebot_id = ls.id
    db.commit()
    db.refresh(ls)
    return RechnungResponse.from_orm_extended(ls)


# ---------------------------------------------------------------------------
# Angebot → Rechnung
# ---------------------------------------------------------------------------

class AngebotStatusUpdate(BaseModel):
    status: str  # offen | akzeptiert | abgelehnt | abgelaufen


class AngebotGueltigBisUpdate(BaseModel):
    gueltig_bis: date  # Issue #701


# ---------------------------------------------------------------------------
# Issue #597: Abschlagsrechnung aus Angebot/Auftrag, Abzug in der Schlussrechnung
# ---------------------------------------------------------------------------

def abschlaege_zu_dokument(db: Session, dok: "Rechnung") -> list["Rechnung"]:
    """Abschlagsrechnungen eines Angebots oder Auftrags. Gehören Angebot und Auftrag zusammen
    (Auftrag aus Angebot), zählen die Abschläge beider – es ist dasselbe Projekt."""
    ids = {dok.id}
    if dok.dokument_typ == "Auftrag":
        angebot = db.query(Rechnung.id).filter(
            Rechnung.auftrag_zu_angebot_id == dok.id, Rechnung.dokument_typ == "Angebot"
        ).first()
        if angebot:
            ids.add(angebot[0])
    elif dok.dokument_typ == "Angebot" and dok.auftrag_zu_angebot_id:
        ids.add(dok.auftrag_zu_angebot_id)
    return (
        db.query(Rechnung)
        .filter(Rechnung.abschlag_zu_dokument_id.in_(ids), Rechnung.dokument_typ == "Abschlagsrechnung")
        .order_by(Rechnung.datum, Rechnung.id)
        .all()
    )


def _neu_berechnen(rechnung: "Rechnung", db: Session) -> None:
    """Positionswerte und Summen über die gemeinsame Berechnung (#332) neu setzen."""
    unternehmen = db.query(Unternehmen).first()
    ist_ku = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    steuerfrei = bool(
        rechnung.ist_reverse_charge or rechnung.ist_eu_lieferung or rechnung.ist_drittland_leistung
        or rechnung.ist_ausfuhrlieferung or rechnung.steuerfrei_4 or rechnung.ist_rc_inland
    )
    positionen = sorted(rechnung.positionen, key=lambda p: p.position_nr or 0)
    summen = _berechne_rechnung(
        positionen, rechnung.eingabemodus or "netto", rechnung.rabatt_prozent or Decimal("0"),
        rechnung.rabatt_betrag, ist_ku, steuerfrei,
    )
    for pos, erg in zip(positionen, summen.positionen):
        pos.ust_satz, pos.ust_betrag, pos.brutto = erg.ust_satz, erg.ust_betrag, erg.brutto
    rechnung.netto_gesamt = summen.netto_gesamt
    rechnung.ust_gesamt = summen.ust_gesamt
    rechnung.brutto_gesamt = summen.brutto_gesamt


def _abschlaege_abziehen(db: Session, dok: "Rechnung", rechnung: "Rechnung") -> None:
    """Schlussrechnung aus Angebot/Auftrag: bezahlte Abschläge dieses Projekts als Abzug
    eintragen – wie die Auswahl im Formular (#419), Abzug = tatsächlich gezahlter Betrag je
    USt-Satz. Unbezahlte bleiben außen vor und stehen weiter in der Auswahl im Formular."""
    db.flush()
    db.expire(rechnung, ["positionen"])
    offene = [
        a for a in abschlaege_zu_dokument(db, dok)
        if not a.storniert and not a.ist_entwurf and not a.verrechnet_in_rechnung_id
    ]
    if not offene:
        return
    nr = max((p.position_nr or 0 for p in rechnung.positionen), default=0)
    hinzu = False
    for a in offene:
        je_satz = _bezahlte_betraege_je_satz(db, a)
        einheit = a.positionen[0].einheit if a.positionen else "pauschal"
        for satz, brutto in je_satz:
            netto = brutto if (rechnung.eingabemodus == "brutto" or not satz) else (
                brutto * 100 / (100 + satz)).quantize(_Q4, ROUND_HALF_UP)
            nr += 1
            db.add(Rechnungsposition(
                rechnung_id=rechnung.id, position_nr=nr,
                beschreibung=f"Abzgl. Abschlagsrechnung {a.rechnungsnummer} vom {a.datum.strftime('%d.%m.%Y')}",
                menge=Decimal("-1"), einheit=einheit, netto=netto, rabatt_prozent=Decimal("0"),
                ust_satz=satz, ust_betrag=Decimal("0"), brutto=Decimal("0"),
                abschlag_rechnung_id=a.id,
            ))
            hinzu = True
    if not hinzu:
        return
    db.flush()
    db.expire(rechnung, ["positionen"])
    _neu_berechnen(rechnung, db)
    _synchronisiere_abschlagsverrechnung(rechnung, set(), db)


class AbschlagAusDokumentRequest(BaseModel):
    prozent: Optional[Decimal] = None   # Anteil am Dokumentbetrag
    betrag: Optional[Decimal] = None    # Bruttobetrag


def _zahl_text(wert: Decimal) -> str:
    text = f"{wert.normalize():f}"
    return text.replace(".", ",")


@router.post("/{dok_id}/abschlag-aus-dokument", response_model=RechnungResponse, status_code=201)
def abschlag_aus_dokument(dok_id: int, data: AbschlagAusDokumentRequest, db: Session = Depends(get_db)):
    """Issue #597: Abschlagsrechnung (Entwurf) über einen Anteil eines Angebots oder Auftrags.
    Je USt-Satz des Dokuments eine anteilige Position; Rechnungsrabatt ist eingerechnet."""
    dok = db.query(Rechnung).filter(
        Rechnung.id == dok_id, Rechnung.dokument_typ.in_(["Angebot", "Auftrag"])
    ).first()
    if not dok:
        raise HTTPException(status_code=404, detail="Angebot oder Auftrag nicht gefunden.")
    unternehmen = db.query(Unternehmen).first()
    if not (unternehmen and unternehmen.abschlagsrechnungen_aktiv):
        raise HTTPException(
            status_code=409,
            detail="Abschlagsrechnungen sind nicht eingeschaltet (Einstellungen → Unternehmen → Funktionen).",
        )
    art = dok.dokument_typ
    if dok.storniert or (art == "Auftrag" and dok.auftrag_status in ("storniert", "abgeschlossen")):
        raise HTTPException(status_code=409, detail=f"Für diesen {art} lässt sich keine Abschlagsrechnung mehr erstellen.")
    if dok.rechnung_zu_auftrag_id or dok.rechnung_zu_angebot_id:
        raise HTTPException(status_code=409, detail=f"Aus diesem {art} wurde bereits die Rechnung erstellt.")
    if (data.prozent is None) == (data.betrag is None):
        raise HTTPException(status_code=422, detail="Bitte entweder einen Prozentsatz oder einen Betrag angeben.")
    if data.prozent is not None and not (Decimal("0") < data.prozent <= Decimal("100")):
        raise HTTPException(status_code=422, detail="Der Prozentsatz muss zwischen 0 und 100 liegen.")
    if data.betrag is not None and data.betrag <= 0:
        raise HTTPException(status_code=422, detail="Der Betrag muss größer als 0 sein.")
    gesamt_brutto = dok.brutto_gesamt or Decimal("0")
    if gesamt_brutto <= 0 or not dok.positionen:
        raise HTTPException(status_code=409, detail=f"Der {art} hat keinen Betrag.")

    anteil = data.prozent / 100 if data.prozent is not None else data.betrag / gesamt_brutto
    ziel_brutto = (gesamt_brutto * anteil).quantize(_Q2, ROUND_HALF_UP) if data.prozent is not None else data.betrag
    bisher = sum(
        (a.brutto_gesamt or Decimal("0")) for a in abschlaege_zu_dokument(db, dok) if not a.storniert
    )
    if ziel_brutto > gesamt_brutto - bisher + Decimal("0.01"):
        def _euro(v: Decimal) -> str:
            return f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
        raise HTTPException(
            status_code=422,
            detail=(
                f"Der Abschlag ({_euro(ziel_brutto)}) übersteigt den noch nicht abgerechneten Betrag "
                f"({_euro(max(gesamt_brutto - bisher, Decimal('0')))})."
            ),
        )

    # Anteile je USt-Satz – in der Eingaberichtung des Dokuments, damit die Summe exakt bleibt
    brutto_modus = (dok.eingabemodus or "netto") == "brutto"
    je_satz: dict[Decimal, Decimal] = {}
    for p in dok.positionen:
        if p.abschlag_rechnung_id:
            continue
        wert = (p.brutto or Decimal("0")) if brutto_modus else (p.brutto or Decimal("0")) - (p.ust_betrag or Decimal("0"))
        satz = p.ust_satz or Decimal("0")
        je_satz[satz] = je_satz.get(satz, Decimal("0")) + wert
    summe = sum(je_satz.values())
    if summe <= 0:
        raise HTTPException(status_code=409, detail=f"Der {art} hat keinen Betrag.")
    gesamt_basis = gesamt_brutto if brutto_modus else (dok.netto_gesamt or Decimal("0"))
    ziel_basis = (gesamt_basis * anteil).quantize(_Q2, ROUND_HALF_UP)
    saetze = sorted(je_satz, key=lambda s: je_satz[s], reverse=True)
    werte: dict[Decimal, Decimal] = {}
    for s in saetze[1:]:
        werte[s] = (ziel_basis * je_satz[s] / summe).quantize(_Q2, ROUND_HALF_UP)
    werte[saetze[0]] = ziel_basis - sum(werte.values())  # Rest auf den größten Satz

    nr_text = dok.rechnungsnummer or f"vom {dok.datum.strftime('%d.%m.%Y')}"
    titel = (
        f"Abschlag {_zahl_text(data.prozent)} % auf {art} {nr_text}" if data.prozent is not None
        else f"Abschlag auf {art} {nr_text}"
    )
    heute = date.today()
    zahlungsziel = kunden_zahlungsziel(db, dok.kunde_id)  # Issue #633
    if zahlungsziel is None:
        zahlungsziel = getattr(unternehmen, "standard_zahlungsziel", 14) or 14
    abschlag = Rechnung(
        typ="ausgang", rechnungsnummer=None, datum=heute,
        faellig_am=heute + timedelta(days=int(zahlungsziel)),
        leistung_von=dok.leistung_von, leistung_bis=dok.leistung_bis,
        kunde_id=dok.kunde_id, partner_freitext=dok.partner_freitext,
        partner_strasse=dok.partner_strasse, partner_hausnummer=dok.partner_hausnummer,
        partner_plz=dok.partner_plz, partner_ort=dok.partner_ort, partner_land=dok.partner_land,
        kunden_bestellnummer=dok.kunden_bestellnummer,
        empfaenger_adresse_id=dok.empfaenger_adresse_id, lieferadresse_id=dok.lieferadresse_id,
        bemerkung_erechnung=dok.bemerkung_erechnung,
        ist_reverse_charge=dok.ist_reverse_charge, ist_eu_lieferung=dok.ist_eu_lieferung,
        ist_drittland_leistung=dok.ist_drittland_leistung, ist_ausfuhrlieferung=dok.ist_ausfuhrlieferung,
        steuerfrei_4=bool(getattr(dok, "steuerfrei_4", False)),
        ist_rc_inland=bool(getattr(dok, "ist_rc_inland", False)),
        ist_entwurf=True, dokument_typ="Abschlagsrechnung",
        bezahlt=False, bezahlt_betrag=Decimal("0.00"), zahlungsstatus="offen",
        eingabemodus=dok.eingabemodus or "netto",
        rabatt_prozent=Decimal("0"), rabatt_betrag=None,
        netto_gesamt=Decimal("0.00"), ust_gesamt=Decimal("0.00"), brutto_gesamt=Decimal("0.00"),
        abschlag_zu_dokument_id=dok.id,
    )
    abschlag.skonto_prozent, abschlag.skonto_tage = dok.skonto_prozent, dok.skonto_tage
    _setze_skonto_vorgabe(abschlag, db)
    db.add(abschlag)
    db.flush()
    for i, s in enumerate(saetze, start=1):
        if not werte[s]:
            continue
        db.add(Rechnungsposition(
            rechnung_id=abschlag.id, position_nr=i,
            beschreibung=titel if len(saetze) == 1 else f"{titel} – Anteil {_zahl_text(s)} % USt",
            menge=Decimal("1"), einheit="pauschal", netto=werte[s], rabatt_prozent=Decimal("0"),
            ust_satz=s, ust_betrag=Decimal("0"), brutto=Decimal("0"),
        ))
    db.flush()
    db.expire(abschlag, ["positionen"])
    _neu_berechnen(abschlag, db)
    abschlag.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(abschlag)
    return RechnungResponse.from_orm_extended(abschlag)


@router.post("/{angebot_id}/rechnung-aus-angebot", response_model=RechnungResponse, status_code=201)
def rechnung_aus_angebot(angebot_id: int, db: Session = Depends(get_db)):
    """Konvertiert ein Angebot in eine Ausgangsrechnung (Positionen werden übernommen)."""
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")
    if angebot.rechnung_zu_angebot_id:
        raise HTTPException(status_code=409, detail="Aus diesem Angebot wurde bereits eine Rechnung erstellt.")

    heute = date.today()
    rechnungsnummer = None  # Issue #465/#551: Nummer erst beim Finalisieren
    unternehmen = db.query(Unternehmen).first()
    zahlungsziel = kunden_zahlungsziel(db, angebot.kunde_id)  # Issue #633
    if zahlungsziel is None:
        zahlungsziel = getattr(unternehmen, "standard_zahlungsziel", 14) or 14
    from datetime import timedelta
    faellig_am = heute + timedelta(days=int(zahlungsziel))

    rechnung = Rechnung(
        typ="ausgang",
        rechnungsnummer=rechnungsnummer,
        datum=heute,
        faellig_am=faellig_am,
        leistung_von=angebot.leistung_von,
        leistung_bis=angebot.leistung_bis,
        kunde_id=angebot.kunde_id,
        partner_freitext=angebot.partner_freitext,
        partner_strasse=angebot.partner_strasse,
        partner_hausnummer=angebot.partner_hausnummer,
        partner_plz=angebot.partner_plz,
        partner_ort=angebot.partner_ort,
        partner_land=angebot.partner_land,
        notizen=angebot.notizen,
        kunden_bestellnummer=angebot.kunden_bestellnummer,
        empfaenger_adresse_id=angebot.empfaenger_adresse_id,  # Issue #495: Leistungsempfänger aus dem Angebot
        bemerkung_erechnung=angebot.bemerkung_erechnung,
        ist_entwurf=True,
        dokument_typ="Rechnung",
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=angebot.eingabemodus,
        rabatt_prozent=angebot.rabatt_prozent,
        rabatt_betrag=angebot.rabatt_betrag,
        netto_gesamt=angebot.netto_gesamt,
        ust_gesamt=angebot.ust_gesamt,
        brutto_gesamt=angebot.brutto_gesamt,
    )
    # Issue #563: Skonto aus dem Angebot, sonst Vorgabe (Kunde, dann Einstellungen)
    rechnung.skonto_prozent, rechnung.skonto_tage = angebot.skonto_prozent, angebot.skonto_tage
    _setze_skonto_vorgabe(rechnung, db)
    db.add(rechnung)
    db.flush()
    _kopiere_positionen(angebot, rechnung, db)
    _abschlaege_abziehen(db, angebot, rechnung)  # Issue #597

    angebot.rechnung_zu_angebot_id = rechnung.id
    angebot.angebot_status = "akzeptiert"
    rechnung.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


# ---------------------------------------------------------------------------
# Angebot → Proforma
# ---------------------------------------------------------------------------

@router.post("/{angebot_id}/proforma-aus-angebot", response_model=RechnungResponse, status_code=201)
def proforma_aus_angebot(angebot_id: int, db: Session = Depends(get_db)):
    """Erstellt eine Proforma-Rechnung aus einem Angebot (Positionen werden übernommen)."""
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")
    if angebot.proforma_zu_angebot_id:
        raise HTTPException(status_code=409, detail="Aus diesem Angebot wurde bereits eine Proforma-Rechnung erstellt.")

    heute = date.today()
    proforma_nr = _naechste_proformanummer(heute, db)

    _unt = db.query(Unternehmen).first()
    _zt = kunden_zahlungsziel(db, angebot.kunde_id)  # Issue #633
    if _zt is None:
        _zt = int(getattr(_unt, "standard_zahlungsziel", 14) or 14) if _unt else 14
    from datetime import timedelta as _td
    _faellig = heute + _td(days=_zt)

    proforma = Rechnung(
        typ="ausgang",
        rechnungsnummer=proforma_nr,
        datum=heute,
        faellig_am=_faellig,
        leistung_von=angebot.leistung_von,
        leistung_bis=angebot.leistung_bis,
        kunde_id=angebot.kunde_id,
        partner_freitext=angebot.partner_freitext,
        partner_strasse=angebot.partner_strasse,
        partner_hausnummer=angebot.partner_hausnummer,
        partner_plz=angebot.partner_plz,
        partner_ort=angebot.partner_ort,
        partner_land=angebot.partner_land,
        notizen=angebot.notizen,
        kunden_bestellnummer=angebot.kunden_bestellnummer,
        bemerkung_erechnung=angebot.bemerkung_erechnung,
        empfaenger_adresse_id=angebot.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=_lieferadresse_nach_umwandlung(db, angebot),
        ist_entwurf=False,
        dokument_typ="Proforma",
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=angebot.eingabemodus,
        rabatt_prozent=angebot.rabatt_prozent,
        rabatt_betrag=angebot.rabatt_betrag,
        netto_gesamt=angebot.netto_gesamt,
        ust_gesamt=angebot.ust_gesamt,
        brutto_gesamt=angebot.brutto_gesamt,
    )
    db.add(proforma)
    db.flush()
    _kopiere_positionen(angebot, proforma, db)

    angebot.proforma_zu_angebot_id = proforma.id
    proforma.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(proforma)
    return RechnungResponse.from_orm_extended(proforma)


# ---------------------------------------------------------------------------
# Proforma → Rechnung
# ---------------------------------------------------------------------------

class ZahlungEingegangen(BaseModel):
    zahlungsart: str   # Bar|Karte|Bank|PayPal
    bezahlt_am: date


@router.post("/{proforma_id}/rechnung-aus-proforma", response_model=RechnungResponse, status_code=201)
def rechnung_aus_proforma(proforma_id: int, zahlung: ZahlungEingegangen, db: Session = Depends(get_db)):
    """Konvertiert eine Proforma-Rechnung in eine echte Ausgangsrechnung und bucht den Zahlungseingang."""
    proforma = db.query(Rechnung).filter(
        Rechnung.id == proforma_id, Rechnung.dokument_typ == "Proforma"
    ).first()
    if not proforma:
        raise HTTPException(status_code=404, detail="Proforma-Rechnung nicht gefunden.")
    if proforma.rechnung_zu_proforma_id:
        raise HTTPException(status_code=409, detail="Aus dieser Proforma wurde bereits eine Rechnung erstellt.")

    heute = date.today()
    rechnungsnummer = _naechste_rechnungsnummer(heute, db)

    rechnung = Rechnung(
        typ="ausgang",
        rechnungsnummer=rechnungsnummer,
        datum=heute,
        faellig_am=zahlung.bezahlt_am,
        leistung_von=proforma.leistung_von,
        leistung_bis=proforma.leistung_bis,
        kunde_id=proforma.kunde_id,
        partner_freitext=proforma.partner_freitext,
        partner_strasse=proforma.partner_strasse,
        partner_hausnummer=proforma.partner_hausnummer,
        partner_plz=proforma.partner_plz,
        partner_ort=proforma.partner_ort,
        partner_land=proforma.partner_land,
        notizen=proforma.notizen,
        kunden_bestellnummer=proforma.kunden_bestellnummer,
        empfaenger_adresse_id=proforma.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=proforma.lieferadresse_id,
        bemerkung_erechnung=proforma.bemerkung_erechnung,
        ist_entwurf=True,
        dokument_typ="Rechnung",
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=proforma.eingabemodus,
        rabatt_prozent=proforma.rabatt_prozent,
        rabatt_betrag=proforma.rabatt_betrag,
        netto_gesamt=proforma.netto_gesamt,
        ust_gesamt=proforma.ust_gesamt,
        brutto_gesamt=proforma.brutto_gesamt,
    )
    db.add(rechnung)
    db.flush()
    _kopiere_positionen(proforma, rechnung, db)
    db.flush()

    # Journaleinträge anlegen (je USt-Gruppe wie beim kassieren-Endpoint)
    unternehmen = db.query(Unternehmen).first()
    ist_kl = bool(unternehmen and unternehmen.ist_kleinunternehmer)
    partner = _partner_name(proforma)
    beschreibung = f"Zahlung {rechnungsnummer}: {partner}"
    steuerbefreiung = "§19 UStG" if ist_kl else None
    brutto = rechnung.brutto_gesamt

    if ist_kl or not rechnung.positionen:
        ust_gruppen: list[tuple[Decimal, Decimal, str | None, str | None]] = [
            (Decimal("0"), brutto, None, None)
        ]
    else:
        gruppen_brutto: dict[int, Decimal] = {}
        for pos in rechnung.positionen:
            s = int(pos.ust_satz)
            gruppen_brutto[s] = gruppen_brutto.get(s, Decimal("0")) + pos.brutto
        gesamt_pos_brutto = sum(gruppen_brutto.values())
        rest_g = brutto
        ust_gruppen = []
        for i, satz in enumerate(sorted(gruppen_brutto.keys())):
            satz_d = Decimal(str(satz))
            g_ust_skr03, g_ust_skr04 = _ust_konto("Einnahme", satz_d) if satz > 0 else (None, None)
            if i == len(gruppen_brutto) - 1:
                g_betrag = rest_g
            else:
                g_betrag = (brutto * gruppen_brutto[satz] / gesamt_pos_brutto).quantize(Decimal("0.01"), ROUND_HALF_UP)
                rest_g -= g_betrag
            ust_gruppen.append((satz_d, g_betrag, g_ust_skr03, g_ust_skr04))

    for satz_d, g_betrag, g_ust_skr03, g_ust_skr04 in ust_gruppen:
        if satz_d > 0:
            n = (g_betrag * 100 / (100 + satz_d)).quantize(Decimal("0.01"), ROUND_HALF_UP)
            u = (g_betrag - n).quantize(Decimal("0.01"), ROUND_HALF_UP)
        else:
            n, u = g_betrag, Decimal("0.00")
        e = Journaleintrag(
            datum=zahlung.bezahlt_am,
            belegnr=_naechste_belegnr_journal(db, zahlung.bezahlt_am),
            beschreibung=beschreibung,
            zahlungsart=zahlung.zahlungsart,
            art="Einnahme",
            netto_betrag=n,
            ust_satz=satz_d,
            ust_betrag=u,
            vorsteuer_betrag=Decimal("0.00"),
            brutto_betrag=g_betrag,
            vorsteuerabzug=False,
            steuerbefreiung_grund=steuerbefreiung,
            rechnung_id=rechnung.id,
            kunde_id=proforma.kunde_id,
            konto_ust_skr03=g_ust_skr03,
            konto_ust_skr04=g_ust_skr04,
            immutable=True,
        )
        e.signatur = signatur_journaleintrag(e)
        db.add(e)
    db.flush()

    proforma.rechnung_zu_proforma_id = rechnung.id
    proforma.zahlungsstatus = "bezahlt"
    db.flush()
    _aktualisiere_zahlungsstatus(rechnung)
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.patch("/{angebot_id}/angebot-status", response_model=RechnungResponse)
def angebot_status_setzen(angebot_id: int, data: AngebotStatusUpdate, db: Session = Depends(get_db)):
    """Ändert den Status eines Angebots."""
    erlaubt = {"offen", "akzeptiert", "abgelehnt", "abgelaufen"}
    if data.status not in erlaubt:
        raise HTTPException(status_code=422, detail=f"Status muss einer von {erlaubt} sein.")
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")
    angebot.angebot_status = data.status
    if data.status == "offen" and angebot.gueltig_bis and angebot.gueltig_bis < date.today():
        angebot.angebot_ablauf_geprueft = angebot.gueltig_bis  # bewusst wieder geöffnet
    db.commit()
    db.refresh(angebot)
    return RechnungResponse.from_orm_extended(angebot)


@router.patch("/{angebot_id}/gueltig-bis", response_model=RechnungResponse)
def angebot_verlaengern(angebot_id: int, data: AngebotGueltigBisUpdate, db: Session = Depends(get_db)):
    """Issue #701: Angebotsfrist verlängern (z. B. zusammen mit einer Erinnerung). Nur offene oder
    abgelaufene Angebote; ein abgelaufenes ist danach wieder offen. Angebote werden nicht
    archiviert, das PDF zeigt danach die neue Frist."""
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")
    if angebot.angebot_status not in ("offen", "abgelaufen", None):
        raise HTTPException(status_code=409, detail="Nur offene oder abgelaufene Angebote lassen sich verlängern.")
    if data.gueltig_bis < date.today() or data.gueltig_bis < angebot.datum:
        raise HTTPException(status_code=422, detail="Die neue Frist darf nicht in der Vergangenheit liegen.")
    angebot.gueltig_bis = data.gueltig_bis
    if angebot.angebot_status == "abgelaufen":
        angebot.angebot_status = "offen"
    db.commit()
    db.refresh(angebot)
    return RechnungResponse.from_orm_extended(angebot)


# ---------------------------------------------------------------------------
# Aufträge
# ---------------------------------------------------------------------------

def _naechste_auftragsnummer(datum: date, db: Session) -> str:
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "auftrag").first()
    if nk:
        # Jahreswechsel-Reset nur vorwärts (Issue #426).
        if nk.reset_jaehrlich and nk.letztes_jahr and datum.year > nk.letztes_jahr:
            nk.naechste_nr = 1
        if not nk.letztes_jahr or datum.year > nk.letztes_jahr:
            nk.letztes_jahr = datum.year
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        return _belegnr_aus_format(nk.format, datum, nr)
    count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Auftrag").count()
    return f"AU-{str(datum.year)[-2:]}{count + 1:04d}"


def leistungszeitraum_aus_positionen(doc: "Rechnung", positionen) -> None:
    """Issue #594: Haben Positionen ein eigenes Leistungsdatum und ist der Leistungszeitraum des
    Dokuments leer, wird er vom frühesten bis zum spätesten Positionsdatum gesetzt. Sonst stünde
    im Kopf das Rechnungsdatum als Leistungsdatum (Pflichtangabe § 14 Abs. 4 Nr. 6 UStG).
    Ein eingetragener Zeitraum bleibt unverändert."""
    if doc.leistung_von:
        return
    daten = sorted(d for d in (getattr(p, "leistungsdatum", None) for p in positionen or []) if d)
    if daten:
        doc.leistung_von = daten[0]
        doc.leistung_bis = daten[-1] if daten[-1] != daten[0] else None


def _kopiere_positionen(quell: "Rechnung", ziel: "Rechnung", db: Session) -> None:
    """Kopiert Positionen von einem Dokument zum anderen."""
    for pos in quell.positionen:
        neue_pos = Rechnungsposition(
            rechnung_id=ziel.id,
            position_nr=pos.position_nr,
            beschreibung=pos.beschreibung,
            menge=pos.menge,
            einheit=pos.einheit,
            netto=pos.netto,
            rabatt_prozent=pos.rabatt_prozent,
            rabatt_betrag=pos.rabatt_betrag,  # Issue #713
            ust_satz=pos.ust_satz,
            ust_betrag=pos.ust_betrag,
            brutto=pos.brutto,
            artikel_id=pos.artikel_id,
            kategorie_id=artikel_kategorie_vorgabe(db, ziel, pos),  # Issue #678
            differenzbesteuerung=pos.differenzbesteuerung,
            ek_netto_25a=pos.ek_netto_25a,
            ust_satz_25a=pos.ust_satz_25a,
            leistungsdatum=pos.leistungsdatum,
        )
        db.add(neue_pos)
    if ziel.typ == "ausgang" and ziel.dokument_typ in ("Rechnung", "Abschlagsrechnung", "Proforma"):
        ziel.steuerfrei_4 = steuerfrei_4_vorgabe(db, bool(getattr(quell, "steuerfrei_4", False)), quell.positionen)


def steuerfrei_4_vorgabe(db: Session, quelle_steuerfrei: bool, positionen) -> bool:
    """Issue #492: Kennzeichen „steuerfrei nach § 4 UStG“ für eine Rechnung, die aus einem anderen
    Dokument entsteht (Angebot, Auftrag, Proforma, Lieferschein, wiederkehrende Vorlage). Angebot,
    Auftrag und Lieferschein haben kein eigenes Kennzeichen: steuerfrei, wenn die Stammdaten einen
    Befreiungsgrund haben und alle Positionen schon 0 % tragen - Beträge ändern sich dadurch nie."""
    if quelle_steuerfrei:
        return True
    unternehmen = db.query(Unternehmen).first()
    if not (unternehmen and unternehmen.steuerbefreiung_4):
        return False
    saetze = [Decimal(str(p.ust_satz or 0)) for p in positionen]
    return bool(saetze) and all(s == 0 for s in saetze)


@router.post("/{angebot_id}/auftrag-aus-angebot", response_model=RechnungResponse, status_code=201)
def auftrag_aus_angebot(angebot_id: int, db: Session = Depends(get_db)):
    """Erstellt einen Auftrag aus einem Angebot (Positionen werden übernommen)."""
    angebot = db.query(Rechnung).filter(
        Rechnung.id == angebot_id, Rechnung.dokument_typ == "Angebot"
    ).first()
    if not angebot:
        raise HTTPException(status_code=404, detail="Angebot nicht gefunden.")
    if angebot.auftrag_zu_angebot_id:
        _vorh = db.query(Rechnung).filter(Rechnung.id == angebot.auftrag_zu_angebot_id).first()
        if _vorh:
            raise HTTPException(status_code=409, detail="Aus diesem Angebot wurde bereits ein Auftrag erstellt.")
        angebot.auftrag_zu_angebot_id = None  # verwaister FK bereinigen

    heute = date.today()
    auftragsnummer = _naechste_auftragsnummer(heute, db)

    auftrag = Rechnung(
        typ="ausgang",
        rechnungsnummer=auftragsnummer,
        datum=heute,
        leistung_von=angebot.leistung_von,
        leistung_bis=angebot.leistung_bis,
        kunde_id=angebot.kunde_id,
        partner_freitext=angebot.partner_freitext,
        partner_strasse=angebot.partner_strasse,
        partner_hausnummer=angebot.partner_hausnummer,
        partner_plz=angebot.partner_plz,
        partner_ort=angebot.partner_ort,
        partner_land=angebot.partner_land,
        notizen=angebot.notizen,
        kunden_bestellnummer=angebot.kunden_bestellnummer,
        bemerkung_erechnung=angebot.bemerkung_erechnung,
        empfaenger_adresse_id=angebot.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=_lieferadresse_nach_umwandlung(db, angebot),
        ist_entwurf=False,
        dokument_typ="Auftrag",
        auftrag_status="offen",
        eingabemodus=angebot.eingabemodus,
        rabatt_prozent=angebot.rabatt_prozent,
        rabatt_betrag=angebot.rabatt_betrag,
        netto_gesamt=angebot.netto_gesamt,
        ust_gesamt=angebot.ust_gesamt,
        brutto_gesamt=angebot.brutto_gesamt,
        skonto_prozent=angebot.skonto_prozent,
        skonto_tage=angebot.skonto_tage,
    )
    db.add(auftrag)
    db.flush()
    _kopiere_positionen(angebot, auftrag, db)
    angebot.auftrag_zu_angebot_id = auftrag.id
    angebot.angebot_status = "akzeptiert"
    auftrag.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(auftrag)
    return RechnungResponse.from_orm_extended(auftrag)


@router.post("/{auftrag_id}/rechnung-aus-auftrag", response_model=RechnungResponse, status_code=201)
def rechnung_aus_auftrag(auftrag_id: int, db: Session = Depends(get_db)):
    """Erstellt eine Ausgangsrechnung aus einem Auftrag."""
    auftrag = db.query(Rechnung).filter(
        Rechnung.id == auftrag_id, Rechnung.dokument_typ == "Auftrag"
    ).first()
    if not auftrag:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    if auftrag.auftrag_status in ("storniert", "in_bearbeitung", "rechnung_gestellt", "abgeschlossen"):
        raise HTTPException(status_code=409, detail="Dokumente können nur für Aufträge mit Status 'offen' erstellt werden.")
    if auftrag.rechnung_zu_auftrag_id:
        raise HTTPException(status_code=409, detail="Aus diesem Auftrag wurde bereits eine Rechnung erstellt.")

    heute = date.today()
    rechnungsnummer = None  # Issue #465/#551: Nummer erst beim Finalisieren
    unternehmen = db.query(Unternehmen).first()
    zahlungsziel = kunden_zahlungsziel(db, auftrag.kunde_id)  # Issue #633
    if zahlungsziel is None:
        zahlungsziel = getattr(unternehmen, "standard_zahlungsziel", 14) or 14
    from datetime import timedelta
    faellig_am = heute + timedelta(days=int(zahlungsziel))

    rechnung = Rechnung(
        typ="ausgang",
        rechnungsnummer=rechnungsnummer,
        datum=heute,
        faellig_am=faellig_am,
        leistung_von=auftrag.leistung_von,
        leistung_bis=auftrag.leistung_bis,
        kunde_id=auftrag.kunde_id,
        partner_freitext=auftrag.partner_freitext,
        partner_strasse=auftrag.partner_strasse,
        partner_hausnummer=auftrag.partner_hausnummer,
        partner_plz=auftrag.partner_plz,
        partner_ort=auftrag.partner_ort,
        partner_land=auftrag.partner_land,
        notizen=auftrag.notizen,
        kunden_bestellnummer=auftrag.kunden_bestellnummer,
        empfaenger_adresse_id=auftrag.empfaenger_adresse_id,  # Issue #495: Auftraggeber
        lieferadresse_id=auftrag.lieferadresse_id,
        bemerkung_erechnung=auftrag.bemerkung_erechnung,
        ist_entwurf=True,
        dokument_typ="Rechnung",
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        eingabemodus=auftrag.eingabemodus,
        rabatt_prozent=auftrag.rabatt_prozent,
        rabatt_betrag=auftrag.rabatt_betrag,
        netto_gesamt=auftrag.netto_gesamt,
        ust_gesamt=auftrag.ust_gesamt,
        brutto_gesamt=auftrag.brutto_gesamt,
        skonto_prozent=auftrag.skonto_prozent,
        skonto_tage=auftrag.skonto_tage,
    )
    _setze_skonto_vorgabe(rechnung, db)  # Issue #563: Auftrag ohne Skonto → Vorgabe
    db.add(rechnung)
    db.flush()
    _kopiere_positionen(auftrag, rechnung, db)
    _abschlaege_abziehen(db, auftrag, rechnung)  # Issue #597
    auftrag.rechnung_zu_auftrag_id = rechnung.id
    if auftrag.auftrag_status not in ("abgeschlossen", "storniert"):
        auftrag.auftrag_status = "in_bearbeitung"
    rechnung.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(rechnung)
    return RechnungResponse.from_orm_extended(rechnung)


@router.post("/{auftrag_id}/lieferschein-aus-auftrag", response_model=RechnungResponse, status_code=201)
def lieferschein_aus_auftrag(auftrag_id: int, db: Session = Depends(get_db)):
    """Erstellt einen Lieferschein aus einem Auftrag - als Entwurf, damit vor dem Finalisieren
    noch die Lieferadresse gewählt werden kann (Issue #495)."""
    auftrag = db.query(Rechnung).filter(
        Rechnung.id == auftrag_id, Rechnung.dokument_typ == "Auftrag"
    ).first()
    if not auftrag:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    if auftrag.auftrag_status in ("storniert", "in_bearbeitung", "rechnung_gestellt", "abgeschlossen"):
        raise HTTPException(status_code=409, detail="Dokumente können nur für Aufträge mit Status 'offen' erstellt werden.")
    if auftrag.lieferschein_zu_auftrag_id:
        raise HTTPException(status_code=409, detail="Aus diesem Auftrag wurde bereits ein Lieferschein erstellt.")

    heute = date.today()
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "lieferschein").first()
    if nk:
        # Jahreswechsel-Reset nur vorwärts (Issue #426).
        if nk.reset_jaehrlich and nk.letztes_jahr and heute.year > nk.letztes_jahr:
            nk.naechste_nr = 1
        if not nk.letztes_jahr or heute.year > nk.letztes_jahr:
            nk.letztes_jahr = heute.year
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        ls_nr = _belegnr_aus_format(nk.format, heute, nr)
    else:
        count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Lieferschein").count()
        ls_nr = f"LS-{str(heute.year)[-2:]}{count + 1:04d}"

    lieferschein = Rechnung(
        typ="ausgang",
        rechnungsnummer=ls_nr,
        datum=heute,
        leistung_von=auftrag.leistung_von,
        leistung_bis=auftrag.leistung_bis,
        kunde_id=auftrag.kunde_id,
        partner_freitext=auftrag.partner_freitext,
        partner_strasse=auftrag.partner_strasse,
        partner_hausnummer=auftrag.partner_hausnummer,
        partner_plz=auftrag.partner_plz,
        partner_ort=auftrag.partner_ort,
        partner_land=auftrag.partner_land,
        notizen=auftrag.notizen,
        kunden_bestellnummer=auftrag.kunden_bestellnummer,
        bemerkung_erechnung=auftrag.bemerkung_erechnung,
        ist_entwurf=True,
        lieferadresse_id=auftrag.lieferadresse_id or _lieferadresse_nach_umwandlung(db, auftrag),
        empfaenger_adresse_id=auftrag.empfaenger_adresse_id,
        dokument_typ="Lieferschein",
        eingabemodus=auftrag.eingabemodus,
        rabatt_prozent=auftrag.rabatt_prozent,
        rabatt_betrag=auftrag.rabatt_betrag,
        netto_gesamt=auftrag.netto_gesamt,
        ust_gesamt=auftrag.ust_gesamt,
        brutto_gesamt=auftrag.brutto_gesamt,
    )
    db.add(lieferschein)
    db.flush()
    _kopiere_positionen(auftrag, lieferschein, db)
    auftrag.lieferschein_zu_auftrag_id = lieferschein.id
    if auftrag.auftrag_status == "offen":
        auftrag.auftrag_status = "in_bearbeitung"
    db.commit()
    db.refresh(lieferschein)
    return RechnungResponse.from_orm_extended(lieferschein)


@router.post("/{auftrag_id}/proforma-aus-auftrag", response_model=RechnungResponse, status_code=201)
def proforma_aus_auftrag(auftrag_id: int, db: Session = Depends(get_db)):
    """Erstellt eine Proforma-Rechnung aus einem Auftrag."""
    auftrag = db.query(Rechnung).filter(
        Rechnung.id == auftrag_id, Rechnung.dokument_typ == "Auftrag"
    ).first()
    if not auftrag:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    if auftrag.auftrag_status in ("storniert", "in_bearbeitung", "rechnung_gestellt", "abgeschlossen"):
        raise HTTPException(status_code=409, detail="Dokumente können nur für Aufträge mit Status 'offen' erstellt werden.")
    if auftrag.proforma_zu_auftrag_id:
        raise HTTPException(status_code=409, detail="Aus diesem Auftrag wurde bereits eine Proforma erstellt.")

    heute = date.today()
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "proforma").first()
    if nk:
        # Jahreswechsel-Reset nur vorwärts (Issue #426).
        if nk.reset_jaehrlich and nk.letztes_jahr and heute.year > nk.letztes_jahr:
            nk.naechste_nr = 1
        if not nk.letztes_jahr or heute.year > nk.letztes_jahr:
            nk.letztes_jahr = heute.year
        nr = nk.naechste_nr
        nk.naechste_nr += 1
        prf_nr = _belegnr_aus_format(nk.format, heute, nr)
    else:
        count = db.query(Rechnung).filter(Rechnung.dokument_typ == "Proforma").count()
        prf_nr = f"PRF-{str(heute.year)[-2:]}{count + 1:04d}"

    proforma = Rechnung(
        typ="ausgang",
        rechnungsnummer=prf_nr,
        datum=heute,
        leistung_von=auftrag.leistung_von,
        leistung_bis=auftrag.leistung_bis,
        kunde_id=auftrag.kunde_id,
        partner_freitext=auftrag.partner_freitext,
        partner_strasse=auftrag.partner_strasse,
        partner_hausnummer=auftrag.partner_hausnummer,
        partner_plz=auftrag.partner_plz,
        partner_ort=auftrag.partner_ort,
        partner_land=auftrag.partner_land,
        notizen=auftrag.notizen,
        kunden_bestellnummer=auftrag.kunden_bestellnummer,
        bemerkung_erechnung=auftrag.bemerkung_erechnung,
        empfaenger_adresse_id=auftrag.empfaenger_adresse_id,  # Issue #495
        lieferadresse_id=auftrag.lieferadresse_id,
        ist_entwurf=False,
        dokument_typ="Proforma",
        eingabemodus=auftrag.eingabemodus,
        rabatt_prozent=auftrag.rabatt_prozent,
        rabatt_betrag=auftrag.rabatt_betrag,
        netto_gesamt=auftrag.netto_gesamt,
        ust_gesamt=auftrag.ust_gesamt,
        brutto_gesamt=auftrag.brutto_gesamt,
    )
    db.add(proforma)
    db.flush()
    _kopiere_positionen(auftrag, proforma, db)
    auftrag.proforma_zu_auftrag_id = proforma.id
    if auftrag.auftrag_status == "offen":
        auftrag.auftrag_status = "in_bearbeitung"
    proforma.absender_snapshot = _absender_snapshot(db)
    db.commit()
    db.refresh(proforma)
    return RechnungResponse.from_orm_extended(proforma)


class AuftragStatusUpdate(BaseModel):
    status: str  # offen | in_bearbeitung | abgeschlossen | storniert


@router.post("/{auftrag_id}/auftrag-status", response_model=RechnungResponse)
def auftrag_status_setzen(auftrag_id: int, data: AuftragStatusUpdate, db: Session = Depends(get_db)):
    erlaubt = {"offen", "in_bearbeitung", "laufend", "rechnung_gestellt", "abgeschlossen", "storniert"}
    if data.status not in erlaubt:
        raise HTTPException(status_code=422, detail=f"Status muss einer von {erlaubt} sein.")
    auftrag = db.query(Rechnung).filter(
        Rechnung.id == auftrag_id, Rechnung.dokument_typ == "Auftrag"
    ).first()
    if not auftrag:
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden.")
    auftrag.auftrag_status = data.status
    db.commit()
    db.refresh(auftrag)
    return RechnungResponse.from_orm_extended(auftrag)




@router.post("/sammelrechnung", response_model=RechnungResponse, status_code=201)
def sammelrechnung_erstellen(data: SammelrechnungCreate, db: Session = Depends(get_db)):
    """Erstellt eine Sammelrechnung aus mehreren Lieferscheinen."""
    if not data.lieferschein_ids:
        raise HTTPException(status_code=422, detail="Mindestens ein Lieferschein erforderlich.")
    lieferscheine = db.query(Rechnung).filter(
        Rechnung.id.in_(data.lieferschein_ids),
        Rechnung.dokument_typ == "Lieferschein",
    ).all()
    if len(lieferscheine) != len(data.lieferschein_ids):
        raise HTTPException(status_code=404, detail="Mindestens ein Lieferschein nicht gefunden.")
    bereits_abgerechnet = [ls.rechnungsnummer for ls in lieferscheine if ls.lieferschein_zu_rechnung_id]
    if bereits_abgerechnet:
        raise HTTPException(status_code=409, detail=f"Bereits abgerechnet: {', '.join(str(x) for x in bereits_abgerechnet)}")
    kunden = {ls.kunde_id for ls in lieferscheine}
    if len(kunden) > 1:
        raise HTTPException(status_code=422, detail="Sammelrechnung nur für Lieferscheine desselben Kunden möglich.")
    rechnungsnummer = None  # Issue #465/#551: Nummer erst beim Finalisieren
    rechnung = _lieferschein_zu_rechnung_konvertieren(
        lieferscheine=lieferscheine,
        datum=data.datum,
        rechnungsnummer=rechnungsnummer,
        leistung_von=data.leistung_von,
        leistung_bis=data.leistung_bis,
        faellig_am=data.faellig_am,
        notizen=data.notizen,
        db=db,
    )
    return RechnungResponse.from_orm_extended(rechnung)


@router.get("/{rechnung_id}/mahnungen")
def rechnung_mahnungen(rechnung_id: int, db: Session = Depends(get_db)):
    """Mahnhistorie einer Rechnung (docs/plan-mahnwesen.md, Abschnitt B)."""
    from database.models import Mahnung, MahnungRechnung
    from .schemas import MahnungResponse

    rows = (
        db.query(Mahnung)
        .join(MahnungRechnung, MahnungRechnung.mahnung_id == Mahnung.id)
        .filter(MahnungRechnung.rechnung_id == rechnung_id)
        .order_by(Mahnung.erstellt_am.desc())
        .all()
    )
    ergebnis = []
    for m in rows:
        alle_rechnung_ids = [
            rid for (rid,) in db.query(MahnungRechnung.rechnung_id).filter(MahnungRechnung.mahnung_id == m.id).all()
        ]
        ergebnis.append(MahnungResponse(
            id=m.id, mahnnummer=m.mahnnummer, kunde_id=m.kunde_id, stufe=m.stufe,
            bezeichnung=m.bezeichnung, erstellt_am=m.erstellt_am, versendet_am=m.versendet_am,
            mahngebuehr=m.mahngebuehr, verzugszinsen=m.verzugszinsen,
            mahngebuehr_bezahlt=m.mahngebuehr_bezahlt, verzugszinsen_bezahlt=m.verzugszinsen_bezahlt,
            uebernommene_gebuehr_vorperioden=m.uebernommene_gebuehr_vorperioden,
            uebertragen_in_mahnung_id=m.uebertragen_in_mahnung_id,
            offener_betrag_gesamt=m.offener_betrag_gesamt, status=m.status, rechnung_ids=alle_rechnung_ids,
        ))
    return ergebnis
