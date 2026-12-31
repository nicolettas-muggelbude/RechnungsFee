"""
Wiederkehrende Buchungen – Vorlagen für Fixkosten (Miete, Leasing, Abonnements).

Zwei Modi:
  direkt – Journal-Eintrag direkt aus Vorlage erstellen (Dauerauftrag, SEPA)
  beleg  – Eingangsrechnung aus Vorlage vorausfüllen (monatliche PDF-Rechnung)
"""

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import (
    Beleg,
    Buchungsvorlage,
    Journaleintrag,
    Kategorie,
    Konto,
    Lieferant,
    Unternehmen,
)
from api.journal import _naechste_belegnr, _berechne_ust, _berechne_vorsteuer, _ust_konto
from api.rechnungen import (
    APP_DATA_DIR, BELEG_DIR, ERLAUBTE_MIME_TYPES, _beleg_loeschen_wenn_unbenutzt, _dateien_entfernen,
)
from utils.aufteilung import aufteilung_abspalten
from utils.signatur import signatur_journaleintrag
from utils.zm_meldezeitraum import hinweis_freie_ig_buchung

router = APIRouter(prefix="/api/buchungsvorlagen", tags=["Buchungsvorlagen"])

Q = Decimal("0.01")
INTERVALLE = {"taeglich", "alle4wochen", "woechentlich", "monatlich", "quartalsweise", "jaehrlich"}
MODI = {"direkt", "beleg"}


# ---------------------------------------------------------------------------
# Pydantic-Schemas
# ---------------------------------------------------------------------------

ARTS = {"Einnahme", "Ausgabe"}
ZAHLUNGSARTEN = {"Bank", "Bar", "Karte", "PayPal"}  # Issue #566


class BuchungsvorlageCreate(BaseModel):
    bezeichnung: str
    lieferant_id: Optional[int] = None
    kategorie_id: Optional[int] = None
    konto_id: Optional[int] = None
    zahlungsart: str = "Bank"
    kunde_id: Optional[int] = None
    betrag: Decimal
    ist_brutto: bool = True
    ust_satz: Decimal = Decimal("0")
    intervall: str = "monatlich"
    naechstes_datum: date
    aktiv: bool = True
    modus: str = "direkt"
    art: str = "Ausgabe"
    notizen: Optional[str] = None


class BuchenRequest(BaseModel):
    beleg_id: Optional[int] = None
    beleg_ids: list[int] = []  # Issue #568 Stufe 2: mehrere eigene Belege


class BuchungsvorlageUpdate(BaseModel):
    bezeichnung: Optional[str] = None
    lieferant_id: Optional[int] = None
    kategorie_id: Optional[int] = None
    konto_id: Optional[int] = None
    zahlungsart: Optional[str] = None
    kunde_id: Optional[int] = None
    betrag: Optional[Decimal] = None
    ist_brutto: Optional[bool] = None
    ust_satz: Optional[Decimal] = None
    intervall: Optional[str] = None
    naechstes_datum: Optional[date] = None
    aktiv: Optional[bool] = None
    modus: Optional[str] = None
    art: Optional[str] = None
    notizen: Optional[str] = None


class BuchungsvorlageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bezeichnung: str
    lieferant_id: Optional[int]
    lieferant_name: Optional[str] = None
    kategorie_id: Optional[int]
    kategorie_name: Optional[str] = None
    konto_id: Optional[int]
    konto_name: Optional[str] = None
    zahlungsart: str = "Bank"
    kunde_id: Optional[int] = None
    kunde_name: Optional[str] = None
    betrag: Decimal
    ist_brutto: bool
    ust_satz: Decimal
    intervall: str
    naechstes_datum: date
    aktiv: bool
    modus: str
    art: str
    notizen: Optional[str]
    beleg_id: Optional[int]
    beleg_name: Optional[str] = None
    letzte_buchung: Optional[date]
    erstellte_buchungen: int
    erstellt_am: datetime


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _vorruecken(d: date, intervall: str) -> date:
    """Datum um ein Intervall vorrücken."""
    if intervall == "taeglich":
        return d + timedelta(days=1)
    if intervall == "alle4wochen":
        return d + timedelta(days=28)
    if intervall == "woechentlich":
        return d + timedelta(days=7)
    if intervall == "monatlich":
        monat = d.month + 1
        jahr = d.year + (monat - 1) // 12
        monat = ((monat - 1) % 12) + 1
        tag = min(d.day, calendar.monthrange(jahr, monat)[1])
        return date(jahr, monat, tag)
    if intervall == "quartalsweise":
        monat = d.month + 3
        jahr = d.year + (monat - 1) // 12
        monat = ((monat - 1) % 12) + 1
        tag = min(d.day, calendar.monthrange(jahr, monat)[1])
        return date(jahr, monat, tag)
    # jaehrlich
    try:
        return date(d.year + 1, d.month, d.day)
    except ValueError:
        return date(d.year + 1, d.month, 28)


