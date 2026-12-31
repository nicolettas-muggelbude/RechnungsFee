"""
UStVA – Umsatzsteuer-Voranmeldung 2026
Berechnet Kennziffern aus dem Journal und exportiert als PDF-Anzeigehilfe.

Zeitraum-Formate:
  Monatlich:       zeitraum=2026-01 … 2026-12
  Vierteljährlich: zeitraum=2026-Q1 … 2026-Q4

KZ-Mapping (konto_ust_skr03/04 → Kennziffer):
  1776 / 3806 → KZ 81      (19% Ausgangsumsatz, Bemessungsgrundlage)
  1771 / 3801 → KZ 86      (7%  Ausgangsumsatz, Bemessungsgrundlage)
  ust_sonderfall="ig_erwerb", je nach ust_satz → KZ 89 (19%) / 93 (7%) / 90 (0%) /
                95+98 (andere Sätze) – jeweils Bemessungsgrundlage, außer 98 (Steuer)
  1583 / 1402 → KZ 61     (Vorsteuer ig. Erwerb, satzunabhängig aggregiert)
  1787        → KZ 84/85  (§13b Abs. 2, Empfänger schuldet)
  1789        → KZ 46/47  (§13b Abs. 1, EU-Dienstleistungen)
  ust_sonderfall="einfuhr_ust" (Konto 1588/1433) → KZ 62 (Einfuhrumsatzsteuer,
                voller Buchungsbetrag = Vorsteuer, kein Netto-/Steuersplit)
  vorsteuer_betrag, art=Ausgabe, andere Konten → KZ 66 (Vorsteuer Inland)

Hinweis: Bei festen Steuersätzen (19%/7%/0%) gibt es laut amtlichem Vordruckmuster
NUR eine Bemessungsgrundlage-Kennzahl – die Steuer wird von ELSTER automatisch daraus
berechnet, nicht separat gemeldet. Nur bei variablen Sätzen (§13b, "andere Steuersätze")
gibt es zusätzlich eine Steuer-Kennzahl. kz_83/kz_88 (Steuer 19%/7% Inland) sind daher
KEINE echten Kennzahlen, sondern nur interne Hilfsgrößen für die Zahllast-Berechnung
(Issue #272).

KZ 41 (ig. Lieferungen) und KZ 43 (Ausfuhrlieferungen) werden über die verknüpfte
Ausgangsrechnung erkannt (Issue #458/#457). KZ 87 (steuerpflichtige Umsätze zu 0 %,
§12 Abs. 3 UStG, z. B. Photovoltaik) bleibt manuell – 0 % kommt in RechnungsFee auch bei
Kleinunternehmern und Auslandsfällen vor und ist daher kein eindeutiges Merkmal.
"""

import calendar
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from utils.konten import ist_ig_lieferung_konto
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Journaleintrag, Kategorie, Unternehmen, UstvaExport, Rechnung, VorsteuerAnspruch
from api.journal import _storno_infos
from utils.elster import ElsterExportFehler, KZ_BEMESSUNGSGRUNDLAGE, build_ustva_xml, steuernummer_elster13
from utils.vorsteuer_soll import CUTOVER_DATUM as CUTOVER_DATUM_VORSTEUER
from utils import zm_meldezeitraum

router = APIRouter(prefix="/api/ustva", tags=["UStVA"])

# Posten-Text je Beitrag aus zm_meldezeitraum.ig_umsaetze() (Issue #497)
_IG_UMSATZ_TEXT = {
    "rechnung": "Rechnung (Meldezeitraum nach §18a Abs. 8 UStG)",
    "storno": "Storno der Rechnung (§17 UStG)",
    "gutschrift": "Gutschrift (§17 UStG)",
    "gutschrift_storno": "Storno der Gutschrift (§17 UStG)",
    "skonto": "Skonto (§17 UStG)",
    "forderungsausfall": "Forderungsausfall (§17 Abs. 2 Nr. 1 UStG)",
    "ausfall_zahlung": "Zahlung nach Forderungsausfall (§17 Abs. 2 Nr. 1 Satz 2 UStG)",
}


def _ig_umsatz_meldezeitraum(u: zm_meldezeitraum.IgUmsatz) -> str:
    """Klammertext im Posten einer Rechnung: warum sie in diesem Monat meldet."""
    if u.nach_storno_original:
        return "Ersatzrechnung, gemeldet im Monat des Stornos der Originalrechnung"
    return "Meldezeitraum nach §18a Abs. 8 UStG"

ZERO = Decimal("0.00")

# ---------------------------------------------------------------------------
# KZ-Definitionen: Reihenfolge wie im amtlichen Formular USt 1 A 2026
# (abschnitt, kz_nr, bezeichnung, ist_steuer_zeile, auto_berechenbar)
# ist_steuer_zeile: rechte Spalte = USt-Betrag (nicht Bemessungsgrundlage)
# auto_berechenbar: True = aus Journal ableitbar
# ---------------------------------------------------------------------------
KZ_META = [
    ("A. Steuerpflichtige Ausgangsumsätze", "81",
     "Umsätze 19 % – Bemessungsgrundlage", False, True),
    ("", "86", "Umsätze 7 % – Bemessungsgrundlage", False, True),
    # Issue #457: KZ 87 laut Vordruck = steuerpflichtige Umsätze zu 0 %, nicht Ausfuhr
    ("", "87",
     "Umsätze zum Steuersatz von 0 % (§12 Abs. 3 UStG, z. B. Photovoltaik)", False, False),

    ("B. Steuerfreie Umsätze mit Vorsteuerabzug", "41",
     "Innergemeinschaftliche Lieferungen (§4 Nr. 1b) an Abnehmer mit USt-IdNr.", False, True),
    ("", "43",
     "Weitere steuerfreie Umsätze mit Vorsteuerabzug (z. B. Ausfuhrlieferungen, §4 Nr. 1a i. V. m. §6 UStG)", False, True),

    # Issue #492: Heilberufe (§4 Nr. 14), Unterricht (§4 Nr. 21) u. a.
    ("Steuerfreie Umsätze ohne Vorsteuerabzug", "48",
     "Umsätze nach §4 Nr. 8 bis 29 UStG (z. B. Heilberufe, Unterricht)", False, True),

    ("Nicht im Inland steuerbare Umsätze", "21",
     "Nicht steuerbare sonstige Leistungen im übrigen Gemeinschaftsgebiet (§3a Abs. 2 UStG)", False, True),
    ("", "45",
     "Übrige nicht im Inland steuerbare Umsätze (u. a. §3a Abs. 2 UStG Drittland)", False, True),

    # Migration 221: eigene Bau-/Reinigungsleistungen u. a., für die der Kunde die Steuer schuldet
    ("Ergänzende Angaben zu Umsätzen", "60",
     "Steuerpflichtige Umsätze, für die der Leistungsempfänger die Steuer nach §13b Abs. 5 UStG schuldet", False, True),

    ("C. Innergemeinschaftliche Erwerbe", "89",
     "Steuerpflichtige Erwerbe 19 % – Bemessungsgrundlage", False, True),
    ("", "93", "Steuerpflichtige Erwerbe 7 % – Bemessungsgrundlage", False, True),
    ("", "90", "Steuerpflichtige Erwerbe 0 % – Bemessungsgrundlage", False, True),
    ("", "95", "Steuerpflichtige Erwerbe zu anderen Steuersätzen – Bemessungsgrundlage", False, True),
    ("", "98", "Umsatzsteuer zu anderen Steuersätzen (ig. Erwerb)", True, True),

    ("D. Leistungsempfänger als Steuerschuldner (§13b UStG)", "46",
     "Sonstige Leistungen EU-Unternehmer (§13b Abs. 1 UStG)", False, True),
    ("", "47", "Umsatzsteuer §13b Abs. 1", True, True),
    ("", "84",
     "Andere §13b-Leistungen (Abs. 2 Nr. 1, 2, 4–12 UStG)", False, True),
    ("", "85", "Umsatzsteuer §13b Abs. 2", True, True),

    ("F. Abziehbare Vorsteuerbeträge", "66",
     "Vorsteuer aus Rechnungen (§15 Abs. 1 Satz 1 Nr. 1 UStG)", False, True),
    ("", "61",
     "Vorsteuer ig. Erwerb (§15 Abs. 1 Satz 1 Nr. 3 UStG)", False, True),
    ("", "62",
     "Entstandene Einfuhrumsatzsteuer (§15 Abs. 1 Satz 1 Nr. 2 UStG)", False, True),
    ("", "67",
     "Vorsteuer aus §13b-Leistungen (§15 Abs. 1 Satz 1 Nr. 4 UStG)", False, True),
]

# USt-Konto → (Bemessungsgrundlage-KZ, Steuer-KZ) für Einnahmen
_KONTO_EINNAHME: dict[str, tuple[str, str]] = {
    "1776": ("kz_81", "kz_83"), "3806": ("kz_81", "kz_83"),  # 19%
    "1771": ("kz_86", "kz_88"), "3801": ("kz_86", "kz_88"),  # 7%
    "1780": ("kz_89", "kz_93"),                               # ig. Erwerb 19%
    "1787": ("kz_84", "kz_85"),                               # §13b Abs. 2
    "1789": ("kz_46", "kz_47"),                               # §13b Abs. 1 (EU-DL)
}

# USt-Konto → Vorsteuer-KZ für Ausgaben
_KONTO_AUSGABE_VST: dict[str, str] = {
    "1583": "kz_61", "1402": "kz_61",   # Vorsteuer ig. Erwerb
    "1787": "kz_67", "1789": "kz_67",   # Vorsteuer §13b
}

# kz_83/kz_88 sind KEINE eigenständig meldepflichtigen Kennzahlen (bei festen Steuersätzen
# berechnet ELSTER die Steuer automatisch aus der Bemessungsgrundlage) – daher nicht in
# KZ_META/Anzeige, aber intern für die Zahllast-Berechnung weiter benötigt.
ALL_KZ_KEYS = [f"kz_{m[1]}" for m in KZ_META] + ["kz_83", "kz_88", "zahllast"]


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _zeitraum_grenzen(zeitraum: str) -> tuple[date, date, str]:
    if "-Q" in zeitraum:
        try:
            jahr_s, q_s = zeitraum.split("-Q")
            jahr, q = int(jahr_s), int(q_s)
            if q not in (1, 2, 3, 4):
                raise ValueError
            von_monat = (q - 1) * 3 + 1
            bis_monat = von_monat + 2
            von = date(jahr, von_monat, 1)
            bis = date(jahr, bis_monat, calendar.monthrange(jahr, bis_monat)[1])
            return von, bis, "quartalsweise"
        except (ValueError, AttributeError):
            raise HTTPException(422, f"Ungültiges Quartal: '{zeitraum}'")
    else:
        try:
            jahr_s, mon_s = zeitraum.split("-")
            jahr, monat = int(jahr_s), int(mon_s)
            if not (1 <= monat <= 12):
                raise ValueError
            von = date(jahr, monat, 1)
            bis = date(jahr, monat, calendar.monthrange(jahr, monat)[1])
            return von, bis, "monatlich"
        except (ValueError, AttributeError):
            raise HTTPException(422, f"Ungültiges Zeitraum-Format: '{zeitraum}'")


