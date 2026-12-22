"""
Wiederkehrende Ausgangsrechnungen (Abo-Vorlagen).

Beim App-Start prüft _pruefen_intern() ob fällige Vorlagen existieren und
legt automatisch Rechnungs-Entwürfe an. Preisabgleich: hat eine Position
eine artikel_id, wird vk_netto aus dem Artikelstamm geholt; weicht der
gespeicherte Preis ab, bekommt der Entwurf den aktuellen Preis und die
Abweichung wird als Preisaenderung zurückgegeben.
"""

import calendar
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import (
    Artikel,
    Beleg,
    Nummernkreis,
    Rechnung,
    Rechnungsposition,
    Rechnungsvorlage,
    Unternehmen,
)
from api.rechnungen import APP_DATA_DIR, BELEG_DIR, ERLAUBTE_MIME_TYPES
from api.nummernkreise import naechste_nummer

router = APIRouter(prefix="/api/wiederkehrend", tags=["Wiederkehrend"])

Q = Decimal("0.01")
Q4 = Decimal("0.0001")  # Issue #710: Einzelpreise wie in Rechnungen (#332) mit 4 Nachkommastellen
EINGABEMODI = {"netto", "brutto"}
INTERVALLE = {"taeglich", "woechentlich", "alle4wochen", "monatlich", "quartalsweise", "jaehrlich"}


# ---------------------------------------------------------------------------
# Pydantic-Schemas
# ---------------------------------------------------------------------------

class VorlagePosition(BaseModel):
    beschreibung: str
    menge: str = "1.000"
    einheit: str = "Stück"
    netto: str
    ust_satz: str = "0.00"
    artikel_id: Optional[int] = None
    kategorie_id: Optional[int] = None


class VorlageCreate(BaseModel):
    bezeichnung: str
    intervall: str
    naechstes_datum: date
    aktiv: bool = True
    kunde_id: Optional[int] = None
    zahlungsziel_tage: Optional[int] = None
    notizen: Optional[str] = None
    positionen: list[VorlagePosition] = []
    auftrag_id: Optional[int] = None
    eingabemodus: str = "netto"


class VorlageUpdate(BaseModel):
    bezeichnung: Optional[str] = None
    intervall: Optional[str] = None
    naechstes_datum: Optional[date] = None
    aktiv: Optional[bool] = None
    beendet: Optional[bool] = None
    kunde_id: Optional[int] = None
    zahlungsziel_tage: Optional[int] = None
    notizen: Optional[str] = None
    positionen: Optional[list[VorlagePosition]] = None
    auftrag_id: Optional[int] = None
    eingabemodus: Optional[str] = None


class Preisaenderung(BaseModel):
    beschreibung: str
    artikel_id: int
    preis_vorlage: str
    preis_aktuell: str


class EntwurfErgebnis(BaseModel):
    vorlage_id: int
    vorlage_bezeichnung: str
    rechnung_id: int
    rechnungsnummer: str | None  # Issue #465: Entwurf ohne Nummer
    preisaenderungen: list[Preisaenderung]


class VorlageRechnungKompakt(BaseModel):
    id: int
    rechnungsnummer: str | None
    datum: str
    brutto_gesamt: str
    zahlungsstatus: str | None
    ist_entwurf: bool
    kunde_name: str | None

    model_config = ConfigDict(from_attributes=True)


class VorlageResponse(BaseModel):
    id: int
    bezeichnung: str
    intervall: str
    naechstes_datum: date
    aktiv: bool
    beendet: bool
    kunde_id: Optional[int]
    kunde_name: Optional[str]
    zahlungsziel_tage: Optional[int]
    notizen: Optional[str]
    positionen: list[VorlagePosition]
    eingabemodus: str
    letzte_erstellung: Optional[date]
    erstellte_rechnungen: int
    erstellt_am: datetime
    auftrag_id: Optional[int]
    auftrag_nr: Optional[str]
    beleg_id: Optional[int]
    beleg_name: Optional[str]


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _naechstes_datum(von: date, intervall: str) -> date:
    """Rückt naechstes_datum um ein Intervall vor (ohne dateutil-Abhängigkeit)."""
    if intervall == "taeglich":
        return von + timedelta(days=1)
    if intervall == "woechentlich":
        return von + timedelta(days=7)
    if intervall == "alle4wochen":
        return von + timedelta(days=28)
    if intervall in ("monatlich", "quartalsweise"):
        monate = 1 if intervall == "monatlich" else 3
        total = von.month + monate
        jahr = von.year + (total - 1) // 12
        monat = ((total - 1) % 12) + 1
        tag = min(von.day, calendar.monthrange(jahr, monat)[1])
        return date(jahr, monat, tag)
    elif intervall == "jaehrlich":
        try:
            return von.replace(year=von.year + 1)
        except ValueError:  # 29. Feb im Nicht-Schaltjahr
            return date(von.year + 1, 2, 28)
    return von


