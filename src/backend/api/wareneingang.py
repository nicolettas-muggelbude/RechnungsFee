"""Wareneingang – Eingangslieferscheine des Lieferanten mit Teillieferungen.

Der bestehende Lieferschein (rechnungen.dokument_typ = 'Lieferschein') ist der Ausgang zum
Kunden und bleibt unangetastet. Hier geht es um die Gegenrichtung: die Sollmenge laut
Lieferantenpapier, jede Ankunft als eigene, unveränderliche Anlieferung, und der offene Rest,
der bis zur letzten Teillieferung sichtbar bleibt. Jede Anlieferung bucht den Lagerzugang
sofort – nicht erst die Eingangsrechnung.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import (
    Artikel, Lagerbewegung, Lieferant, Rechnung, Rechnungsposition, WareneingangAnlieferung,
    WareneingangAnlieferungPosition, WareneingangLieferschein, WareneingangPosition,
)
from utils.lager import bestand_aendern
from .nummernkreise import naechste_nummer
from .schemas_wareneingang import (
    AnlieferungCreate, AnlieferungPositionResponse, AnlieferungResponse, EingangsrechnungKurz,
    OffenePositionResponse, RechnungPositionUebernahme, StornoCreate,
    WareneingangLieferscheinCreate, WareneingangLieferscheinResponse,
    WareneingangLieferscheinUpdate, WareneingangPositionResponse,
)

router = APIRouter(prefix="/api/wareneingang", tags=["Wareneingang"])

STATUS_OFFEN = "offen"
STATUS_TEILGELIEFERT = "teilgeliefert"
STATUS_VOLLSTAENDIG = "vollstaendig"


# ── Berechnungen ──────────────────────────────────────────────────────────────

def _geliefert_je_position(lieferschein_id: int, db: Session) -> dict[int, Decimal]:
    """Summe der angekommenen Mengen je Sollposition – stornierte Anlieferungen zählen nicht."""
    zeilen = (
        db.query(
            WareneingangAnlieferungPosition.wareneingang_position_id,
            func.sum(WareneingangAnlieferungPosition.menge),
        )
        .join(WareneingangAnlieferung,
              WareneingangAnlieferung.id == WareneingangAnlieferungPosition.anlieferung_id)
        .filter(
            WareneingangAnlieferung.lieferschein_id == lieferschein_id,
            WareneingangAnlieferung.storniert == False,  # noqa: E712 - SQLAlchemy-Vergleich
        )
        .group_by(WareneingangAnlieferungPosition.wareneingang_position_id)
        .all()
    )
    return {pos_id: Decimal(menge or 0) for pos_id, menge in zeilen}


def _status_aus(positionen: list[WareneingangPosition],
                geliefert: dict[int, Decimal]) -> tuple[str, bool]:
    """(Status, überliefert) aus Soll- und Istmengen. Offen bleibt offen, auch bei 0 Positionen."""
    if not positionen:
        return STATUS_OFFEN, False
    ist = {p.id: geliefert.get(p.id, Decimal("0")) for p in positionen}
    ueberliefert = any(ist[p.id] > p.menge_soll for p in positionen)
    if all(ist[p.id] >= p.menge_soll for p in positionen):
        return STATUS_VOLLSTAENDIG, ueberliefert
    if all(ist[p.id] == 0 for p in positionen):
        return STATUS_OFFEN, ueberliefert
    return STATUS_TEILGELIEFERT, ueberliefert


def _status_setzen(lieferschein: WareneingangLieferschein, db: Session) -> None:
    geliefert = _geliefert_je_position(lieferschein.id, db)
    status, ueberliefert = _status_aus(lieferschein.positionen, geliefert)
    lieferschein.status = status
    lieferschein.ueberliefert = ueberliefert


def _naechste_eigene_nummer(db: Session, datum: date) -> Optional[str]:
    """Nummer aus dem Kreis WE-YY####; überspringt bereits vergebene (Rückdatierung)."""
    for _ in range(50):
        nummer = naechste_nummer("wareneingang", db, datum)
        if not nummer:
            return None
        if not db.query(WareneingangLieferschein).filter(
            WareneingangLieferschein.eigene_nummer == nummer
        ).first():
            return nummer
    return None


