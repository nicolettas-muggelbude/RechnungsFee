"""
Pauschalen-Auswertung – genutzte und mögliche Absetzungen je Wirtschaftsjahr

Stellt je Pauschale gegenüber:
  genutzt  = tatsächlich gebuchter Betrag, exakt wie in der EÜR-Zeile (inkl. Storno-
             Gegenbuchungen und nicht abziehbarer USt) über api.euer._euer_haupt_beitrag
  möglich  = rechnerische Obergrenze bzw. abzugsfähiger Anteil

Die Auswertung bucht nichts und verändert keine EÜR-/GuV-Zahl – sie zeigt nur, was im
Jahr bereits gebucht wurde und welches Potenzial noch offen ist.
"""

import csv
import io
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.euer import _euer_haupt_beitrag
from database.connection import get_db
from database.models import Journaleintrag, Kategorie, Unternehmen
from utils.storno_kette import PRAEFIX, ist_storno, stornos_je_glied
from utils.wirtschaftsjahr import wirtschaftsjahr_zeitraum

router = APIRouter(prefix="/api/pauschalen", tags=["Pauschalen"])

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")

# Homeoffice: 6 €/Tag, höchstens 1.260 €/Jahr (210 Tage) – § 4 Abs. 5 Nr. 6c EStG
HOME_OFFICE_SATZ = Decimal("6.00")
HOME_OFFICE_MAX = Decimal("1260.00")
# Telefon/Internet bei gemischter Nutzung ohne Einzelnachweis: 20 % der Kosten, max. 20 €/Monat
TELEFON_ANTEIL = Decimal("0.20")
TELEFON_MAX_MONAT = Decimal("20.00")
# Bewirtung: 70 % des Nettoaufwands abzugsfähig – § 4 Abs. 5 Nr. 2 EStG
BEWIRTUNG_ANTEIL = Decimal("0.70")
# Fahrtkosten Privat-PKW: 0,30 €/km – § 9 Abs. 1 Nr. 4 EStG
FAHRT_SATZ_KM = Decimal("0.30")