def _naechste_rechnungsnr(datum: date, db: Session) -> str:
    """Nummer für eine aus einer Wiederkehrenden Vorlage erzeugte Ausgangsrechnung.

    Nutzt standardmäßig denselben Nummernkreis wie normale Ausgangsrechnungen
    (rechnung_ausgang) - ein eigener Kreis (rechnung_wiederkehrend) wird nur verwendet, wenn
    er in den Nummernkreis-Einstellungen aktiv geschaltet wurde (Issue #399, Wunsch 2: eigene
    Nummernserie für wiederkehrende Rechnungen, ohne die normale Rechnungsfolge zu stören).
    Kein hartcodierter "RE-"-Präfix mehr - das am jeweiligen Nummernkreis hinterlegte Format
    bestimmt die Nummer vollständig (Issue #399, Wunsch 1)."""
    eigener_kreis_aktiv = db.query(Nummernkreis).filter(
        Nummernkreis.typ == "rechnung_wiederkehrend", Nummernkreis.aktiv == True,  # noqa: E712
    ).first() is not None
    typ = "rechnung_wiederkehrend" if eigener_kreis_aktiv else "rechnung_ausgang"
    nr = naechste_nummer(typ, db, datum)
    if nr:
        return nr
    count = db.query(Rechnung).filter(Rechnung.typ == "ausgang").count()
    return f"{str(datum.year)[-2:]}{count + 1:04d}"


def _kunde_name(vorlage: Rechnungsvorlage) -> Optional[str]:
    if not vorlage.kunde:
        return None
    teile = []
    if vorlage.kunde.firmenname:
        teile.append(vorlage.kunde.firmenname)
    if vorlage.kunde.vorname or vorlage.kunde.nachname:
        teile.append(f"{vorlage.kunde.vorname or ''} {vorlage.kunde.nachname or ''}".strip())
    return ", ".join(t for t in teile if t) or None


def _to_response(v: Rechnungsvorlage, db: Session) -> VorlageResponse:
    positionen = [VorlagePosition(**p) for p in json.loads(v.positionen_json or "[]")]
    # Live gezählt statt aus v.erstellte_rechnungen gelesen (Community-Issue #370): der
    # gespeicherte Zähler wurde bei jedem Entwurf hochgezählt, aber nie wieder runter, wenn
    # der Entwurf ohne Finalisierung wieder gelöscht wurde - "3× erstellt" blieb bestehen,
    # obwohl real keine einzige Rechnung mehr existierte. Eine Live-Zählung der tatsächlich
    # noch vorhandenen Rechnungen (Entwurf oder final) korrigiert sich dadurch von selbst.
    anzahl_rechnungen = db.query(Rechnung).filter(Rechnung.vorlage_id == v.id).count()
    return VorlageResponse(
        id=v.id,
        bezeichnung=v.bezeichnung,
        intervall=v.intervall,
        naechstes_datum=v.naechstes_datum,
        aktiv=v.aktiv,
        beendet=bool(v.beendet),
        kunde_id=v.kunde_id,
        kunde_name=_kunde_name(v),
        zahlungsziel_tage=v.zahlungsziel_tage,
        notizen=v.notizen,
        positionen=positionen,
        eingabemodus=v.eingabemodus or "netto",
        letzte_erstellung=v.letzte_erstellung,
        erstellte_rechnungen=anzahl_rechnungen,
        erstellt_am=v.erstellt_am,
        auftrag_id=v.auftrag_id,
        auftrag_nr=v.auftrag.rechnungsnummer if v.auftrag else None,
        beleg_id=v.beleg_id,
        beleg_name=v.beleg.original_name if v.beleg else None,
    )


def _pruefe_eingabemodus(modus: str) -> str:
    if modus not in EINGABEMODI:
        raise HTTPException(400, "eingabemodus muss netto oder brutto sein.")
    return modus