def _antwort(lieferschein: WareneingangLieferschein, db: Session,
             mit_anlieferungen: bool = True) -> WareneingangLieferscheinResponse:
    geliefert = _geliefert_je_position(lieferschein.id, db)
    positionen = []
    offene_positionen = 0
    offene_menge = Decimal("0")
    for pos in lieferschein.positionen:
        ist = geliefert.get(pos.id, Decimal("0"))
        offen = max(pos.menge_soll - ist, Decimal("0"))
        if offen > 0:
            offene_positionen += 1
            offene_menge += offen
        positionen.append(WareneingangPositionResponse(
            id=pos.id,
            position_nr=pos.position_nr,
            artikel_id=pos.artikel_id,
            artikelnummer=pos.artikel.artikelnummer if pos.artikel else None,
            beschreibung=pos.beschreibung,
            menge_soll=pos.menge_soll,
            einheit=pos.einheit,
            geliefert=ist,
            offen=offen,
            notizen=pos.notizen,
        ))
    anlieferungen = []
    if mit_anlieferungen:
        for anl in lieferschein.anlieferungen:
            anlieferungen.append(AnlieferungResponse(
                id=anl.id,
                ankunftsdatum=anl.ankunftsdatum,
                beleg_id=anl.beleg_id,
                notiz=anl.notiz,
                storniert=anl.storniert,
                storno_grund=anl.storno_grund,
                storno_datum=anl.storno_datum,
                erfasst_am=anl.erfasst_am,
                positionen=[
                    AnlieferungPositionResponse(
                        id=ap.id,
                        wareneingang_position_id=ap.wareneingang_position_id,
                        position_nr=ap.position.position_nr,
                        menge=ap.menge,
                        bemerkung=ap.bemerkung,
                    )
                    for ap in anl.positionen
                ],
            ))
    return WareneingangLieferscheinResponse(
        id=lieferschein.id,
        lieferscheinnummer=lieferschein.lieferscheinnummer,
        eigene_nummer=lieferschein.eigene_nummer,
        lieferant_id=lieferschein.lieferant_id,
        lieferant_name=lieferschein.lieferant.firmenname if lieferschein.lieferant else None,
        datum=lieferschein.datum,
        status=lieferschein.status,
        ueberliefert=lieferschein.ueberliefert,
        beleg_id=lieferschein.beleg_id,
        notizen=lieferschein.notizen,
        erstellt_am=lieferschein.erstellt_am,
        aktualisiert_am=lieferschein.aktualisiert_am,
        positionen=positionen,
        anlieferungen=anlieferungen,
        offene_positionen=offene_positionen,
        offene_menge=offene_menge,
    )


def _lade(db: Session, lieferschein_id: int) -> WareneingangLieferschein:
    lieferschein = db.query(WareneingangLieferschein).filter(
        WareneingangLieferschein.id == lieferschein_id
    ).first()
    if not lieferschein:
        raise HTTPException(status_code=404, detail="Eingangslieferschein nicht gefunden")
    return lieferschein


def _hat_anlieferung(lieferschein_id: int, db: Session) -> bool:
    """Nur wirksame Anlieferungen sperren den Lieferschein. Stornierte zählen nicht –
    sonst bliebe ein Lieferschein nach dem Storno dauerhaft unänderbar."""
    return db.query(WareneingangAnlieferung).filter(
        WareneingangAnlieferung.lieferschein_id == lieferschein_id,
        WareneingangAnlieferung.storniert == False,  # noqa: E712 - SQLAlchemy-Vergleich
    ).first() is not None


