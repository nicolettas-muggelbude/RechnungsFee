"""
Reverse Charge (§13b UStG) mit privatem Anteil (Issue #503, Migration 207).

Nach § 13b Abs. 5 UStG schuldet der Leistungsempfänger die Steuer auch für den privat genutzten
Teil voll - KZ 46/47 bzw. 84/85 immer voll, die Vorsteuer (KZ 67) nur für den betrieblichen Teil.
Bisher hing der Vorsteuer-Anteil nur an der Kategorie und wurde bei Reverse Charge ignoriert,
eine Splitbuchung mit Privat-Kategorie verlor die §13b-Steuer ganz.

Jetzt:
- Eingangsrechnung (oder direkte Journalbuchung) mit „privater Anteil %“.
- Vorsteuer-Anspruch (Soll-Prinzip) beim Finalisieren: Bemessungsgrundlage und Steuer voll,
  Vorsteuer anteilig.
- Zahlung: wird in zwei Journalbuchungen aufgeteilt - der betriebliche Teil wie bisher (Vorsteuer
  voll auf diesen Teil), der private Teil auf „Privatentnahme“ mit seiner §13b-Steuer, ohne
  Vorsteuer. Verknüpft über journal.privatanteil_zu_id (privat → betrieblich), Storno und
  „Zahlung korrigieren“ behandeln beide Teile gemeinsam.
- EÜR: privater Netto-Teil = Privatentnahme (Hinweiszeile), seine §13b-Steuer in Zeile 17
  („Umsatzsteuer auf unentgeltliche Wertabgaben“) - sonst wäre die tatsächlich ans Finanzamt
  gezahlte Differenz (Zeile 58) eine Betriebsausgabe. Ergebnis wie der Weg über die Wertabgabe.
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from database.models import Journaleintrag, Kategorie
from utils.signatur import signatur_journaleintrag

SONDERFAELLE_13B = ("13b_abs1", "13b_abs2")
_Q = Decimal("0.01")


def privatanteil_normalisieren(typ: Optional[str], prozent: Optional[Decimal]) -> Optional[Decimal]:
    """0/leer = kein privater Anteil; nur bei Eingangsrechnungen bzw. Ausgaben, 0 < p < 100."""
    if prozent is None or typ not in ("eingang", "Ausgabe"):
        return None
    p = Decimal(str(prozent)).quantize(_Q, ROUND_HALF_UP)
    if p == 0:
        return None
    if p < 0 or p >= 100:
        raise HTTPException(
            status_code=422,
            detail="Der private Anteil muss zwischen 0 und 100 % liegen (100 % privat ist keine Betriebsausgabe).",
        )
    return p


def privat_teil(betrag: Optional[Decimal], prozent: Decimal) -> Decimal:
    """Privater Anteil eines Betrags (kaufmännisch gerundet) - der betriebliche Teil ist der Rest."""
    return ((betrag or Decimal("0")) * prozent / 100).quantize(_Q, ROUND_HALF_UP)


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


def ist_privater_13b_teil(e: Journaleintrag) -> bool:
    """Privater Teil einer §13b-Buchung (Privat-Kategorie mit §13b-Sonderfall)."""
    kat = e.kategorie
    return bool(e.ust_sonderfall in SONDERFAELLE_13B and kat is not None and kat.kontenart == "Privat")


def privatanteil_abspalten(db: Session, e: Journaleintrag, prozent: Optional[Decimal]) -> Optional[Journaleintrag]:
    """Spaltet von einer noch nicht gespeicherten §13b-Ausgabe den privaten Teil ab.

    e wird auf den betrieblichen Teil verkleinert und neu signiert, danach eingefügt (flush), der
    private Teil verweist per privatanteil_zu_id darauf. Ohne Anteil, ohne §13b oder bei
    Storno/negativen Beträgen bleibt e unverändert. Muss VOR dem ersten flush von e laufen
    (versiegelte Zeilen sind danach unveränderlich)."""
    if not prozent or e.ust_sonderfall not in SONDERFAELLE_13B or e.art != "Ausgabe" or (e.brutto_betrag or 0) <= 0:
        return None
    kat = db.query(Kategorie).filter(Kategorie.id == e.kategorie_id).first() if e.kategorie_id else None
    if kat is not None and kat.kontenart == "Privat":
        return None
    priv_kat = privatentnahme_kategorie(db)
    if priv_kat is None:
        raise HTTPException(status_code=422, detail="Kategorie „Privatentnahme“ nicht gefunden.")

    p_netto = privat_teil(e.netto_betrag, prozent)
    p_brutto = privat_teil(e.brutto_betrag, prozent)
    p_ust = privat_teil(e.ust_betrag, prozent)
    p_vst = privat_teil(e.vorsteuer_betrag, prozent)

    e.netto_betrag = (e.netto_betrag - p_netto).quantize(_Q)
    e.brutto_betrag = (e.brutto_betrag - p_brutto).quantize(_Q)
    e.ust_betrag = (e.ust_betrag - p_ust).quantize(_Q)
    e.vorsteuer_betrag = ((e.vorsteuer_betrag or Decimal("0")) - p_vst).quantize(_Q)
    e.signatur = signatur_journaleintrag(e)
    if e not in db:
        db.add(e)
    db.flush()

    from api.journal import _naechste_belegnr
    privat = Journaleintrag(
        datum=e.datum,
        belegnr=_naechste_belegnr(db, e.datum),
        beschreibung=f"Privater Anteil {prozent.normalize():f} % zu {e.beschreibung}"[:500],
        kategorie_id=priv_kat.id,
        konto_skr03=priv_kat.konto_skr03,
        konto_skr04=priv_kat.konto_skr04,
        konto_ust_skr03=e.konto_ust_skr03,
        konto_ust_skr04=e.konto_ust_skr04,
        zahlungsart=e.zahlungsart,
        art="Ausgabe",
        netto_betrag=p_netto,
        ust_satz=e.ust_satz,
        ust_betrag=p_ust,
        vorsteuer_betrag=Decimal("0.00"),
        brutto_betrag=p_brutto,
        vorsteuerabzug=False,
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
    privat.signatur = signatur_journaleintrag(privat)
    db.add(privat)
    db.flush()
    return privat


def partner_buchung(db: Session, e: Journaleintrag) -> Optional[Journaleintrag]:
    """Gegenstück eines aufgeteilten §13b-Paars (privat ↔ betrieblich) oder None."""
    if e.privatanteil_zu_id:
        return db.query(Journaleintrag).filter(Journaleintrag.id == e.privatanteil_zu_id).first()
    return db.query(Journaleintrag).filter(Journaleintrag.privatanteil_zu_id == e.id).first()