def _artikelpreis(art: Artikel, eingabemodus: str) -> Decimal:
    """Issue #710: Preis des Artikels in der Bedeutung der Vorlage (netto/brutto), ungerundet
    auf den Cent - sonst wird aus 285,00 € brutto über 239,50 € netto ein Entwurf über 285,01 €."""
    preis = art.vk_brutto if eingabemodus == "brutto" else art.vk_netto
    return Decimal(str(preis or 0)).quantize(Q4, ROUND_HALF_UP)


def _set_auftrag_laufend(auftrag: Rechnung) -> None:
    """Setzt Auftrag-Status auf 'laufend' wenn noch nicht abgeschlossen/storniert."""
    if auftrag.auftrag_status not in ("abgeschlossen", "storniert"):
        auftrag.auftrag_status = "laufend"


def _revert_auftrag_status(auftrag_id: int, db: Session, ziel_status: str = "in_bearbeitung") -> None:
    """Setzt Auftrag-Status zurück wenn keine aktiven Vorlagen mehr existieren."""
    hat_aktive = db.query(Rechnungsvorlage).filter(
        Rechnungsvorlage.auftrag_id == auftrag_id,
        Rechnungsvorlage.aktiv == True,  # noqa: E712
    ).first()
    if hat_aktive:
        return
    auftrag = db.query(Rechnung).filter(Rechnung.id == auftrag_id).first()
    if auftrag and auftrag.auftrag_status == "laufend":
        auftrag.auftrag_status = ziel_status