def _positionen_aktualisieren(lieferschein: WareneingangLieferschein,
                              positionen, db: Session) -> None:
    """Positionen an Ort und Stelle aktualisieren statt löschen und neu anlegen.

    Ein Rebuild würde die Verweise stornierter Anlieferungspositionen auf ihre Sollposition
    zerstören (FK NOT NULL) – nach einem Storno wäre der Lieferschein sonst nicht mehr
    bearbeitbar. Bestehende Positionen behalten deshalb ihre id.
    """
    vorhanden = {p.position_nr: p for p in lieferschein.positionen}
    neue_nrn = set()
    for index, pos in enumerate(positionen, start=1):
        nr = pos.position_nr or index
        neue_nrn.add(nr)
        artikel = None
        if pos.artikel_id:
            artikel = db.query(Artikel).filter(Artikel.id == pos.artikel_id).first()
            if not artikel:
                raise HTTPException(status_code=404, detail=f"Artikel {pos.artikel_id} nicht gefunden")
        ziel = vorhanden.get(nr)
        if ziel is None:
            lieferschein.positionen.append(WareneingangPosition(
                position_nr=nr,
                artikel_id=pos.artikel_id,
                beschreibung=pos.beschreibung,
                menge_soll=pos.menge_soll,
                einheit=pos.einheit or (artikel.einheit if artikel else "Stück"),
                notizen=pos.notizen,
            ))
        else:
            ziel.artikel_id = pos.artikel_id
            ziel.beschreibung = pos.beschreibung
            ziel.menge_soll = pos.menge_soll
            ziel.einheit = pos.einheit or (artikel.einheit if artikel else "Stück")
            ziel.notizen = pos.notizen

    for nr, pos in vorhanden.items():
        if nr in neue_nrn:
            continue
        if pos.anlieferung_positionen:
            raise HTTPException(
                status_code=409,
                detail=f"Position {nr} wird von einer stornierten Anlieferung referenziert und kann "
                       f"nicht entfernt werden. Ändere stattdessen ihre Menge.",
            )
        lieferschein.positionen.remove(pos)


def _positionen_anlegen(lieferschein: WareneingangLieferschein,
                        positionen, db: Session) -> None:
    """Positionen neu aufbauen; ohne position_nr wird fortlaufend nummeriert."""
    for index, pos in enumerate(positionen, start=1):
        artikel = None
        if pos.artikel_id:
            artikel = db.query(Artikel).filter(Artikel.id == pos.artikel_id).first()
            if not artikel:
                raise HTTPException(status_code=404, detail=f"Artikel {pos.artikel_id} nicht gefunden")
        lieferschein.positionen.append(WareneingangPosition(
            position_nr=pos.position_nr or index,
            artikel_id=pos.artikel_id,
            beschreibung=pos.beschreibung,
            menge_soll=pos.menge_soll,
            einheit=pos.einheit or (artikel.einheit if artikel else "Stück"),
            notizen=pos.notizen,
        ))


# ── Endpunkte ─────────────────────────────────────────────────────────────────

@router.get("/lieferscheine", response_model=list[WareneingangLieferscheinResponse])
def list_lieferscheine(
    status: Annotated[Optional[str], Query(description="offen|teilgeliefert|vollstaendig")] = None,
    lieferant_id: Annotated[Optional[int], Query()] = None,
    q: Annotated[Optional[str], Query(description="Lieferschein- oder Lieferantenname")] = None,
    von: Annotated[Optional[date], Query()] = None,
    bis: Annotated[Optional[date], Query()] = None,
    db: Session = Depends(get_db),
):
    query = db.query(WareneingangLieferschein)
    if status:
        query = query.filter(WareneingangLieferschein.status == status)
    if lieferant_id:
        query = query.filter(WareneingangLieferschein.lieferant_id == lieferant_id)
    if von:
        query = query.filter(WareneingangLieferschein.datum >= von)
    if bis:
        query = query.filter(WareneingangLieferschein.datum <= bis)
    if q:
        like = f"%{q}%"
        query = query.join(Lieferant).filter(
            (WareneingangLieferschein.lieferscheinnummer.ilike(like))
            | (WareneingangLieferschein.eigene_nummer.ilike(like))
            | (Lieferant.firmenname.ilike(like))
        )
    lieferscheine = query.order_by(
        WareneingangLieferschein.datum.desc(), WareneingangLieferschein.id.desc()
    ).all()
    return [_antwort(ls, db, mit_anlieferungen=False) for ls in lieferscheine]