def _addiere_sonderfall_kz(
    kz: dict[str, Decimal],
    sonderfall: str,
    netto_betrag: Decimal,
    ust_betrag: Decimal,
    vorsteuer_betrag: Decimal,
    satz: Decimal | None,
    posten: dict[str, list[dict]] | None = None,
    quelle: dict | None = None,
) -> Decimal:
    """Ordnet einen Reverse-Charge-Sonderfall (ig_erwerb/13b_abs1/13b_abs2/einfuhr_ust) den
    passenden Bemessungsgrundlage- UND Vorsteuer-Kennziffern zu. Gemeinsam genutzt vom
    Journal-Pfad (Zahlungsdatum) und vom vorsteuer_ansprueche-Pfad (Rechnungsdatum,
    Issue #338) - Bemessungsgrundlage und Vorsteuer müssen bei Sonderfällen immer in derselben
    Periode landen, dürfen also nie über zwei unterschiedliche Quellen auseinanderfallen (anders
    als beim Standardfall KZ 66, wo es keine separat zu meldende Bemessungsgrundlage gibt).

    posten/quelle (Issue #353, optional): sammelt für die Posten-Aufschlüsselung parallel zur
    Summenbildung den exakt selben Betrag, der gerade in kz[...] einfließt - single source of
    truth, damit Summe und Aufschlüsselung nie auseinanderlaufen können.

    Gibt den Anteil an ige_steuer_feste_saetze zurück (interne Zahllast-Hilfsgröße, Issue #272) -
    der Aufrufer summiert das selbst auf, da es keine eigene Kennzahl ist.
    """
    def _add(nr: str, betrag: Decimal) -> None:
        if posten is not None and quelle is not None and betrag:
            posten[nr].append({**quelle, "betrag": betrag})

    ige_delta = ZERO
    if sonderfall == "ig_erwerb":
        # Bemessungsgrundlage nach TATSÄCHLICHEM Steuersatz einsortieren (Issue #272).
        satz_i = int(satz) if satz is not None else None
        if satz_i == 19:
            kz["kz_89"] += netto_betrag
            _add("kz_89", netto_betrag)
            ige_delta = ust_betrag
        elif satz_i == 7:
            kz["kz_93"] += netto_betrag
            _add("kz_93", netto_betrag)
            ige_delta = ust_betrag
        elif satz_i == 0:
            kz["kz_90"] += netto_betrag
            _add("kz_90", netto_betrag)
        else:
            kz["kz_95"] += netto_betrag
            _add("kz_95", netto_betrag)
            kz["kz_98"] += ust_betrag
            _add("kz_98", ust_betrag)
        if vorsteuer_betrag:
            kz["kz_61"] += vorsteuer_betrag
            _add("kz_61", vorsteuer_betrag)
    elif sonderfall == "13b_abs1":
        kz["kz_46"] += netto_betrag
        _add("kz_46", netto_betrag)
        kz["kz_47"] += ust_betrag
        _add("kz_47", ust_betrag)
        if vorsteuer_betrag:
            kz["kz_67"] += vorsteuer_betrag
            _add("kz_67", vorsteuer_betrag)
    elif sonderfall == "13b_abs2":
        kz["kz_84"] += netto_betrag
        _add("kz_84", netto_betrag)
        kz["kz_85"] += ust_betrag
        _add("kz_85", ust_betrag)
        if vorsteuer_betrag:
            kz["kz_67"] += vorsteuer_betrag
            _add("kz_67", vorsteuer_betrag)
    elif sonderfall == "einfuhr_ust":
        # Entstandene Einfuhrumsatzsteuer: kein Bemessungsgrundlage/Steuer-Paar wie bei den
        # anderen Sonderfällen, nur der abziehbare Vorsteuerbetrag selbst (KZ 62).
        if vorsteuer_betrag:
            kz["kz_62"] += vorsteuer_betrag
            _add("kz_62", vorsteuer_betrag)
    return ige_delta


def _skonto_minderungen(von: date, bis: date, db: Session) -> list[tuple]:
    """Skonto auf Eingangsrechnungen, deren Vorsteuer nach Rechnungsdatum läuft (Soll-Prinzip, #338):
    der Vorsteuer-Anspruch enthält den vollen Rechnungsbetrag, das Skonto mindert Bemessungsgrundlage
    und Vorsteuer in dem Zeitraum, in dem es gezogen wurde (§17 Abs. 1 UStG). Bei Zahlungsdatum-
    Rechnungen steckt die Minderung schon im kleineren Zahlbetrag.

    Gibt (Skonto-Buchung, Vorsteuer-Anspruch, netto, ust, vorsteuer) mit Vorzeichen zurück, anteilig
    aus dem Anspruch gerechnet - so stimmen §13b, gekürzter Abzug und Aufteilung von selbst.

    Storno der Rechnung: der Anspruch wird am Stornotag voll zurückgenommen, die Gegenbuchung des
    Skontos steht im Journal aber am Zahlungstag. Sie zählt hier deshalb ebenfalls am Stornotag,
    sonst änderte sich der schon gemeldete Zeitraum nachträglich."""
    buchungen = (
        db.query(Journaleintrag)
        .join(Rechnung, Journaleintrag.rechnung_id == Rechnung.id)
        .filter(
            Journaleintrag.zahlungsart == "Skonto",
            Rechnung.typ == "eingang", Rechnung.datum >= CUTOVER_DATUM_VORSTEUER,
            or_(
                (Journaleintrag.datum >= von) & (Journaleintrag.datum <= bis),
                (Rechnung.storno_datum >= von) & (Rechnung.storno_datum <= bis),
            ),
        )
        .all()
    )
    q = Decimal("0.01")
    ergebnis: list[tuple] = []
    for e in buchungen:
        # art=Ausgabe gibt es bei erhaltenem Skonto nur als Gegenbuchung des Rechnungs-Stornos;
        # „Zahlung korrigieren“ behält die art und dreht das Vorzeichen des Betrags
        ist_gegenbuchung = e.art == "Ausgabe"
        tag = (e.rechnung.storno_datum if ist_gegenbuchung else None) or e.datum
        if not von <= tag <= bis:
            continue
        ansprueche = [va for va in e.rechnung.vorsteuer_ansprueche if va.typ == "anspruch"]
        ansprueche = [va for va in ansprueche if va.ust_satz == e.ust_satz] or ansprueche
        # Zahlbetrag je Anspruch: bei Reverse Charge ist das der Nettobetrag
        zahlbetraege = [
            va.netto_betrag + (ZERO if va.ust_sonderfall in ("ig_erwerb", "13b_abs1", "13b_abs2") else va.ust_betrag)
            for va in ansprueche
        ]
        gesamt = sum(zahlbetraege, ZERO)
        if not gesamt:
            continue
        faktor = (e.brutto_betrag if ist_gegenbuchung else -e.brutto_betrag) / gesamt
        for va in ansprueche:
            ergebnis.append((e, va, *(
                (betrag * faktor).quantize(q, ROUND_HALF_UP)
                for betrag in (va.netto_betrag, va.ust_betrag, va.vorsteuer_betrag)
            )))
    return ergebnis