def _erstelle_entwurf(vorlage: Rechnungsvorlage, db: Session) -> tuple[int, str, list[dict]]:
    """Erstellt EINEN Rechnungs-Entwurf aus der Vorlage - bündelt dabei alle fälligen, noch
    nicht abgerechneten Perioden in dieser einen Rechnung (Issue #432-Folgefund: war die App
    länger nicht offen, soll nicht jede verpasste Periode einen eigenen Entwurf über mehrere
    künftige App-Starts verteilt nachholen, sondern eine einzige Sammelrechnung entstehen).
    Jede Periode trägt die Positionen der Vorlage einmal; ab der zweiten Periode wird der
    jeweilige Zeitraum an die Beschreibung angehängt, damit nachvollziehbar bleibt wofür
    abgerechnet wird. vorlage.naechstes_datum wird dabei komplett bis zur nächsten
    ZUKÜNFTIGEN Periode vorgerückt (nicht nur um einen Schritt) - der Aufrufer muss es danach
    nicht mehr selbst anpassen. Gibt (id, nummer, preisaenderungen) zurück."""
    unt = db.query(Unternehmen).first()
    ist_kleinunternehmer = unt.ist_kleinunternehmer if unt else False
    zt = vorlage.zahlungsziel_tage
    if zt is None:  # Issue #633: dann das Zahlungsziel des Kunden, sonst der Standard
        from .rechnungen import kunden_zahlungsziel
        zt = kunden_zahlungsziel(db, vorlage.kunde_id)
    if zt is None and unt:
        zt = int(getattr(unt, "standard_zahlungsziel", 14) or 14)

    # Alle fälligen Perioden sammeln. "jetzt erstellen" kann auch vorzeitig ausgelöst werden
    # (naechstes_datum liegt dann noch in der Zukunft) - in dem Fall trotzdem genau eine
    # (die kommende) Periode abrechnen statt gar keine.
    heute = date.today()
    perioden: list[date] = []
    d = vorlage.naechstes_datum
    while d <= heute:
        perioden.append(d)
        d = _naechstes_datum(d, vorlage.intervall)
    if not perioden:
        perioden = [vorlage.naechstes_datum]
        d = _naechstes_datum(vorlage.naechstes_datum, vorlage.intervall)
    vorlage.naechstes_datum = d
    mehrere_perioden = len(perioden) > 1

    # Issue #432: Rechnungsdatum ist das tatsächliche Ausstellungsdatum (§14 Abs. 4 UStG), nicht
    # einer der (ggf. vergangenen) Periodentermine - die erscheinen stattdessen je Position als
    # Periodenhinweis, sobald mehrere Perioden gebündelt werden.
    rechnungsdatum = heute
    rechnungsnummer = None  # Issue #465/#551: Nummer (ggf. eigener Kreis) erst beim Finalisieren

    rechnung = Rechnung(
        typ="ausgang",
        rechnungsnummer=rechnungsnummer,
        datum=rechnungsdatum,
        faellig_am=rechnungsdatum + timedelta(days=zt) if zt else None,
        kunde_id=vorlage.kunde_id,
        notizen=vorlage.notizen,
        ist_entwurf=True,
        dokument_typ="Rechnung",
        bezahlt=False,
        bezahlt_betrag=Decimal("0.00"),
        zahlungsstatus="offen",
        netto_gesamt=Decimal("0.00"),
        ust_gesamt=Decimal("0.00"),
        brutto_gesamt=Decimal("0.00"),
        vorlage_id=vorlage.id,
        eingabemodus=vorlage.eingabemodus or "netto",  # Issue #710
    )
    db.add(rechnung)
    db.flush()

    from .rechnungen import artikel_kategorie_vorgabe
    positionen_raw: list[dict] = json.loads(vorlage.positionen_json or "[]")
    preisaenderungen: list[dict] = []
    gemeldete_artikel: set[int] = set()
    pos_nr = 0

    for periode in perioden:
        for p in positionen_raw:
            pos_nr += 1
            # Einzelpreis in der Bedeutung von vorlage.eingabemodus, 4 Nachkommastellen (Issue #710)
            netto = Decimal(str(p.get("netto", "0"))).quantize(Q4, ROUND_HALF_UP)
            ust_satz = Decimal(str(p.get("ust_satz", "0")))
            artikel_id = p.get("artikel_id")
            beschreibung = p.get("beschreibung", "")

            # Preisabgleich mit aktuellem Artikelstamm - Hinweis nur einmal je Artikel melden,
            # nicht einmal pro gebündelter Periode.
            if artikel_id:
                art = db.query(Artikel).filter(Artikel.id == artikel_id).first()
                aktuell = _artikelpreis(art, vorlage.eingabemodus or "netto") if art else None
                # Abweichung erst ab einem Cent melden: Altvorlagen speichern den Preis mit
                # anderer Genauigkeit (ungerundet bzw. auf den Cent)
                if art and abs(aktuell - netto) >= Q:
                    if artikel_id not in gemeldete_artikel:
                        preisaenderungen.append({
                            "beschreibung": beschreibung,
                            "artikel_id": artikel_id,
                            "preis_vorlage": str(netto),
                            "preis_aktuell": str(aktuell),
                        })
                        gemeldete_artikel.add(artikel_id)
                    netto = aktuell
                    ust_satz = art.steuersatz
                elif art:
                    netto = aktuell  # gleicher Preis, aber exakt wie im Artikelstamm

            if ist_kleinunternehmer:
                ust_satz = Decimal("0")

            menge = Decimal(str(p.get("menge", "1"))).quantize(Decimal("0.001"), ROUND_HALF_UP)
            if mehrere_perioden:
                beschreibung = f"{beschreibung} (Periode {periode.strftime('%d.%m.%Y')})"
            pos = Rechnungsposition(
                rechnung_id=rechnung.id,
                artikel_id=artikel_id,
                kategorie_id=p.get("kategorie_id"),
                position_nr=pos_nr,
                beschreibung=beschreibung,
                menge=menge,
                einheit=p.get("einheit", "Stück"),
                netto=netto,
                ust_satz=ust_satz,
                ust_betrag=Decimal("0.00"),
                brutto=Decimal("0.00"),
            )
            pos.kategorie_id = artikel_kategorie_vorgabe(db, rechnung, pos)  # Issue #678
            db.add(pos)

    # Issue #492: steuerfrei nach § 4 UStG, wenn Befreiungsgrund in den Stammdaten und alle
    # erzeugten Positionen 0 % tragen (gleiche Regel wie bei Umwandlungen)
    from .rechnungen import _neu_berechnen, steuerfrei_4_vorgabe
    db.flush()
    db.refresh(rechnung)
    rechnung.steuerfrei_4 = steuerfrei_4_vorgabe(db, False, rechnung.positionen)
    # Issue #634: Positionswerte und Summen über die gemeinsame Berechnung (#332) - ust_betrag/brutto
    # der Position sind die Positionssumme (Menge × Einzelpreis), nicht der Stückpreis. Vorher
    # rechnete der Generator selbst je Stück; die E-Rechnung zeigte dadurch 1,10 € statt 13,20 €.
    _neu_berechnen(rechnung, db)
    db.commit()
    db.refresh(rechnung)
    return rechnung.id, rechnungsnummer, preisaenderungen


