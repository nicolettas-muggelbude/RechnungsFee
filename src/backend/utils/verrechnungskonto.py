"""
Guthaben über ein Verrechnungskonto (Nebenfund Issue #502, Migration 206).

Bisher standen Guthaben aus Überzahlungen nur als offener Posten in `forderungen`, nicht im
Journal. Im DATEV-Export wich dadurch das Bankkonto bis zur Rückzahlung vom Kontoauszug ab, eine
Verrechnung mit der nächsten Rechnung (zahlungsart="Verrechnung") hatte kein Gegenkonto und fiel
samt Erlös/Aufwand und Steuer aus dem Export, eine Rückerstattung schloss den Posten ohne Buchung.

Jetzt:
- Entstehung: der Überschuss wird vom Zahlungskonto auf die Kategorie „Verrechnungskonto
  Guthaben“ (Kontenart Neutral, SKR03 1371 / SKR04 1486) gebucht - weder EÜR noch UStVA.
- Auflösung: Verrechnung und Ausbuchen bekommen im DATEV-Export das Verrechnungskonto als
  Gegenkonto, eine Rückzahlung bucht vom Verrechnungskonto zurück aufs Zahlungskonto.

Guthaben ohne Entstehungsbuchung (von vor dem Umbau) laufen unverändert auf dem alten Weg.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from database.models import Forderung, ForderungBuchung, Journaleintrag, Kategorie
from database.seed import VERRECHNUNGSKONTO_KONTEN, VERRECHNUNGSKONTO_NAME
from utils.signatur import signatur_journaleintrag

# Nur diese Zahlungsarten bewegen echtes Geld - nur dann gibt es etwas aufs Verrechnungskonto zu buchen
GELD_ZAHLUNGSARTEN = ("Bank", "Bar", "Karte", "PayPal")


def verrechnungskonto_kategorie(db: Session) -> Optional[Kategorie]:
    return (
        db.query(Kategorie)
        .filter(Kategorie.name == VERRECHNUNGSKONTO_NAME, Kategorie.kontenart == "Neutral")
        .first()
    )


def verrechnungskonto_nummer(db: Session, kontenrahmen: str) -> str:
    """DATEV-Konto des Verrechnungskontos (eigene Anpassung an der Kategorie hat Vorrang)."""
    kat = verrechnungskonto_kategorie(db)
    if kat:
        nr = kat.konto_skr04 if kontenrahmen == "SKR04" else kat.konto_skr03
        if nr:
            return nr
    return VERRECHNUNGSKONTO_KONTEN.get(kontenrahmen, VERRECHNUNGSKONTO_KONTEN["SKR03"])


def ueber_verrechnungskonto(db: Session, forderung: Forderung) -> bool:
    """Wurde das Guthaben beim Entstehen aufs Verrechnungskonto gebucht? (sonst: Altbestand)"""
    return db.query(ForderungBuchung.id).filter(
        ForderungBuchung.forderung_id == forderung.id,
        ForderungBuchung.art == "entstehung",
    ).first() is not None


def neutrale_buchung(
    db: Session, *, datum: date, beschreibung: str, art: str, betrag: Decimal,
    zahlungsart: str, konto_id: Optional[int] = None, kategorie_id: Optional[int] = None,
) -> Optional[Journaleintrag]:
    """Journalbuchung ohne Steuer auf das Verrechnungskonto (oder eine andere Kategorie).

    zahlungsart darf hier auch "Verrechnung" sein (kein Geldfluss, Gegenkonto im DATEV-Export ist
    dann das Verrechnungskonto) - JournalEintragCreate kennt sie nicht, deshalb nachträglich gesetzt."""
    from api.journal import _felder_aus_data, _naechste_belegnr
    from api.schemas import JournalEintragCreate

    if kategorie_id is None:
        kat = verrechnungskonto_kategorie(db)
        if not kat:
            return None
        kategorie_id = kat.id
    data = JournalEintragCreate(
        datum=datum,
        beschreibung=beschreibung[:255],
        kategorie_id=kategorie_id,
        zahlungsart=zahlungsart if zahlungsart in GELD_ZAHLUNGSARTEN else "Keine",
        art=art,
        brutto_betrag=betrag,
        ust_satz=Decimal("0"),
        vorsteuerabzug=False,
    )
    felder = _felder_aus_data(data, db)
    felder["zahlungsart"] = zahlungsart
    eintrag = Journaleintrag(
        belegnr=_naechste_belegnr(db, datum),
        konto_id=konto_id if zahlungsart in ("Bank", "Karte", "PayPal") else None,
        immutable=True,
        **felder,
    )
    eintrag.signatur = signatur_journaleintrag(eintrag)
    db.add(eintrag)
    db.flush()
    return eintrag


def verknuepfe(db: Session, forderung: Forderung, eintrag: Journaleintrag, art: str, betrag: Decimal) -> None:
    db.add(ForderungBuchung(forderung_id=forderung.id, journal_id=eintrag.id, art=art, betrag=betrag))
    db.flush()


def guthaben_anlegen(
    db: Session, *, typ: str, betrag: Decimal, partner_typ: str, partner_id: Optional[int],
    partner_name: str, notiz: str, datum: date, zahlungsart: str,
    konto_id: Optional[int] = None, rechnung_id: Optional[int] = None, journal_id: Optional[int] = None,
) -> Forderung:
    """Legt ein Kunden-/Lieferantenguthaben an und bucht den Überschuss aufs Verrechnungskonto.

    Kundenguthaben: Geld kam herein (Einnahme aufs Verrechnungskonto), Lieferantenguthaben: Geld
    ging hinaus (Ausgabe). Ohne Geldfluss (z. B. zahlungsart „Keine“) bleibt es beim offenen Posten."""
    forderung = Forderung(
        typ=typ, betrag=betrag, partner_typ=partner_typ, partner_id=partner_id,
        rechnung_id=rechnung_id, journal_id=journal_id, notiz=notiz,
    )
    db.add(forderung)
    db.flush()
    if zahlungsart in GELD_ZAHLUNGSARTEN:
        ist_kunde = typ == "kundenguthaben"
        eintrag = neutrale_buchung(
            db, datum=datum,
            beschreibung=f"Überzahlung {partner_name} auf Verrechnungskonto",
            art="Einnahme" if ist_kunde else "Ausgabe",
            betrag=betrag, zahlungsart=zahlungsart, konto_id=konto_id,
        )
        if eintrag:
            verknuepfe(db, forderung, eintrag, "entstehung", betrag)
    return forderung


def buche_rueckzahlung(
    db: Session, forderung: Forderung, *, datum: date, betrag: Decimal, zahlungsart: str,
    konto_id: Optional[int] = None, partner_name: str = "",
) -> Optional[Journaleintrag]:
    """Rückzahlung eines Guthabens vom Verrechnungskonto aufs Zahlungskonto (nur neuer Weg).

    Kundenguthaben: Geld geht an den Kunden zurück (Ausgabe), Lieferantenguthaben: der Lieferant
    zahlt zurück (Einnahme)."""
    if not ueber_verrechnungskonto(db, forderung):
        return None
    ist_kunde = forderung.typ == "kundenguthaben"
    eintrag = neutrale_buchung(
        db, datum=datum,
        beschreibung=f"Rückzahlung Guthaben {partner_name}".strip(),
        art="Ausgabe" if ist_kunde else "Einnahme",
        betrag=betrag, zahlungsart=zahlungsart, konto_id=konto_id,
    )
    if eintrag:
        verknuepfe(db, forderung, eintrag, "aufloesung", betrag)
    return eintrag


def altbestand_verrechnungen(db: Session) -> dict[int, tuple[Optional[Journaleintrag], Decimal]]:
    """Verrechnungen von Guthaben ohne Entstehungsbuchung, die ab dem Umbau gebucht wurden
    (art="altbestand"): Journal-ID → (ursprüngliche Zahlung mit der Überzahlung oder None,
    verrechneter Betrag = nachzubuchender Betrag).

    Der DATEV-Export bucht sie gegen das Verrechnungskonto und meldet, dass die damalige
    Überzahlung (Bank an Verrechnungskonto) beim Steuerbüro nachzubuchen ist. Verrechnungen von
    vor dem Umbau haben keine Verknüpfung und bleiben übersprungen - sonst tauchten sie bei einem
    erneuten Export schon gemeldeter Zeiträume plötzlich auf (ggf. doppelt zur Handbuchung)."""
    ergebnis: dict[int, tuple[Optional[Journaleintrag], Decimal]] = {}
    for b in db.query(ForderungBuchung).filter(ForderungBuchung.art == "altbestand").all():
        f = db.query(Forderung).filter(Forderung.id == b.forderung_id).first()
        zahlung = (
            db.query(Journaleintrag).filter(Journaleintrag.id == f.journal_id).first()
            if f and f.journal_id else None
        )
        ergebnis[b.journal_id] = (zahlung, b.betrag)
    return ergebnis


def aufloesungs_buchungen(db: Session) -> set[int]:
    """Journal-IDs, die ein Guthaben gegen das Verrechnungskonto auflösen (für den DATEV-Export):
    Verrechnung, Ausbuchen und die Abschlags-Überzahlung in der Schlussrechnung samt Storno."""
    return {
        jid for (jid,) in db.query(ForderungBuchung.journal_id)
        .filter(ForderungBuchung.art.in_(("aufloesung", "abschlag")))
        .all()
    }


# ---------------------------------------------------------------------------
# Zahlung zurückgenommen oder Rechnung storniert (Issue #724)
# ---------------------------------------------------------------------------

def storno_buchung(db: Session, eintrag: Journaleintrag, grund: str) -> None:
    """Gegenbuchung am selben Datum und Konto - nichts, wenn die Buchung schon storniert ist."""
    from api.journal import _naechste_belegnr
    from utils.storno_kette import storno_zu

    if storno_zu(db, eintrag) is not None:
        return
    storno = Journaleintrag(
        datum=eintrag.datum, belegnr=_naechste_belegnr(db, eintrag.datum),
        beschreibung=f"STORNO {eintrag.belegnr}: {grund}"[:255],
        kategorie_id=eintrag.kategorie_id, konto_skr03=eintrag.konto_skr03, konto_skr04=eintrag.konto_skr04,
        zahlungsart=eintrag.zahlungsart, art="Ausgabe" if eintrag.art == "Einnahme" else "Einnahme",
        netto_betrag=eintrag.netto_betrag, ust_satz=eintrag.ust_satz, ust_betrag=eintrag.ust_betrag,
        vorsteuer_betrag=-eintrag.vorsteuer_betrag, brutto_betrag=eintrag.brutto_betrag,
        vorsteuerabzug=False, gruppe_id=eintrag.gruppe_id or eintrag.id, konto_id=eintrag.konto_id,
        immutable=True,
    )
    storno.signatur = signatur_journaleintrag(storno)
    db.add(storno)
    db.flush()


def ist_genutzt(db: Session, forderung: Forderung) -> bool:
    """Guthaben (auch nur teilweise) verrechnet, ausgezahlt oder ausgebucht."""
    from utils.storno_kette import storno_zu

    if forderung.status == "storniert":
        return False
    if forderung.status != "offen":
        return True
    buchungen = (
        db.query(Journaleintrag)
        .join(ForderungBuchung, ForderungBuchung.journal_id == Journaleintrag.id)
        .filter(ForderungBuchung.forderung_id == forderung.id, ForderungBuchung.art.in_(("aufloesung", "altbestand")))
    )
    return any(storno_zu(db, e) is None for e in buchungen)


def guthaben_stornieren(db: Session, forderung: Forderung, grund: str) -> None:
    """Die Zahlung, aus der das Guthaben entstand, gilt nicht mehr: Überzahlung vom
    Verrechnungskonto zurückbuchen und den Posten schließen (nur für ungenutzte Guthaben)."""
    if forderung.status == "storniert":
        return
    for e in (
        db.query(Journaleintrag)
        .join(ForderungBuchung, ForderungBuchung.journal_id == Journaleintrag.id)
        .filter(ForderungBuchung.forderung_id == forderung.id, ForderungBuchung.art == "entstehung")
        .all()
    ):
        storno_buchung(db, e, grund)
    forderung.status = "storniert"
    db.flush()


def verrechnung_zuruecknehmen(db: Session, journal_ids) -> None:
    """Eine Verrechnungsbuchung wurde storniert: das verrechnete Guthaben wieder öffnen."""
    for b in db.query(ForderungBuchung).filter(
        ForderungBuchung.journal_id.in_(list(journal_ids)), ForderungBuchung.art.in_(("aufloesung", "altbestand")),
    ).all():
        f = db.get(Forderung, b.forderung_id)
        if f is None or f.status not in ("offen", "ausgeglichen"):
            continue
        # Teilweise verrechnet: forderung.betrag ist der noch offene Rest. Bei „ausgeglichen“ steht
        # dort der zuletzt verrechnete Betrag, der nur zählt, wenn genau diese Buchung zurückgeht
        f.betrag = f.betrag + b.betrag if f.status == "offen" else b.betrag
        f.status, f.ausgleich_journal_id = "offen", None
    db.flush()