@router.post("/lieferscheine", response_model=WareneingangLieferscheinResponse, status_code=201)
def create_lieferschein(data: WareneingangLieferscheinCreate, db: Session = Depends(get_db)):
    if not db.query(Lieferant).filter(Lieferant.id == data.lieferant_id).first():
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden")
    lieferschein = WareneingangLieferschein(
        lieferscheinnummer=data.lieferscheinnummer,
        eigene_nummer=_naechste_eigene_nummer(db, data.datum),
        lieferant_id=data.lieferant_id,
        datum=data.datum,
        status=STATUS_OFFEN,
        ueberliefert=False,
        beleg_id=data.beleg_id,
        notizen=data.notizen,
    )
    _positionen_anlegen(lieferschein, data.positionen, db)
    db.add(lieferschein)
    db.commit()
    db.refresh(lieferschein)
    return _antwort(lieferschein, db)


@router.get("/offene", response_model=list[OffenePositionResponse])
def offene_positionen(db: Session = Depends(get_db)):
    """Alle noch nicht vollständig angekommenen Positionen – Grundlage fürs Dashboard."""
    lieferscheine = db.query(WareneingangLieferschein).filter(
        WareneingangLieferschein.status != STATUS_VOLLSTAENDIG
    ).order_by(WareneingangLieferschein.datum).all()
    ergebnis = []
    for ls in lieferscheine:
        geliefert = _geliefert_je_position(ls.id, db)
        for pos in ls.positionen:
            ist = geliefert.get(pos.id, Decimal("0"))
            offen = max(pos.menge_soll - ist, Decimal("0"))
            if offen <= 0:
                continue
            ergebnis.append(OffenePositionResponse(
                lieferschein_id=ls.id,
                lieferscheinnummer=ls.lieferscheinnummer,
                eigene_nummer=ls.eigene_nummer,
                lieferant_id=ls.lieferant_id,
                lieferant_name=ls.lieferant.firmenname if ls.lieferant else None,
                datum=ls.datum,
                status=ls.status,
                position_id=pos.id,
                position_nr=pos.position_nr,
                beschreibung=pos.beschreibung,
                einheit=pos.einheit,
                menge_soll=pos.menge_soll,
                geliefert=ist,
                offen=offen,
            ))
    return ergebnis


@router.get("/rechnungen", response_model=list[EingangsrechnungKurz])
def eingangsrechnungen(
    lieferant_id: Annotated[Optional[int], Query(description="nur Rechnungen dieses Lieferanten")] = None,
    q: Annotated[Optional[str], Query(description="Rechnungsnummer oder Lieferantenname")] = None,
    db: Session = Depends(get_db),
):
    """Eingangsrechnungen als Quelle für die Positionsübernahme.

    lieferant_id ist bewusst optional: in Bestandsdaten ist der Lieferant oft nicht gesetzt,
    dann soll die Rechnung trotzdem wählbar bleiben.
    """
    query = (
        db.query(Rechnung)
        .filter(
            Rechnung.typ == "eingang",
            Rechnung.storniert == False,  # noqa: E712 - SQLAlchemy-Vergleich
            Rechnung.ist_entwurf == False,  # noqa: E712
        )
    )
    if lieferant_id:
        query = query.filter(Rechnung.lieferant_id == lieferant_id)
    if q:
        like = f"%{q}%"
        query = query.outerjoin(Lieferant, Lieferant.id == Rechnung.lieferant_id).filter(
            (Rechnung.rechnungsnummer.ilike(like))
            | (Rechnung.externe_belegnr.ilike(like))
            | (Lieferant.firmenname.ilike(like))
        )
    rechnungen = query.order_by(Rechnung.datum.desc(), Rechnung.id.desc()).all()
    anzahl = dict(
        db.query(Rechnungsposition.rechnung_id, func.count(Rechnungsposition.id))
        .filter(Rechnungsposition.rechnung_id.in_([r.id for r in rechnungen] or [0]))
        .group_by(Rechnungsposition.rechnung_id)
        .all()
    )
    return [
        EingangsrechnungKurz(
            id=r.id,
            rechnungsnummer=r.rechnungsnummer,
            externe_belegnr=r.externe_belegnr,
            datum=r.datum,
            lieferant_id=r.lieferant_id,
            lieferant_name=r.lieferant.firmenname if r.lieferant else None,
            netto_gesamt=r.netto_gesamt,
            brutto_gesamt=r.brutto_gesamt,
            positionen_anzahl=anzahl.get(r.id, 0),
        )
        for r in rechnungen
    ]