def pruefen_intern(db: Session) -> list[dict]:
    """
    Prüft alle aktiven Vorlagen und erstellt fällige Entwürfe.
    Wird beim App-Start aus main.py aufgerufen.
    Gibt Liste der erstellten Ergebnisse zurück.
    """
    heute = date.today()
    vorlagen = (
        db.query(Rechnungsvorlage)
        .filter(
            Rechnungsvorlage.aktiv == True,  # noqa: E712
            Rechnungsvorlage.beendet == False,  # noqa: E712
            Rechnungsvorlage.naechstes_datum <= heute,
        )
        .all()
    )
    ergebnisse = []
    for v in vorlagen:
        rid, rnr, pa = _erstelle_entwurf(v, db)  # rückt v.naechstes_datum bereits selbst vor
        v.letzte_erstellung = heute
        db.commit()
        ergebnisse.append({
            "vorlage_id": v.id,
            "vorlage_bezeichnung": v.bezeichnung,
            "rechnung_id": rid,
            "rechnungsnummer": rnr,
            "preisaenderungen": pa,
        })
    return ergebnisse


# ---------------------------------------------------------------------------
# CRUD-Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=list[VorlageResponse])
def liste_vorlagen(db: Session = Depends(get_db)):
    vorlagen = db.query(Rechnungsvorlage).order_by(Rechnungsvorlage.bezeichnung).all()
    return [_to_response(v, db) for v in vorlagen]


@router.post("", response_model=VorlageResponse, status_code=201)
def erstelle_vorlage(data: VorlageCreate, db: Session = Depends(get_db)):
    if data.intervall not in INTERVALLE:
        raise HTTPException(400, f"intervall muss einer von {sorted(INTERVALLE)} sein.")
    if data.auftrag_id:
        auftrag = db.query(Rechnung).filter(Rechnung.id == data.auftrag_id).first()
        if not auftrag or auftrag.dokument_typ != "Auftrag":
            raise HTTPException(404, "Auftrag nicht gefunden.")
    v = Rechnungsvorlage(
        bezeichnung=data.bezeichnung,
        intervall=data.intervall,
        naechstes_datum=data.naechstes_datum,
        aktiv=data.aktiv,
        kunde_id=data.kunde_id,
        zahlungsziel_tage=data.zahlungsziel_tage,
        notizen=data.notizen,
        positionen_json=json.dumps([p.model_dump() for p in data.positionen], default=str),
        auftrag_id=data.auftrag_id,
        eingabemodus=_pruefe_eingabemodus(data.eingabemodus),
    )
    db.add(v)
    db.flush()
    if data.auftrag_id and data.aktiv:
        _set_auftrag_laufend(auftrag)
    db.commit()
    db.refresh(v)
    return _to_response(v, db)


@router.get("/{vorlage_id}", response_model=VorlageResponse)
def get_vorlage(vorlage_id: int, db: Session = Depends(get_db)):
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    return _to_response(v, db)


@router.put("/{vorlage_id}", response_model=VorlageResponse)
def aktualisiere_vorlage(vorlage_id: int, data: VorlageUpdate, db: Session = Depends(get_db)):
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    if data.bezeichnung is not None:
        v.bezeichnung = data.bezeichnung
    if data.intervall is not None:
        if data.intervall not in INTERVALLE:
            raise HTTPException(400, f"intervall muss einer von {sorted(INTERVALLE)} sein.")
        v.intervall = data.intervall
    if data.naechstes_datum is not None:
        v.naechstes_datum = data.naechstes_datum
    alter_auftrag_id = v.auftrag_id
    if data.aktiv is not None:
        war_aktiv = v.aktiv
        v.aktiv = data.aktiv
        if war_aktiv and not data.aktiv and v.auftrag_id:
            db.flush()
            _revert_auftrag_status(v.auftrag_id, db)
        elif not war_aktiv and data.aktiv and v.auftrag_id:
            auftrag = db.query(Rechnung).filter(Rechnung.id == v.auftrag_id).first()
            if auftrag:
                _set_auftrag_laufend(auftrag)
    if data.kunde_id is not None:
        v.kunde_id = data.kunde_id
    if data.zahlungsziel_tage is not None:
        v.zahlungsziel_tage = data.zahlungsziel_tage
    if data.notizen is not None:
        v.notizen = data.notizen
    if data.positionen is not None:
        v.positionen_json = json.dumps([p.model_dump() for p in data.positionen], default=str)
    if data.eingabemodus is not None:
        v.eingabemodus = _pruefe_eingabemodus(data.eingabemodus)
    if data.auftrag_id is not None:
        if data.auftrag_id != v.auftrag_id:
            # Alten Auftrag-Status ggf. zurücksetzen
            if alter_auftrag_id:
                db.flush()
                _revert_auftrag_status(alter_auftrag_id, db)
            if data.auftrag_id > 0:
                neuer_auftrag = db.query(Rechnung).filter(Rechnung.id == data.auftrag_id).first()
                if not neuer_auftrag or neuer_auftrag.dokument_typ != "Auftrag":
                    raise HTTPException(404, "Auftrag nicht gefunden.")
                v.auftrag_id = data.auftrag_id
                if v.aktiv:
                    _set_auftrag_laufend(neuer_auftrag)
            else:
                v.auftrag_id = None
    db.commit()
    db.refresh(v)
    return _to_response(v, db)


