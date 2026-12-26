"""
Anlage AVEÜR – Abschreibungsplan für Anlagegüter (KFZ, EDV, Sonstiges)

Ermöglicht:
- CRUD für Wirtschaftsgüter im Anlagevermögen
- Lineare AfA-Berechnung (Monatsprinzip im Kaufjahr)
- Abschreibungsplan als JSON und PDF-Export
"""

import calendar
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from math import ceil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, model_validator
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Anlagegut, Unternehmen

router = APIRouter(prefix="/api/anlageverzeichnis", tags=["Anlageverzeichnis"])

ZERO = Decimal("0.00")
ONE_CENT = Decimal("0.01")


# ---------------------------------------------------------------------------
# Pydantic-Schemas
# ---------------------------------------------------------------------------

class AnlagegutBase(BaseModel):
    bezeichnung: str
    typ: str = "sonstig"            # kfz | edv | sonstig
    kaufdatum: date
    kaufpreis_netto: Decimal
    nutzungsdauer_jahre: int
    afa_methode: str = "linear"
    afa_sofort: bool = False        # Issue #578: voller Abzug im Anschaffungsjahr (EDV, ND 1)
    kennzeichen: Optional[str] = None
    privat_anteil_prozent: Decimal = ZERO
    verkauft_am: Optional[date] = None
    notizen: Optional[str] = None
    aktiv: bool = True
    journal_id: Optional[int] = None  # Issue #607: Buchung, aus der das Anlagegut eingetragen wurde

    @model_validator(mode="after")
    def check_afa_methode(self) -> "AnlagegutBase":
        if self.afa_methode not in ("linear", "degressiv"):
            raise ValueError("afa_methode muss 'linear' oder 'degressiv' sein")
        if self.afa_sofort and not (self.typ == "edv" and self.nutzungsdauer_jahre == 1
                                    and self.afa_methode == "linear"):
            raise ValueError(
                "Der volle Abzug im Anschaffungsjahr gilt nur für EDV/Software mit einer Nutzungsdauer "
                "von 1 Jahr (BMF-Schreiben zu Computerhardware und Software)."
            )
        if self.afa_methode == "degressiv" and not degressiv_moeglich(self.kaufdatum):
            raise ValueError(
                "Degressive AfA gilt nur für Anschaffungen zwischen 01.07.2025 und 31.12.2027 (§7 Abs. 2 EStG)."
            )
        return self

class AnlagegutCreate(AnlagegutBase):
    pass

class AnlagegutOut(AnlagegutBase):
    id: int
    erstellt_am: datetime
    aktualisiert_am: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# AfA-Berechnung
# ---------------------------------------------------------------------------

# Degressive AfA ("Investitionsbooster", §7 Abs. 2 EStG): bewegliche Wirtschaftsgüter,
# angeschafft zwischen 01.07.2025 und 31.12.2027. Satz: bis zum 3-fachen der linearen
# AfA, gedeckelt auf 30 % vom (jeweiligen) Restbuchwert. Wechsel zu linear ist jederzeit
# möglich (und Pflicht sobald linear auf den Restbuchwert günstiger ist) – umgekehrt
# (linear→degressiv) ist nicht zulässig.
DEGRESSIV_AB = date(2025, 7, 1)
DEGRESSIV_BIS = date(2027, 12, 31)


def degressiv_moeglich(kaufdatum: date) -> bool:
    return DEGRESSIV_AB <= kaufdatum <= DEGRESSIV_BIS