def _kunde_name(k) -> Optional[str]:
    if not k:
        return None
    return k.firmenname or " ".join(filter(None, [k.vorname, k.nachname])) or None


def _pruefe_vorlage(art: str, zahlungsart: str, kunde_id: Optional[int]) -> None:
    """Issue #566: gültige Zahlungsart; Kunde nur bei Einnahme-Vorlagen."""
    if zahlungsart not in ZAHLUNGSARTEN:
        raise HTTPException(422, "zahlungsart muss Bank, Bar, Karte oder PayPal sein")
    if kunde_id and art != "Einnahme":
        raise HTTPException(422, "Ein Kunde kann nur bei Einnahme-Vorlagen hinterlegt werden")


def _to_response(v: Buchungsvorlage) -> BuchungsvorlageResponse:
    return BuchungsvorlageResponse(
        id=v.id,
        bezeichnung=v.bezeichnung,
        lieferant_id=v.lieferant_id,
        lieferant_name=v.lieferant.firmenname if v.lieferant else None,
        kategorie_id=v.kategorie_id,
        kategorie_name=v.kategorie.name if v.kategorie else None,
        konto_id=v.konto_id,
        konto_name=v.konto.name if v.konto else None,
        zahlungsart=v.zahlungsart or "Bank",
        kunde_id=v.kunde_id,
        kunde_name=_kunde_name(v.kunde),
        betrag=v.betrag,
        ist_brutto=bool(v.ist_brutto),
        ust_satz=v.ust_satz,
        intervall=v.intervall,
        naechstes_datum=v.naechstes_datum,
        aktiv=bool(v.aktiv),
        modus=v.modus,
        art=v.art if v.art else "Ausgabe",
        notizen=v.notizen,
        beleg_id=v.beleg_id,
        beleg_name=v.beleg.original_name if v.beleg else None,
        letzte_buchung=v.letzte_buchung,
        erstellte_buchungen=v.erstellte_buchungen,
        erstellt_am=v.erstellt_am,
    )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

@router.get("", response_model=list[BuchungsvorlageResponse])
def list_vorlagen(db: Session = Depends(get_db)):
    vorlagen = db.query(Buchungsvorlage).order_by(Buchungsvorlage.bezeichnung).all()
    return [_to_response(v) for v in vorlagen]


@router.post("", response_model=BuchungsvorlageResponse, status_code=201)
def erstelle_vorlage(data: BuchungsvorlageCreate, db: Session = Depends(get_db)):
    if data.intervall not in INTERVALLE:
        raise HTTPException(422, f"intervall muss einer von {INTERVALLE} sein")
    if data.modus not in MODI:
        raise HTTPException(422, f"modus muss 'direkt' oder 'beleg' sein")
    if data.art not in ARTS:
        raise HTTPException(422, "art muss 'Einnahme' oder 'Ausgabe' sein")
    if data.art == "Einnahme" and data.modus == "beleg":
        raise HTTPException(422, "Einnahme-Vorlagen können nicht im Beleg-Modus betrieben werden")
    _pruefe_vorlage(data.art, data.zahlungsart, data.kunde_id)
    v = Buchungsvorlage(**data.model_dump())
    db.add(v)
    db.commit()
    db.refresh(v)
    return _to_response(v)


@router.get("/faellige", response_model=list[BuchungsvorlageResponse])
def faellige_vorlagen(db: Session = Depends(get_db)):
    """Aktive Vorlagen, deren naechstes_datum heute oder früher liegt."""
    heute = date.today()
    vorlagen = (
        db.query(Buchungsvorlage)
        .filter(Buchungsvorlage.aktiv == True, Buchungsvorlage.naechstes_datum <= heute)
        .order_by(Buchungsvorlage.naechstes_datum)
        .all()
    )
    return [_to_response(v) for v in vorlagen]


