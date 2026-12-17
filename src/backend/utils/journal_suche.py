"""
Issue #687: Text-/Betragssuche des Journals auch im Export (PDF/CSV).

Gleiche Regeln wie im Frontend (`utils/betragssuche.ts`, `JournalPage.tsx`, Issue #565): gesucht
wird in Beschreibung, Belegnummern, Rechnungsnummer, Kunde/Lieferant, Kategorie und den
Storno-Bezügen, dazu nach Betrag (Brutto oder Netto). Ein Betrag mit Nachkommastellen muss genau
passen, ohne Nachkommastellen reicht der Euro-Teil; das Vorzeichen zählt nicht.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_BETRAG_RE = re.compile(r"^\d{1,3}(\.\d{3})*(,\d{1,2})?$|^\d+(,\d{1,2})?$|^\d+\.\d{1,2}$")
_PUNKT_DEZIMAL_RE = re.compile(r"^\d+\.\d{1,2}$")
_NACHKOMMA_RE = re.compile(r"[.,]\d{1,2}$")
_NUR_TAUSENDER_RE = re.compile(r"^\d{1,3}(\.\d{3})+$")

SUCHFELDER = (
    "beschreibung", "belegnr", "externe_belegnr", "rechnung_nr", "kunde_name", "lieferant_name",
    "kategorie_name", "storno_belegnr", "storno_von_belegnr",
)


def suchbetrag(suche: str) -> tuple[int, bool] | None:
    """Liest die Eingabe als deutschen Betrag → (Cent, mit Nachkommastellen) oder None."""
    s = re.sub(r"\s", "", suche.replace("€", ""))
    s = re.sub(r"^[-+]", "", s)
    if not _BETRAG_RE.match(s):
        return None
    if "," in s:
        normal = s.replace(".", "").replace(",", ".")
    elif _PUNKT_DEZIMAL_RE.match(s):
        normal = s                      # 119.50 (Punkt als Dezimaltrenner)
    else:
        normal = s.replace(".", "")     # 1.190 (Tausenderpunkt)
    try:
        wert = Decimal(normal)
    except InvalidOperation:
        return None
    cent = int((wert * 100).quantize(Decimal("1"), ROUND_HALF_UP))
    return cent, bool(_NACHKOMMA_RE.search(s)) and not _NUR_TAUSENDER_RE.match(s)


def betrag_passt(suche: str, betrag) -> bool:
    b = suchbetrag(suche)
    if b is None or betrag is None or betrag == "":
        return False
    try:
        cent = abs(int((Decimal(str(betrag)) * 100).quantize(Decimal("1"), ROUND_HALF_UP)))
    except InvalidOperation:
        return False
    such_cent, mit_nachkomma = b
    return cent == such_cent if mit_nachkomma else cent // 100 == such_cent // 100


def eintrag_passt(suche: str, eintrag) -> bool:
    """eintrag: JournalEintragResponse (oder ein Objekt mit denselben Attributen)."""
    text = suche.strip().lower()
    if not text:
        return True
    if any(text in (getattr(eintrag, f, None) or "").lower() for f in SUCHFELDER):
        return True
    return betrag_passt(text, getattr(eintrag, "brutto_betrag", None)) or \
        betrag_passt(text, getattr(eintrag, "netto_betrag", None))