def _afa_jahresplan(gut: Anlagegut, bis_jahr: Optional[int] = None) -> list[dict]:
    """Abschreibungsplan inkl. Verkauf: Nebenfund zu Issue #578 - „Verkauft am“ wurde bisher nur
    gespeichert, die AfA lief nach dem Verkauf unverändert weiter. Jetzt im Veräußerungsjahr
    zeitanteilig bis einschließlich Verkaufsmonat (R 7.4 Abs. 8 EStR), danach keine AfA mehr.
    Beim vollen Abzug im Anschaffungsjahr (EDV, ND 1) bleibt es beim vollen Betrag."""
    plan = _afa_jahresplan_ohne_verkauf(gut, bis_jahr)
    verkauf = getattr(gut, "verkauft_am", None)
    if not verkauf or verkauf < gut.kaufdatum or getattr(gut, "afa_sofort", False):
        return plan
    kauf = gut.kaufdatum
    nd = gut.nutzungsdauer_jahre
    ergebnis: list[dict] = []
    for zeile in plan:
        jahr = zeile["jahr"]
        if jahr > verkauf.year:
            break
        if jahr == verkauf.year:
            # Monate, für die diese Planzeile normalerweise gilt
            if jahr == kauf.year:
                monate_normal = 12 - kauf.month + 1
            elif jahr == kauf.year + nd and kauf.month > 1:
                monate_normal = kauf.month - 1          # Restjahr
            else:
                monate_normal = 12
            monate_bis_verkauf = verkauf.month - (kauf.month - 1 if jahr == kauf.year else 0)
            anteil = Decimal(min(monate_bis_verkauf, monate_normal)) / Decimal(monate_normal)
            afa = (Decimal(str(zeile["afa_brutto"])) * anteil).quantize(ONE_CENT, ROUND_HALF_UP)
            abziehbar = (Decimal(str(zeile["afa_abziehbar"])) * anteil).quantize(ONE_CENT, ROUND_HALF_UP)
            rest_vorher = Decimal(str(zeile["restbuchwert_ende"])) + Decimal(str(zeile["afa_brutto"]))
            zeile = {**zeile, "afa_brutto": float(afa), "afa_abziehbar": float(abziehbar),
                     "restbuchwert_ende": float((rest_vorher - afa).quantize(ONE_CENT, ROUND_HALF_UP))}
        ergebnis.append(zeile)
    return ergebnis


def _afa_jahresplan_ohne_verkauf(gut: Anlagegut, bis_jahr: Optional[int] = None) -> list[dict]:
    """
    Gibt den vollständigen Abschreibungsplan zurück (ohne Berücksichtigung eines Verkaufs).
    Jedes Dict: { jahr, afa_brutto, afa_abziehbar, restbuchwert_ende }

    Monatsprinzip im Kaufjahr: AfA nur für die Monate ab Kaufmonat (inkl.).
    Für KFZ: abziehbarer Anteil = brutto * (1 - privat_anteil_prozent / 100).
    Bei afa_methode="degressiv": jährlicher Wechsel-Check auf linear (s.o.).
    """
    kauf = gut.kaufdatum
    preis = Decimal(str(gut.kaufpreis_netto))
    nd = gut.nutzungsdauer_jahre
    privat = Decimal(str(gut.privat_anteil_prozent)) / 100
    betrieb = Decimal("1") - privat
    ist_degressiv = gut.afa_methode == "degressiv"

    # Issue #578: Computerhardware/Software mit ND 1 Jahr - voller Abzug im Anschaffungsjahr
    # (BMF-Schreiben, „wird nicht beanstandet“), keine Verteilung nach Monaten
    if getattr(gut, "afa_sofort", False) and gut.typ == "edv" and nd == 1 and not ist_degressiv:
        return [{
            "jahr": kauf.year,
            "afa_brutto": float(preis),
            "afa_abziehbar": float((preis * betrieb).quantize(ONE_CENT, ROUND_HALF_UP)),
            "restbuchwert_ende": 0.0,
            "wechsel_zu_linear": False,
        }]

    afa_voll_linear = (preis / nd).quantize(ONE_CENT, ROUND_HALF_UP)
    degressiv_satz = min(Decimal("3") / nd, Decimal("0.30")) if ist_degressiv else None

    # Monate im Kaufjahr (inkl. Kaufmonat bis Dezember)
    monate_kaufjahr = 12 - kauf.month + 1

    # Restjahr: was nach ND vollständigen Jahren noch übrig bleibt
    ende_jahr = kauf.year + nd  # das Jahr in dem ggf. ein kleiner Rest abgeschrieben wird

    plan = []
    restbuchwert = preis
    linear_aktiv = not ist_degressiv  # sobald True, bleibt es (Wechsel degressiv→linear ist einseitig)
    afa_jahr_voll = afa_voll_linear  # voller Jahresbetrag vor Monatsanteil; für degressiv pro Jahr neu ermittelt

    year = kauf.year
    max_year = bis_jahr if bis_jahr else (kauf.year + nd + 1)

    while restbuchwert > ZERO and year <= max_year + 1:
        wechsel_dieses_jahr = False
        if year < ende_jahr and ist_degressiv:
            verbleibende_jahre = max(nd - (year - kauf.year), 1)
            if linear_aktiv:
                afa_jahr_voll = (restbuchwert / verbleibende_jahre).quantize(ONE_CENT, ROUND_HALF_UP)
            else:
                afa_degressiv = (restbuchwert * degressiv_satz).quantize(ONE_CENT, ROUND_HALF_UP)
                afa_linear_rest = (restbuchwert / verbleibende_jahre).quantize(ONE_CENT, ROUND_HALF_UP)
                if afa_linear_rest >= afa_degressiv:
                    linear_aktiv = True
                    wechsel_dieses_jahr = True  # Issue #270: Hinweis im Plan, in welchem Jahr gewechselt wird
                    afa_jahr_voll = afa_linear_rest
                else:
                    afa_jahr_voll = afa_degressiv

        if year == kauf.year:
            afa = min((afa_jahr_voll * monate_kaufjahr / 12).quantize(ONE_CENT, ROUND_HALF_UP), restbuchwert)
        elif year == ende_jahr and monate_kaufjahr < 12:
            # Restjahr: übrige Monate aus dem ersten Jahr
            restmonate = 12 - monate_kaufjahr
            afa = min((afa_jahr_voll * restmonate / 12).quantize(ONE_CENT, ROUND_HALF_UP), restbuchwert)
        elif year > ende_jahr:
            break
        else:
            afa = min(afa_jahr_voll, restbuchwert)

        if afa <= ZERO:
            break

        afa_abziehbar = (afa * betrieb).quantize(ONE_CENT, ROUND_HALF_UP)
        restbuchwert = (restbuchwert - afa).quantize(ONE_CENT, ROUND_HALF_UP)

        plan.append({
            "jahr": year,
            "afa_brutto": float(afa),
            "afa_abziehbar": float(afa_abziehbar),
            "restbuchwert_ende": float(restbuchwert),
            "wechsel_zu_linear": wechsel_dieses_jahr,
        })
        year += 1

    return plan