@router.get("/{vorlage_id}", response_model=BuchungsvorlageResponse)
def get_vorlage(vorlage_id: int, db: Session = Depends(get_db)):
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    return _to_response(v)


@router.put("/{vorlage_id}", response_model=BuchungsvorlageResponse)
def aktualisiere_vorlage(vorlage_id: int, data: BuchungsvorlageUpdate, db: Session = Depends(get_db)):
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    for field, val in data.model_dump(exclude_unset=True).items():
        setattr(v, field, val)
    if data.intervall and data.intervall not in INTERVALLE:
        raise HTTPException(422, f"intervall muss einer von {INTERVALLE} sein")
    if data.modus and data.modus not in MODI:
        raise HTTPException(422, f"modus muss 'direkt' oder 'beleg' sein")
    if data.art and data.art not in ARTS:
        raise HTTPException(422, "art muss 'Einnahme' oder 'Ausgabe' sein")
    neue_art = data.art if data.art else v.art
    neuer_modus = data.modus if data.modus else v.modus
    if neue_art == "Einnahme" and neuer_modus == "beleg":
        raise HTTPException(422, "Einnahme-Vorlagen können nicht im Beleg-Modus betrieben werden")
    if neue_art != "Einnahme":
        v.kunde_id = None  # Kunde gehört nur zu Einnahme-Vorlagen (Issue #566)
    _pruefe_vorlage(neue_art, v.zahlungsart or "Bank", v.kunde_id)
    db.commit()
    db.refresh(v)
    return _to_response(v)


@router.delete("/{vorlage_id}", status_code=204)
def loesche_vorlage(vorlage_id: int, db: Session = Depends(get_db)):
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    if v.erstellte_buchungen and v.erstellte_buchungen > 0:
        raise HTTPException(409, "Vorlage hat bereits Buchungen – Löschen nicht möglich.")
    beleg_id = v.beleg_id
    db.delete(v)
    db.flush()
    # Hinterlegten Beleg mit entfernen, sofern ihn nichts anderes verwendet (kein Datenmüll).
    # Buchungsvorlagen speichern beleg.dateiname relativ zu BELEG_DIR, nicht zu uploads/.
    dateien = _beleg_loeschen_wenn_unbenutzt(beleg_id, db, basis=BELEG_DIR) if beleg_id else []
    db.commit()
    _dateien_entfernen(dateien)


# ---------------------------------------------------------------------------
# Direkt-Buchen: Journal-Eintrag aus Vorlage erstellen
# ---------------------------------------------------------------------------

