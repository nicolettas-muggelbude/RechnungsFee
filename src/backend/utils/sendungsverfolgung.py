"""
Sendungsverfolgung: Tracking-Link aus Versanddienstleister und Sendungsnummer.

Bewusst ohne Netzwerkzugriff, ohne Anbieter-API und ohne Zugangsdaten - die URL wird
lokal aus einem festen Muster gebaut. Das passt zum Offline-First-Ansatz und liefert
denselben Link, egal ob die App gerade online ist.

Die Anbieterkürzel sind eine eigene, kleine Liste. Sie ist absichtlich nicht an
utils/versand_produkte.py (Issue #648, Versandlabel) gekoppelt: die Sendungsnummer
gehört zum Beleg und soll auch ohne das Label-Paket funktionieren.
"""
from urllib.parse import quote

from io import BytesIO

# Reihenfolge = Reihenfolge im Auswahlfeld des Frontends
ANBIETER: tuple[str, ...] = ("DHL", "HERMES", "DPD", "GLS", "UPS", "FEDEX", "SONSTIGE")

ANBIETER_NAMEN: dict[str, str] = {
    "DHL": "DHL",
    "HERMES": "Hermes",
    "DPD": "DPD",
    "GLS": "GLS",
    "UPS": "UPS",
    "FEDEX": "FedEx",
    "SONSTIGE": "Sonstige",
}

# {nr} wird durch die URL-kodierte Sendungsnummer ersetzt.
_URL_MUSTER: dict[str, str] = {
    "DHL": "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode={nr}",
    "HERMES": "https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation/#{nr}",
    "DPD": "https://tracking.dpd.de/status/de_DE/parcel/{nr}",
    "GLS": "https://gls-group.com/DE/de/sendungsverfolgung?match={nr}",
    "UPS": "https://www.ups.com/track?tracknum={nr}",
    "FEDEX": "https://www.fedex.com/fedextrack/?trknbr={nr}",
}


def anbieter_normalisieren(anbieter: str | None) -> str | None:
    """Anbieterkürzel auf einen der erlaubten Codes bringen - None bei unbekanntem Wert."""
    code = (anbieter or "").strip().upper()
    return code if code in ANBIETER else None


def link_fuer(anbieter: str | None, nummer: str | None, override: str | None = None) -> str | None:
    """Tracking-URL aus Anbieter und Sendungsnummer.

    override gewinnt, wenn gesetzt (z. B. für SONSTIGE oder einen Anbieter, dessen Muster
    nicht passt). Ohne Nummer und ohne override gibt es keinen Link.
    """
    eigen = (override or "").strip()
    if eigen:
        return eigen
    code = anbieter_normalisieren(anbieter)
    if not code:
        return None
    muster = _URL_MUSTER.get(code)
    if not muster:
        return None  # SONSTIGE ohne eigenes URL-Feld
    nr = (nummer or "").strip()
    if not nr:
        return None
    return muster.replace("{nr}", quote(nr, safe=""))


def link_anzeige(url: str | None) -> str:
    """URL für den Druck kürzen: Schema und www. weg, der Rest bleibt abtippbar.

    Auf Papier zählt jedes Zeichen: „https://www." kostet 12 Zeichen in einer Zeile, die
    ohnehin knapp ist. Der Link selbst bleibt unverändert klickbar."""
    ziel = (url or "").strip()
    if not ziel:
        return ""
    for praefix in ("https://", "http://"):
        if ziel.lower().startswith(praefix):
            ziel = ziel[len(praefix):]
            break
    if ziel.lower().startswith("www."):
        ziel = ziel[4:]
    return ziel.rstrip("/")


def link_anzeige_zeilen(url: str | None, breite: int = 58) -> list[str]:
    """Anzeige-URL in höchstens zwei Zeilen, an ? oder / getrennt.

    Ein harter Zeichenumbruch mitten im Wort („piececo" / „de=…") liest sich schlecht und
    lädt zum Vertippen ein. Deshalb wird zuerst am Fragezeichen getrennt, sonst am letzten
    Schrägstrich vor der Grenze."""
    anzeige = link_anzeige(url)
    if not anzeige:
        return []
    if len(anzeige) <= breite:
        return [anzeige]
    if "?" in anzeige:
        kopf, rest = anzeige.split("?", 1)
        return [kopf + "?", rest]
    schnitt = anzeige.rfind("/", 0, breite)
    if schnitt <= 0:
        schnitt = breite
    return [anzeige[:schnitt + 1], anzeige[schnitt + 1:]]


def qr_png_bytes(url: str | None, scale: int = 6) -> bytes | None:
    """QR-Code als PNG-Bytes für das PDF - None bei fehlender URL oder Fehler.

    segno ist bereits Abhängigkeit (requirements.txt), es kommt also kein Paket dazu.
    Der Aufruf darf das PDF nie scheitern lassen: im Zweifel kein QR-Code."""
    ziel = (url or "").strip()
    if not ziel:
        return None
    try:
        import segno
        puffer = BytesIO()
        segno.make(ziel, error="m").save(puffer, kind="png", scale=scale, border=1)
        return puffer.getvalue()
    except Exception:
        return None