def _afa_fuer_jahr(gut: Anlagegut, jahr: int) -> Decimal:
    """Gibt den abziehbaren AfA-Betrag für ein bestimmtes Jahr zurück."""
    for zeile in _afa_jahresplan(gut, bis_jahr=jahr):
        if zeile["jahr"] == jahr:
            return Decimal(str(zeile["afa_abziehbar"]))
    return ZERO


def restbuchwert_bei_verkauf(gut: Anlagegut, jahr: int) -> Decimal:
    """Restbuchwert eines im Jahr verkauften Anlageguts (EÜR-Zeile 38, Kz 135): Anschaffungskosten
    minus AfA bis einschließlich Verkaufsmonat, als voller Buchwert (ohne Abzug eines
    Privatanteils, der betrifft nur die AfA). Kein Verkauf im Jahr → 0."""
    verkauf = getattr(gut, "verkauft_am", None)
    if not verkauf or verkauf.year != jahr or verkauf < gut.kaufdatum:
        return ZERO
    plan = _afa_jahresplan(gut, bis_jahr=jahr)
    if not plan:
        return Decimal(str(gut.kaufpreis_netto)).quantize(ONE_CENT, ROUND_HALF_UP)
    for zeile in plan:
        if zeile["jahr"] == jahr:
            return Decimal(str(zeile["restbuchwert_ende"])).quantize(ONE_CENT, ROUND_HALF_UP)
    # Verkauf nach Ende der Nutzungsdauer: Buchwert am Ende des letzten Planjahres (meist 0)
    return max(Decimal(str(plan[-1]["restbuchwert_ende"])), ZERO).quantize(ONE_CENT, ROUND_HALF_UP)