@router.post("/{vorlage_id}/beenden", response_model=VorlageResponse)
def beende_vorlage(vorlage_id: int, db: Session = Depends(get_db)):
    """Vorlage dauerhaft beenden: aktiv=False, beendet=True. Auftrag → abgeschlossen."""
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    auftrag_id = v.auftrag_id
    v.aktiv = False
    v.beendet = True
    db.flush()  # aktiv=False muss in DB sichtbar sein bevor _revert_auftrag_status abfragt
    if auftrag_id:
        _revert_auftrag_status(auftrag_id, db, ziel_status="abgeschlossen")
    db.commit()
    db.refresh(v)
    return _to_response(v, db)


@router.delete("/{vorlage_id}", status_code=204)
def loesche_vorlage(vorlage_id: int, db: Session = Depends(get_db)):
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    if db.query(Rechnung).filter(Rechnung.vorlage_id == vorlage_id).count() > 0:
        raise HTTPException(409, "Vorlage hat bereits Rechnungen – bitte 'Beenden' statt Löschen verwenden.")
    if v.auftrag_id:
        raise HTTPException(409, "Vorlage ist mit einem Auftrag verknüpft – bitte 'Beenden' statt Löschen verwenden.")
    if v.beleg_id:
        raise HTTPException(409, "Vorlage hat ein Vertragsdokument – bitte zuerst das Dokument entfernen.")
    db.delete(v)
    db.commit()


@router.get("/{vorlage_id}/rechnungen", response_model=list[VorlageRechnungKompakt])
def get_vorlage_rechnungen(vorlage_id: int, db: Session = Depends(get_db)):
    """Alle Rechnungen die aus dieser Vorlage erstellt wurden."""
    from database.models import Kunde
    rows = (
        db.query(Rechnung, Kunde)
        .outerjoin(Kunde, Rechnung.kunde_id == Kunde.id)
        .filter(Rechnung.vorlage_id == vorlage_id)
        .order_by(Rechnung.datum.desc())
        .all()
    )
    result = []
    for re, k in rows:
        name = None
        if k:
            name = k.firmenname or " ".join(filter(None, [k.vorname, k.nachname])) or None
        result.append(VorlageRechnungKompakt(
            id=re.id,
            rechnungsnummer=re.rechnungsnummer,
            datum=str(re.datum),
            brutto_gesamt=str(re.brutto_gesamt or "0.00"),
            zahlungsstatus=re.zahlungsstatus,
            ist_entwurf=bool(re.ist_entwurf),
            kunde_name=name,
        ))
    return result


@router.post("/pruefen", response_model=list[EntwurfErgebnis])
def pruefen(db: Session = Depends(get_db)):
    """Erstellt Entwürfe für alle fälligen Vorlagen. Frontend ruft das beim Start auf."""
    ergebnisse = pruefen_intern(db)
    return [
        EntwurfErgebnis(
            vorlage_id=e["vorlage_id"],
            vorlage_bezeichnung=e["vorlage_bezeichnung"],
            rechnung_id=e["rechnung_id"],
            rechnungsnummer=e["rechnungsnummer"],
            preisaenderungen=[Preisaenderung(**p) for p in e["preisaenderungen"]],
        )
        for e in ergebnisse
    ]