def _berechne_kz(von: date, bis: date, db: Session) -> tuple[dict[str, Decimal], dict[str, list[dict]]]:
    """Gibt (kz, posten) zurück - posten (Issue #353) enthält pro Kennziffer die Liste der
    einzelnen Journaleinträge/Vorsteuer-Ansprüche, die zu ihrer Summe beigetragen haben (für
    die Anzeigehilfe-Aufschlüsselung /posten). Wird immer mitberechnet (keine Zusatzabfrage,
    nur zusätzliche Listen-Einträge während der ohnehin laufenden Schleife) - Aufrufer, die
    nur die Summen brauchen, ignorieren den zweiten Rückgabewert einfach.

    KZ 41/21 für Ausgangsrechnungen ab zm_meldezeitraum.CUTOVER_DATUM (Issue #497) kommen nicht
    aus dem Journal, sondern aus zm_meldezeitraum.ig_umsaetze() - dieselbe Quelle wie die ZM.
    Ihre Posten haben quelle="rechnung", quelle_id = Rechnung bzw. Gutschrift, datum = Meldedatum
    (eine Rechnung kann im selben Monat mehrere Posten haben: Rechnung, Storno, Skonto)."""
    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.datum >= von, Journaleintrag.datum <= bis)
        .all()
    )
    # Storno-Paarung je Eintrag (dieselbe Erkennung wie im Journal, Issue #321) - für die
    # Bündelung/Ausblendung in der Posten-Aufschlüsselung, konstant 2 Zusatzabfragen.
    storno_infos = _storno_infos(db, eintraege)

    # Eingangsrechnungen ab CUTOVER_DATUM_VORSTEUER: deren Vorsteuer läuft über
    # vorsteuer_ansprueche (Rechnungsdatum, Issue #338), nicht mehr über den
    # Zahlungs-Journaleintrag - sonst würde sie doppelt gezählt. Nur die VORSTEUER-Zuordnung
    # dieser Journaleinträge wird unten übersprungen, alle anderen Kennziffern (z.B. eine
    # etwaige Ausgangsumsatz-Zuordnung) bleiben unberührt, da Ausgabe-Journaleinträge dort
    # ohnehin nie einsortiert werden (deren Konten kommen in _KONTO_EINNAHME nicht vor).
    _soll_vorsteuer_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id)
        .filter(Rechnung.typ == "eingang", Rechnung.datum >= CUTOVER_DATUM_VORSTEUER)
        .all()
    }

    # KZ 21/45 (Issue #372): Ausgangsrechnungen mit ist_reverse_charge (EU-B2B-Dienstleistung,
    # §3a Abs. 2 UStG) bzw. ist_drittland_leistung (Drittland-Dienstleistung, §3a Abs. 2 UStG)
    # haben 0% USt (Positionen werden bei aktivem Flag bereits im Formular auf 0% gesetzt,
    # siehe RechnungenPage.tsx) - der resultierende Journaleintrag hat daher ust_betrag=0 und
    # kein konto_ust_skr03/04, fällt also schon heute korrekt NICHT in KZ 81/86 (kein Risiko
    # einer Doppelzählung durch diesen neuen Block), war bisher aber für keine Kennziffer
    # sichtbar - genau das hat der Community-Report bemängelt. Bewusst per Bulk-Lookup hier in
    # ustva.py gelöst statt die Zahlungsbuchung (api/rechnungen.py) anzufassen, analog zum
    # bereits bestehenden _soll_vorsteuer_rechnung_ids-Muster direkt darüber.
    _eu_dl_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id).filter(Rechnung.ist_reverse_charge == True).all()  # noqa: E712
    }
    _drittland_dl_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id).filter(Rechnung.ist_drittland_leistung == True).all()  # noqa: E712
    }
    # KZ 41 (Issue #458): die Zahlungsbuchung einer Rechnung setzt steuerbefreiung_grund nie auf
    # "§4 Nr. 1b UStG" (nur freie Journalbuchungen tun das, api/journal.py) - ig. Lieferungen aus
    # Rechnungen fehlten dadurch in KZ 41, während die ZM sie (nur über das Konto) korrekt zählte.
    # Erkennung deshalb zusätzlich über die Rechnung, analog zu KZ 21.
    _ig_lieferung_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id)
        .filter(Rechnung.typ == "ausgang", Rechnung.ist_eu_lieferung == True).all()  # noqa: E712
    }
    # KZ 43 (Issue #457): Ausfuhrlieferungen (§4 Nr. 1a i. V. m. §6 UStG, Flag seit #323) waren
    # in der UStVA bisher gar nicht sichtbar - nur ein falsch beschriftetes manuelles Feld 87.
    _ausfuhr_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id)
        .filter(Rechnung.typ == "ausgang", Rechnung.ist_ausfuhrlieferung == True).all()  # noqa: E712
    }

    # KZ 48 (Issue #492): steuerfreie Leistungen nach §4 UStG ohne Vorsteuerabzug - Erkennung über
    # die Rechnung (Kennzeichen steuerfrei_4), analog zu KZ 41/43; die Zahlung hat 0 % USt und kein
    # USt-Konto, fällt also in keine andere Kennzahl.
    _steuerfrei_4_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id)
        .filter(Rechnung.typ == "ausgang", Rechnung.steuerfrei_4 == True).all()  # noqa: E712
    }
    # KZ 60 (Migration 221): § 13b im Inland - Kunde schuldet die Steuer, Zahlung ohne USt-Konto
    _rc_inland_rechnung_ids = {
        r[0] for r in db.query(Rechnung.id)
        .filter(Rechnung.typ == "ausgang", Rechnung.ist_rc_inland == True).all()  # noqa: E712
    }

    # KZ 41/21 nach Rechnung statt Zahlung (Issue #497): Ausgangsrechnungen ab
    # zm_meldezeitraum.CUTOVER_DATUM melden über zm_meldezeitraum.ig_umsaetze() (unten, dieselbe
    # Quelle wie die ZM) - ihre Journalbuchungen (Zahlung, Storno-Gegenbuchung) zählen für
    # KZ 41/21 nicht mehr, sonst doppelt. Ältere Rechnungen bleiben auf dem Zahlungsdatum-Pfad.
    _ig_neu_rechnung_ids = zm_meldezeitraum.neue_rechnung_ids(db)
    _eu_dl_rechnung_ids -= _ig_neu_rechnung_ids
    _ig_lieferung_rechnung_ids -= _ig_neu_rechnung_ids

    # Lookup-Cache: Original-id (gruppe_id) → marge_25a_brutto (für Storno-Fallback bei alten Einträgen)
    _marge_cache: dict[int, Decimal | None] = {}

    kz: dict[str, Decimal] = {k: ZERO for k in ALL_KZ_KEYS}
    posten: dict[str, list[dict]] = {k: [] for k in ALL_KZ_KEYS}
    # Interne Hilfssumme: tatsächliche Steuer aus ig. Erwerb zu festen Sätzen (19%/7%/0%).
    # Keine eigene Kennzahl (die Steuer wird bei festen Sätzen nicht separat gemeldet,
    # siehe KZ_META-Kommentar) – wird nur für die Zahllast-Berechnung gebraucht (Issue #272).
    ige_steuer_feste_saetze = ZERO

    for e in eintraege:
        ust_konto = e.konto_ust_skr03 or e.konto_ust_skr04 or ""
        _si = storno_infos[e.id]
        quelle = {
            "quelle": "journal",
            "quelle_id": e.id,
            "datum": e.datum,
            "referenz": e.belegnr,
            "beschreibung": e.beschreibung,
            "rechnung_id": e.rechnung_id,
            "rechnungsnummer": e.rechnung.rechnungsnummer if e.rechnung else None,
            "storniert": _si["storniert"],
            "storno_belegnr": _si["storno_belegnr"],
            "ist_storno": _si["ist_storno"],
            "storno_von_belegnr": _si["storno_von_belegnr"],
        }

        # Reverse-Charge-Sonderfälle: separat behandeln, nicht in reguläre KZs
        sf = getattr(e, "ust_sonderfall", None) or ("ig_erwerb" if getattr(e, "ist_ig_erwerb", False) else None)
        if sf:
            # Eingangsrechnungen ab CUTOVER_DATUM_VORSTEUER: Bemessungsgrundlage UND Vorsteuer
            # dieses Sonderfalls laufen bereits vollständig über vorsteuer_ansprueche (unten) -
            # hier komplett überspringen, sonst würde die Bemessungsgrundlage doppelt gezählt.
            if e.rechnung_id not in _soll_vorsteuer_rechnung_ids:
                # Storno-Vorzeichen aus art ableiten, analog zum regulären Zweig unten (Issue
                # #344): der Storno-Endpunkt legt sein Vorzeichen nur in art ab (invertiert) und
                # in vorsteuer_betrag (direkt negiert) - netto_betrag/ust_betrag bleiben beide
                # positiv. Ohne diese Ableitung addierten sich Original und Storno statt sich
                # aufzuheben, waehrend nur KZ 67 (aus vorsteuer_betrag) korrekt verschwand. Ein
                # Sonderfall ist konstruktionsbedingt immer eine Ausgabe (das Formular bietet ihn
                # nur bei art='Ausgabe' an) - art='Einnahme' mit gesetztem Sonderfall kann daher
                # nur eine Storno-Gegenbuchung sein.
                vz = -1 if e.art == "Einnahme" else 1
                ige_steuer_feste_saetze += _addiere_sonderfall_kz(
                    kz, sf, vz * e.netto_betrag, vz * e.ust_betrag, e.vorsteuer_betrag, e.ust_satz,
                    posten, quelle,
                )
            continue  # nicht in reguläre USt/VSt-Erkennung

        if e.art == "Einnahme" and e.ust_betrag and e.ust_betrag != 0:
            mapping = _KONTO_EINNAHME.get(ust_konto)
            if mapping:
                # §25a: Bemessungsgrundlage = Netto-Marge (Brutto-Marge − USt), nicht Netto-VK
                marge = getattr(e, "marge_25a_brutto", None)
                bg_delta = (marge - e.ust_betrag) if marge is not None else e.netto_betrag
                kz[mapping[0]] += bg_delta
                posten[mapping[0]].append({**quelle, "betrag": bg_delta})
                kz[mapping[1]] += e.ust_betrag
                posten[mapping[1]].append({**quelle, "betrag": e.ust_betrag})

        # Storno einer Einnahme: art ist "Ausgabe" (umgekehrt), konto_ust_skr ist Einnahme-Konto.
        # Muss Ausgangsumsätze (KZ 81/83 etc.) reduzieren – sonst bleibt der Original-Umsatz
        # stehen und der Storno ist in der UStVA unsichtbar.
        # Skonto-Einträge (zahlungsart == "Skonto") ausschließen: der Zahlungseingang (brutto)
        # enthält bereits den reduzierten Betrag (Zuflussprinzip / Ist-Versteuerung) – eine
        # zusätzliche Kürzung durch den Skonto-Gegeneintrag würde KZ 81/83 doppelt mindern.
        if e.art == "Ausgabe" and e.ust_betrag and e.ust_betrag != 0 and e.zahlungsart != "Skonto":
            mapping = _KONTO_EINNAHME.get(ust_konto)
            if mapping:
                # §25a: Storno muss marge_25a_brutto verwenden (wie Einnahme-Pfad),
                # nicht netto_betrag – sonst wird mehr aus KZ 81 subtrahiert als addiert wurde.
                marge_st = getattr(e, "marge_25a_brutto", None)
                if marge_st is None and e.gruppe_id:
                    # Fallback für alte Storno-Einträge ohne eigenes marge_25a_brutto:
                    # Original über gruppe_id nachschlagen (ersetzt frueheres Text-Parsing
                    # der Beschreibung "STORNO <belegnr>: ...").
                    if e.gruppe_id not in _marge_cache:
                        orig = db.query(Journaleintrag).filter(Journaleintrag.id == e.gruppe_id).first()
                        _marge_cache[e.gruppe_id] = getattr(orig, "marge_25a_brutto", None) if orig else None
                    marge_st = _marge_cache[e.gruppe_id]
                bg_delta = -(marge_st if marge_st else e.netto_betrag)
                kz[mapping[0]] += bg_delta
                posten[mapping[0]].append({**quelle, "betrag": bg_delta})
                ust_delta = -e.ust_betrag
                kz[mapping[1]] += ust_delta
                posten[mapping[1]].append({**quelle, "betrag": ust_delta})

        # KZ 41 – ig. Lieferungen: 0% USt, Erkennung via konto_skr03 8125/3125
        # bzw. über die verknüpfte Rechnung mit ist_eu_lieferung (Issue #458)
        if e.art == "Einnahme" and (
            e.rechnung_id in _ig_lieferung_rechnung_ids
            or (ist_ig_lieferung_konto(e.konto_skr03, e.konto_skr04)
                and e.steuerbefreiung_grund == "§4 Nr. 1b UStG"
                and e.rechnung_id not in _ig_neu_rechnung_ids)
        ):
            kz["kz_41"] += e.netto_betrag
            posten["kz_41"].append({**quelle, "betrag": e.netto_betrag})
        # Storno/Gutschrift-Zahlung einer ig.-Lieferungs-Rechnung mindert KZ 41 (Skonto nicht,
        # der Zahlungseingang enthält den reduzierten Betrag bereits - wie bei KZ 21 unten)
        elif e.art == "Ausgabe" and e.zahlungsart != "Skonto" and e.rechnung_id in _ig_lieferung_rechnung_ids:
            kz["kz_41"] -= e.netto_betrag
            posten["kz_41"].append({**quelle, "betrag": -e.netto_betrag})

        # KZ 43 – Ausfuhrlieferungen (Issue #457), gleiche Logik wie KZ 41 über die Rechnung
        if e.art == "Einnahme" and e.rechnung_id in _ausfuhr_rechnung_ids:
            kz["kz_43"] += e.netto_betrag
            posten["kz_43"].append({**quelle, "betrag": e.netto_betrag})
        elif e.art == "Ausgabe" and e.zahlungsart != "Skonto" and e.rechnung_id in _ausfuhr_rechnung_ids:
            kz["kz_43"] -= e.netto_betrag
            posten["kz_43"].append({**quelle, "betrag": -e.netto_betrag})

        # KZ 48 (Issue #492) – steuerfreie Umsätze nach §4 UStG; Kleinunternehmer-Buchungen
        # (§19 UStG) gehören nicht in die Voranmeldung
        if e.rechnung_id in _steuerfrei_4_rechnung_ids and e.steuerbefreiung_grund != "§19 UStG":
            if e.art == "Einnahme":
                kz["kz_48"] += e.netto_betrag
                posten["kz_48"].append({**quelle, "betrag": e.netto_betrag})
            elif e.zahlungsart != "Skonto":
                kz["kz_48"] -= e.netto_betrag
                posten["kz_48"].append({**quelle, "betrag": -e.netto_betrag})

        # KZ 60 (Migration 221) - wie KZ 48: Einnahme positiv, Storno/Gutschrift negativ, Skonto
        # nicht (der Zahlungseingang enthält den reduzierten Betrag schon)
        if e.rechnung_id in _rc_inland_rechnung_ids and e.steuerbefreiung_grund != "§19 UStG":
            if e.art == "Einnahme":
                kz["kz_60"] += e.netto_betrag
                posten["kz_60"].append({**quelle, "betrag": e.netto_betrag})
            elif e.zahlungsart != "Skonto":
                kz["kz_60"] -= e.netto_betrag
                posten["kz_60"].append({**quelle, "betrag": -e.netto_betrag})

        # KZ 21/45 (Issue #372) – nicht steuerbare Auslands-Dienstleistungen. Erkennung über
        # rechnung_id statt Konto/steuerbefreiung_grund, da diese Buchungen kein eigenes
        # USt-Konto haben (0% USt, siehe Kommentar bei _eu_dl_rechnung_ids oben).
        if e.art == "Einnahme" and e.rechnung_id in _eu_dl_rechnung_ids:
            kz["kz_21"] += e.netto_betrag
            posten["kz_21"].append({**quelle, "betrag": e.netto_betrag})
        elif e.art == "Einnahme" and e.rechnung_id in _drittland_dl_rechnung_ids:
            kz["kz_45"] += e.netto_betrag
            posten["kz_45"].append({**quelle, "betrag": e.netto_betrag})

        # Storno (art="Ausgabe", umgekehrt, analog zum KZ-81/86-Storno-Block oben) – Skonto
        # ausschließen: der Zahlungseingang (Einnahme) enthält bei Ist-Versteuerung/
        # Zuflussprinzip bereits den skontierten (reduzierten) Betrag; eine zusätzliche
        # Kürzung durch den separaten Skonto-Gegeneintrag würde KZ 21/45 doppelt mindern
        # (identisches Muster wie beim bestehenden KZ-81/86-Storno-Ausschluss weiter oben).
        elif e.art == "Ausgabe" and e.zahlungsart != "Skonto" and e.rechnung_id in _eu_dl_rechnung_ids:
            kz["kz_21"] -= e.netto_betrag
            posten["kz_21"].append({**quelle, "betrag": -e.netto_betrag})
        elif e.art == "Ausgabe" and e.zahlungsart != "Skonto" and e.rechnung_id in _drittland_dl_rechnung_ids:
            kz["kz_45"] -= e.netto_betrag
            posten["kz_45"].append({**quelle, "betrag": -e.netto_betrag})

        # Ausgabe-Vorsteuer → KZ 66/61/67. Storno einer Einnahme hat ebenfalls art=Ausgabe, aber
        # konto_ust ist ein Einnahme-Konto → ausschließen, damit kein falscher Vorsteuer-Eintrag
        # entsteht. Eingangsrechnungen ab CUTOVER_DATUM_VORSTEUER laufen bereits vollständig
        # über vorsteuer_ansprueche (unten) → hier ebenfalls ausschließen (Issue #338).
        # Skonto nicht: der Zahlbetrag ist schon gemindert, auch beim Storno (sonst doppelt).
        if e.art == "Ausgabe" and e.vorsteuer_betrag and e.vorsteuer_betrag != 0 and e.zahlungsart != "Skonto":
            if not _KONTO_EINNAHME.get(ust_konto) and e.rechnung_id not in _soll_vorsteuer_rechnung_ids:
                vst_kz = _KONTO_AUSGABE_VST.get(ust_konto, "kz_66")
                kz[vst_kz] += e.vorsteuer_betrag
                posten[vst_kz].append({**quelle, "betrag": e.vorsteuer_betrag})

        # Storno einer Ausgabe: art ist "Einnahme" (umgekehrt), vorsteuer_betrag ist negativ.
        # Muss Vorsteuer (KZ 66 etc.) reduzieren – sonst bleibt die Original-Vorsteuer stehen.
        if (e.art == "Einnahme" and e.vorsteuer_betrag and e.vorsteuer_betrag < 0 and e.zahlungsart != "Skonto"
                and e.rechnung_id not in _soll_vorsteuer_rechnung_ids):
            vst_kz = _KONTO_AUSGABE_VST.get(ust_konto, "kz_66")
            kz[vst_kz] += e.vorsteuer_betrag  # negativer Wert → reduziert KZ
            posten[vst_kz].append({**quelle, "betrag": e.vorsteuer_betrag})

    # KZ 41/21 aus Rechnungen ab dem Stichtag (Issue #497) - Meldemonat nach §18a Abs. 8 /
    # §18b UStG statt Zahlungsdatum, gleiche Quelle wie api/zm.py.
    for u in zm_meldezeitraum.ig_umsaetze(von, bis, db):
        nr = "kz_41" if u.kennzeichen == "L" else "kz_21"
        kz[nr] += u.betrag
        posten[nr].append({
            "quelle": "rechnung",
            "quelle_id": u.rechnung_id,
            "datum": u.datum,
            "referenz": u.rechnungsnummer,
            # datum ist das Meldedatum (bestimmt den Monat), das Rechnungsdatum steht im Text
            "beschreibung": (f"Rechnung vom {u.rechnungsdatum:%d.%m.%Y} ({_ig_umsatz_meldezeitraum(u)})"
                             if u.art == "rechnung" and u.rechnungsdatum
                             else _IG_UMSATZ_TEXT.get(u.art, _IG_UMSATZ_TEXT["rechnung"])),
            "rechnung_id": u.rechnung_id,
            "rechnungsnummer": u.rechnungsnummer,
            "betrag": u.betrag,
        })

    # Vorsteuer nach Soll-Prinzip (Rechnungsdatum statt Zahlungsdatum, Issue #338): Eingangs-
    # rechnungen ab CUTOVER_DATUM_VORSTEUER wurden oben aus der Journal-Aggregation
    # ausgeschlossen und laufen stattdessen hier über ihren bei Finalisierung eingefrorenen
    # Snapshot. typ='korrektur'-Zeilen (Storno) sind bereits mit negierten Beträgen gespeichert,
    # tragen also automatisch korrekt zur jeweiligen Korrekturperiode bei.
    ansprueche = (
        db.query(VorsteuerAnspruch)
        .filter(VorsteuerAnspruch.datum >= von, VorsteuerAnspruch.datum <= bis)
        .all()
    )
    for va in ansprueche:
        quelle_va = {
            "quelle": "vorsteuer_anspruch",
            "quelle_id": va.id,
            "datum": va.datum,
            "referenz": va.rechnung.rechnungsnummer if va.rechnung else None,
            "beschreibung": (
                (va.rechnung.lieferant.firmenname if va.rechnung and va.rechnung.lieferant else None)
                or (va.rechnung.partner_freitext if va.rechnung else None)
                or "Eingangsrechnung"
            ),
            "rechnung_id": va.rechnung_id,
            "rechnungsnummer": va.rechnung.rechnungsnummer if va.rechnung else None,
        }
        if va.ust_sonderfall:
            ige_steuer_feste_saetze += _addiere_sonderfall_kz(
                kz, va.ust_sonderfall, va.netto_betrag, va.ust_betrag, va.vorsteuer_betrag, va.ust_satz,
                posten, quelle_va,
            )
        elif va.vorsteuer_betrag:
            kz["kz_66"] += va.vorsteuer_betrag
            posten["kz_66"].append({**quelle_va, "betrag": va.vorsteuer_betrag})

    # Skonto auf diese Rechnungen mindert die Vorsteuer im Monat der Zahlung
    for e, va, netto, ust, vorsteuer in _skonto_minderungen(von, bis, db):
        quelle_sk = {
            "quelle": "journal", "quelle_id": e.id,
            "datum": (e.rechnung.storno_datum if e.art == "Ausgabe" else None) or e.datum,
            "referenz": e.belegnr, "beschreibung": e.beschreibung,
            "rechnung_id": e.rechnung_id, "rechnungsnummer": e.rechnung.rechnungsnummer,
        }
        if va.ust_sonderfall:
            ige_steuer_feste_saetze += _addiere_sonderfall_kz(
                kz, va.ust_sonderfall, netto, ust, vorsteuer, va.ust_satz, posten, quelle_sk,
            )
        elif vorsteuer:
            kz["kz_66"] += vorsteuer
            posten["kz_66"].append({**quelle_sk, "betrag": vorsteuer})

    q = Decimal("0.01")
    for k in kz:
        if k != "zahllast":
            kz[k] = kz[k].quantize(q, ROUND_HALF_UP)

    # kz_98 (ig. Erwerb andere Sätze) ist eine echte Steuer-Kennzahl, kz_83/kz_88 (Inland
    # 19%/7%) und ige_steuer_feste_saetze (ig. Erwerb 19%/7%/0%) sind interne Hilfsgrößen
    # ohne eigene Kennzahl (siehe KZ_META-Kommentar).
    ust = (kz["kz_83"] + kz["kz_88"] + kz["kz_98"] + kz["kz_47"] + kz["kz_85"]
           + ige_steuer_feste_saetze.quantize(q, ROUND_HALF_UP))
    vst = kz["kz_66"] + kz["kz_61"] + kz["kz_62"] + kz["kz_67"]
    kz["zahllast"] = (ust - vst).quantize(q, ROUND_HALF_UP)
    return kz, posten