PAUSCHALEN: list[dict] = [
    {
        "id": "homeoffice",
        "name": "Homeoffice-Tagespauschale",
        "gruppe": "Pauschalen",
        "art": "pauschale",
        "kategorien": ["Homeoffice-Tagespauschale"],
        "satz": "6,00 € je Tag",
        "maximum": HOME_OFFICE_MAX,
        "einheit": "Tag",
        "rechtsgrundlage": "§ 4 Abs. 5 Nr. 6c EStG",
        "hinweis": "6 € für jeden Kalendertag mit ausschließlich häuslicher Tätigkeit, höchstens "
                   "1.260 € im Jahr (210 Tage). Kein Zahlungsfluss – als Buchung ohne Beleg erfassen.",
        "nur_natuerliche_person": True,
        "grund_rechtsform": "Die Homeoffice-Tagespauschale gilt nur für Einzelunternehmen und "
                            "Personengesellschaften. Bei GmbH, UG, AG oder Verein zieht sie die "
                            "natürliche Person in ihrer Einkommensteuererklärung ab "
                            "(§ 9 Abs. 5 EStG), nicht die Gesellschaft.",
    },
    {
        "id": "verpflegung",
        "name": "Verpflegungsmehraufwand",
        "gruppe": "Pauschalen",
        "art": "pauschale",
        "kategorien": ["Verpflegungsmehraufwand"],
        "satz": "28 €/Tag (24 h), 14 € An-/Abreise",
        "maximum": None,
        "einheit": "Tag",
        "rechtsgrundlage": "§ 9 Abs. 4a EStG",
        "hinweis": "28 € für jeden vollen 24-Stunden-Tag, 14 € am An- und Abreisetag sowie bei mehr "
                   "als 8 Stunden Abwesenheit. Kein Jahresdeckel, aber nur für Auswärtstätigkeiten "
                   "mit Aufzeichnung.",
    },
    {
        "id": "fahrtkosten",
        "name": "Fahrtkosten Privat-PKW (km-Pauschale)",
        "gruppe": "Pauschalen",
        "art": "pauschale",
        "kategorien": ["Fahrtkosten Privat-PKW (0,10 €/km)", "Fahrtkosten (km-Pauschale)"],
        "satz": "0,30 € je km",
        "maximum": None,
        "einheit": "km",
        "rechtsgrundlage": "§ 9 Abs. 1 Nr. 4 EStG",
        "hinweis": "0,30 € je betrieblich gefahrenem Kilometer mit dem privaten PKW. Die Kilometerzahl "
                   "wird beim Buchen im Feld „km-Anzahl“ erfasst; die EKS rechnet davon abweichend "
                   "0,10 €/km.",
    },
    {
        "id": "telefon",
        "name": "Telefon & Internet (Anteil)",
        "gruppe": "Pauschalen",
        "art": "pauschale",
        "kategorien": ["Telefon & Internet"],
        "satz": "20 % (Schätzung), max. 20 €/Monat",
        "maximum": None,
        "einheit": "Monat",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG (Schätzung; 20-%-Regel nur für Arbeitnehmer, "
                           "§ 9 Abs. 1 Nr. 7 EStG)",
        "hinweis": "Für Selbstständige ist die 20-%-Grenze nicht gesetzlich festgeschrieben; sie "
                   "stammt aus dem Lohnsteuerrecht und ist hier nur eine plausible Schätzung. "
                   "Maßgeblich ist der nachweisbare betriebliche Anteil – mit Einzelnachweis ist "
                   "der tatsächliche Anteil absetzbar.",
    },
    {
        "id": "bewirtung",
        "name": "Bewirtungskosten",
        "gruppe": "Pauschalen",
        "art": "pauschale",
        "kategorien": ["Bewirtungskosten", "Bewirtungskosten (nicht abzugsfähig)"],
        "satz": "70 % des Nettoaufwands",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 5 Nr. 2 EStG",
        "hinweis": "Nur 70 % des Nettoaufwands sind abzugsfähig, 30 % nicht. Die Vorsteuer ist "
                   "dagegen zu 100 % abziehbar. Bewirtungen müssen mit Anlass, Teilnehmern und "
                   "Ort auf der Rechnung vermerkt sein.",
    },
    {
        "id": "oepnv",
        "name": "Reisekosten – ÖPNV",
        "gruppe": "Reisekosten",
        "art": "pruefung",
        "kategorien": ["Reisekosten – ÖPNV"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 9 Abs. 1 Nr. 4 EStG, § 35 UStDV",
        "hinweis": "Bahnen, Busse, Taxi und Fahrausweise sind in voller Höhe Betriebsausgabe. "
                   "Fahrausweise berechtigen zum Vorsteuerabzug – bei Bahnfahrten ermäßigt 7 %, "
                   "beim Nahverkehr oft 7 %. Steht hier 0,00 €, fehlen Belege oder Buchungen.",
    },
    {
        "id": "uebernachtung",
        "name": "Reisekosten – Übernachtung",
        "gruppe": "Reisekosten",
        "art": "pruefung",
        "kategorien": ["Reisekosten – Übernachtung"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 9 Abs. 1 Nr. 5a EStG",
        "hinweis": "Hotelrechnungen sind in voller Höhe absetzbar. Frühstück und andere Nebenleistungen "
                   "gehören auf „Reisekosten – Nebenkosten“, weil sie den Verpflegungsmehraufwand "
                   "kürzen.",
    },
    {
        "id": "reisenebenkosten",
        "name": "Reisekosten – Nebenkosten",
        "gruppe": "Reisekosten",
        "art": "pruefung",
        "kategorien": ["Reisekosten – Nebenkosten"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 9 Abs. 1 EStG",
        "hinweis": "Gepäckaufbewahrung, Parkgebühren, Telefonate auf Reisen und Frühstücksanteile im "
                   "Hotel. Ein im Hotelpreis enthaltener Frühstücksanteil kürzt den "
                   "Verpflegungsmehraufwand um 20 %.",
    },
    {
        "id": "arbeitszimmer",
        "name": "Arbeitszimmer (anteilig)",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Arbeitszimmer (anteilig)"],
        "satz": "anteilige Kosten",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 5 Nr. 6b EStG",
        "hinweis": "Anteilige Miete, Nebenkosten und Einrichtung für ein häusliches Arbeitszimmer. "
                   "Seit 2023 ohne Höchstbetrag, wenn das Zimmer Mittelpunkt der gesamten Tätigkeit "
                   "ist – sonst greift nur die Homeoffice-Tagespauschale.",
    },
    {
        "id": "gwg",
        "name": "Geringwertige Wirtschaftsgüter (GWG)",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Geringwertige Wirtschaftsgüter (GWG)"],
        "satz": "bis 800 € netto sofort",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 6 Abs. 2 EStG",
        "hinweis": "Anschaffungen bis 800 € netto sind im Jahr der Anschaffung voll absetzbar, ohne "
                   "Abschreibung. Darüber gehört das Wirtschaftsgut ins Anlagenverzeichnis – dort "
                   "rechnet das Cockpit die AfA.",
    },
    {
        "id": "buromaterial",
        "name": "Büromaterial & Büroausstattung",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Büromaterial", "Büroausstattung"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Papier, Toner, Ordner und kleinere Ausstattung sind laufender Betriebsaufwand. "
                   "Vorsteuer nur abziehen, wenn eine Rechnung auf den Betrieb lautet.",
    },
    {
        "id": "porto",
        "name": "Porto & Versand",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Porto & Versand"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Porto, Paketmarken und Kurierdienste sind Betriebsausgabe. Bei Postwertzeichen "
                   "über 50 € ist die Vorsteuer nur mit Einzelbeleg abziehbar.",
    },
    {
        "id": "fortbildung",
        "name": "Fortbildung & Fachliteratur",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Fortbildung & Fachliteratur"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Seminare, Kurse und Fachbücher sind absetzbar, wenn sie den Betrieb betreffen. "
                   "Bewirtung und Übernachtung im Rahmen der Fortbildung gehören auf die jeweilige "
                   "Reisekosten-Kategorie.",
    },
    {
        "id": "software",
        "name": "Software & Abonnements",
        "gruppe": "Arbeitsmittel & Büro",
        "art": "pruefung",
        "kategorien": ["Software & Abonnements"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Laufende Lizenzen und Abos sind Betriebsausgabe. Eine dauerhaft genutzte "
                   "Einmallizenz über 800 € netto gehört ins Anlagenverzeichnis.",
    },
    {
        "id": "bankgebuehren",
        "name": "Kontoführung (Bankgebühren)",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Bankgebühren"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Kontoführungs- und Kartengebühren sind in voller Höhe Betriebsausgabe. Steht hier "
                   "0,00 €, fehlen vermutlich Buchungen oder ein Kontoauszug-Import.",
    },
    {
        "id": "versicherungen",
        "name": "Betriebsversicherungen",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Betriebsversicherungen", "Berufsgenossenschaft"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Betriebshaftpflicht, Inhalts- und Rechtsschutzversicherung sowie Beiträge zur "
                   "Berufsgenossenschaft sind absetzbar. Private Versicherungen gehören nicht hierher.",
    },
    {
        "id": "steuerberatung",
        "name": "Steuerberatung & Buchführung",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Steuerberatung", "Buchführungskosten", "Rechts- & Beratungskosten"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Honorare für Steuerberatung, Buchführung und Rechtsberatung sind Betriebsausgabe. "
                   "Der auf das Privatvermögen entfallende Anteil (z. B. Einkommensteuererklärung) "
                   "ist nicht abziehbar.",
    },
    {
        "id": "mitgliedsbeitraege",
        "name": "Mitgliedsbeiträge",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Mitgliedsbeiträge"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Beiträge zu Berufsverbänden, IHK und Kammern sind absetzbar, soweit sie den Betrieb "
                   "betreffen. Beiträge zu Parteien und Vereinen mit privatem Einschlag nicht.",
    },
    {
        "id": "zinsen",
        "name": "Zinsen & Darlehenskosten",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Zinsen & Darlehenskosten"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Zinsen für betriebliche Darlehen und Kontokorrent sind Betriebsausgabe. Die "
                   "Tilgung selbst ist keine Ausgabe – dafür gibt es die Kategorie „Kredittilgung“.",
    },
    {
        "id": "spenden",
        "name": "Spenden (betrieblich)",
        "gruppe": "Betriebsausgaben",
        "art": "pruefung",
        "kategorien": ["Spenden (betrieblich)"],
        "satz": "voll abzugsfähig",
        "maximum": None,
        "einheit": "Buchung",
        "rechtsgrundlage": "§ 4 Abs. 4 EStG",
        "hinweis": "Betriebliche Spenden sind absetzbar, wenn eine Zuwendungsbestätigung vorliegt. "
                   "Der Vorsteuerabzug entfällt bei Spenden – die gezahlte USt ist Teil der Spende.",
    },
]

# Kategorien, deren Betrag in die km-Summe einfließt (journal.km_anzahl)
_KM_KATEGORIEN = {"Fahrtkosten Privat-PKW (0,10 €/km)", "Fahrtkosten (km-Pauschale)"}

# Rechtsformen ohne natürliche Person als Inhaber. Eine Kapitalgesellschaft oder ein Verein
# kann die Homeoffice-Tagespauschale nicht als eigene Betriebsausgabe abziehen.
_KAPITALGESELLSCHAFTEN = ("gmbh", "ug", "ag", "se", "kgaa", "eg", "verein", "e.v.")


def _ist_natuerliche_person(rechtsform: Optional[str]) -> bool:
    rf = (rechtsform or "").lower()
    return not any(k in rf for k in _KAPITALGESELLSCHAFTEN)


def _gilt_fuer(p: dict, rechtsform: Optional[str]) -> bool:
    """Ob eine Pauschale für die Rechtsform des Unternehmens überhaupt in Frage kommt."""
    if p.get("nur_natuerliche_person") and not _ist_natuerliche_person(rechtsform):
        return False
    return True


def _normalisiere_kategorie(name: str) -> str:
    """Kategoriename ohne abschließenden Klammerzusatz, kleingeschrieben.

    „Fahrtkosten Privat-PKW (0,10 €/km)" und „Fahrtkosten Privat-PKW (km-Pauschale)"
    ergeben denselben Schlüssel. Klammerzusätze mitten im Namen bleiben erhalten.
    """
    s = re.sub(r"\s*\([^()]*\)\s*$", "", name or "")
    return " ".join(s.lower().replace("–", "-").split())


def _kategorie_zuordnung(db: Session, namen: set[str]) -> dict[str, str]:
    """Tatsächlicher Kategoriename → konfigurierter Name aus PAUSCHALEN.

    Zuerst exakt. Ist ein konfigurierter Name nicht mehr vorhanden (umbenannt), greift
    der normalisierte Vergleich ohne abschließenden Klammerzusatz – aber nur, wenn er
    eindeutig ist. So bricht eine Umbenennung von „(0,10 €/km)" auf „(km-Pauschale)"
    die Auswertung nicht mehr.
    """
    vorhanden = [k.name for k in db.query(Kategorie).all()]
    vorhanden_set = set(vorhanden)
    zuordnung = {n: n for n in namen if n in vorhanden_set}
    offen = [n for n in namen if n not in vorhanden_set]
    if offen:
        nach_norm: dict[str, list[str]] = {}
        for name in vorhanden:
            nach_norm.setdefault(_normalisiere_kategorie(name), []).append(name)
        for name in offen:
            treffer = nach_norm.get(_normalisiere_kategorie(name), [])
            if len(treffer) == 1:
                zuordnung[treffer[0]] = name
    return zuordnung


def _r(v: Decimal) -> Decimal:
    return v.quantize(Q2, ROUND_HALF_UP)


def _status(genutzt: Decimal, moeglich: Optional[Decimal]) -> str:
    if genutzt <= ZERO:
        return "ungenutzt"
    if moeglich is None:
        return "gebucht"
    if genutzt > moeglich:
        return "ueber"
    if genutzt >= moeglich:
        return "ausgeschoepft"
    return "teilweise"


def _ohne_storno(eintraege: list, db: Session) -> list:
    """Entfernt Gegenbuchungen und die von ihnen aufgehobenen Buchungen.

    Maßgeblich ist die Storno-Kette (Wurzel-id + aufgehobene Belegnr.): so zählt eine
    stornierte Korrektur-Neubuchung (Issue #601) ebenfalls nicht, und eine Gegenbuchung
    mit Datum außerhalb des Zeitraums hebt das Original trotzdem auf.
    """
    wurzeln = {e.gruppe_id or e.id for e in eintraege}
    if not wurzeln:
        return []
    stornos = (
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.gruppe_id.in_(wurzeln),
            Journaleintrag.beschreibung.like(PRAEFIX + "%"),
        )
        .all()
    )
    aufgehoben = stornos_je_glied(stornos)
    return [
        e for e in eintraege
        if not ist_storno(e) and (e.gruppe_id or e.id, e.belegnr) not in aufgehoben
    ]


def _berechne(jahr: int, db: Session) -> dict:
    unt = db.query(Unternehmen).first()
    von, bis = wirtschaftsjahr_zeitraum(unt, jahr) if unt else (date(jahr, 1, 1), date(jahr, 12, 31))

    eintraege = (
        db.query(Journaleintrag)
        .filter(Journaleintrag.datum >= von, Journaleintrag.datum <= bis)
        .all()
    )

    # Kategorie-Name → (genutzt, anzahl, km, monate)
    namen = {n for p in PAUSCHALEN for n in p["kategorien"]}
    werte: dict[str, dict] = {
        n: {"genutzt": ZERO, "anzahl": 0, "km": ZERO, "monate": set()} for n in namen
    }
    zuordnung = _kategorie_zuordnung(db, namen)

    for e in _ohne_storno(eintraege, db):
        kat = e.kategorie
        if not kat:
            continue
        schluessel = zuordnung.get(kat.name)
        if schluessel is None:
            continue
        _, beitrag = _euer_haupt_beitrag(e)
        if beitrag == ZERO:
            continue
        w = werte[schluessel]
        w["genutzt"] += beitrag
        w["anzahl"] += 1
        if schluessel in _KM_KATEGORIEN and e.km_anzahl:
            w["km"] += Decimal(str(e.km_anzahl))
        if schluessel == "Telefon & Internet":
            w["monate"].add((e.datum.year, e.datum.month))

    positionen: list[dict] = []
    summe_genutzt = ZERO
    summe_moeglich = ZERO
    summe_potenzial = ZERO

    # Die Rechtsform entscheidet, welche Pauschalen überhaupt abziehbar sind: eine GmbH oder
    # ein Verein hat keine natürliche Person, die im Homeoffice sitzt. Wechselt die Rechtsform
    # im laufenden Jahr, bleiben bereits gebuchte Beträge sichtbar – sie sind entstanden, bevor
    # die Pauschale wegfiel, und dürfen aus der Auswertung nicht verschwinden.
    rechtsform = unt.rechtsform if unt else None
    ausgeblendet: list[dict] = []

    for p in PAUSCHALEN:
        genutzt = ZERO
        anzahl = 0
        km = ZERO
        monate: set = set()
        for name in p["kategorien"]:
            w = werte[name]
            genutzt += w["genutzt"]
            anzahl += w["anzahl"]
            km += w["km"]
            monate |= w["monate"]
        genutzt = _r(genutzt)
        km = _r(km)

        # Ohne Buchung im Jahr verschwindet die Position ganz; mit Buchung bleibt sie stehen,
        # damit ein Rechtsformwechsel mitten im Jahr die gebuchten Beträge nicht versteckt.
        gilt = _gilt_fuer(p, rechtsform)
        if not gilt and genutzt <= ZERO:
            ausgeblendet.append(
                {"id": p["id"], "name": p["name"], "grund": p.get("grund_rechtsform", "")}
            )
            continue

        moeglich: Optional[Decimal] = None
        menge: Optional[Decimal] = None
        menge_einheit: Optional[str] = None
        zusatz: Optional[str] = None

        if p["id"] == "homeoffice":
            moeglich = HOME_OFFICE_MAX
            menge = _r(genutzt / HOME_OFFICE_SATZ) if genutzt > ZERO else ZERO
            menge_einheit = "Tage"
            zusatz = f"{menge:.0f} von 210 Tagen ausgeschöpft"
        elif p["id"] == "fahrtkosten":
            menge = km
            menge_einheit = "km"
            moeglich = _r(km * FAHRT_SATZ_KM) if km > ZERO else None
            zusatz = f"{km:.1f} km × 0,30 €" if km > ZERO else None
        elif p["id"] == "telefon":
            if genutzt > ZERO:
                monats_deckel = TELEFON_MAX_MONAT * len(monate)
                moeglich = _r(min(genutzt * TELEFON_ANTEIL, monats_deckel))
                zusatz = f"20 % von {genutzt:.2f} €, gedeckelt auf 20 € × {len(monate)} Monat(e)"
            menge = Decimal(len(monate)) if monate else ZERO
            menge_einheit = "Monate"
        elif p["id"] == "bewirtung":
            if genutzt > ZERO:
                nicht_abzugsfaehig = sum(
                    (werte[n]["genutzt"] for n in p["kategorien"]
                     if n != "Bewirtungskosten"),
                    ZERO,
                )
                if nicht_abzugsfaehig > ZERO:
                    # Die Buchung ist bereits 70/30 geteilt: der abzugsfähige Anteil steht
                    # auf „Bewirtungskosten". Nicht noch einmal 70 % darauf rechnen.
                    moeglich = _r(genutzt - nicht_abzugsfaehig)
                    zusatz = (f"bereits geteilt gebucht: {moeglich:.2f} € abzugsfähig, "
                              f"{nicht_abzugsfaehig:.2f} € nicht abzugsfähig")
                else:
                    moeglich = _r(genutzt * BEWIRTUNG_ANTEIL)
                    zusatz = f"70 % von {genutzt:.2f} € abzugsfähig, 30 % nicht"
        elif p["id"] == "verpflegung":
            menge_einheit = "Buchungen"
            menge = Decimal(anzahl)
        elif p["id"] == "bankgebuehren":
            menge_einheit = "Buchungen"
            menge = Decimal(anzahl)

        potenzial: Optional[Decimal] = None
        if moeglich is not None:
            potenzial = _r(max(ZERO, moeglich - genutzt))

        summe_genutzt += genutzt
        if moeglich is not None:
            summe_moeglich += moeglich
        if potenzial is not None:
            summe_potenzial += potenzial

        positionen.append({
            "id": p["id"],
            "name": p["name"],
            "gruppe": p.get("gruppe", "Pauschalen"),
            "art": p["art"],
            "kategorien": p["kategorien"],
            "satz": p["satz"],
            "rechtsgrundlage": p["rechtsgrundlage"],
            "hinweis": p["hinweis"],
            "genutzt": str(genutzt),
            "anzahl": anzahl,
            "moeglich": str(moeglich) if moeglich is not None else None,
            "potenzial": str(potenzial) if potenzial is not None else None,
            "maximum": str(_r(p["maximum"])) if p["maximum"] is not None else None,
            "menge": str(menge) if menge is not None else None,
            "menge_einheit": menge_einheit,
            "zusatz": zusatz,
            "buchen_erlaubt": gilt,
            "rechtsform_hinweis": None if gilt else p.get("grund_rechtsform", ""),
            "status": _status(genutzt, moeglich),
        })

    return {
        "jahr": jahr,
        "von": von.isoformat(),
        "bis": bis.isoformat(),
        "rechtsform": rechtsform or "",
        "positionen": positionen,
        "ausgeblendet": ausgeblendet,
        "summen": {
            "genutzt": str(_r(summe_genutzt)),
            "moeglich": str(_r(summe_moeglich)),
            "potenzial": str(_r(summe_potenzial)),
        },
    }


@router.get("")
def get_pauschalen(jahr: int = Query(...), db: Session = Depends(get_db)):
    return _berechne(jahr, db)


# ---------------------------------------------------------------------------
# Jahresbuchung: Pauschale gebündelt für ein Jahr eintragen
# ---------------------------------------------------------------------------

# Nur Pauschalen mit einer Menge (Tage/km) lassen sich sinnvoll als Jahresbuchung eintragen.
# Telefon, Bewirtung und Kontoführung hängen an tatsächlichen Kosten und werden nicht geschätzt.
EINGEBBAR = {"homeoffice", "verpflegung", "fahrtkosten"}

# Verpflegungsmehraufwand (§ 9 Abs. 4a EStG): 28 € für jeden vollen Tag mit 24 Stunden
# Abwesenheit, 14 € am An- und am Abreisetag. Beides wird getrennt erfasst, weil sich die
# Tagessätze unterscheiden – ein fester Satz je Tag wäre falsch.
VERPFLEGUNG_SATZ_TAG = Decimal("28.00")
VERPFLEGUNG_SATZ_AN_ABREISE = Decimal("14.00")


class PauschaleBuchen(BaseModel):
    jahr: int
    pauschale_id: str
    menge: Decimal
    # Nur Verpflegung: An- und Abreisetage zum Satz von 14 €
    menge_an_abreise: Optional[Decimal] = None
    datum: Optional[date] = None
    trotzdem: bool = False


def _pauschale(pauschale_id: str) -> dict:
    p = next((x for x in PAUSCHALEN if x["id"] == pauschale_id), None)
    if p is None:
        raise HTTPException(status_code=404, detail=f"Unbekannte Pauschale: {pauschale_id}")
    if pauschale_id not in EINGEBBAR:
        raise HTTPException(
            status_code=422,
            detail=f"„{p['name']}“ hängt an den tatsächlichen Kosten und wird nicht als "
                   f"Jahresbuchung eingetragen.",
        )
    return p


def _menge_und_betrag(
    pauschale_id: str, menge: Decimal, menge_an_abreise: Optional[Decimal] = None
) -> tuple[Decimal, Decimal, str]:
    """(menge, betrag, beschreibung) – Menge wird auf die gesetzliche Obergrenze gekappt."""
    if pauschale_id == "verpflegung":
        # Zwei Tagessätze: volle Tage 28 €, An-/Abreisetage 14 €
        an_ab = Decimal(menge_an_abreise or ZERO)
        if menge < ZERO or an_ab < ZERO:
            raise HTTPException(status_code=422, detail="Die Anzahl der Tage darf nicht negativ sein.")
        if menge <= ZERO and an_ab <= ZERO:
            raise HTTPException(
                status_code=422,
                detail="Bitte mindestens einen vollen Tag oder einen An-/Abreisetag eintragen.",
            )
        betrag = _r(menge * VERPFLEGUNG_SATZ_TAG + an_ab * VERPFLEGUNG_SATZ_AN_ABREISE)
        teile = []
        if menge > ZERO:
            teile.append(f"{menge:.0f} volle Tag(e) × 28,00 €")
        if an_ab > ZERO:
            teile.append(f"{an_ab:.0f} An-/Abreisetag(e) × 14,00 €")
        return menge + an_ab, betrag, " + ".join(teile)

    if menge <= ZERO:
        raise HTTPException(status_code=422, detail="Die Menge muss größer als 0 sein.")

    if pauschale_id == "homeoffice":
        tage = min(menge, HOME_OFFICE_MAX / HOME_OFFICE_SATZ)  # 210 Tage
        betrag = _r(tage * HOME_OFFICE_SATZ)
        return tage, betrag, f"{tage:.0f} Tag(e) × 6,00 €"
    # fahrtkosten
    betrag = _r(menge * FAHRT_SATZ_KM)
    return menge, betrag, f"{menge:.1f} km × 0,30 €"


@router.post("/buchen", status_code=201)
def buche_pauschale(data: PauschaleBuchen, db: Session = Depends(get_db)):
    """Trägt eine Pauschale gebündelt als EINE Journalbuchung für das Jahr ein.

    Kein Zahlungsfluss (zahlungsart „Keine“), Datum standardmäßig der 31.12. des Jahres bzw.
    heute im laufenden Jahr. Eine bereits vorhandene Buchung derselben Kategorie im Jahr wird
    nicht überschrieben – dann hilft nur Storno im Journal (GoBD).
    """
    from api.journal import create_eintrag
    from api.schemas import JournalEintragCreate

    p = _pauschale(data.pauschale_id)
    menge, betrag, rechenweg = _menge_und_betrag(
        data.pauschale_id, Decimal(data.menge), data.menge_an_abreise
    )

    unt = db.query(Unternehmen).first()
    von, bis = wirtschaftsjahr_zeitraum(unt, data.jahr) if unt else (
        date(data.jahr, 1, 1), date(data.jahr, 12, 31)
    )

    if not _gilt_fuer(p, unt.rechtsform if unt else None):
        raise HTTPException(status_code=422, detail=p.get("grund_rechtsform", ""))

    zuordnung = _kategorie_zuordnung(db, set(p["kategorien"]))
    kat = None
    for konfiguriert in p["kategorien"]:
        tatsaechlich = next(
            (name for name, schluessel in zuordnung.items() if schluessel == konfiguriert),
            None,
        )
        if tatsaechlich is None:
            continue
        kat = db.query(Kategorie).filter(Kategorie.name == tatsaechlich).first()
        if kat is not None:
            break
    if kat is None:
        raise HTTPException(
            status_code=404,
            detail=f"Kategorie „{p['kategorien'][0]}“ nicht gefunden – bitte in den Einstellungen prüfen.",
        )

    vorhanden = _ohne_storno(
        db.query(Journaleintrag)
        .filter(
            Journaleintrag.datum >= von,
            Journaleintrag.datum <= bis,
            Journaleintrag.kategorie_id == kat.id,
        )
        .order_by(Journaleintrag.datum)
        .all(),
        db,
    )
    if vorhanden and not data.trotzdem:
        liste = ", ".join(
            f"{e.belegnr} vom {e.datum.strftime('%d.%m.%Y')} über {e.brutto_betrag:.2f} €"
            for e in vorhanden[:5]
        )
        raise HTTPException(
            status_code=409,
            detail=f"Für {data.jahr} ist bereits gebucht: {liste}. Storniere die Buchung im "
                   f"Journal, wenn du sie ersetzen willst.",
        )

    heute = date.today()
    datum = data.datum or (heute if von <= heute <= bis else bis)
    if not (von <= datum <= bis):
        raise HTTPException(
            status_code=422,
            detail=f"Das Datum muss im Wirtschaftsjahr {von.strftime('%d.%m.%Y')} bis "
                   f"{bis.strftime('%d.%m.%Y')} liegen.",
        )

    eintrag = create_eintrag(
        JournalEintragCreate(
            datum=datum,
            beschreibung=f"{p['name']} {data.jahr} ({rechenweg})",
            kategorie_id=kat.id,
            art="Ausgabe",
            zahlungsart="Keine",
            brutto_betrag=betrag,
            ust_satz=ZERO,
            vorsteuerabzug=False,
            km_anzahl=menge if data.pauschale_id == "fahrtkosten" else None,
        ),
        db=db,
    )

    return {
        "belegnr": eintrag.belegnr,
        "datum": datum.isoformat(),
        "betrag": str(betrag),
        "menge": str(menge),
        "rechenweg": rechenweg,
        "pauschale": _berechne(data.jahr, db),
    }


@router.get("/export")
def pauschalen_export(
    jahr: int = Query(...),
    format: str = Query("pdf", description="pdf oder csv"),
    db: Session = Depends(get_db),
):
    ergebnis = _berechne(jahr, db)
    positionen = ergebnis["positionen"]

    if format == "csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Pauschale", "Satz", "Genutzt (EUR)", "Möglich (EUR)", "Potenzial (EUR)", "Status", "Hinweis"])
        for p in positionen:
            writer.writerow([
                p["name"], p["satz"],
                f"{Decimal(p['genutzt']):.2f}".replace(".", ","),
                f"{Decimal(p['moeglich']):.2f}".replace(".", ",") if p["moeglich"] else "",
                f"{Decimal(p['potenzial']):.2f}".replace(".", ",") if p["potenzial"] else "",
                p["status"], p["hinweis"],
            ])
        csv_bytes = ("\ufeff" + out.getvalue()).encode("utf-8")
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="Pauschalen_{jahr}.csv"'},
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

    from utils.pdf_pauschalen import erstelle_pauschalen_pdf
    pdf_bytes = erstelle_pauschalen_pdf(unt_dict, positionen, ergebnis["summen"], jahr)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="Pauschalen_{jahr}.pdf"'},
    )
