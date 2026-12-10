"""
Kontokorrent-Übersicht: alle Kunden und Lieferanten mit offenem Saldo (Forderung
oder Guthaben) auf einen Blick, statt jeden Partner einzeln öffnen zu müssen.

Nutzt bewusst dieselben Funktionen wie die bestehende Einzelansicht
(kontokorrent_kunde/kontokorrent_lieferant), statt die Saldo-Berechnung ein
zweites Mal nachzubauen - Korrektheit/Konsistenz hat hier Vorrang vor
Performance, die Seite wird manuell geöffnet und ist kein Hot Path.
"""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Kunde, Lieferant, Rechnung
from .kunden import kontokorrent_kunde
from .lieferanten import kontokorrent_lieferant

router = APIRouter(prefix="/api/kontokorrent", tags=["Kontokorrent"])

# Altersgliederung der offenen Rechnungen nach Tagen seit Fälligkeit (Forderungsspiegel)
ALTERSKLASSEN = ("nicht_faellig", "tage_1_30", "tage_31_60", "tage_61_90", "ueber_90")


class Altersgliederung(BaseModel):
    nicht_faellig: float = 0.0
    tage_1_30: float = 0.0
    tage_31_60: float = 0.0
    tage_61_90: float = 0.0
    ueber_90: float = 0.0


class PartnerSaldo(BaseModel):
    partner_typ: str  # kunde | lieferant
    partner_id: int
    name: str
    nummer: str | None = None  # Debitor- bzw. Kreditornummer
    saldo: float
    status: str  # offen | guthaben
    # Nur offene Rechnungen – Guthaben und Mahngebühren haben keine Fälligkeit, die Summe
    # kann deshalb vom Saldo abweichen
    alter: Altersgliederung = Altersgliederung()


def _name(firmenname: str | None, vorname: str | None, nachname: str | None) -> str:
    return firmenname or f"{vorname or ''} {nachname or ''}".strip() or "-"


def altersklasse(faellig: date, heute: date) -> str:
    tage = (heute - faellig).days
    if tage <= 0:
        return "nicht_faellig"
    if tage <= 30:
        return "tage_1_30"
    if tage <= 60:
        return "tage_31_60"
    if tage <= 90:
        return "tage_61_90"
    return "ueber_90"


from utils.abschlag_verrechnung import verrechnende_schlussrechnung  # noqa: E402


def _altersgliederung(db: Session, heute: date) -> dict[tuple[str, int], dict[str, Decimal]]:
    """Offener Betrag je Partner und Altersklasse – Rechnungen und Abschlagsrechnungen, finalisiert,
    nicht storniert, Status offen/teilweise (uneinbringliche sind ausgebucht). Fälligkeit fehlt →
    Rechnungsdatum."""
    ergebnis: dict[tuple[str, int], dict[str, Decimal]] = {}
    offene = (
        db.query(Rechnung)
        .filter(
            Rechnung.ist_entwurf == False,  # noqa: E712
            Rechnung.storniert == False,  # noqa: E712
            Rechnung.dokument_typ.in_(["Rechnung", "Abschlagsrechnung"]),
            Rechnung.zahlungsstatus.in_(["offen", "teilweise"]),
        )
        .all()
    )
    for r in offene:
        if r.typ == "ausgang" and r.kunde_id:
            schluessel = ("kunde", r.kunde_id)
        elif r.typ == "eingang" and r.lieferant_id:
            schluessel = ("lieferant", r.lieferant_id)
        else:
            continue
        offen = Decimal(r.brutto_gesamt or 0) - Decimal(r.bezahlt_betrag or 0)
        # Issue #657: Rest einer verrechneten Abschlagsrechnung steckt in der Schlussrechnung
        if r.dokument_typ == "Abschlagsrechnung" and verrechnende_schlussrechnung(db, r) is not None:
            continue
        if offen <= 0:
            continue
        klasse = altersklasse(r.faellig_am or r.datum, heute)
        je_klasse = ergebnis.setdefault(schluessel, {})
        je_klasse[klasse] = je_klasse.get(klasse, Decimal("0")) + offen
    return ergebnis


def _alter(werte: dict[str, Decimal] | None) -> Altersgliederung:
    werte = werte or {}
    return Altersgliederung(**{k: float(werte.get(k, Decimal("0"))) for k in ALTERSKLASSEN})


@router.get("/uebersicht", response_model=list[PartnerSaldo])
def kontokorrent_uebersicht(db: Session = Depends(get_db)):
    ergebnis: list[PartnerSaldo] = []
    alter = _altersgliederung(db, date.today())

    for k in db.query(Kunde).all():
        bewegungen = kontokorrent_kunde(k.id, db)
        saldo = bewegungen[-1].saldo if bewegungen else 0.0
        if round(saldo, 2) == 0:
            continue
        ergebnis.append(PartnerSaldo(
            partner_typ="kunde", partner_id=k.id,
            name=_name(k.firmenname, k.vorname, k.nachname),
            nummer=k.debitor_nr, saldo=saldo, status="offen" if saldo > 0 else "guthaben",
            alter=_alter(alter.get(("kunde", k.id))),
        ))

    for l in db.query(Lieferant).all():
        bewegungen = kontokorrent_lieferant(l.id, db)
        saldo = bewegungen[-1].saldo if bewegungen else 0.0
        if round(saldo, 2) == 0:
            continue
        ergebnis.append(PartnerSaldo(
            partner_typ="lieferant", partner_id=l.id,
            name=_name(l.firmenname, l.vorname, l.nachname),
            nummer=l.kreditor_nr, saldo=saldo, status="offen" if saldo > 0 else "guthaben",
            alter=_alter(alter.get(("lieferant", l.id))),
        ))

    ergebnis.sort(key=lambda p: abs(p.saldo), reverse=True)
    return ergebnis