@router.get("/rechnungen/{rechnung_id}/positionen",
            response_model=list[RechnungPositionUebernahme])
def rechnung_positionen(rechnung_id: int, db: Session = Depends(get_db)):
    """Positionen einer Eingangsrechnung, abgebildet auf Wareneingangspositionen."""
    rechnung = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not rechnung:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden")
    if rechnung.typ != "eingang":
        raise HTTPException(
            status_code=422,
            detail="Nur Eingangsrechnungen können in den Wareneingang übernommen werden.",
        )
    return [
        RechnungPositionUebernahme(
            artikel_id=pos.artikel_id,
            artikelnummer=pos.artikel.artikelnummer if pos.artikel else None,
            beschreibung=pos.beschreibung,
            menge=pos.menge,
            einheit=pos.einheit,
        )
        for pos in sorted(rechnung.positionen, key=lambda p: p.position_nr)
    ]


@router.get("/lieferscheine/{lieferschein_id}", response_model=WareneingangLieferscheinResponse)
def get_lieferschein(lieferschein_id: int, db: Session = Depends(get_db)):
    return _antwort(_lade(db, lieferschein_id), db)


@router.put("/lieferscheine/{lieferschein_id}", response_model=WareneingangLieferscheinResponse)
def update_lieferschein(lieferschein_id: int, data: WareneingangLieferscheinUpdate,
                        db: Session = Depends(get_db)):
    lieferschein = _lade(db, lieferschein_id)
    if _hat_anlieferung(lieferschein.id, db):
        raise HTTPException(
            status_code=409,
            detail="Der Lieferschein hat bereits Anlieferungen – Positionen lassen sich nicht mehr ändern. "
                   "Storniere die Anlieferungen oder lege einen neuen Lieferschein an.",
        )
    if not db.query(Lieferant).filter(Lieferant.id == data.lieferant_id).first():
        raise HTTPException(status_code=404, detail="Lieferant nicht gefunden")
    lieferschein.lieferscheinnummer = data.lieferscheinnummer
    lieferschein.lieferant_id = data.lieferant_id
    lieferschein.datum = data.datum
    lieferschein.beleg_id = data.beleg_id
    lieferschein.notizen = data.notizen
    _positionen_aktualisieren(lieferschein, data.positionen, db)
    db.flush()
    _status_setzen(lieferschein, db)
    db.commit()
    db.refresh(lieferschein)
    return _antwort(lieferschein, db)


@router.delete("/lieferscheine/{lieferschein_id}", status_code=204)
def delete_lieferschein(lieferschein_id: int, db: Session = Depends(get_db)):
    lieferschein = _lade(db, lieferschein_id)
    if _hat_anlieferung(lieferschein.id, db):
        raise HTTPException(
            status_code=409,
            detail="Der Lieferschein hat bereits Anlieferungen und kann nicht gelöscht werden.",
        )
    db.delete(lieferschein)
    db.commit()


@router.get("/lieferscheine/{lieferschein_id}/anlieferungen",
            response_model=list[AnlieferungResponse])