def afa_je_monat(gut: Anlagegut, jahr: int) -> dict[int, Decimal]:
    """Issue #607: abziehbare AfA eines Jahres auf Monate verteilt (für das Cockpit, das
    monatsweise rechnet). Summe = _afa_fuer_jahr(), damit Cockpit-Jahr und EÜR übereinstimmen.
    Voller Abzug (afa_sofort): alles im Kaufmonat. Sonst gleichmäßig auf die Monate, für die im
    Jahr AfA anfällt: Kaufjahr ab Kaufmonat, Restjahr bis vor den Kaufmonat, Verkaufsjahr bis
    einschließlich Verkaufsmonat. Rundungsrest im letzten Monat."""
    betrag = _afa_fuer_jahr(gut, jahr)
    if betrag == ZERO:
        return {}
    kauf = gut.kaufdatum
    if getattr(gut, "afa_sofort", False):
        return {kauf.month: betrag}
    von, bis = 1, 12
    if jahr == kauf.year:
        von = kauf.month
    elif jahr == kauf.year + gut.nutzungsdauer_jahre and kauf.month > 1:
        bis = kauf.month - 1
    verkauf = getattr(gut, "verkauft_am", None)
    if verkauf and verkauf.year == jahr and verkauf >= kauf:
        bis = min(bis, verkauf.month)
    monate = list(range(von, max(bis, von) + 1))
    anteil = (betrag / len(monate)).quantize(ONE_CENT, ROUND_HALF_UP)
    ergebnis = {m: anteil for m in monate}
    ergebnis[monate[-1]] = betrag - anteil * (len(monate) - 1)
    return ergebnis


def _zahlung_praefix_weg(text: str) -> str:
    """„Zahlung ER-260007: Hottgenroth Software AG“ → „Hottgenroth Software AG“."""
    if text.startswith("Zahlung ") and ": " in text:
        return text.split(": ", 1)[1].strip() or text
    return text


def _anschaffungskosten(e) -> Decimal:
    """Bemessungsgrundlage der AfA: netto plus nicht abziehbare Vorsteuer - gleiche Basis wie
    euer.py::_anlage_zugang_beitrag() (Kleinunternehmer = brutto, Regelbesteuerung = netto).
    Bei einer Eingangsrechnung deren Gesamtbetrag (Teilzahlungen sind eine Anschaffung)."""
    netto = Decimal(str(e.netto_betrag or 0))
    ust = Decimal(str(e.ust_betrag or 0))
    vorsteuer = Decimal(str(e.vorsteuer_betrag or 0))
    if e.ust_sonderfall:
        nicht_abziehbar_anteil = Decimal("0")
    else:
        nicht_abziehbar_anteil = ((ust - vorsteuer) / ust) if ust else Decimal("0")
    r = getattr(e, "rechnung", None)
    if r is not None and r.brutto_gesamt:
        netto, ust = Decimal(str(r.netto_gesamt)), Decimal(str(r.ust_gesamt))
    return (netto + ust * nicht_abziehbar_anteil).quantize(ONE_CENT, ROUND_HALF_UP)