@router.post("/{vorlage_id}/jetzt", response_model=EntwurfErgebnis)
def entwurf_jetzt(vorlage_id: int, db: Session = Depends(get_db)):
    """Erstellt sofort einen Entwurf aus der Vorlage (manuell, ohne Datumscheck)."""
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    rid, rnr, pa = _erstelle_entwurf(v, db)  # rückt v.naechstes_datum bereits selbst vor
    v.letzte_erstellung = date.today()
    db.commit()
    return EntwurfErgebnis(
        vorlage_id=v.id,
        vorlage_bezeichnung=v.bezeichnung,
        rechnung_id=rid,
        rechnungsnummer=rnr,
        preisaenderungen=[Preisaenderung(**p) for p in pa],
    )


@router.post("/{vorlage_id}/preise-sync", response_model=VorlageResponse)
def preise_synchronisieren(vorlage_id: int, db: Session = Depends(get_db)):
    """Aktualisiert alle Artikel-Preise in der Vorlage auf die aktuellen Artikelpreise
    (je nach eingabemodus vk_netto oder vk_brutto)."""
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    positionen: list[dict] = json.loads(v.positionen_json or "[]")
    for p in positionen:
        if p.get("artikel_id"):
            art = db.query(Artikel).filter(Artikel.id == p["artikel_id"]).first()
            if art:
                p["netto"] = str(_artikelpreis(art, v.eingabemodus or "netto"))
                p["ust_satz"] = str(art.steuersatz)
    v.positionen_json = json.dumps(positionen, default=str)
    db.commit()
    db.refresh(v)
    return _to_response(v, db)


@router.post("/{vorlage_id}/vertrag", response_model=VorlageResponse)
async def upload_vertrag(vorlage_id: int, datei: UploadFile = File(...), db: Session = Depends(get_db)):
    """Vertrag-PDF an eine Vorlage hängen (ersetzt vorherigen Vertrag)."""
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    mime = datei.content_type or ""
    if mime not in ERLAUBTE_MIME_TYPES:
        raise HTTPException(422, f"Dateityp '{mime}' nicht erlaubt. Erlaubt: PDF, JPEG, PNG, TIFF.")
    inhalt = await datei.read()
    sha256 = hashlib.sha256(inhalt).hexdigest()
    jetzt = datetime.now()
    ziel_dir = BELEG_DIR / str(jetzt.year) / jetzt.strftime("%m")
    ziel_dir.mkdir(parents=True, exist_ok=True)
    original = Path(datei.filename or "vertrag")
    stem = original.stem[:50]
    suffix = original.suffix.lower() or ".bin"
    dateiname_lokal = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    rel_pfad = f"belege/{jetzt.year}/{jetzt.strftime('%m')}/{dateiname_lokal}"
    (ziel_dir / dateiname_lokal).write_bytes(inhalt)
    if v.beleg_id:
        alter_beleg = db.query(Beleg).filter(Beleg.id == v.beleg_id).first()
        if alter_beleg:
            alter_pfad = APP_DATA_DIR / "uploads" / alter_beleg.dateiname
            if alter_pfad.exists():
                alter_pfad.unlink()
            db.delete(alter_beleg)
    beleg = Beleg(
        dateiname=rel_pfad,
        original_name=datei.filename or "vertrag",
        mime_type=mime,
        dateigroesse=len(inhalt),
        sha256=sha256,
    )
    db.add(beleg)
    db.flush()
    v.beleg_id = beleg.id
    db.commit()
    db.refresh(v)
    return _to_response(v, db)


@router.delete("/{vorlage_id}/vertrag", response_model=VorlageResponse)
def loesche_vertrag(vorlage_id: int, db: Session = Depends(get_db)):
    """Vertrag-PDF von Vorlage entfernen."""
    v = db.query(Rechnungsvorlage).filter(Rechnungsvorlage.id == vorlage_id).first()
    if not v:
        raise HTTPException(404, "Vorlage nicht gefunden.")
    if v.beleg_id:
        beleg = db.query(Beleg).filter(Beleg.id == v.beleg_id).first()
        if beleg:
            pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
            if pfad.exists():
                pfad.unlink()
            db.delete(beleg)
        v.beleg_id = None
    db.commit()
    db.refresh(v)
    return _to_response(v, db)