@router.post("/{vorlage_id}/buchen", status_code=201)
def buche_vorlage(vorlage_id: int, data: BuchenRequest = BuchenRequest(), db: Session = Depends(get_db)):
    """Legt einen Journal-Eintrag aus der Vorlage an und rückt das Datum vor.

    data.beleg_id (optional): Issue #355 - Beleg wird analog zur Split-Buchung (Issue #310)
    vorab über POST /journal/anhang-vorab hochgeladen, da der Journal-Eintrag ab Erstellung
    immutable ist und ein nachträglicher Upload wie bei Eingangsrechnungen nicht möglich ist."""
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    if v.modus != "direkt":
        raise HTTPException(422, "Nur Direkt-Vorlagen können direkt gebucht werden")

    unternehmen = db.query(Unternehmen).first()
    ist_kleinunternehmer = bool(unternehmen and unternehmen.ist_kleinunternehmer)

    heute = date.today()
    faellig_am = v.naechstes_datum  # tatsaechliches Datum der Buchung - kann in der Vergangenheit liegen
    kat = db.query(Kategorie).filter(Kategorie.id == v.kategorie_id).first() if v.kategorie_id else None
    art = v.art if v.art else "Ausgabe"

    # §19 UStG (Issue #400-Folgefund, analog zu Issue #397): bei einer Einnahme darf ein
    # Kleinunternehmer nie USt auf den eigenen Umsatz ausweisen - bei einer Ausgabe (z.B. Miete)
    # bleibt der reale USt-Satz des Lieferanten/Vermieters dagegen erhalten, hier entfaellt nur
    # der Vorsteuerabzug weiter unten. Diese Funktion baut den Journaleintrag direkt, ohne ueber
    # journal.py::_felder_aus_data() zu laufen, das die §19-Sperre schon kennt - v.ust_satz wurde
    # bislang ungeprueft uebernommen.
    # Privatbuchungen (z. B. Krankenversicherung) sind wie im Journal immer ohne USt.
    ist_privat = kat is not None and kat.kontenart == "Privat"
    ust_satz_effektiv = Decimal("0") if ist_privat or (ist_kleinunternehmer and art == "Einnahme") else v.ust_satz

    # Betrag: brutto oder netto → immer als brutto speichern
    brutto = v.betrag if v.ist_brutto else (v.betrag * (1 + ust_satz_effektiv / 100)).quantize(Q, ROUND_HALF_UP)
    netto, ust_betrag = _berechne_ust(brutto, ust_satz_effektiv)

    if art == "Einnahme":
        vorsteuerabzug_flag = False
        vorsteuer = Decimal("0")
    else:
        # "and not ist_kleinunternehmer": ohne diese Sperre wuerde ein Kleinunternehmer, der z.B.
        # seine Miete ueber eine Vorlage bucht, bei jedem Ausfuehren automatisch einen echten
        # (unzulaessigen) Vorsteuerabzug gutgeschrieben bekommen - §19 UStG schliesst das aus.
        vorsteuerabzug_flag = bool(ust_satz_effektiv > 0 and not ist_kleinunternehmer)
        vorsteuer = _berechne_vorsteuer(ust_betrag, vorsteuerabzug_flag, kat)

    konto_skr03 = kat.konto_skr03 if kat else None
    konto_skr04 = kat.konto_skr04 if kat else None
    konto_ust_skr03, konto_ust_skr04 = _ust_konto(art, ust_satz_effektiv)

    # Issue #566: Zahlungsart aus der Vorlage (bisher fest „Bank“). Das Konto (DATEV-Gegenkonto,
    # Issue #110) wird jetzt mitgegeben - nur bei unbarer Zahlung, bar läuft über die Kasse.
    zahlungsart = v.zahlungsart or "Bank"
    if art == "Ausgabe" and zahlungsart == "Bar":
        from api.journal import _get_bar_kassenstand
        kassenstand = _get_bar_kassenstand(db)
        if brutto > kassenstand:
            raise HTTPException(
                409,
                f"Kassenstand nicht ausreichend. Aktueller Kassenstand: {kassenstand:.2f} €, Ausgabe: {brutto:.2f} €.",
            )

    # Issue #568: ohne eigenen Beleg beim Buchen den Vertrag der Vorlage als eigene Kopie
    # anhängen - eigene Datei im Journal-Ordner (Vorlagen speichern relativ zu uploads/belege/,
    # das Journal relativ zu uploads/), hält den Stand zum Buchungszeitpunkt fest (GoBD).
    # Issue #568 Stufe 2: eigene Belege UND Vertrag - der Vertrag wird immer als eigene Kopie
    # angehängt, nicht mehr nur ohne eigenen Beleg (vorher ersetzte die Monatsabrechnung ihn).
    beleg_ids = list(dict.fromkeys(([data.beleg_id] if data.beleg_id else []) + list(data.beleg_ids)))
    if v.beleg_id and v.beleg is not None:
        quelle = BELEG_DIR / v.beleg.dateiname
        if quelle.exists():
            from api.journal import beleg_aus_bytes_speichern
            kopie = beleg_aus_bytes_speichern(
                quelle.read_bytes(), v.beleg.original_name or quelle.name, v.beleg.mime_type or "", db,
            )
            beleg_ids.append(kopie.id)
    beleg_id = beleg_ids[0] if beleg_ids else None

    belegnr = _naechste_belegnr(db, faellig_am)
    eintrag = Journaleintrag(
        datum=faellig_am,
        belegnr=belegnr,
        beschreibung=v.bezeichnung + (f" ({v.notizen})" if v.notizen else ""),
        kategorie_id=v.kategorie_id,
        zahlungsart=zahlungsart,
        konto_id=v.konto_id if zahlungsart != "Bar" else None,
        kunde_id=v.kunde_id if art == "Einnahme" else None,
        lieferant_id=v.lieferant_id if art == "Ausgabe" else None,  # Issue #566
        art=art,
        brutto_betrag=brutto,
        netto_betrag=netto,
        ust_satz=ust_satz_effektiv,
        ust_betrag=ust_betrag,
        vorsteuer_betrag=vorsteuer,
        vorsteuerabzug=vorsteuerabzug_flag,
        konto_skr03=konto_skr03,
        konto_skr04=konto_skr04,
        konto_ust_skr03=konto_ust_skr03 if ust_satz_effektiv > 0 else None,
        konto_ust_skr04=konto_ust_skr04 if ust_satz_effektiv > 0 else None,
        steuerbefreiung_grund="§19 UStG" if ist_kleinunternehmer else "Privatbuchung" if ist_privat else None,
        buchungsvorlage_id=v.id,
        beleg_id=beleg_id,
        immutable=True,
    )
    eintrag.signatur = signatur_journaleintrag(eintrag)
    db.add(eintrag)
    # Issue #617: Voreinstellung der Kategorie (z. B. 30 % Bewirtung nicht abziehbar) gilt auch hier,
    # wie im Buchungsformular - ohne eigenes Feld in der Vorlage. Muss vor dem ersten flush laufen.
    if kat is not None and art == "Ausgabe":
        aufteilung_abspalten(db, eintrag, kat.aufteilung_prozent, kat.aufteilung_kategorie_id)
    db.flush()
    from database.models import JournalAnhang
    for bid in beleg_ids:
        db.add(JournalAnhang(journal_id=eintrag.id, beleg_id=bid))

    v.letzte_buchung = heute
    v.erstellte_buchungen = (v.erstellte_buchungen or 0) + 1
    v.naechstes_datum = _vorruecken(v.naechstes_datum, v.intervall)

    db.commit()
    db.refresh(eintrag)
    from api.schemas import JournalEintragResponse
    resp = JournalEintragResponse.from_orm_with_kunde(eintrag)
    resp.hinweis = hinweis_freie_ig_buchung(eintrag)  # Issue #497
    return resp


