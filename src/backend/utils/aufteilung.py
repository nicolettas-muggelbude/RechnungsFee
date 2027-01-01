"""
Aufteilung einer Ausgabe auf eine zweite Kategorie (Issue #617, aus Issue #503 verallgemeinert).

Issue #503 (Migration 207): Reverse Charge (§13b UStG) mit privatem Anteil. Nach § 13b Abs. 5 UStG
schuldet der Leistungsempfänger die Steuer auch für den privat genutzten Teil voll - KZ 46/47 bzw.
84/85 immer voll, die Vorsteuer (KZ 67) nur für den betrieblichen Teil.

Issue #617 (Migration 215): dieselbe Mechanik für jede Ausgabe und mit wählbarer Zielkategorie,
z. B. Bewirtungsbeleg 30 % auf „Bewirtungskosten (nicht abzugsfähig)“ oder Telefon 20 % privat.

- Eingangsrechnung (rechnungen.aufteilung_prozent + aufteilung_kategorie_id) oder direkte
  Journalbuchung; Voreinstellung je Kategorie (kategorien.aufteilung_*), vom Frontend vorausgefüllt.
- Zielkategorie leer = Privatentnahme (Verhalten von #503).
- Zahlung: jede Ausgabebuchung wird in zwei Journalbuchungen geteilt (alle Positionen, Kategorien
  und Steuersätze, weil jede Zahlungsbuchung einzeln geteilt wird). Der abgespaltene Teil bekommt
  die Zielkategorie, gleichen Steuersatz und Sonderfall; Rundungsreste bleiben im Hauptteil.
  Vorsteuer des Teils: Privat → keine; sonst nach der Zielkategorie (vorsteuer_prozent, bei
  Reverse Charge voll). Verknüpft über journal.privatanteil_zu_id (Teil → Hauptteil, Name aus
  #503 beibehalten, steht in der Signatur); Storno und „Zahlung korrigieren“ behandeln beide Teile
  gemeinsam.
- Lieferantengutschrift: übernimmt die Aufteilung der Rechnung, Erstattung und Verrechnung werden
  ebenso geteilt (negative Beträge) - sonst nähme sie mehr Vorsteuer zurück, als abgezogen war.
- Vorsteuer nach Soll-Prinzip (vorsteuer_ansprueche): wird beim Finalisieren gleich gemindert.
- EÜR: privater Teil = Privatentnahme (Hinweiszeile). Bei §13b steht seine Steuer in Zeile 17
  („Umsatzsteuer auf unentgeltliche Wertabgaben“), sonst wäre die ans Finanzamt gezahlte Differenz
  (Zeile 58) eine Betriebsausgabe. Ohne §13b ist die Steuer Teil der Privatentnahme (an den
  Lieferanten gezahlt, kein Vorsteuerabzug).
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from database.models import Journaleintrag, Kategorie
from utils.signatur import signatur_journaleintrag

SONDERFAELLE_13B = ("13b_abs1", "13b_abs2")
# Kontenarten, auf die abgespalten werden darf (Ausgabeseite)
ZIEL_KONTENARTEN = ("Aufwand", "Anlage", "Privat")
_Q = Decimal("0.01")


def aufteilung_normalisieren(typ: Optional[str], prozent: Optional[Decimal]) -> Optional[Decimal]:
    """0/leer = keine Aufteilung; nur bei Eingangsrechnungen bzw. Ausgaben, 0 < p < 100."""
    if prozent is None or typ not in ("eingang", "Ausgabe"):
        return None
    p = Decimal(str(prozent)).quantize(_Q, ROUND_HALF_UP)
    if p == 0:
        return None
    if p < 0 or p >= 100:
        raise HTTPException(
            status_code=422,
            detail="Der aufgeteilte Anteil muss zwischen 0 und 100 % liegen.",
        )
    return p


def aufteilung_ziel_pruefen(db: Session, ziel_id: Optional[int]) -> Optional[int]:
    """Zielkategorie beim Speichern prüfen. None = Privatentnahme."""
    if not ziel_id:
        return None
    kat = db.query(Kategorie).filter(Kategorie.id == ziel_id).first()
    if kat is None:
        raise HTTPException(status_code=422, detail="Die Kategorie für die Aufteilung gibt es nicht.")
    if kat.kontenart not in ZIEL_KONTENARTEN:
        raise HTTPException(
            status_code=422,
            detail="Aufteilen lässt sich nur auf eine Ausgaben-, Anlage- oder Privatkategorie.",
        )
    return kat.id


def anteil(betrag: Optional[Decimal], prozent: Decimal) -> Decimal:
    """Abgespaltener Anteil eines Betrags (kaufmännisch gerundet) - der Hauptteil ist der Rest."""
    return ((betrag or Decimal("0")) * prozent / 100).quantize(_Q, ROUND_HALF_UP)


# Name aus Issue #503, wird u. a. von „Zahlung korrigieren“ genutzt
privat_teil = anteil


def privatentnahme_kategorie(db: Session) -> Optional[Kategorie]:
    kat = db.query(Kategorie).filter(Kategorie.name == "Privatentnahme", Kategorie.kontenart == "Privat").first()
    if kat:
        return kat
    return (
        db.query(Kategorie)
        .filter(Kategorie.kontenart == "Privat", Kategorie.euer_zeile == 106)
        .order_by(Kategorie.id)
        .first()
    )


def ziel_kategorie(db: Session, ziel_id: Optional[int]) -> Optional[Kategorie]:
    """Zielkategorie der Aufteilung; leer, gelöscht oder unpassend → Privatentnahme."""
    if ziel_id:
        kat = db.query(Kategorie).filter(Kategorie.id == ziel_id).first()
        if kat is not None and kat.kontenart in ZIEL_KONTENARTEN:
            return kat
    return privatentnahme_kategorie(db)


def vorsteuer_nach_aufteilung(
    db: Session, vorsteuer: Decimal, ust_betrag: Decimal, vorsteuerabzug: bool,
    kat: Optional[Kategorie], sonderfall: Optional[str], prozent: Optional[Decimal], ziel_id: Optional[int],
) -> Decimal:
    """Vorsteuer einer Gruppe nach der Aufteilung (Soll-Prinzip beim Finalisieren): Hauptteil
    behält seinen Anteil, der abgespaltene Teil zieht nach der Zielkategorie ab - wie die
    Zahlungsbuchungen von aufteilung_abspalten()."""
    if not prozent or (kat is not None and kat.kontenart == "Privat"):
        return vorsteuer
    ziel = ziel_kategorie(db, ziel_id)
    if ziel is None or (kat is not None and ziel.id == kat.id):
        return vorsteuer
    ergebnis = vorsteuer - anteil(vorsteuer, prozent)
    if ziel.kontenart != "Privat":
        from api.journal import _berechne_vorsteuer
        ergebnis += _berechne_vorsteuer(anteil(ust_betrag, prozent), vorsteuerabzug, ziel, bool(sonderfall))
    return ergebnis


def ist_privater_13b_teil(e: Journaleintrag) -> bool:
    """Privater Teil einer §13b-Buchung (Privat-Kategorie mit §13b-Sonderfall)."""
    kat = e.kategorie
    return bool(e.ust_sonderfall in SONDERFAELLE_13B and kat is not None and kat.kontenart == "Privat")


def aufteilung_abspalten(
    db: Session, e: Journaleintrag, prozent: Optional[Decimal], ziel_id: Optional[int] = None,
) -> Optional[Journaleintrag]:
    """Spaltet von einer noch nicht gespeicherten Ausgabe den Anteil für die Zielkategorie ab.

    e wird auf den Hauptteil verkleinert und neu signiert, danach eingefügt (flush), der
    abgespaltene Teil verweist per privatanteil_zu_id darauf. Negative Beträge (Erstattung einer
    Lieferantengutschrift) werden genauso geteilt. Ohne Anteil, bei Einnahmen, Privat-Buchungen
    oder gleicher Zielkategorie bleibt e unverändert.
    Muss VOR dem ersten flush von e laufen (versiegelte Zeilen sind danach unveränderlich)."""
    if not prozent or e.art != "Ausgabe" or not e.brutto_betrag:
        return None
    kat = db.query(Kategorie).filter(Kategorie.id == e.kategorie_id).first() if e.kategorie_id else None
    if kat is not None and kat.kontenart == "Privat":
        return None
    ziel = ziel_kategorie(db, ziel_id)
    if ziel is None:
        raise HTTPException(status_code=422, detail="Kategorie „Privatentnahme“ nicht gefunden.")
    if kat is not None and ziel.id == kat.id:
        return None
    ziel_privat = ziel.kontenart == "Privat"

    p_netto = anteil(e.netto_betrag, prozent)
    p_brutto = anteil(e.brutto_betrag, prozent)
    p_ust = anteil(e.ust_betrag, prozent)
    p_vst = anteil(e.vorsteuer_betrag, prozent)

    e.netto_betrag = (e.netto_betrag - p_netto).quantize(_Q)
    e.brutto_betrag = (e.brutto_betrag - p_brutto).quantize(_Q)
    e.ust_betrag = (e.ust_betrag - p_ust).quantize(_Q)
    e.vorsteuer_betrag = ((e.vorsteuer_betrag or Decimal("0")) - p_vst).quantize(_Q)
    e.signatur = signatur_journaleintrag(e)
    if e not in db:
        db.add(e)
    db.flush()

    if ziel_privat:
        teil_vst_abzug, teil_vst = False, Decimal("0.00")
        beschreibung = f"Privater Anteil {prozent.normalize():f} % zu {e.beschreibung}"
    else:
        from api.journal import _berechne_vorsteuer
        teil_vst_abzug = bool(e.vorsteuerabzug)
        teil_vst = _berechne_vorsteuer(p_ust, teil_vst_abzug, ziel, bool(e.ust_sonderfall))
        beschreibung = f"Anteil {prozent.normalize():f} % ({ziel.name}) zu {e.beschreibung}"
    # Privatentnahme ohne Reverse Charge: die an den Lieferanten gezahlte Steuer ist Teil der
    # Entnahme, ein Vorsteuerkonto gibt es dafür nicht. Bei §13b bleibt das USt-Konto (eigene Schuld).
    ohne_ust_konto = ziel_privat and not e.ust_sonderfall

    from api.journal import _naechste_belegnr
    teil = Journaleintrag(
        datum=e.datum,
        belegnr=_naechste_belegnr(db, e.datum),
        beschreibung=beschreibung[:500],
        kategorie_id=ziel.id,
        konto_skr03=ziel.konto_skr03,
        konto_skr04=ziel.konto_skr04,
        konto_ust_skr03=None if ohne_ust_konto else e.konto_ust_skr03,
        konto_ust_skr04=None if ohne_ust_konto else e.konto_ust_skr04,
        zahlungsart=e.zahlungsart,
        art="Ausgabe",
        netto_betrag=p_netto,
        ust_satz=e.ust_satz,
        ust_betrag=p_ust,
        vorsteuer_betrag=teil_vst,
        brutto_betrag=p_brutto,
        vorsteuerabzug=teil_vst_abzug,
        steuerbefreiung_grund=e.steuerbefreiung_grund,
        ust_sonderfall=e.ust_sonderfall,
        rechnung_id=e.rechnung_id,
        gruppe_id=e.gruppe_id,
        konto_id=e.konto_id,
        lieferant_id=e.lieferant_id,
        externe_belegnr=e.externe_belegnr,
        privatanteil_zu_id=e.id,
        immutable=e.immutable,
    )
    teil.signatur = signatur_journaleintrag(teil)
    db.add(teil)
    db.flush()
    return teil


def partner_buchung(db: Session, e: Journaleintrag) -> Optional[Journaleintrag]:
    """Gegenstück eines aufgeteilten Paars (Teil ↔ Hauptteil) oder None."""
    if e.privatanteil_zu_id:
        return db.query(Journaleintrag).filter(Journaleintrag.id == e.privatanteil_zu_id).first()
    return db.query(Journaleintrag).filter(Journaleintrag.privatanteil_zu_id == e.id).first()