def offene_anschaffungen(db: Session, von: date, bis: date) -> list[dict]:
    """Issue #607: Buchungen auf Anlage-Kategorien (Ausgabe, nicht storniert) im Zeitraum, die
    nicht im Anlagenverzeichnis stehen. Ohne Eintrag dort fehlt der Aufwand in Cockpit UND EÜR
    (die Anlage-Kategorie selbst hat keine EÜR-Zeile, der Aufwand kommt nur über die AfA).

    Eingetragen gilt eine Buchung, wenn ein Anlagegut auf sie verweist (journal_id) - bei
    Einträgen von vor dieser Verknüpfung, wenn ein Anlagegut ohne Verweis dieselben
    Anschaffungskosten hat und höchstens 120 Tage vom Zahlungs- bzw. Rechnungsdatum entfernt
    gekauft wurde (jedes Anlagegut zählt dabei nur für eine Buchung). Mehrere Zahlungen auf
    dieselbe Eingangsrechnung erscheinen als eine Anschaffung."""
    from database.models import Journaleintrag, Kategorie
    from api.journal import _storno_infos

    eintraege = (
        db.query(Journaleintrag).join(Kategorie, Journaleintrag.kategorie_id == Kategorie.id)
        .filter(Kategorie.kontenart == "Anlage", Journaleintrag.art == "Ausgabe",
                Journaleintrag.datum >= von, Journaleintrag.datum <= bis)
        .order_by(Journaleintrag.datum, Journaleintrag.id).all()
    )
    if not eintraege:
        return []
    infos = _storno_infos(db, eintraege)
    gueter = db.query(Anlagegut).all()
    verknuepft = {g.journal_id for g in gueter if g.journal_id}
    ohne_verweis = [g for g in gueter if not g.journal_id]

    ergebnis: list[dict] = []
    rechnungen_gesehen: set[int] = set()
    for e in eintraege:
        info = infos.get(e.id, {})
        if info.get("storniert") or info.get("ist_storno") or e.id in verknuepft:
            continue
        if e.rechnung_id:
            if e.rechnung_id in rechnungen_gesehen:
                continue
            rechnungen_gesehen.add(e.rechnung_id)
            # Ein Anlagegut, das auf eine andere Zahlung derselben Rechnung verweist, deckt sie ab
            if any(j.id in verknuepft for j in db.query(Journaleintrag)
                   .filter(Journaleintrag.rechnung_id == e.rechnung_id).all()):
                continue
        kosten = _anschaffungskosten(e)
        bezugsdaten = [e.datum] + ([e.rechnung.datum] if e.rechnung is not None and e.rechnung.datum else [])
        treffer = next((g for g in ohne_verweis
                        if Decimal(str(g.kaufpreis_netto)) in (kosten, Decimal(str(e.netto_betrag)), Decimal(str(e.brutto_betrag)))
                        and min(abs((g.kaufdatum - d).days) for d in bezugsdaten) <= 120), None)
        if treffer is not None:
            ohne_verweis.remove(treffer)
            continue
        ergebnis.append({
            "journal_id": e.id,
            "datum": e.datum.isoformat(),
            "belegnr": e.belegnr,
            "beschreibung": e.beschreibung,
            "kategorie": e.kategorie.name if e.kategorie else None,
            "betrag": float(kosten),
        })
    return ergebnis


def vorschlag_aus_buchung(db: Session, journal_id: int) -> dict:
    """Issue #607: vorausgefüllter Anlagegut-Eintrag aus einer Buchung auf einer Anlage-Kategorie."""
    from database.models import Journaleintrag

    e = db.get(Journaleintrag, journal_id)
    if not e:
        raise HTTPException(404, "Buchung nicht gefunden")
    kat_name = (e.kategorie.name if e.kategorie else "").lower()
    typ = "edv" if ("edv" in kat_name or "software" in kat_name) else "kfz" if "kfz" in kat_name else "sonstig"
    r = e.rechnung
    bezeichnung = _zahlung_praefix_weg(e.beschreibung)
    if r is not None:
        texte = [p.beschreibung.strip() for p in r.positionen if (p.beschreibung or "").strip()]
        if len(texte) == 1:
            bezeichnung = texte[0]
    return {
        "bezeichnung": bezeichnung[:200],
        "typ": typ,
        "kaufdatum": (r.datum if r is not None and r.datum else e.datum).isoformat(),
        "kaufpreis_netto": str(_anschaffungskosten(e)),
        # „Sofortabschreibung“-Kategorie: EDV mit ND 1 und vollem Abzug im Kaufjahr (#578)
        "nutzungsdauer_jahre": 1 if typ == "edv" else 6 if typ == "kfz" else 5,
        "afa_sofort": typ == "edv",
        "journal_id": e.id,
    }


# ---------------------------------------------------------------------------
# CRUD-Endpunkte
# ---------------------------------------------------------------------------

@router.get("", response_model=list[AnlagegutOut])
def liste(db: Session = Depends(get_db)):
    return db.query(Anlagegut).order_by(Anlagegut.kaufdatum.desc()).all()


@router.post("", response_model=AnlagegutOut, status_code=201)
def erstellen(data: AnlagegutCreate, db: Session = Depends(get_db)):
    gut = Anlagegut(**data.model_dump())
    db.add(gut)
    db.commit()
    db.refresh(gut)
    return gut