def list_anlieferungen(lieferschein_id: int, db: Session = Depends(get_db)):
    lieferschein = _lade(db, lieferschein_id)
    return _antwort(lieferschein, db).anlieferungen


@router.post("/lieferscheine/{lieferschein_id}/anlieferungen",
             response_model=WareneingangLieferscheinResponse, status_code=201)
def erfasse_anlieferung(lieferschein_id: int, data: AnlieferungCreate,
                        db: Session = Depends(get_db)):
    """Teillieferung erfassen: Anlieferung + Positionen + Lagerzugang in einem Schritt."""
    lieferschein = _lade(db, lieferschein_id)
    soll = {pos.id: pos for pos in lieferschein.positionen}
    if not soll:
        raise HTTPException(status_code=409, detail="Der Lieferschein hat keine Positionen")

    # Erst alles prüfen, dann buchen: eine abgelehnte Anlieferung darf keinen halben
    # Lagerzugang und keine halbe Anlieferung hinterlassen.
    for eintrag in data.positionen:
        position = soll.get(eintrag.wareneingang_position_id)
        if not position:
            raise HTTPException(
                status_code=422,
                detail=f"Position {eintrag.wareneingang_position_id} gehört nicht zu diesem Lieferschein",
            )
        artikel = position.artikel

    anlieferung = WareneingangAnlieferung(
        lieferschein_id=lieferschein.id,
        ankunftsdatum=data.ankunftsdatum,
        beleg_id=data.beleg_id,
        notiz=data.notiz,
        storniert=False,
    )
    db.add(anlieferung)
    db.flush()

    for eintrag in data.positionen:
        position = soll[eintrag.wareneingang_position_id]
        artikel = position.artikel
        anlieferung_position = WareneingangAnlieferungPosition(
            anlieferung_id=anlieferung.id,
            wareneingang_position_id=position.id,
            menge=eintrag.menge,
            bemerkung=eintrag.bemerkung,
        )
        db.add(anlieferung_position)
        db.flush()
        if artikel and artikel.lager_aktiv:
            bestand_aendern(artikel, Decimal(eintrag.menge), Decimal(eintrag.menge))
            db.add(Lagerbewegung(
                artikel_id=artikel.id,
                rechnung_id=None,
                wareneingang_anlieferung_position_id=anlieferung_position.id,
                menge=Decimal(eintrag.menge),
                art="zugang",
            ))

    db.flush()
    _status_setzen(lieferschein, db)
    db.commit()
    db.refresh(lieferschein)
    return _antwort(lieferschein, db)


@router.post("/anlieferungen/{anlieferung_id}/storno",
             response_model=WareneingangLieferscheinResponse)
def storniere_anlieferung(anlieferung_id: int, data: StornoCreate,
                          db: Session = Depends(get_db)):
    """Anlieferung stornieren: Bestand zurückbuchen, Status neu berechnen. Kein Löschen."""
    anlieferung = db.query(WareneingangAnlieferung).filter(
        WareneingangAnlieferung.id == anlieferung_id
    ).first()
    if not anlieferung:
        raise HTTPException(status_code=404, detail="Anlieferung nicht gefunden")
    if anlieferung.storniert:
        raise HTTPException(status_code=409, detail="Diese Anlieferung ist bereits storniert")
    lieferschein = _lade(db, anlieferung.lieferschein_id)

    for ap in anlieferung.positionen:
        artikel = ap.position.artikel
        if not artikel or not artikel.lager_aktiv:
            continue
        bestand_aendern(artikel, -Decimal(ap.menge), Decimal(ap.menge))
        db.add(Lagerbewegung(
            artikel_id=artikel.id,
            rechnung_id=None,
            wareneingang_anlieferung_position_id=ap.id,
            menge=-Decimal(ap.menge),
            art="zugang_storno",
        ))

    anlieferung.storniert = True
    anlieferung.storno_grund = data.grund
    anlieferung.storno_datum = date.today()
    db.flush()
    _status_setzen(lieferschein, db)
    db.commit()
    db.refresh(lieferschein)
    return _antwort(lieferschein, db)