# ---------------------------------------------------------------------------
# Vertragsdokument (Beleg) an Vorlage hängen
# ---------------------------------------------------------------------------

@router.post("/{vorlage_id}/beleg", status_code=201)
async def upload_beleg(vorlage_id: int, datei: UploadFile = File(...), db: Session = Depends(get_db)):
    import hashlib, uuid as _uuid
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    if datei.content_type not in ERLAUBTE_MIME_TYPES:
        raise HTTPException(422, "Nur PDF, JPG und PNG erlaubt")

    inhalt = await datei.read()
    sha = hashlib.sha256(inhalt).hexdigest()
    ext = Path(datei.filename).suffix.lower() if datei.filename else ".pdf"
    dateiname = f"{_uuid.uuid4().hex}{ext}"
    BELEG_DIR.mkdir(parents=True, exist_ok=True)
    (BELEG_DIR / dateiname).write_bytes(inhalt)

    if v.beleg_id:
        alter = db.query(Beleg).filter(Beleg.id == v.beleg_id).first()
        if alter:
            try:
                (BELEG_DIR / alter.dateiname).unlink(missing_ok=True)
            except Exception:
                pass
            db.delete(alter)
            db.flush()

    beleg = Beleg(
        dateiname=dateiname,
        original_name=datei.filename or dateiname,
        mime_type=datei.content_type,
        dateigroesse=len(inhalt),
        sha256=sha,
    )
    db.add(beleg)
    db.flush()
    v.beleg_id = beleg.id
    db.commit()
    return {"id": beleg.id, "original_name": beleg.original_name}


@router.post("/{vorlage_id}/erledigt", response_model=BuchungsvorlageResponse)
def vorlage_erledigt(vorlage_id: int, db: Session = Depends(get_db)):
    """Rückt naechstes_datum vor – beleg-Modus: Eingangsrechnung wurde verarbeitet."""
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden")
    v.letzte_buchung = date.today()
    v.erstellte_buchungen = (v.erstellte_buchungen or 0) + 1
    v.naechstes_datum = _vorruecken(v.naechstes_datum, v.intervall)
    db.commit()
    db.refresh(v)
    return _to_response(v)


@router.delete("/{vorlage_id}/beleg", status_code=204)
def loesche_beleg(vorlage_id: int, db: Session = Depends(get_db)):
    v = db.query(Buchungsvorlage).filter(Buchungsvorlage.id == vorlage_id).first()
    if not v or not v.beleg_id:
        raise HTTPException(404, "Kein Beleg vorhanden")
    beleg = db.query(Beleg).filter(Beleg.id == v.beleg_id).first()
    if beleg:
        try:
            (BELEG_DIR / beleg.dateiname).unlink(missing_ok=True)
        except Exception:
            pass
        v.beleg_id = None
        db.delete(beleg)
    db.commit()