@router.put("/{gut_id}", response_model=AnlagegutOut)
def aktualisieren(gut_id: int, data: AnlagegutCreate, db: Session = Depends(get_db)):
    gut = db.get(Anlagegut, gut_id)
    if not gut:
        raise HTTPException(404, "Wirtschaftsgut nicht gefunden")
    for k, v in data.model_dump().items():
        if k == "journal_id" and k not in data.model_fields_set:
            continue  # Issue #607: Verknüpfung bleibt beim Bearbeiten erhalten
        setattr(gut, k, v)
    db.commit()
    db.refresh(gut)
    return gut


@router.delete("/{gut_id}", status_code=204)
def loeschen(gut_id: int, db: Session = Depends(get_db)):
    gut = db.get(Anlagegut, gut_id)
    if not gut:
        raise HTTPException(404, "Wirtschaftsgut nicht gefunden")
    db.delete(gut)
    db.commit()


@router.get("/{gut_id}/plan")
def abschreibungsplan(gut_id: int, db: Session = Depends(get_db)):
    gut = db.get(Anlagegut, gut_id)
    if not gut:
        raise HTTPException(404, "Wirtschaftsgut nicht gefunden")
    return _afa_jahresplan(gut)


@router.get("/offene-anschaffungen")
def offene_anschaffungen_endpunkt(von: date = Query(...), bis: date = Query(...), db: Session = Depends(get_db)):
    """Issue #607: Anlage-Buchungen im Zeitraum ohne Eintrag im Anlagenverzeichnis."""
    return offene_anschaffungen(db, von, bis)


@router.get("/vorschlag/{journal_id}")
def vorschlag_endpunkt(journal_id: int, db: Session = Depends(get_db)):
    return vorschlag_aus_buchung(db, journal_id)


@router.get("/zusammenfassung")
def zusammenfassung(jahr: int = Query(...), db: Session = Depends(get_db)):
    """Gesamt-AfA aller aktiven Güter für ein Jahr (→ EÜR Zeile 33)."""
    gueter = db.query(Anlagegut).filter(Anlagegut.aktiv == True).all()
    einzel = []
    gesamt = ZERO
    for g in gueter:
        afa = _afa_fuer_jahr(g, jahr)
        if afa > ZERO:
            gesamt += afa
            einzel.append({
                "id": g.id,
                "bezeichnung": g.bezeichnung,
                "typ": g.typ,
                "afa_abziehbar": float(afa),
            })
    return {"jahr": jahr, "gesamt_afa": float(gesamt), "einzel": einzel}


# ---------------------------------------------------------------------------
# PDF-Export
# ---------------------------------------------------------------------------