# Issue #459: Kleinunternehmer (§19 UStG) schulden die Steuer als Leistungsempfänger trotzdem -
# bei §13b-Leistungen (z. B. Provisionen ausländischer Plattformen) und beim ig. Erwerb - und
# geben nur für diese Zeiträume eine Voranmeldung ab (§18 Abs. 4a UStG), ohne Vorsteuerabzug.
_KU_KZ = {"kz_46", "kz_47", "kz_84", "kz_85", "kz_89", "kz_93", "kz_90", "kz_95", "kz_98"}


def _nur_ku_kz(kz: dict[str, Decimal], posten: dict[str, list[dict]] | None = None):
    """Beschränkt ein _berechne_kz()-Ergebnis auf die Kennzahlen, für die ein Kleinunternehmer
    selbst Steuer schuldet. Alle übrigen (eigene Umsätze, Vorsteuer) werden 0; die Zahllast wird
    entsprechend neu gebildet (inkl. der internen ig.-Erwerb-Steuer zu festen Sätzen, die nur in
    der ursprünglichen Zahllast steckt)."""
    vst = kz["kz_66"] + kz["kz_61"] + kz["kz_62"] + kz["kz_67"]
    eigene_ust = kz["kz_83"] + kz["kz_88"]
    zahllast = (kz["zahllast"] + vst - eigene_ust).quantize(Decimal("0.01"), ROUND_HALF_UP)
    neu = {k: (v if k in _KU_KZ else ZERO) for k, v in kz.items()}
    neu["zahllast"] = zahllast
    if posten is not None:
        posten = {k: (v if k in _KU_KZ else []) for k, v in posten.items()}
    return neu, posten


def _berechne_kz_fuer(unt, von: date, bis: date, db: Session):
    """_berechne_kz() mit Kleinunternehmer-Beschränkung (Issue #459)."""
    kz, posten = _berechne_kz(von, bis, db)
    if unt and unt.ist_kleinunternehmer:
        kz, posten = _nur_ku_kz(kz, posten)
    return kz, posten


def _hat_ku_steuer(kz: dict[str, Decimal]) -> bool:
    return any(kz.get(k, ZERO) != ZERO for k in _KU_KZ)


# Bemessungsgrundlage-Kennzahlen, die ELSTER in vollen Euro erwartet (Issue #428) - nur diese
# werden für die "ELSTER-Eingabewert"-Spalte auf volle Euro gerundet; die direkt gemeldeten
# Steuerbeträge (83/88/98/47/85) und Vorsteuerbeträge (66/61/62/67) bleiben centgenau, da sie
# in ELSTER selbst centgenau eingetragen werden (keine eigene Bemessungsgrundlage-Rundung).
_BEMESSUNGSGRUNDLAGE_KZS = KZ_BEMESSUNGSGRUNDLAGE


def _voller_euro(betrag: Decimal) -> Decimal:
    """Rundung auf volle Euro nach §123 AO (kaufmännisch: ab 50 Cent aufrunden)."""
    return betrag.quantize(Decimal("1"), ROUND_HALF_UP)


def _elster_rundung(kz: dict[str, Decimal]) -> tuple[dict[str, Decimal], Decimal, Decimal]:
    """Issue #428: ELSTER erwartet Bemessungsgrundlagen in vollen Euro (§123 AO) und berechnet
    bei festen Steuersätzen (KZ 81/86/89/93) die zugehörige Steuer automatisch aus dem
    GERUNDETEN Betrag - nicht aus dem centgenauen Buchungswert. Dadurch entsteht eine kleine,
    strukturell unvermeidbare Differenz zur centgenau gebuchten Zahllast (Issue #428,
    UweKoslowski). kz_90 (0%-ig. Erwerb) trägt nie zur Steuer bei, kein Sonderfall nötig.

    Gibt zurück: (kz_gerundet, zahllast_elster_voraussichtlich, zahllast_rundungsdifferenz).
    kz_gerundet enthält nur die Bemessungsgrundlage-KZs (gerundet, Schlüssel = reine KZ-Nummer
    ohne "kz_"-Präfix) - Steuer-/Vorsteuerbeträge sind in ELSTER identisch zum centgenauen
    Buchungswert, werden deshalb nicht dupliziert.
    """
    kz_gerundet = {nr: _voller_euro(kz[f"kz_{nr}"]) for nr in _BEMESSUNGSGRUNDLAGE_KZS}

    q = Decimal("0.01")
    steuer_81 = (kz_gerundet["81"] * Decimal("19") / 100).quantize(q, ROUND_HALF_UP)
    steuer_86 = (kz_gerundet["86"] * Decimal("7") / 100).quantize(q, ROUND_HALF_UP)
    steuer_89 = (kz_gerundet["89"] * Decimal("19") / 100).quantize(q, ROUND_HALF_UP)
    steuer_93 = (kz_gerundet["93"] * Decimal("7") / 100).quantize(q, ROUND_HALF_UP)
    # kz_98/kz_47/kz_85 sind eigenständig gemeldete, centgenaue Steuerbeträge - unverändert
    # aus dem Buchungswert übernommen (siehe Docstring).
    ust_elster = steuer_81 + steuer_86 + steuer_89 + steuer_93 + kz["kz_98"] + kz["kz_47"] + kz["kz_85"]
    vst_elster = kz["kz_66"] + kz["kz_61"] + kz["kz_62"] + kz["kz_67"]
    zahllast_elster = (ust_elster - vst_elster).quantize(q, ROUND_HALF_UP)
    differenz = (zahllast_elster - kz["zahllast"]).quantize(q, ROUND_HALF_UP)
    return kz_gerundet, zahllast_elster, differenz