def _fonts() -> Path:
    import sys
    if getattr(sys, "frozen", False):
        p = Path(sys._MEIPASS) / "fonts"  # type: ignore[attr-defined]
        if (p / "DejaVuSans.ttf").exists():
            return p
    local = Path(__file__).parent.parent / "fonts"
    if (local / "DejaVuSans.ttf").exists():
        return local
    for p in [Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/dejavu")]:
        if (p / "DejaVuSans.ttf").exists():
            return p
    raise FileNotFoundError("DejaVu-Fonts nicht gefunden.")


@router.get("/pdf")
def pdf_export(jahr: int = Query(...), db: Session = Depends(get_db)):
    """PDF-Abschreibungsplan (Anlage AVEÜR) für ein Wirtschaftsjahr."""
    gueter = db.query(Anlagegut).order_by(Anlagegut.kaufdatum).all()
    unt = db.query(Unternehmen).first()

    from fpdf import FPDF

    BLAU  = (37, 99, 235)
    DUNKEL = (30, 41, 59)
    MITTEL = (100, 116, 139)
    HELLGRAU = (245, 246, 248)
    ORANGE = (234, 88, 12)

    fonts = _fonts()
    pdf = FPDF(orientation="L", unit="mm", format="A4")  # Querformat wegen vieler Spalten
    pdf.add_font("DejaVu", "",  str(fonts / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(fonts / "DejaVuSans-Bold.ttf"))
    pdf.add_page()
    pdf.set_margins(15, 20, 15)
    pdf.set_auto_page_break(True, margin=20)

    # Header-Banner
    pdf.set_fill_color(*BLAU)
    pdf.rect(0, 0, 297, 18, "F")
    pdf.set_font("DejaVu", "B", 11)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(15, 5)
    pdf.cell(0, 8, f"Anlagenverzeichnis / Anlage AVEÜR – Wirtschaftsjahr {jahr}", ln=True)

    name = (unt.firmenname or f"{unt.vorname or ''} {unt.nachname or ''}".strip()) if unt else "—"
    pdf.set_xy(15, 24)
    pdf.set_text_color(*DUNKEL)
    pdf.set_font("DejaVu", "B", 12)
    pdf.cell(0, 7, name, ln=True)
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(*MITTEL)
    stnr = (unt.steuernummer or "—") if unt else "—"
    pdf.cell(0, 5, f"Steuernummer: {stnr}  ·  Erstellt am: {date.today().strftime('%d.%m.%Y')}", ln=True)
    pdf.ln(5)

    def euro(v) -> str:
        d = Decimal(str(v))
        neg = d < 0
        s = f"{abs(d):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
        return ("− " if neg else "") + s

    def fmt_date(d: Optional[date]) -> str:
        return d.strftime("%d.%m.%Y") if d else "—"

    # Spalten: Bezeichnung | Typ | Kaufdatum | Kaufpreis netto | ND | AfA/Jahr brutto | Privatanteil | AfA/Jahr abziehbar | AfA {jahr} | Restwert Ende {jahr}
    COL_W = [52, 14, 22, 28, 10, 28, 16, 30, 25, 32]
    HEADERS = [
        "Bezeichnung", "Typ", "Kaufdatum", "Kaufpreis netto",
        "ND", "AfA/Jahr", "Privat %", "AfA abziehbar",
        f"AfA {jahr}", f"RBW Ende {jahr}",
    ]
    ROW_H = 6.5
    HEADER_H = 7

    def table_header():
        pdf.set_fill_color(*BLAU)
        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_text_color(255, 255, 255)
        x = pdf.get_x()
        y = pdf.get_y()
        for i, (h, w) in enumerate(zip(HEADERS, COL_W)):
            align = "R" if i >= 3 else "L"
            pdf.set_xy(x + sum(COL_W[:i]), y)
            pdf.cell(w, HEADER_H, h, border=0, fill=True, align=align)
        pdf.ln(HEADER_H + 1)

    # Nach Typ gruppieren
    TYPEN = [("kfz", "Kraftfahrzeuge"), ("edv", "EDV / Software"), ("sonstig", "Übrige Wirtschaftsgüter")]

    gesamt_afa_jahr = ZERO
    hat_inhalt = False

    for typ_key, typ_label in TYPEN:
        typ_gueter = [g for g in gueter if g.typ == typ_key]
        if not typ_gueter:
            continue

        hat_inhalt = True

        # Abschnitts-Header
        pdf.set_fill_color(229, 231, 235)
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(*DUNKEL)
        pdf.set_x(15)
        pdf.cell(267, 6, f"  {typ_label}", fill=True, ln=True)
        pdf.ln(1)

        table_header()

        abschnitt_afa = ZERO
        for i, g in enumerate(typ_gueter):
            plan = _afa_jahresplan(g, bis_jahr=jahr)
            plan_jahr = next((z for z in plan if z["jahr"] == jahr), None)
            preis = Decimal(str(g.kaufpreis_netto))
            nd = g.nutzungsdauer_jahre
            privat = Decimal(str(g.privat_anteil_prozent))
            ist_degressiv = g.afa_methode == "degressiv"
            afa_j = Decimal(str(plan_jahr["afa_abziehbar"])) if plan_jahr else ZERO
            rbw_ende = Decimal(str(plan_jahr["restbuchwert_ende"])) if plan_jahr else ZERO

            gesamt_afa_jahr += afa_j
            abschnitt_afa += afa_j

            fill_color = HELLGRAU if i % 2 == 0 else (255, 255, 255)
            pdf.set_fill_color(*fill_color)
            pdf.set_text_color(*DUNKEL)
            pdf.set_font("DejaVu", "", 8)

            if ist_degressiv:
                satz = min(Decimal("3") / nd, Decimal("0.30")) * 100
                afa_jahr_spalte = f"degressiv {satz:.0f}%"
                afa_abziehbar_spalte = "—"
            else:
                afa_brutto = (preis / nd).quantize(ONE_CENT, ROUND_HALF_UP)
                afa_jahr_spalte = euro(afa_brutto)
                afa_abziehbar_spalte = euro((afa_brutto * (1 - privat / 100)).quantize(ONE_CENT, ROUND_HALF_UP))

            x = 15
            y = pdf.get_y()
            vals = [
                (g.bezeichnung + (f" [{g.kennzeichen}]" if g.kennzeichen else ""), "L"),
                (g.typ.upper(), "L"),
                (fmt_date(g.kaufdatum), "L"),
                (euro(g.kaufpreis_netto), "R"),
                (str(nd), "R"),
                (afa_jahr_spalte, "R"),
                (f"{privat:.0f} %" if privat > 0 else "—", "R"),
                (afa_abziehbar_spalte, "R"),
                (euro(afa_j) if plan_jahr else "—", "R"),
                (euro(rbw_ende) if plan_jahr else "—", "R"),
            ]
            for j_col, (val, align) in enumerate(vals):
                pdf.set_xy(x + sum(COL_W[:j_col]), y)
                pdf.cell(COL_W[j_col], ROW_H, val, border=0, fill=True, align=align)
            pdf.ln(ROW_H)

        # Abschnitts-Summe
        pdf.set_fill_color(209, 213, 219)
        pdf.set_font("DejaVu", "B", 8)
        pdf.set_text_color(*DUNKEL)
        x = 15
        y = pdf.get_y()
        label_w = sum(COL_W[:-2])
        pdf.set_xy(x, y)
        pdf.cell(label_w, ROW_H, f"  Summe {typ_label}", fill=True, align="L")
        pdf.set_xy(x + sum(COL_W[:-2]), y)
        pdf.cell(COL_W[-2], ROW_H, euro(abschnitt_afa), fill=True, align="R")
        pdf.cell(COL_W[-1], ROW_H, "", fill=True)
        pdf.ln(ROW_H + 4)

    if not hat_inhalt:
        pdf.set_font("DejaVu", "", 9)
        pdf.set_text_color(*MITTEL)
        pdf.set_x(15)
        pdf.cell(0, 8, "Keine Wirtschaftsgüter im Anlagevermögen erfasst.", ln=True)
    else:
        # Gesamt-Summe
        pdf.set_fill_color(*BLAU)
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(255, 255, 255)
        x = 15
        y = pdf.get_y()
        label_w = sum(COL_W[:-2])
        pdf.set_xy(x, y)
        pdf.cell(label_w, 8, f"  Gesamt-AfA {jahr} (→ EÜR Zeile 33)", fill=True, align="L")
        pdf.set_xy(x + label_w, y)
        pdf.cell(COL_W[-2], 8, euro(gesamt_afa_jahr), fill=True, align="R")
        pdf.cell(COL_W[-1], 8, "", fill=True)
        pdf.ln(12)

    # Hinweis-Box
    pdf.set_fill_color(254, 243, 199)
    pdf.set_x(15)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(120, 80, 0)
    pdf.multi_cell(267, 5,
        "Hinweis: Anzeigehilfe auf Basis des Anlagenverzeichnisses. Bitte Werte in ELSTER (Anlage AVEÜR) oder mit dem "
        "Steuerberater übertragen. Nutzungsdauer nach AfA-Tabellen des BMF. Lineare oder degressive AfA "
        "(§7 Abs. 2 EStG, Investitionsbooster, nur für Anschaffungen 01.07.2025-31.12.2027; automatischer "
        "Wechsel zu linear sobald günstiger). Monatsprinzip im Kaufjahr (ab Kaufmonat), außer bei EDV/Software "
        "mit Nutzungsdauer 1 Jahr und gewähltem vollem Abzug im Anschaffungsjahr (BMF-Schreiben).", fill=True, align="L")

    # Footer
    pdf.set_y(-15)
    pdf.set_font("DejaVu", "", 7)
    pdf.set_text_color(*MITTEL)
    pdf.set_x(15)
    pdf.cell(133, 5, f"Erstellt mit RechnungsFee  ·  {name[:50]}", align="L")
    pdf.cell(134, 5, f"Wirtschaftsjahr {jahr}", align="R")

    buf = BytesIO()
    buf.write(pdf.output())
    buf.seek(0)
    filename = f"anlageverzeichnis_{jahr}.pdf"
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