def _zeitraum_label(zeitraum: str) -> str:
    MONATE = ["", "Januar", "Februar", "März", "April", "Mai", "Juni",
              "Juli", "August", "September", "Oktober", "November", "Dezember"]
    if "-Q" in zeitraum:
        jahr, q = zeitraum.split("-Q")
        return f"Q{q}/{jahr}"
    try:
        jahr, monat = zeitraum.split("-")
        return f"{MONATE[int(monat)]} {jahr}"
    except Exception:
        return zeitraum


# ---------------------------------------------------------------------------
# PDF-Anzeigehilfe
# ---------------------------------------------------------------------------

def _generate_pdf(zeitraum: str, kz: dict, unt: Unternehmen, gerundet: dict, zahllast_elster: Decimal, zahllast_diff: Decimal) -> bytes:
    from fpdf import FPDF

    def _find_dejavu_dir() -> Path:
        import sys
        if getattr(sys, "frozen", False):
            p = Path(sys._MEIPASS) / "fonts"  # type: ignore[attr-defined]
            if (p / "DejaVuSans.ttf").exists():
                return p
        local = Path(__file__).parent.parent / "fonts"
        if (local / "DejaVuSans.ttf").exists():
            return local
        for p in [
            Path("/usr/share/fonts/truetype/dejavu"),
            Path("/usr/share/fonts/dejavu"),
            Path("/usr/share/fonts/dejavu-sans-fonts"),
        ]:
            if (p / "DejaVuSans.ttf").exists():
                return p
        raise FileNotFoundError("DejaVu-Fonts nicht gefunden.")

    BLAU   = (37, 99, 235)
    GRAU   = (245, 246, 248)
    DUNKEL = (30, 41, 59)
    MITTEL = (100, 116, 139)

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    fonts = _find_dejavu_dir()
    pdf.add_font("DejaVu", "",  str(fonts / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(fonts / "DejaVuSans-Bold.ttf"))
    pdf.add_page()
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(True, margin=20)

    # Kopfzeile
    pdf.set_fill_color(*BLAU)
    pdf.rect(0, 0, 210, 18, "F")
    pdf.set_font("DejaVu", "B", 11)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(20, 5)
    pdf.cell(0, 8, "Umsatzsteuer-Voranmeldung 2026 – Anzeigehilfe", ln=True, align="L")
    pdf.set_text_color(*DUNKEL)

    pdf.set_xy(20, 24)
    pdf.set_font("DejaVu", "B", 14)
    pdf.cell(0, 8, _zeitraum_label(zeitraum), ln=True, align="L")

    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(*MITTEL)
    name = unt.firmenname or f"{unt.vorname or ''} {unt.nachname or ''}".strip()
    pdf.cell(0, 5,
        f"{name}  ·  Steuernummer: {unt.steuernummer or '—'}  ·  Finanzamt: {unt.finanzamt or '—'}",
        ln=True, align="L")
    if unt.w_idnr:
        pdf.cell(0, 5, f"Wirtschafts-IdNr. (Zeile 1): {unt.w_idnr}", ln=True, align="L")
    pdf.ln(4)

    def euro(v: Decimal) -> str:
        neg = v < 0
        s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
        return f"− {s}" if neg else s

    def kz_row(kz_nr: str, bezeichnung: str, wert: Decimal, ist_steuer: bool = False, bold: bool = False):
        y = pdf.get_y()
        h = 7
        pdf.set_fill_color(*BLAU)
        pdf.set_font("DejaVu", "B", 8)
        pdf.set_text_color(255, 255, 255)
        pdf.set_xy(20, y)
        pdf.cell(12, h, kz_nr, border=0, fill=True, align="C")

        font_size = 8 if ist_steuer else 9
        pdf.set_font("DejaVu", "B" if bold else "", font_size)
        pdf.set_text_color(MITTEL if ist_steuer else DUNKEL)
        pdf.set_xy(34, y)
        pdf.cell(120, h, bezeichnung, border=0, align="L")

        color = (220, 38, 38) if wert < 0 else DUNKEL
        pdf.set_text_color(*color)
        pdf.set_font("DejaVu", "B" if bold else "", 9)
        pdf.set_xy(155, y)
        pdf.cell(35, h, euro(wert), align="R", border=0)
        pdf.ln(h + 1)

    def kz_sub_row(text: str):
        """Issue #428: kleine graue Hinweiszeile unter einer Bemessungsgrundlage-Zeile,
        zeigt den auf volle Euro gerundeten ELSTER-Eingabewert wenn er vom centgenauen
        Buchungswert abweicht."""
        y = pdf.get_y()
        pdf.set_font("DejaVu", "", 7.5)
        pdf.set_text_color(*MITTEL)
        pdf.set_xy(34, y)
        pdf.cell(156, 4.5, text, border=0, align="L")
        pdf.ln(5)

    def section(titel: str):
        pdf.set_fill_color(229, 231, 235)
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(*DUNKEL)
        pdf.set_x(20)
        pdf.cell(170, 6, f"  {titel}", fill=True, ln=True, align="L")
        pdf.ln(1)

    # Nur Zeilen mit Wert ≠ 0 rendern, Abschnitte bei Bedarf
    letzter_abschnitt = None
    meta_abschnitt = ""  # Abschnitt aus KZ_META, auch über KZs ohne Wert hinweg (Issue #457)
    for (abschnitt, kz_nr, bezeichnung, ist_steuer, _auto) in KZ_META:
        meta_abschnitt = abschnitt or meta_abschnitt
        key = f"kz_{kz_nr}"
        wert = kz.get(key, ZERO)
        if wert == ZERO:
            continue
        eff_abschnitt = meta_abschnitt
        if eff_abschnitt != letzter_abschnitt:
            if letzter_abschnitt is not None:
                pdf.ln(2)
            section(eff_abschnitt)
            letzter_abschnitt = eff_abschnitt
        kz_row(kz_nr, bezeichnung, wert, ist_steuer=ist_steuer)
        wert_gerundet = gerundet.get(kz_nr)
        if wert_gerundet is not None and wert_gerundet != wert:
            kz_sub_row(f"ELSTER-Eingabewert (volle Euro, §123 AO): {euro(wert_gerundet)}")

    # Zahllast immer anzeigen
    pdf.ln(2)
    section("H. Vorauszahlung / Überschuss")
    zahllast = kz.get("zahllast", ZERO)
    label = "Verbleibender Überschuss (Erstattung)" if zahllast < 0 else "Umsatzsteuer-Vorauszahlung"
    kz_row("—", f"{label} (centgenau laut Buchhaltung)", zahllast, bold=True)
    if zahllast_diff != ZERO:
        label_el = "Verbleibender Überschuss (Erstattung)" if zahllast_elster < 0 else "Umsatzsteuer-Vorauszahlung"
        kz_row("—", f"{label_el} (voraussichtlich laut ELSTER)", zahllast_elster)
    pdf.ln(4)

    # Hinweis
    pdf.set_fill_color(254, 243, 199)
    pdf.set_x(20)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(120, 80, 0)
    rundungshinweis = (
        "ELSTER erwartet Bemessungsgrundlagen in vollen Euro (§123 AO, kaufmännisch gerundet) "
        "und berechnet die Steuer bei festen Sätzen (KZ 81/86/89/93) automatisch aus diesem "
        "gerundeten Betrag - dadurch kann die tatsächliche ELSTER-Zahllast geringfügig von der "
        "hier centgenau nach deinen Buchungen berechneten abweichen. "
        if zahllast_diff != ZERO else ""
    )
    pdf.multi_cell(170, 5,
        "Hinweis: Dieses Dokument ist eine Anzeigehilfe und kein amtliches Formular. "
        "Bitte übertrage die Kennziffern in ELSTER (www.elster.de) oder übergib sie "
        "deinem Steuerberater. Umsatzsteuer auf eigene Umsätze: Journalbuchungen nach "
        "Ist-Versteuerung (Zahlungsdatum). Vorsteuer aus Eingangsrechnungen mit Rechnungsdatum "
        f"ab {CUTOVER_DATUM_VORSTEUER.strftime('%d.%m.%Y')}: nach Soll-Prinzip (§15 UStG, "
        "Rechnungsdatum statt Zahlungsdatum), davor weiterhin Zahlungsdatum. "
        "Nicht automatisch berechnete Felder (z.B. EU-Lieferungen KZ 41) müssen "
        "manuell eingetragen werden. " + rundungshinweis,
        fill=True, align="L"
    )

    # Fußzeile
    pdf.set_y(-15)
    pdf.set_font("DejaVu", "", 7)
    pdf.set_text_color(*MITTEL)
    name_kurz = (unt.firmenname or f"{unt.vorname or ''} {unt.nachname or ''}".strip())[:40]
    pdf.cell(85, 5, f"Erstellt mit RechnungsFee  ·  {name_kurz}", align="L")
    pdf.cell(85, 5, _zeitraum_label(zeitraum), align="R")

    buf = BytesIO()
    pdf.output(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Response-Schema
# ---------------------------------------------------------------------------

class UStVAErgebnis(BaseModel):
    zeitraum: str
    zeitraum_typ: str
    von: date
    bis: date
    # A – Ausgangsumsätze
    kz_81: Decimal = ZERO
    kz_83: Decimal = ZERO
    kz_86: Decimal = ZERO
    kz_88: Decimal = ZERO
    kz_87: Decimal = ZERO   # 0 % (manuell, Issue #457)
    # B – Steuerfreie Umsätze mit Vorsteuerabzug
    kz_41: Decimal = ZERO
    kz_43: Decimal = ZERO   # Ausfuhrlieferungen (Issue #457)
    # Steuerfreie Umsätze ohne Vorsteuerabzug (Issue #492)
    kz_48: Decimal = ZERO
    # Nicht im Inland steuerbare Umsätze (Issue #372)
    kz_21: Decimal = ZERO
    kz_45: Decimal = ZERO
    kz_60: Decimal = ZERO   # § 13b im Inland, Kunde schuldet die Steuer (Migration 221)
    # C – ig. Erwerb
    kz_89: Decimal = ZERO
    kz_93: Decimal = ZERO
    kz_90: Decimal = ZERO
    kz_95: Decimal = ZERO
    kz_98: Decimal = ZERO
    # D – §13b
    kz_46: Decimal = ZERO
    kz_47: Decimal = ZERO
    kz_84: Decimal = ZERO
    kz_85: Decimal = ZERO
    # F – Vorsteuer
    kz_66: Decimal = ZERO
    kz_61: Decimal = ZERO
    kz_62: Decimal = ZERO
    kz_67: Decimal = ZERO
    zahllast: Decimal = ZERO
    ist_kleinunternehmer: bool = False
    # Issue #430: zusätzlich zu Kleinunternehmern (§19 UStG) kann das Finanzamt auch reguläre
    # Unternehmer von der UStVA-Pflicht befreien (§18 Abs. 2 Satz 3 UStG, Vorjahressteuer
    # ≤ 2.000 €, voranmeldungsrhythmus="keine"). befreit ist in beiden Fällen True - entscheidet
    # im Frontend, ob die volle KZ-Tabelle unterdrückt wird; ist_kleinunternehmer bleibt die
    # präzise Kennzahl für den konkreten §19-Rechtsgrund.
    befreit: bool = False
    hinweis: Optional[str] = None
    # Issue #428: ELSTER erwartet Bemessungsgrundlagen in vollen Euro (§123 AO) und berechnet
    # die Steuer bei festen Sätzen (81/86/89/93) daraus selbst - gerundet enthält die auf volle
    # Euro gerundeten Bemessungsgrundlage-KZs (Schlüssel = reine KZ-Nummer, z.B. "81"), die
    # übrigen (Steuer-/Vorsteuerbeträge) bleiben centgenau wie oben und sind hier nicht
    # dupliziert. zahllast bleibt die centgenaue Buchhaltungs-Zahllast (GoBD-Quelle der
    # Wahrheit), zahllast_elster_voraussichtlich/-differenz sind reine Anzeigehilfe.
    gerundet: dict[str, Decimal] = {}
    zahllast_elster_voraussichtlich: Decimal = ZERO
    zahllast_rundungsdifferenz: Decimal = ZERO


class UStVASpeichernRequest(BaseModel):
    zeitraum: str
    kz_81: Decimal = ZERO
    kz_83: Decimal = ZERO
    kz_86: Decimal = ZERO
    kz_88: Decimal = ZERO
    kz_41: Decimal = ZERO
    kz_43: Decimal = ZERO
    kz_48: Decimal = ZERO  # Issue #492
    kz_87: Decimal = ZERO
    kz_21: Decimal = ZERO
    kz_45: Decimal = ZERO
    kz_60: Decimal = ZERO  # Migration 221
    kz_89: Decimal = ZERO
    kz_93: Decimal = ZERO
    kz_90: Decimal = ZERO
    kz_95: Decimal = ZERO
    kz_98: Decimal = ZERO
    kz_46: Decimal = ZERO
    kz_47: Decimal = ZERO
    kz_84: Decimal = ZERO
    kz_85: Decimal = ZERO
    kz_66: Decimal = ZERO
    kz_61: Decimal = ZERO
    kz_62: Decimal = ZERO
    kz_67: Decimal = ZERO
    zahllast: Decimal = ZERO


class UStVAPostenItem(BaseModel):
    """Einzelner Beitrag zu einer Kennziffer (Issue #353 – Anzeigehilfe aufschlüsseln)."""
    quelle: str            # "journal" | "vorsteuer_anspruch" | "rechnung" (Issue #497)
    quelle_id: int
    datum: date
    referenz: Optional[str] = None       # Belegnr. (Journal) bzw. Rechnungsnummer
    beschreibung: str
    betrag: Decimal
    rechnung_id: Optional[int] = None
    rechnungsnummer: Optional[str] = None
    # Storno-Bündelung (wie EÜR-Aufschlüsselung): Original ↔ Gegenbuchung als Paar
    storniert: bool = False
    storno_belegnr: Optional[str] = None
    ist_storno: bool = False
    storno_von_belegnr: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpunkte
# ---------------------------------------------------------------------------

@router.get("/berechnen", response_model=UStVAErgebnis)
def ustva_berechnen(
    zeitraum: str = Query(..., description="YYYY-MM oder YYYY-QN"),
    db: Session = Depends(get_db),
):
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(404, "Unternehmensdaten nicht gefunden.")

    von, bis, typ = _zeitraum_grenzen(zeitraum)
    ist_ku = bool(unt.ist_kleinunternehmer)
    # Issue #430: §18 Abs. 2 Satz 3 UStG - Befreiung durch das Finanzamt, unabhängig vom
    # Kleinunternehmerstatus (Vorjahressteuer ≤ 2.000 €).
    fa_befreit = (getattr(unt, "voranmeldungsrhythmus", None) == "keine") and not ist_ku
    befreit = ist_ku or fa_befreit
    ku_kz = None
    if ist_ku:
        # Issue #459: Zeiträume mit §13b/ig. Erwerb sind auch für Kleinunternehmer meldepflichtig
        ku_kz, _ = _berechne_kz_fuer(unt, von, bis, db)
        if _hat_ku_steuer(ku_kz):
            befreit = False

    if befreit:
        kz: dict = {k: ZERO for k in ALL_KZ_KEYS}
        if ist_ku:
            hinweis = ("Als Kleinunternehmer nach §19 UStG bist du von der UStVA befreit. "
                       "Umsätze werden in Zeile 23 (KZ 48) als steuerfreie Umsätze ohne "
                       "Vorsteuerabzug eingetragen – nur einmal jährlich in der Jahressteuererklärung.")
        else:
            hinweis = ("Laut hinterlegtem Voranmeldungsrhythmus bist du vom Finanzamt von der "
                       "Abgabepflicht für Voranmeldungen befreit (§18 Abs. 2 Satz 3 UStG, "
                       "Vorjahressteuer ≤ 2.000 €). Prüfe diese Einstellung unter Einstellungen → "
                       "Unternehmen → Steuer & Recht, falls sich deine Situation geändert hat.")
        gerundet, zahllast_elster, zahllast_diff = {}, ZERO, ZERO
    elif ku_kz is not None:
        kz = ku_kz
        hinweis = ("Als Kleinunternehmer nach §19 UStG gibst du nur für Zeiträume eine Voranmeldung ab, "
                   "in denen du selbst Steuer schuldest – hier für §13b-Leistungen bzw. innergemeinschaftliche "
                   "Erwerbe (§18 Abs. 4a UStG). Gemeldet wird nur diese Steuer, ein Vorsteuerabzug ist "
                   "ausgeschlossen; deine eigenen Umsätze gehören nicht hinein.")
        gerundet, zahllast_elster, zahllast_diff = _elster_rundung(kz)
    else:
        kz, _ = _berechne_kz(von, bis, db)
        hinweis = None
        gerundet, zahllast_elster, zahllast_diff = _elster_rundung(kz)

    return UStVAErgebnis(
        zeitraum=zeitraum, zeitraum_typ=typ, von=von, bis=bis,
        ist_kleinunternehmer=ist_ku, befreit=befreit, hinweis=hinweis,
        **{k: v for k, v in kz.items() if k != "zahllast"},
        zahllast=kz["zahllast"],
        gerundet=gerundet,
        zahllast_elster_voraussichtlich=zahllast_elster,
        zahllast_rundungsdifferenz=zahllast_diff,
    )


@router.get("/posten", response_model=list[UStVAPostenItem])
def ustva_posten(
    zeitraum: str = Query(..., description="YYYY-MM oder YYYY-QN"),
    kz: str = Query(..., description="Kennziffer, z.B. '66' oder 'kz_66'"),
    db: Session = Depends(get_db),
):
    """Einzelposten hinter einer Kennziffer (Issue #353) – Abstimm-/Prüfhilfe zur
    Anzeigehilfe: welche Journaleinträge/Vorsteuer-Ansprüche stecken in dieser Summe."""
    von, bis, _ = _zeitraum_grenzen(zeitraum)
    nr = kz if kz.startswith("kz_") else f"kz_{kz}"
    if nr not in ALL_KZ_KEYS:
        raise HTTPException(422, f"Unbekannte Kennziffer: {kz}")
    _, posten = _berechne_kz_fuer(db.query(Unternehmen).first(), von, bis, db)
    eintraege = sorted(posten.get(nr, []), key=lambda p: p["datum"])
    return [UStVAPostenItem(**p) for p in eintraege]


class BuchungsTreffer(BaseModel):
    regel: str  # steuer_fehlt | rechnung | ohne_kennzahl | land_kategorie | vorsteuer_fehlt | satz_kategorie
    text: str
    tipp: str
    quelle: str  # journal | rechnung
    quelle_id: int
    datum: date
    referenz: Optional[str] = None
    beschreibung: str
    betrag: Decimal
    rechnung_id: Optional[int] = None
    rechnungsnummer: Optional[str] = None


@router.get("/pruefung", response_model=list[BuchungsTreffer])
def buchungen_pruefen(
    zeitraum: Optional[str] = Query(None, description="YYYY-MM oder YYYY-QN"),
    von: Optional[date] = None,
    bis: Optional[date] = None,
    db: Session = Depends(get_db),
):
    """Buchungen mit widersprüchlichen Angaben (Issue #725) – vor UStVA (zeitraum) und
    DATEV-Export (von/bis). Nur Hinweise, die Voranmeldung wird nicht verändert."""
    if zeitraum:
        von, bis, _ = _zeitraum_grenzen(zeitraum)
    if von is None or bis is None:
        raise HTTPException(422, "Bitte einen Zeitraum angeben.")
    from utils.buchungspruefung import pruefe_buchungen
    return pruefe_buchungen(db, von, bis)


class GeprueftRequest(BaseModel):
    quelle: Literal["journal", "rechnung"]
    quelle_id: int
    regel: str
    geprueft: bool = True


@router.put("/pruefung/geprueft", status_code=204)
def pruefung_geprueft(data: GeprueftRequest, db: Session = Depends(get_db)):
    """Issue #724: Hinweis als richtig bestätigen (geprueft=false nimmt das zurück)."""
    from database.models import BuchungspruefungGeprueft
    from utils.buchungspruefung import ABHAKBARE_REGELN
    if data.regel not in ABHAKBARE_REGELN:
        raise HTTPException(422, "Dieser Hinweis lässt sich nicht als geprüft markieren.")
    modell = Journaleintrag if data.quelle == "journal" else Rechnung
    if db.get(modell, data.quelle_id) is None:
        raise HTTPException(404, "Buchung nicht gefunden.")
    vorhanden = db.query(BuchungspruefungGeprueft).filter_by(
        quelle=data.quelle, quelle_id=data.quelle_id, regel=data.regel).first()
    if data.geprueft and vorhanden is None:
        db.add(BuchungspruefungGeprueft(quelle=data.quelle, quelle_id=data.quelle_id, regel=data.regel))
    elif not data.geprueft and vorhanden is not None:
        db.delete(vorhanden)
    db.commit()


class KUPruefung(BaseModel):
    hat_reverse_charge: bool


@router.get("/kleinunternehmer-pruefen", response_model=KUPruefung)
def ku_pruefen(db: Session = Depends(get_db)):
    """Issue #459: Menüpunkt UStVA für Kleinunternehmer nur zeigen, wenn es überhaupt
    §13b-/ig.-Erwerb-Buchungen gibt (Journal oder Vorsteuer-Anspruch)."""
    sonderfaelle = ("ig_erwerb", "13b_abs1", "13b_abs2")
    hat = (
        db.query(Journaleintrag.id).filter(Journaleintrag.ust_sonderfall.in_(sonderfaelle)).first() is not None
        or db.query(VorsteuerAnspruch.id).filter(VorsteuerAnspruch.ust_sonderfall.in_(sonderfaelle)).first() is not None
    )
    return KUPruefung(hat_reverse_charge=hat)


@router.post("/speichern")
def ustva_speichern(req: UStVASpeichernRequest, db: Session = Depends(get_db)):
    _zeitraum_grenzen(req.zeitraum)
    eintrag = db.query(UstvaExport).filter(UstvaExport.zeitraum == req.zeitraum).first()
    if not eintrag:
        eintrag = UstvaExport(zeitraum=req.zeitraum)
        db.add(eintrag)
    _, _, typ = _zeitraum_grenzen(req.zeitraum)
    eintrag.zeitraum_typ = typ
    eintrag.kz_81 = req.kz_81; eintrag.kz_83 = req.kz_83
    eintrag.kz_86 = req.kz_86; eintrag.kz_88 = req.kz_88
    eintrag.kz_66 = req.kz_66; eintrag.kz_41 = req.kz_41
    eintrag.zahllast = req.zahllast
    eintrag.daten_json = json.dumps({k: str(v) for k, v in req.model_dump().items()})
    db.commit()
    return {"ok": True, "zeitraum": req.zeitraum}


@router.get("/historie")
def ustva_historie(db: Session = Depends(get_db)):
    eintraege = db.query(UstvaExport).order_by(UstvaExport.zeitraum.desc()).all()
    return [
        {"zeitraum": e.zeitraum, "zeitraum_typ": e.zeitraum_typ,
         "zahllast": float(e.zahllast), "erstellt_am": e.erstellt_am.isoformat()}
        for e in eintraege
    ]


@router.get("/pdf")
def ustva_pdf(
    zeitraum: str = Query(...),
    db: Session = Depends(get_db),
):
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(404, "Unternehmensdaten nicht gefunden.")
    von, bis, _ = _zeitraum_grenzen(zeitraum)
    kz, _ = _berechne_kz_fuer(unt, von, bis, db)
    gerundet, zahllast_elster, zahllast_diff = _elster_rundung(kz)
    pdf_bytes = _generate_pdf(zeitraum, kz, unt, gerundet, zahllast_elster, zahllast_diff)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="UStVA_{zeitraum}.pdf"'},
    )


@router.get("/xml")
def ustva_xml(
    zeitraum: str = Query(...),
    db: Session = Depends(get_db),
):
    """UStVA als ELSTER-XML (Nutzdaten) für den Upload in Mein ELSTER. Issue #360."""
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(404, "Unternehmensdaten nicht gefunden.")
    von, bis, _ = _zeitraum_grenzen(zeitraum)
    kz, _ = _berechne_kz_fuer(unt, von, bis, db)
    if unt.ist_kleinunternehmer and not _hat_ku_steuer(kz):
        raise HTTPException(422, "Als Kleinunternehmer (§19 UStG) gibst du für diesen Zeitraum keine "
                                 "Umsatzsteuer-Voranmeldung ab – es gibt keine §13b-Leistungen oder ig. Erwerbe.")
    try:
        stnr13 = steuernummer_elster13(unt.steuernummer, unt.bundesland)
    except ElsterExportFehler as exc:
        raise HTTPException(422, str(exc))
    gerundet, zahllast_elster, _ = _elster_rundung(kz)

    kz_werte = {nr: gerundet.get(nr, kz[f"kz_{nr}"]) for _, nr, *_ in KZ_META}
    kz_werte["83"] = zahllast_elster  # Pflichtfeld: verbleibende Steuer

    try:
        xml_bytes = build_ustva_xml(
            zeitraum=zeitraum, steuernummer13=stnr13,
            unternehmen=unt, kz_werte=kz_werte,
        )
    except ElsterExportFehler as exc:
        raise HTTPException(422, str(exc))

    return StreamingResponse(
        BytesIO(xml_bytes),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="UStVA_{zeitraum}_ELSTER.xml"'},
    )


# ===========================================================================
# Jahresumsatzsteuererklärung (USt 2A / Anlage UR)
# ===========================================================================

class JahresUStVAErgebnis(BaseModel):
    jahr: int
    von: date
    bis: date
    ist_kleinunternehmer: bool
    # Reguläre KZs – identisch mit den Voranmeldungs-KZs, Jahressumme aus Journal
    kz_81: Decimal = ZERO; kz_83: Decimal = ZERO
    kz_86: Decimal = ZERO; kz_88: Decimal = ZERO
    kz_41: Decimal = ZERO; kz_43: Decimal = ZERO; kz_87: Decimal = ZERO
    kz_21: Decimal = ZERO; kz_45: Decimal = ZERO
    kz_60: Decimal = ZERO  # Migration 221
    kz_89: Decimal = ZERO; kz_93: Decimal = ZERO
    kz_90: Decimal = ZERO; kz_95: Decimal = ZERO; kz_98: Decimal = ZERO
    kz_46: Decimal = ZERO; kz_47: Decimal = ZERO
    kz_84: Decimal = ZERO; kz_85: Decimal = ZERO
    kz_66: Decimal = ZERO; kz_61: Decimal = ZERO; kz_62: Decimal = ZERO; kz_67: Decimal = ZERO
    zahllast: Decimal = ZERO
    # §19 Kleinunternehmer: Brutto-Umsätze ohne USt-Ausweis (Zeile 23)
    kz_48: Decimal = ZERO
    # Vorauszahlungsanrechnung (aus gespeicherten Voranmeldungen)
    summe_vorauszahlungen: Decimal = ZERO
    restschuld: Decimal = ZERO          # positiv = Nachzahlung, negativ = Erstattung
    gespeicherte_perioden: int = 0
    hat_ig_transaktionen: bool = False  # → Anlage UR erforderlich


def _berechne_ku_kz48(von: date, bis: date, db: Session) -> Decimal:
    """KZ 48: §19-Umsätze (Kleinunternehmer). Brutto-Einnahmen ohne Privateinlagen (euer_zeile=107)."""
    eintraege = (
        db.query(Journaleintrag)
        .outerjoin(Kategorie, Journaleintrag.kategorie_id == Kategorie.id)
        .filter(
            Journaleintrag.datum >= von,
            Journaleintrag.datum <= bis,
            Journaleintrag.art == "Einnahme",
            Journaleintrag.zahlungsart != "Skonto",
            # Privateinlagen (euer_zeile=107) ausschließen
            or_(
                Journaleintrag.kategorie_id.is_(None),
                Kategorie.euer_zeile.is_(None),
                Kategorie.euer_zeile != 107,
            ),
            # Issue #564: Durchlaufende Posten (Kontenart Neutral) sind kein Umsatz
            or_(Journaleintrag.kategorie_id.is_(None), Kategorie.kontenart != "Neutral"),
        )
        .all()
    )
    # Startwert Decimal: ohne Einnahmen lieferte sum() int 0 und .quantize() schlug fehl
    total = sum((Decimal(str(e.brutto_betrag or 0)) for e in eintraege), Decimal("0"))
    return total.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _generate_pdf_jahres(jahr: int, ergebnis: JahresUStVAErgebnis, unt: Unternehmen) -> bytes:
    from fpdf import FPDF

    def _find_dejavu_dir() -> Path:
        import sys
        if getattr(sys, "frozen", False):
            p = Path(sys._MEIPASS) / "fonts"  # type: ignore[attr-defined]
            if (p / "DejaVuSans.ttf").exists():
                return p
        local = Path(__file__).parent.parent / "fonts"
        if (local / "DejaVuSans.ttf").exists():
            return local
        for p in [
            Path("/usr/share/fonts/truetype/dejavu"),
            Path("/usr/share/fonts/dejavu"),
            Path("/usr/share/fonts/dejavu-sans-fonts"),
        ]:
            if (p / "DejaVuSans.ttf").exists():
                return p
        raise FileNotFoundError("DejaVu-Fonts nicht gefunden.")

    BLAU   = (37, 99, 235)
    DUNKEL = (30, 41, 59)
    MITTEL = (100, 116, 139)

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    fonts = _find_dejavu_dir()
    pdf.add_font("DejaVu", "",  str(fonts / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(fonts / "DejaVuSans-Bold.ttf"))
    pdf.add_page()
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(True, margin=20)

    # Kopfzeile
    pdf.set_fill_color(*BLAU)
    pdf.rect(0, 0, 210, 18, "F")
    pdf.set_font("DejaVu", "B", 11)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(20, 5)
    pdf.cell(0, 8, f"Jahresumsatzsteuererklärung {jahr} – Anzeigehilfe (USt 2A)", ln=True, align="L")
    pdf.set_text_color(*DUNKEL)

    pdf.set_xy(20, 24)
    pdf.set_font("DejaVu", "B", 14)
    pdf.cell(0, 8, f"Wirtschaftsjahr {jahr}", ln=True, align="L")

    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(*MITTEL)
    name = unt.firmenname or f"{unt.vorname or ''} {unt.nachname or ''}".strip()
    pdf.cell(0, 5,
        f"{name}  ·  Steuernummer: {unt.steuernummer or '—'}  ·  Finanzamt: {unt.finanzamt or '—'}",
        ln=True, align="L")
    if unt.w_idnr:
        pdf.cell(0, 5, f"Wirtschafts-IdNr. (Zeile 1): {unt.w_idnr}", ln=True, align="L")
    pdf.ln(4)

    def euro(v: Decimal) -> str:
        neg = v < 0
        s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
        return f"− {s}" if neg else s

    def kz_row(kz_nr: str, bezeichnung: str, wert: Decimal, ist_steuer: bool = False, bold: bool = False):
        y = pdf.get_y()
        h = 7
        chip_color = (71, 85, 105) if bold else BLAU
        pdf.set_fill_color(*chip_color)
        pdf.set_font("DejaVu", "B", 8)
        pdf.set_text_color(255, 255, 255)
        pdf.set_xy(20, y)
        pdf.cell(12, h, kz_nr, border=0, fill=True, align="C")
        font_size = 8 if ist_steuer else 9
        pdf.set_font("DejaVu", "B" if bold else "", font_size)
        pdf.set_text_color(MITTEL if ist_steuer else DUNKEL)
        pdf.set_xy(34, y)
        pdf.cell(120, h, bezeichnung, border=0, align="L")
        color = (220, 38, 38) if wert < 0 else DUNKEL
        pdf.set_text_color(*color)
        pdf.set_font("DejaVu", "B" if bold else "", 9)
        pdf.set_xy(155, y)
        pdf.cell(35, h, euro(wert), align="R", border=0)
        pdf.ln(h + 1)

    def section(titel: str):
        pdf.set_fill_color(229, 231, 235)
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(*DUNKEL)
        pdf.set_x(20)
        pdf.cell(170, 6, f"  {titel}", fill=True, ln=True, align="L")
        pdf.ln(1)

    if ergebnis.ist_kleinunternehmer:
        section("Kleinunternehmer §19 UStG")
        kz_row("48", "Umsätze, für die als KU keine USt geschuldet wird (§19 Abs. 1 UStG)", ergebnis.kz_48, bold=True)
        pdf.ln(2)
        pdf.set_fill_color(219, 234, 254)
        pdf.set_x(20)
        pdf.set_font("DejaVu", "", 8)
        pdf.set_text_color(30, 64, 175)
        pdf.multi_cell(170, 5,
            f"Dein Gesamtumsatz {jahr}: {euro(ergebnis.kz_48)}. "
            "Als Kleinunternehmer §19 UStG schulde ich keine Umsatzsteuer. "
            "Der Umsatz ist in der Jahressteuererklärung (USt 2A, Zeile 23 / KZ 48) anzugeben, "
            "damit das Finanzamt prüfen kann ob die §19-Grenze eingehalten wurde.",
            fill=True, align="L")
        pdf.ln(4)
        # Issue #459: Steuer als Leistungsempfänger (§13b/ig. Erwerb) schuldet auch der Kleinunternehmer
        ku_zeilen = [m for m in KZ_META if f"kz_{m[1]}" in _KU_KZ and getattr(ergebnis, f"kz_{m[1]}", ZERO) != ZERO]
        if ku_zeilen:
            section("Steuer als Leistungsempfänger (§13b UStG / ig. Erwerb)")
            for (_abschnitt, kz_nr, bezeichnung, ist_steuer, _auto) in ku_zeilen:
                kz_row(kz_nr, bezeichnung, getattr(ergebnis, f"kz_{kz_nr}"), ist_steuer=ist_steuer)
            kz_row("—", "Zu zahlende Umsatzsteuer (ohne Vorsteuerabzug)", ergebnis.zahllast, bold=True)
            pdf.ln(4)
    else:
        # Reguläre KZ-Tabelle (nur Zeilen ≠ 0)
        letzter_abschnitt = None
        meta_abschnitt = ""  # wie oben (Issue #457)
        for (abschnitt, kz_nr, bezeichnung, ist_steuer, _auto) in KZ_META:
            meta_abschnitt = abschnitt or meta_abschnitt
            key = f"kz_{kz_nr}"
            wert: Decimal = getattr(ergebnis, key, ZERO)
            if wert == ZERO:
                continue
            eff = meta_abschnitt
            if eff != letzter_abschnitt:
                if letzter_abschnitt is not None:
                    pdf.ln(2)
                section(eff)
                letzter_abschnitt = eff
            kz_row(kz_nr, bezeichnung, wert, ist_steuer=ist_steuer)

        # Jahressteuer
        pdf.ln(2)
        section("H. Jahressteuer")
        label = "Verbleibender Überschuss (Erstattung)" if ergebnis.zahllast < 0 else "Jahresumsatzsteuer"
        kz_row("—", label, ergebnis.zahllast, bold=True)

        # Vorauszahlungsanrechnung
        if ergebnis.gespeicherte_perioden > 0:
            pdf.ln(2)
            section(f"Vorauszahlungsanrechnung ({ergebnis.gespeicherte_perioden} Voranmeldungen gespeichert)")
            kz_row("76", "Summe der Vorauszahlungen (aus UStVA-Voranmeldungen)", ergebnis.summe_vorauszahlungen)
            restlabel = "Verbleibender Überschuss (Erstattung)" if ergebnis.restschuld < 0 else "Verbleibende Zahllast"
            kz_row("—", restlabel, ergebnis.restschuld, bold=True)
            pdf.ln(2)
            pdf.set_fill_color(254, 243, 199)
            pdf.set_x(20)
            pdf.set_font("DejaVu", "", 8)
            pdf.set_text_color(120, 80, 0)
            pdf.multi_cell(170, 5,
                "Hinweis Vorauszahlungen: Die Summe ergibt sich aus den in RechnungsFee gespeicherten "
                "Voranmeldungen. Wurden nicht alle Zeiträume gespeichert, weicht die Summe ab. "
                "Eine Dauerfristverlängerungs-Sondervorauszahlung muss ggf. manuell ergänzt werden.",
                fill=True, align="L")
        elif not ergebnis.ist_kleinunternehmer:
            pdf.ln(2)
            pdf.set_fill_color(243, 244, 246)
            pdf.set_x(20)
            pdf.set_font("DejaVu", "", 8)
            pdf.set_text_color(*MITTEL)
            pdf.multi_cell(170, 5,
                "Vorauszahlungen: Keine Voranmeldungen in RechnungsFee gespeichert. "
                "Trage deine geleisteten Vorauszahlungen manuell in ELSTER ein (KZ 76).",
                fill=True, align="L")

        # Anlage-UR-Hinweis
        if ergebnis.hat_ig_transaktionen:
            pdf.ln(3)
            pdf.set_fill_color(254, 226, 226)
            pdf.set_x(20)
            pdf.set_font("DejaVu", "B", 8)
            pdf.set_text_color(185, 28, 28)
            pdf.multi_cell(170, 5,
                "Anlage UR erforderlich: Im Journal existieren innergemeinschaftliche Umsätze "
                "(KZ 41/89/93) oder §13b-Leistungen (KZ 46/84). "
                "Die Anlage UR ist separat in ELSTER auszufüllen (Aufschlüsselung nach EU-Ländern).",
                fill=True, align="L")

    pdf.ln(4)
    # Allgemeiner Hinweis
    pdf.set_fill_color(254, 243, 199)
    pdf.set_x(20)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(120, 80, 0)
    pdf.multi_cell(170, 5,
        "Dieses Dokument ist eine Anzeigehilfe und kein amtliches Formular. "
        "Übertrage die Kennziffern in ELSTER (www.elster.de) oder übergib sie deinem Steuerberater. "
        "Umsatzsteuer auf eigene Umsätze: Journalbuchungen nach Ist-Versteuerung (Zahlungsdatum). "
        "Vorsteuer aus Eingangsrechnungen mit Rechnungsdatum ab "
        f"{CUTOVER_DATUM_VORSTEUER.strftime('%d.%m.%Y')}: nach Soll-Prinzip (§15 UStG, "
        "Rechnungsdatum statt Zahlungsdatum), davor weiterhin Zahlungsdatum. "
        "Nicht abgedeckt: KZ 50 (unterjähriger KU-Wechsel), "
        "Reiseleistungen §25 UStG, Durchschnittssatz §23/23a UStG.",
        fill=True, align="L")

    # Fußzeile
    pdf.set_y(-15)
    pdf.set_font("DejaVu", "", 7)
    pdf.set_text_color(*MITTEL)
    name_kurz = name[:40]
    pdf.cell(85, 5, f"Erstellt mit RechnungsFee  ·  {name_kurz}", align="L")
    pdf.cell(85, 5, f"Jahresumsatzsteuererklärung {jahr}", align="R")

    buf = BytesIO()
    pdf.output(buf)
    return buf.getvalue()


@router.get("/jahreserklarung", response_model=JahresUStVAErgebnis)
def jahresumsatzsteuer(
    jahr: int = Query(..., description="Wirtschaftsjahr (z. B. 2026)"),
    db: Session = Depends(get_db),
):
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(404, "Unternehmensdaten nicht gefunden.")

    von = date(jahr, 1, 1)
    bis = date(jahr, 12, 31)
    ist_ku = bool(unt.ist_kleinunternehmer)

    kz_48 = ZERO
    if ist_ku:
        # §13b/ig. Erwerb schuldet auch der Kleinunternehmer (Issue #459), alles andere bleibt 0
        kz, _ = _berechne_kz_fuer(unt, von, bis, db)
        kz_48 = _berechne_ku_kz48(von, bis, db)
    else:
        kz, _ = _berechne_kz(von, bis, db)
        kz_48 = kz.get("kz_48", ZERO)  # Issue #492: steuerfreie Umsätze nach §4

    # Gespeicherte Voranmeldungen für Vorauszahlungsanrechnung
    voranmeldungen = (
        db.query(UstvaExport)
        .filter(UstvaExport.zeitraum.like(f"{jahr}-%"))
        .all()
    )
    q = Decimal("0.01")
    summe_voa = sum((Decimal(str(v.zahllast)) for v in voranmeldungen), Decimal("0")).quantize(q, ROUND_HALF_UP)
    jahressteuer = kz["zahllast"]
    restschuld = (jahressteuer - summe_voa).quantize(q, ROUND_HALF_UP)

    hat_ig = any(
        kz.get(k, ZERO) != ZERO
        for k in ["kz_41", "kz_89", "kz_93", "kz_90", "kz_95", "kz_98", "kz_46", "kz_47", "kz_84", "kz_85", "kz_21", "kz_45"]
    )

    return JahresUStVAErgebnis(
        jahr=jahr, von=von, bis=bis, ist_kleinunternehmer=ist_ku,
        kz_81=kz.get("kz_81", ZERO), kz_83=kz.get("kz_83", ZERO),
        kz_86=kz.get("kz_86", ZERO), kz_88=kz.get("kz_88", ZERO),
        kz_41=kz.get("kz_41", ZERO), kz_43=kz.get("kz_43", ZERO), kz_87=kz.get("kz_87", ZERO),
        kz_21=kz.get("kz_21", ZERO), kz_45=kz.get("kz_45", ZERO), kz_60=kz.get("kz_60", ZERO),
        kz_89=kz.get("kz_89", ZERO), kz_93=kz.get("kz_93", ZERO),
        kz_90=kz.get("kz_90", ZERO), kz_95=kz.get("kz_95", ZERO), kz_98=kz.get("kz_98", ZERO),
        kz_46=kz.get("kz_46", ZERO), kz_47=kz.get("kz_47", ZERO),
        kz_84=kz.get("kz_84", ZERO), kz_85=kz.get("kz_85", ZERO),
        kz_66=kz.get("kz_66", ZERO), kz_61=kz.get("kz_61", ZERO),
        kz_62=kz.get("kz_62", ZERO), kz_67=kz.get("kz_67", ZERO),
        zahllast=jahressteuer,
        kz_48=kz_48,
        summe_vorauszahlungen=summe_voa,
        restschuld=restschuld,
        gespeicherte_perioden=len(voranmeldungen),
        hat_ig_transaktionen=hat_ig,
    )


@router.get("/jahreserklarung/pdf")
def jahresumsatzsteuer_pdf(
    jahr: int = Query(...),
    db: Session = Depends(get_db),
):
    unt = db.query(Unternehmen).first()
    if not unt:
        raise HTTPException(404, "Unternehmensdaten nicht gefunden.")

    von = date(jahr, 1, 1)
    bis = date(jahr, 12, 31)
    ist_ku = bool(unt.ist_kleinunternehmer)

    kz_48 = ZERO
    if ist_ku:
        # §13b/ig. Erwerb schuldet auch der Kleinunternehmer (Issue #459), alles andere bleibt 0
        kz, _ = _berechne_kz_fuer(unt, von, bis, db)
        kz_48 = _berechne_ku_kz48(von, bis, db)
    else:
        kz, _ = _berechne_kz(von, bis, db)
        kz_48 = kz.get("kz_48", ZERO)  # Issue #492: steuerfreie Umsätze nach §4

    voranmeldungen = (
        db.query(UstvaExport)
        .filter(UstvaExport.zeitraum.like(f"{jahr}-%"))
        .all()
    )
    q = Decimal("0.01")
    summe_voa = sum((Decimal(str(v.zahllast)) for v in voranmeldungen), Decimal("0")).quantize(q, ROUND_HALF_UP)
    jahressteuer = kz["zahllast"]

    hat_ig = any(
        kz.get(k, ZERO) != ZERO
        for k in ["kz_41", "kz_89", "kz_93", "kz_90", "kz_95", "kz_98", "kz_46", "kz_47", "kz_84", "kz_85", "kz_21", "kz_45"]
    )

    ergebnis = JahresUStVAErgebnis(
        jahr=jahr, von=von, bis=bis, ist_kleinunternehmer=ist_ku,
        kz_81=kz.get("kz_81", ZERO), kz_83=kz.get("kz_83", ZERO),
        kz_86=kz.get("kz_86", ZERO), kz_88=kz.get("kz_88", ZERO),
        kz_41=kz.get("kz_41", ZERO), kz_43=kz.get("kz_43", ZERO), kz_87=kz.get("kz_87", ZERO),
        kz_21=kz.get("kz_21", ZERO), kz_45=kz.get("kz_45", ZERO), kz_60=kz.get("kz_60", ZERO),
        kz_89=kz.get("kz_89", ZERO), kz_93=kz.get("kz_93", ZERO),
        kz_90=kz.get("kz_90", ZERO), kz_95=kz.get("kz_95", ZERO), kz_98=kz.get("kz_98", ZERO),
        kz_46=kz.get("kz_46", ZERO), kz_47=kz.get("kz_47", ZERO),
        kz_84=kz.get("kz_84", ZERO), kz_85=kz.get("kz_85", ZERO),
        kz_66=kz.get("kz_66", ZERO), kz_61=kz.get("kz_61", ZERO),
        kz_62=kz.get("kz_62", ZERO), kz_67=kz.get("kz_67", ZERO),
        zahllast=jahressteuer, kz_48=kz_48,
        summe_vorauszahlungen=summe_voa,
        restschuld=(jahressteuer - summe_voa).quantize(q, ROUND_HALF_UP),
        gespeicherte_perioden=len(voranmeldungen),
        hat_ig_transaktionen=hat_ig,
    )
    pdf_bytes = _generate_pdf_jahres(jahr, ergebnis, unt)
    return StreamingResponse(
        BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="JahresUSt_{jahr}.pdf"'},
    )
