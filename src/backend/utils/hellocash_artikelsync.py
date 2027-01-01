"""
Issue #647 Stufe 2: Artikel, Dienstleistungen, Warengruppen und Lagerbestand mit helloCash abgleichen.

Opt-in (unternehmen.hellocash_artikel_abgleich), läuft mit dem Kundenabgleich im eingestellten Takt.

Stammdaten – RechnungsFee führt:
- Aktive Artikel/Dienstleistungen ohne Verknüpfung legt RechnungsFee in helloCash an (Fremdleistungen
  als Dienstleistung, Fremdleistungsgruppe → Dienstleistungskategorie, ohne Gruppe Kategorie
  „Fremdleistung“). Warengruppen/Servicegruppen werden zu Artikel-/Dienstleistungskategorien (Verknüpfung
  bereich warengruppe/servicegruppe → artikel_gruppen.id, gleichnamige vorhandene Kategorie wird
  übernommen); eine umbenannte Gruppe benennt die Kategorie mit um.
- Geänderte Felder erkennt der Abgleich wie bei den Kunden am Vergleich beider Seiten mit dem zuletzt
  abgeglichenen Stand (abgleich_stand, JSON): nur RechnungsFee geändert → nach helloCash schreiben;
  nur helloCash geändert oder beide → Abweichung, du entscheidest (`abweichung_klaeren`). Ohne Stand
  (z. B. vorhandenen Artikel verknüpft) werden Unterschiede als Abweichung gemeldet.
- Bestand, Kategorie, Kommentar und Lagereinstellungen liefert helloCash nur in der Einzelabfrage. Der
  schnelle Lauf vergleicht sie nur, wenn sie sich in RechnungsFee geändert haben (dann Einzelabfrage
  für diesen Artikel); der vollständige Lauf (App-Start, Fenster „helloCash“) fragt alle einzeln ab.

Bestand – beide Seiten buchen ihre Bewegungen, ausgetauscht werden nur Mengenänderungen, nie Bestände:
- Startpunkt je Artikel (stand["ab"]): ab dann zählen Bons. Neu in helloCash angelegt → RechnungsFee
  bucht dort seinen Bestand dazu. Verknüpfter Artikel ohne Startpunkt → RechnungsFee übernimmt einmal den
  helloCash-Bestand als Korrektur (bis dahin hat helloCash den Bestand geführt).
- helloCash → RechnungsFee: jeder abgeschlossene Bon ab dem Startpunkt wird einmal verarbeitet
  (Verknüpfung bereich bon, ziel_id 0, Positionen im Stand); Position mit verknüpftem Artikel →
  Lagerbewegung „kasse“. Ein stornierter Bon bucht genau diese Bewegungen zurück („kasse_storno“).
- RechnungsFee → helloCash: stand["bestand"] ist der Bestand in RechnungsFee beim letzten Abgleich
  (Bon-Bewegungen sind darin schon enthalten). Alles darüber hinaus (Wareneingang, Korrektur, Rechnung,
  Lieferschein, Storno …) geht als Mengenänderung an helloCash. Bucht helloCash weniger (kein
  Minusbestand erlaubt), gibt es einen Hinweis.

Committet nicht; Schreibzugriffe auf helloCash passieren sofort.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Callable

from sqlalchemy.orm import Session

from database.models import Artikel, ArtikelGruppe, HelloCashVerknuepfung, Lagerbewegung, Unternehmen, UstSatz

BEREICHE = ("artikel", "dienstleistung")
GLEICHZEITIGE_ABFRAGEN = 5   # Einzelabfragen parallel; mehr bremst helloCash mit 429 aus
# Einzelabfragen (Warengruppe, Kommentar, Lagereinstellungen, Startbestand) je Lauf. Bei tausenden
# Artikeln wären alle auf einmal Minuten: der Hintergrund prüft je Lauf eine Etappe, die am längsten
# nicht geprüften zuerst; von Hand nur wenige noch nie geprüfte, damit das Fenster schnell bleibt.
ETAPPE_HINTERGRUND = 80   # mit ZF_ETAPPE zusammen unter vier Minuten (60 Abfragen/min erlaubt)
ETAPPE_HAND = 30
# Fremdleistungen kennt helloCash nicht: sie gehen als Dienstleistung, ihre Fremdleistungsgruppe wird eine
# Dienstleistungskategorie (Verknüpfung wie Servicegruppen unter „servicegruppe“), ohne Gruppe FREMD_KATEGORIE
GRUPPEN_BEREICH = {"artikel": "warengruppe", "dienstleistung": "servicegruppe"}
TYPEN = {"artikel": ("artikel",), "dienstleistung": ("dienstleistung", "fremdleistung")}
FREMD_KATEGORIE = "Fremdleistung"
FELDER: dict[str, list[tuple[str, str]]] = {
    "artikel": [
        ("name", "Bezeichnung"), ("code", "Artikelcode"), ("ean", "EAN"), ("preis", "Preis brutto"),
        ("steuersatz", "Steuersatz"), ("einheit", "Einheit"), ("ek", "Einkaufspreis"), ("aktiv", "Aktiv"), ("gruppe", "Warengruppe"),
        ("beschreibung", "Beschreibung"), ("lager", "Bestand führen"), ("mindestbestand", "Mindestbestand"),
        ("minusbestand", "Minusbestand erlaubt"),
    ],
    "dienstleistung": [
        ("name", "Bezeichnung"), ("ean", "EAN"), ("preis", "Preis brutto"), ("steuersatz", "Steuersatz"),
        ("aktiv", "Aktiv"), ("gruppe", "Servicegruppe"), ("beschreibung", "Beschreibung"),
    ],
}
DETAIL = {"gruppe", "beschreibung", "lager", "mindestbestand", "minusbestand"}
BESTAND_BESCHREIBUNG = "RechnungsFee"


def _t(wert: Any) -> str:
    return str(wert).strip() if wert is not None else ""


def _zahl(wert: Any) -> Decimal | None:
    s = _t(wert).replace(",", ".")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _geld(wert: Any) -> str:
    d = _zahl(wert)
    return format(d.quantize(Decimal("0.01"), ROUND_HALF_UP), "f") if d is not None else ""


def _ek(wert: Any) -> str:
    d = _zahl(wert)
    return "" if not d else _geld(d)   # helloCash: 0 = kein Einkaufspreis


def _menge(wert: Any) -> str:
    d = _zahl(wert)
    if d is None:
        return "0"
    d = d.quantize(Decimal("0.001"), ROUND_HALF_UP)
    return "0" if d == 0 else format(d.normalize(), "f")


def _ja(wert: Any) -> str:
    return "1" if str(wert).lower() in ("true", "1") else "0"


def _einheit(wert: Any) -> str:
    from utils.hellocash_uebernahme import _einheit as einheit
    return einheit(wert)


def jetzt_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _zeit(wert: Any) -> datetime | None:
    try:
        z = datetime.fromisoformat(_t(wert).replace("Z", "+00:00"))
    except ValueError:
        return None
    return z if z.tzinfo else z.replace(tzinfo=timezone.utc)


def stand_lesen(v: HelloCashVerknuepfung) -> dict:
    try:
        stand = json.loads(v.abgleich_stand) if v.abgleich_stand else {}
    except ValueError:
        stand = {}
    return stand if isinstance(stand, dict) else {}


def stand_setzen(v: HelloCashVerknuepfung, stand: dict) -> None:
    v.abgleich_stand = json.dumps(stand, ensure_ascii=False, sort_keys=True)


def _name(a: Artikel) -> str:
    return f"{a.artikelnummer} {a.bezeichnung}"


# ── vergleichbare Werte ──────────────────────────────────────────────────────────────────────

def _ean(wert: Any) -> str:
    """Vergleichswert der EAN: helloCash entfernt führende Nullen beim Speichern."""
    return _t(wert).lstrip("0")


def stand_rf(a: Artikel, bereich: str) -> dict:
    s = {
        "name": _t(a.bezeichnung)[:150], "ean": _ean(a.ean),
        "preis": _geld(a.vk_brutto), "steuersatz": _geld(a.steuersatz), "aktiv": "1" if a.aktiv else "0",
        "gruppe": _t(a.gruppe_obj.name) if a.gruppe_obj else (FREMD_KATEGORIE if a.typ == "fremdleistung" else ""),
        "beschreibung": _t(a.beschreibung),
    }
    if bereich == "artikel":
        s.update(code=_t(a.artikelcode)[:20], einheit=_t(a.einheit) or "Stück", ek=_ek(a.ek_netto),
                 lager="1" if a.lager_aktiv else "0",
                 mindestbestand=_menge(a.mindestbestand), minusbestand="1" if a.minusbestand_erlaubt else "0")
    return s


def ist_detail(hc: dict) -> bool:
    return "category_id" in hc or "category" in hc


def _hc_gruppe(db: Session, hc: dict, bereich: str) -> str:
    """Name der Kategorie in helloCash; ist sie mit einer RechnungsFee-Gruppe verknüpft, deren
    aktueller Name (eine umbenannte Gruppe benennt die Kategorie im selben Lauf mit um)."""
    kat = hc.get("category") if isinstance(hc.get("category"), dict) else None
    kat_id = hc.get("category_id") if hc.get("category_id") is not None else (kat or {}).get("id")
    if kat_id in (None, 0, "0"):
        return ""
    v = db.query(HelloCashVerknuepfung).filter_by(bereich=GRUPPEN_BEREICH[bereich], hellocash_id=str(kat_id)).first()
    g = db.get(ArtikelGruppe, v.ziel_id) if v else None
    return _t(g.name) if g else _t((kat or {}).get("name"))


def stand_hc(db: Session, hc: dict, bereich: str) -> dict:
    s = {
        "name": _t(hc.get("name")), "ean": _ean(hc.get("ean_code")),
        "preis": _geld(hc.get("gross_selling_price")), "steuersatz": _geld(hc.get("tax_rate")),
        "aktiv": "1" if hc.get("status", "active") == "active" else "0",
    }
    if bereich == "artikel":
        s.update(code=_t(hc.get("code")), einheit=_einheit(hc.get("unit")), ek=_ek(hc.get("purchase_price")))
    if ist_detail(hc):
        s.update(gruppe=_hc_gruppe(db, hc, bereich), beschreibung=_t(hc.get("comment")))
        if bereich == "artikel":
            s.update(lager="0" if str(hc.get("stock_status")) == "2" else "1",
                     mindestbestand=_menge(hc.get("min_stocks")), minusbestand=_ja(hc.get("negative_stock")))
    return s


# ── Kategorien ───────────────────────────────────────────────────────────────────────────────

class _Kategorien:
    """Warengruppe/Servicegruppe ↔ Kategorie in helloCash (anlegen, umbenennen)."""

    def __init__(self, db: Session, token: str, hinweise: list[str]):
        self.db, self.token, self.hinweise = db, token, hinweise
        self._liste: dict[str, list[dict]] = {}

    def liste(self, bereich: str) -> list[dict]:
        from utils import hellocash
        if bereich not in self._liste:
            self._liste[bereich] = hellocash.kategorien(self.token, bereich)
        return self._liste[bereich]

    def fuer_artikel(self, bereich: str, a: Artikel) -> int | None:
        """Kategorie eines Artikels; Fremdleistung ohne Gruppe → Kategorie „Fremdleistung“."""
        return self.id_fuer(bereich, a.gruppe_obj, fremd=a.typ == "fremdleistung")

    def id_fuer(self, bereich: str, gruppe: ArtikelGruppe | None, fremd: bool = False) -> int | None:
        from utils import hellocash
        if gruppe is None:
            if not fremd:
                return None
            # gemeinsame Kategorie ohne Verknüpfung (gehört keiner Gruppe), per Name gefunden oder angelegt
            treffer = [k for k in self.liste(bereich) if _t(k.get("name")).lower() == FREMD_KATEGORIE.lower()]
            if treffer:
                return int(treffer[0]["id"])
            neu = hellocash.kategorie_anlegen(self.token, bereich, FREMD_KATEGORIE)
            self.liste(bereich).append(neu)
            return int(neu["id"])
        gb = GRUPPEN_BEREICH[bereich]
        v = self.db.query(HelloCashVerknuepfung).filter_by(bereich=gb, ziel_id=gruppe.id).first()
        if v:
            return int(v.hellocash_id)
        name = _t(gruppe.name)
        treffer = [k for k in self.liste(bereich) if _t(k.get("name")).lower() == name.lower()]
        if treffer:
            hc_id = str(treffer[0]["id"])
        else:
            neu = hellocash.kategorie_anlegen(self.token, bereich, name)
            self.liste(bereich).append(neu)
            hc_id = str(neu["id"])
        if not self.db.query(HelloCashVerknuepfung).filter_by(bereich=gb, hellocash_id=hc_id).first():
            self.db.add(HelloCashVerknuepfung(bereich=gb, hellocash_id=hc_id, ziel_id=gruppe.id))
            self.db.flush()
        return int(hc_id)

    def namen_abgleichen(self) -> None:
        """Umbenannte Gruppen: Kategorie in helloCash mit umbenennen. Gelöschte Gruppen: Verknüpfung lösen."""
        from utils import hellocash
        for bereich, gb in GRUPPEN_BEREICH.items():
            links = self.db.query(HelloCashVerknuepfung).filter_by(bereich=gb).all()
            if not links:
                continue
            nach_id = {str(k.get("id")): k for k in self.liste(bereich)}
            for v in links:
                g = self.db.get(ArtikelGruppe, v.ziel_id)
                kat = nach_id.get(v.hellocash_id)
                if g is None or kat is None:
                    self.db.delete(v)
                    continue
                if _t(kat.get("name")) != _t(g.name):
                    try:
                        hellocash.kategorie_aendern(self.token, bereich, v.hellocash_id, {"name": _t(g.name)[:100]})
                        kat["name"] = g.name
                    except hellocash.HelloCashFehler as e:
                        self.hinweise.append(f"Kategorie „{g.name}“: Umbenennen in helloCash fehlgeschlagen ({e}).")
            self.db.flush()


# ── nach helloCash schreiben ─────────────────────────────────────────────────────────────────

def _lagermodus(a: Artikel) -> int:
    """helloCash stock_status: 0 = führen mit Warnung beim Mindestbestand, 1 = ohne Warnung, 2 = nicht führen."""
    if not a.lager_aktiv:
        return 2
    return 0 if (a.mindestbestand or 0) > 0 else 1


def _hc_daten(a: Artikel, bereich: str, felder: list[str], hc: dict | None, kategorie_id: Callable[[], int | None]) -> dict:
    """Teildatensatz für POST/PUT mit den Werten aus RechnungsFee."""
    daten: dict[str, Any] = {}
    for feld in felder:
        if feld == "name":
            daten["name"] = _t(a.bezeichnung)[:150]
        elif feld == "code":
            daten["code"] = _t(a.artikelcode)[:20] or None
        elif feld == "ean":
            daten["ean_code"] = _t(a.ean) or None
        elif feld in ("preis", "steuersatz"):
            brutto = Decimal(a.vk_brutto).quantize(Decimal("0.01"), ROUND_HALF_UP)
            daten["gross_selling_price"] = float(brutto)
            daten["tax_rate"] = float(a.steuersatz)
            # helloCash leitet den Nettopreis selbst aus Brutto und Steuersatz ab und lehnt
            # Abweichungen über 1 Cent ab – daher genauso ableiten statt vk_netto zu senden
            daten["net_selling_price"] = float(
                (brutto / (1 + Decimal(a.steuersatz) / 100)).quantize(Decimal("0.0001"), ROUND_HALF_UP))
        elif feld == "einheit":
            daten["unit"] = (_t(a.einheit) or "Stück")[:25]
        elif feld == "ek":
            daten["purchase_price"] = float(a.ek_netto) if a.ek_netto else 0
        elif feld == "aktiv":
            daten["status"] = "active" if a.aktiv else "inactive"
        elif feld == "gruppe":
            daten["category_id"] = kategorie_id()
        elif feld == "beschreibung":
            daten["comment"] = _t(a.beschreibung) or None
        elif feld in ("lager", "mindestbestand", "minusbestand"):
            daten["stock_status"] = _lagermodus(a)
            daten["min_stocks"] = float(a.mindestbestand or 0)
            daten["negative_stock"] = bool(a.minusbestand_erlaubt)
    return daten


# ── in RechnungsFee übernehmen ───────────────────────────────────────────────────────────────

def _preise_neu(db: Session, a: Artikel) -> None:
    from api.artikel import _berechne_preise
    unt = db.query(Unternehmen).first()
    a.vk_brutto, a.vk_netto, a.ek_brutto = _berechne_preise(
        Decimal(a.vk_brutto), Decimal(a.vk_netto) if a.vk_netto is not None else None, a.vk_eingabe or "brutto",
        a.ek_netto, Decimal(a.steuersatz), bool(a.differenzbesteuerung), bool(unt and unt.ist_kleinunternehmer))


def _ean_pruefen(db: Session, a: Artikel, wert: Any) -> str | None:
    """EAN aus helloCash für RechnungsFee: gültig und bei keinem anderen Artikel eingetragen."""
    from api.schemas_artikel import ean_normalisieren
    ean = ean_normalisieren(_t(wert))   # ValueError bei ungültiger EAN
    if ean:
        anderer = db.query(Artikel).filter(Artikel.ean == ean, Artikel.id != a.id).first()
        if anderer:
            raise ValueError(f"Die EAN {ean} ist schon beim Artikel {anderer.artikelnummer} eingetragen.")
    return ean


def ean_nachtragen(db: Session, a: Artikel, hc: dict, bereich: str, alt: dict | None) -> None:
    """Migration 239: Bis dahin stand die EAN im Artikelcode (Übernahme: Code, sonst EAN). Ist das
    EAN-Feld noch nie abgeglichen worden, übernimmt RechnungsFee die EAN aus helloCash einmal und
    leert den Artikelcode, wenn er nur die EAN enthielt."""
    if a.ean or (alt is not None and "ean" in alt):
        return
    hc_ean = _ean(hc.get("ean_code"))
    if not hc_ean:
        return
    try:
        ean = _ean_pruefen(db, a, hc.get("ean_code"))
    except ValueError:
        return
    if _ean(a.artikelcode) == hc_ean and (bereich == "dienstleistung" or not _t(hc.get("code"))):
        a.artikelcode = None
    a.ean = ean
    db.flush()


def servicegruppe_nachtragen(db: Session, a: Artikel, hc: dict, bereich: str, alt: dict | None) -> None:
    """Die Übernahme ließ die Servicegruppe bis v0.7.22 weg: noch nie abgeglichen und in RechnungsFee
    leer → einmal aus helloCash übernehmen statt für jede Dienstleistung eine Abweichung zu melden."""
    from utils.hellocash_uebernahme import servicegruppe_fehlt
    if bereich == "dienstleistung" and servicegruppe_fehlt(a, alt) and _hc_gruppe(db, hc, bereich):
        _nach_rf(db, a, "gruppe", hc, bereich)
        db.refresh(a, ["gruppe_obj"])


def _nach_rf(db: Session, a: Artikel, feld: str, hc: dict, bereich: str) -> None:
    """Wert aus helloCash übernehmen. ValueError, wenn er in RechnungsFee nicht geht."""
    if feld == "name":
        a.bezeichnung = _t(hc.get("name"))[:200] or a.bezeichnung
    elif feld == "code":
        a.artikelcode = _t(hc.get("code"))[:100] or None
    elif feld == "ean":
        a.ean = _ean_pruefen(db, a, hc.get("ean_code"))
    elif feld == "preis":
        preis = _zahl(hc.get("gross_selling_price"))
        if preis is None:
            raise ValueError("helloCash liefert keinen Preis.")
        a.vk_brutto, a.vk_eingabe = preis, "brutto"
        _preise_neu(db, a)
    elif feld == "steuersatz":
        satz = (_zahl(hc.get("tax_rate")) or Decimal("0")).quantize(Decimal("0.01"))
        saetze = {Decimal(s.satz) for s in db.query(UstSatz).filter(UstSatz.ist_aktiv == True).all()}  # noqa: E712
        if satz not in saetze:
            raise ValueError(f"Steuersatz {_geld(satz).replace('.', ',')} % ist unter MwSt.-Sätze nicht eingerichtet.")
        a.steuersatz = satz
        _preise_neu(db, a)
    elif feld == "einheit":
        a.einheit = _einheit(hc.get("unit"))
    elif feld == "ek":
        ek = _zahl(hc.get("purchase_price"))
        a.ek_netto = ek.quantize(Decimal("0.01")) if ek else None
        _preise_neu(db, a)
    elif feld == "aktiv":
        a.aktiv = hc.get("status", "active") == "active"
    elif feld == "gruppe":
        name = _hc_gruppe(db, hc, bereich)
        typ = a.typ if a.typ in TYPEN.get(bereich, ()) else bereich
        if not name or (typ == "fremdleistung" and name == FREMD_KATEGORIE
                        and not db.query(ArtikelGruppe).filter_by(typ=typ, name=name).first()):
            a.gruppe_id = None   # Kategorie „Fremdleistung“ = Fremdleistung ohne Gruppe
        else:
            from utils.hellocash_uebernahme import _Lauf
            a.gruppe_id = _Lauf(db, bestaende=False).gruppe(typ, name)
    elif feld == "beschreibung":
        a.beschreibung = _t(hc.get("comment")) or None
    elif feld == "lager":
        an = str(hc.get("stock_status")) != "2"
        unt = db.query(Unternehmen).first()
        if an and not (unt and unt.lagerführung_aktiv):
            raise ValueError("Die Lagerführung ist unter Funktionen ausgeschaltet.")
        a.lager_aktiv = an
    elif feld == "mindestbestand":
        a.mindestbestand = _zahl(hc.get("min_stocks")) or Decimal("0")
    elif feld == "minusbestand":
        a.minusbestand_erlaubt = _ja(hc.get("negative_stock")) == "1"
    db.flush()


# ── Abgleich ─────────────────────────────────────────────────────────────────────────────────

class _Abgleich:
    def __init__(self, db: Session, token: str, hintergrund: bool, vorab: dict | None = None):
        # hintergrund: Takt/App-Start, darf dauern → Etappe von ETAPPE_HINTERGRUND Einzelabfragen.
        # Von Hand (Fenster) nur Listen, RF-Änderungen und wenige noch nie geprüfte (ETAPPE_HAND).
        # vorab: außerhalb der Sperre geholte Etappe (details_vorholen) – dann keine eigene Etappe.
        self.db, self.token, self.hintergrund = db, token, hintergrund
        self.vorab = vorab
        self._budget = 0 if vorab is not None else (ETAPPE_HINTERGRUND if hintergrund else ETAPPE_HAND)
        self.ausstehend: set[tuple[str, str]] = set()   # noch nie einzeln geprüft (erster Abgleich)
        self.unt = db.query(Unternehmen).first()
        self.lager = bool(self.unt and self.unt.lagerführung_aktiv)
        self.geaendert: list[dict] = []
        self.angelegt: list[dict] = []
        self.abweichungen: list[dict] = []
        self.hinweise: list[str] = []
        self.bestand: list[dict] = []
        self.kategorien = _Kategorien(db, token, self.hinweise)
        self.jetzt = jetzt_iso()
        self._neu_ids: set[str] = set()

    # -- Stammdaten -----------------------------------------------------------------------------
    def stammdaten(self, listen: dict[str, list[dict]]) -> dict[str, dict[str, dict]]:
        """Liefert je Bereich die (ggf. per Einzelabfrage ergänzten) helloCash-Einträge nach ID."""
        self.kategorien.namen_abgleichen()
        hc_alle: dict[str, dict[str, dict]] = {}
        for bereich in BEREICHE:
            hc_nach_id = {str(h.get("id")): h for h in listen.get(bereich, [])}
            hc_alle[bereich] = hc_nach_id
            verknuepft: set[str] = set()
            links = self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich).order_by(HelloCashVerknuepfung.id).all()
            self._details_vorab(bereich, links, hc_nach_id)
            for v in links:
                a = self.db.get(Artikel, v.ziel_id)
                if a is None:
                    self.db.delete(v)
                    continue
                verknuepft.add(v.hellocash_id)
                hc = hc_nach_id.get(v.hellocash_id)
                if hc is None:
                    continue   # in helloCash gelöscht: nichts tun, Bestand bleibt unverändert
                hc = self._vergleichen(bereich, v, a, hc)
                hc_nach_id[v.hellocash_id] = hc
            self._neue_anlegen(bereich, hc_nach_id)
            ohne = [h for i, h in hc_nach_id.items() if i not in verknuepft and i not in self._neu_ids
                    and h.get("status", "active") == "active"]
            if ohne:
                art = "Artikel" if bereich == "artikel" else "Dienstleistungen"
                self.hinweise.append(
                    f"{len(ohne)} {art} in helloCash {'ist' if len(ohne) == 1 else 'sind'} mit nichts in RechnungsFee "
                    "verknüpft. Übernehmen kannst du sie unter Einstellungen → Unternehmen → POS → „Stammdaten übernehmen“.")
        self.db.flush()
        return hc_alle

    def _rf_detail_geaendert(self, bereich: str, v: HelloCashVerknuepfung, a: Artikel, hc: dict) -> bool:
        """Detailfeld in RechnungsFee seit dem letzten Abgleich geändert → Einzelabfrage sofort nötig."""
        if ist_detail(hc):
            return False
        alt = stand_lesen(v).get("felder")
        if alt is None:
            return False
        rf = stand_rf(a, bereich)
        return any(rf.get(f) != alt.get(f) for f in DETAIL if f in rf)

    def _noch_nie_geprueft(self, bereich: str, v: HelloCashVerknuepfung, a: Artikel) -> bool:
        """Erster Abgleich: kein Stand oder (geführter Artikel) noch ohne Startbestand."""
        stand = stand_lesen(v)
        return stand.get("felder") is None or (bereich == "artikel" and self.lager and self._gefuehrt(a)
                                               and "ab" not in stand)

    def _details_vorab(self, bereich: str, links: list[HelloCashVerknuepfung], hc_nach_id: dict[str, dict]) -> None:
        """Einzelabfragen gleichzeitig statt nacheinander. Immer: in RechnungsFee geänderte Detailfelder.
        Dazu im Rahmen der Etappe zuerst noch nie geprüfte, im Hintergrund danach die am längsten
        nicht geprüften. Fehlgeschlagene (geänderte) holt _vergleichen einzeln nach und meldet sie."""
        from concurrent.futures import ThreadPoolExecutor
        from utils import hellocash

        sofort, erstmals, rest = [], [], []
        for v in links:
            a = self.db.get(Artikel, v.ziel_id)
            hc = hc_nach_id.get(v.hellocash_id)
            if a is None or hc is None or ist_detail(hc):
                continue
            geholt = (self.vorab or {}).get((bereich, v.hellocash_id))
            if geholt and geholt[0] == v.abgleich_stand:
                # vorab geholt und der Stand ist seitdem unverändert (kein Lauf dazwischen) → verwenden
                hc_nach_id[v.hellocash_id] = hc = {**hc, **geholt[1]}
                continue
            if self._rf_detail_geaendert(bereich, v, a, hc):
                sofort.append(v.hellocash_id)
            elif self._noch_nie_geprueft(bereich, v, a):
                erstmals.append(v.hellocash_id)
            elif self.hintergrund:
                rest.append((stand_lesen(v).get("geprueft") or "", v.hellocash_id))
        rest.sort()
        auswahl = (erstmals + [i for _, i in rest])[:max(self._budget, 0)]
        self._budget -= len(auswahl)
        ids = sofort + auswahl
        if not ids:
            return

        def holen(hc_id: str):
            try:
                return hc_id, hellocash.stammdatum(self.token, bereich, hc_id)
            except hellocash.HelloCashFehler:
                return hc_id, None

        with ThreadPoolExecutor(max_workers=GLEICHZEITIGE_ABFRAGEN) as pool:
            for hc_id, detail in pool.map(holen, ids):
                if detail is not None:
                    hc_nach_id[hc_id] = {**hc_nach_id[hc_id], **detail}

    def _vergleichen(self, bereich: str, v: HelloCashVerknuepfung, a: Artikel, hc: dict) -> dict:
        from utils import hellocash
        from utils.hellocash_uebernahme import minus_erlaubnis_fehlt

        stand = stand_lesen(v)
        alt = stand.get("felder")
        ean_nachtragen(self.db, a, hc, bereich, alt)
        if alt is not None and "ean" not in alt:
            alt["ean"] = _ean(hc.get("ean_code"))   # Feld neu (Migration 239): helloCash-Wert war der gemeinsame Stand
        rf = stand_rf(a, bereich)
        if self._rf_detail_geaendert(bereich, v, a, hc):   # vorab nicht geholt (Fehler) → einzeln nachholen
            try:
                hc = {**hc, **hellocash.stammdatum(self.token, bereich, v.hellocash_id)}
            except hellocash.HelloCashFehler as e:
                self.hinweise.append(f"{_name(a)}: Einzelabfrage in helloCash fehlgeschlagen ({e}).")
        if alt is None and not ist_detail(hc):
            # erster Abgleich ohne Einzelabfrage (nicht in dieser Etappe): später vollständig vergleichen
            self.ausstehend.add((bereich, v.hellocash_id))
            return hc
        if ist_detail(hc):
            stand["geprueft"] = self.jetzt
            servicegruppe_nachtragen(self.db, a, hc, bereich, alt)
            if bereich == "artikel" and _ja(hc.get("negative_stock")) == "1" and minus_erlaubnis_fehlt(a, alt):
                a.minusbestand_erlaubt = True   # bis v0.7.22 kam beim Verknüpfen nur der Minusbestand mit
            rf = stand_rf(a, bereich)
        hcv = stand_hc(self.db, hc, bereich)
        felder = [f for f, _ in FELDER[bereich] if f in hcv]
        neu = dict(alt or {})
        nach_hc, konflikt = [], []
        geaendert: dict[str, str] = {}   # Feld → wo seit dem letzten Abgleich geändert
        for feld in felder:
            if alt is None or feld not in alt:
                if rf[feld] == hcv[feld]:
                    neu[feld] = rf[feld]
                else:
                    konflikt.append(feld)
                    geaendert[feld] = "neu"
                continue
            r_neu, h_neu = rf[feld] != alt[feld], hcv[feld] != alt[feld]
            if rf[feld] == hcv[feld]:
                neu[feld] = rf[feld]
            elif h_neu:
                konflikt.append(feld)   # RechnungsFee führt: Änderungen an der Kasse nie stillschweigend
                geaendert[feld] = "beide" if r_neu else "hellocash"
            elif r_neu:
                nach_hc.append(feld)
        if nach_hc:
            try:
                daten = _hc_daten(a, bereich, nach_hc, hc, lambda: self.kategorien.fuer_artikel(bereich, a))
                hellocash.stammdatum_aendern(self.token, bereich, v.hellocash_id, daten)
                for feld in nach_hc:
                    neu[feld] = rf[feld]
                self.geaendert.append({"artikel_id": a.id, "name": _name(a), "nach_hellocash": [dict(FELDER[bereich])[f] for f in nach_hc]})
            except hellocash.HelloCashFehler as e:
                self.hinweise.append(f"{_name(a)}: Änderung an helloCash fehlgeschlagen ({e}). Neuer Versuch beim nächsten Abgleich.")
        stand["felder"] = neu
        stand_setzen(v, stand)
        if "beide" in geaendert.values() and not hc.get("updated_at"):
            # Zeitstempel gibt es nur in der Einzelabfrage – als Entscheidungshilfe nachholen
            try:
                hc = {**hc, **hellocash.stammdatum(self.token, bereich, v.hellocash_id)}
            except hellocash.HelloCashFehler:
                pass
        if konflikt:
            self.abweichungen.append({
                "bereich": bereich, "hellocash_id": v.hellocash_id, "artikel_id": a.id,
                "artikelnummer": a.artikelnummer, "name": a.bezeichnung,
                "felder": [{"feld": f, "label": dict(FELDER[bereich])[f], "rechnungsfee": _anzeige(rf[f], f),
                            "hellocash": _anzeige(hcv[f], f), "geaendert": geaendert[f]} for f in konflikt],
                "zeit_rf": _zeit_iso(a.aktualisiert_am), "zeit_hc": _zeit_iso(hc.get("updated_at")),
            })
        return hc

    def _neue_anlegen(self, bereich: str, hc_nach_id: dict[str, dict]) -> None:
        from utils import hellocash

        vergeben = {v.ziel_id for v in self.db.query(HelloCashVerknuepfung).filter(
            HelloCashVerknuepfung.bereich.in_(BEREICHE)).all()}
        neue = (self.db.query(Artikel).filter(Artikel.aktiv == True, Artikel.typ.in_(TYPEN[bereich]))  # noqa: E712
                .order_by(Artikel.id).all())
        for a in neue:
            if a.id in vergeben:
                continue
            felder = [f for f, _ in FELDER[bereich]]
            try:
                daten = _hc_daten(a, bereich, felder, None, lambda a=a: self.kategorien.fuer_artikel(bereich, a))
                if bereich == "artikel" and not (self.lager and a.lager_aktiv):
                    daten["stock_status"] = 2
                neu = hellocash.stammdatum_anlegen(self.token, bereich, daten)
            except hellocash.HelloCashFehler as e:
                self.hinweise.append(f"{_name(a)}: Anlegen in helloCash fehlgeschlagen ({e}). Neuer Versuch beim nächsten Abgleich.")
                continue
            hc_id = str(neu["id"])
            v = HelloCashVerknuepfung(bereich=bereich, hellocash_id=hc_id, ziel_id=a.id)
            stand: dict[str, Any] = {"felder": stand_rf(a, bereich)}
            if bereich == "artikel" and self.lager and a.lager_aktiv:
                bestand = Decimal(a.bestand_aktuell or 0)
                gebucht = Decimal("0")
                if bestand:
                    try:
                        gebucht = hellocash.bestand_aendern(self.token, hc_id, bestand, BESTAND_BESCHREIBUNG)
                    except hellocash.HelloCashFehler as e:
                        self.hinweise.append(f"{_name(a)}: Bestand in helloCash nicht gebucht ({e}).")
                        gebucht = None
                if gebucht is not None:
                    stand.update(bestand=str(bestand), ab=self.jetzt)
                    if gebucht != bestand:
                        self.hinweise.append(f"{_name(a)}: helloCash hat nur {_menge(gebucht)} statt {_menge(bestand)} gebucht.")
            stand_setzen(v, stand)
            self.db.add(v)
            self.db.flush()
            self._neu_ids.add(hc_id)
            hc_nach_id[hc_id] = {**neu, "stocks": a.bestand_aktuell}
            self.angelegt.append({"artikel_id": a.id, "name": _name(a), "bereich": bereich})

    # -- Bestand --------------------------------------------------------------------------------
    def _gefuehrt(self, a: Artikel | None) -> bool:
        return bool(self.lager and a is not None and a.lager_aktiv)

    def bestand_abgleichen(self, hc_artikel: dict[str, dict]) -> None:
        from utils import hellocash

        if not self.lager:
            return
        links = self.db.query(HelloCashVerknuepfung).filter_by(bereich="artikel").order_by(HelloCashVerknuepfung.id).all()
        # 1. Startpunkt: verknüpfte Artikel ohne Startpunkt übernehmen einmal den helloCash-Bestand
        for v in links:
            a = self.db.get(Artikel, v.ziel_id)
            stand = stand_lesen(v)
            if not self._gefuehrt(a) or "ab" in stand:
                continue
            hc = hc_artikel.get(v.hellocash_id)
            if hc is None:
                continue
            if "stocks" not in hc:
                # Bestand nur aus der Einzelabfrage – kommt mit seiner Etappe (Verkäufe zählen ab dann)
                self.ausstehend.add(("artikel", v.hellocash_id))
                continue
            if str(hc.get("stock_status")) == "2":
                continue
            neu = (_zahl(hc.get("stocks")) or Decimal("0")).quantize(Decimal("0.001"))
            alt = Decimal(a.bestand_aktuell or 0)
            if neu != alt:
                a.bestand_aktuell = neu
                self.db.add(Lagerbewegung(artikel_id=a.id, rechnung_id=None, menge=neu - alt, art="korrektur",
                                          kommentar="Bestand aus helloCash übernommen"))
                self.bestand.append({"artikel_id": a.id, "name": _name(a), "text": f"Bestand aus helloCash übernommen: {_menge(neu)}"})
            if neu < 0 and not a.minusbestand_erlaubt and _ja(hc.get("negative_stock")) == "1":
                # Minusbestand übernommen → auch die Erlaubnis dazu, statt sie als Abweichung zu melden
                a.minusbestand_erlaubt = True
                stand.setdefault("felder", {})["minusbestand"] = "1"
                for abw in self.abweichungen:
                    if (abw["bereich"], abw["hellocash_id"]) == ("artikel", v.hellocash_id):
                        abw["felder"] = [f for f in abw["felder"] if f["feld"] != "minusbestand"]
                self.abweichungen = [abw for abw in self.abweichungen if abw["felder"]]
            stand.update(bestand=str(neu), ab=self.jetzt)
            stand_setzen(v, stand)
        self.db.flush()

        # 2. Bons aus helloCash
        self._bons(links)

        # 3. eigene Bewegungen nach helloCash
        for v in links:
            a = self.db.get(Artikel, v.ziel_id)
            stand = stand_lesen(v)
            if not self._gefuehrt(a) or "ab" not in stand:
                continue
            alt = Decimal(stand.get("bestand") or "0")
            delta = Decimal(a.bestand_aktuell or 0) - alt
            if not delta:
                continue
            try:
                gebucht = hellocash.bestand_aendern(self.token, v.hellocash_id, delta, BESTAND_BESCHREIBUNG)
            except hellocash.HelloCashFehler as e:
                self.hinweise.append(f"{_name(a)}: Bestandsänderung an helloCash fehlgeschlagen ({e}). Neuer Versuch beim nächsten Abgleich.")
                continue
            stand["bestand"] = str(Decimal(a.bestand_aktuell or 0))
            stand_setzen(v, stand)
            self.bestand.append({"artikel_id": a.id, "name": _name(a), "text": f"nach helloCash: {'+' if delta > 0 else ''}{_menge(delta)}"})
            if gebucht != delta:
                self.hinweise.append(
                    f"{_name(a)}: helloCash hat nur {_menge(gebucht)} statt {_menge(delta)} gebucht, weil dort kein "
                    "Minusbestand erlaubt ist. Die Bestände weichen jetzt voneinander ab.")
        self.db.flush()

    def _bons(self, links: list[HelloCashVerknuepfung]) -> None:
        from utils import hellocash

        starts = {}
        for v in links:
            stand = stand_lesen(v)
            a = self.db.get(Artikel, v.ziel_id)
            z = _zeit(stand.get("ab"))
            if self._gefuehrt(a) and z:
                starts[v.hellocash_id] = (v, z)
        if not starts:
            return
        heute = date.today()
        frueh = min(z for _, z in starts.values()).astimezone().date()
        von = self.unt.hellocash_bon_stand or frueh
        verarbeitet = {v.hellocash_id: v for v in self.db.query(HelloCashVerknuepfung).filter_by(bereich="bon").all()}
        try:
            abgeschlossen = hellocash.bons(self.token, von.isoformat(), heute.isoformat(), "completed")
            storniert = hellocash.bons(self.token, frueh.isoformat(), heute.isoformat(), "cancelled")
        except hellocash.HelloCashFehler as e:
            self.hinweise.append(f"Bons aus helloCash nicht lesbar ({e}). Neuer Versuch beim nächsten Abgleich.")
            return
        fehler = False
        storno_ids = {str(b.get("id")) for b in storniert}
        neue = list({str(b.get("id")): b for b in abgeschlossen
                     if str(b.get("id")) not in verarbeitet and str(b.get("id")) not in storno_ids}.values())

        def holen(b: dict):
            try:
                return b, hellocash.bon(self.token, str(b.get("id"))), None
            except hellocash.HelloCashFehler as e:
                return b, None, e

        # Positionen gleichzeitig holen, gebucht wird danach der Reihe nach
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=GLEICHZEITIGE_ABFRAGEN) as pool:
            geholt = list(pool.map(holen, neue))
        for b, detail, e in geholt:
            bid = str(b.get("id"))
            if detail is None:
                self.hinweise.append(f"Bon {b.get('invoice_number') or bid} nicht lesbar ({e}).")
                fehler = True
                continue
            verarbeitet[bid] = self._bon_buchen(detail, starts)
        for b in storniert:
            bid = str(b.get("id"))
            v = verarbeitet.get(bid)
            if v is None:
                # vor dem ersten Lesen schon storniert: in helloCash ist nichts abgebucht
                v = HelloCashVerknuepfung(bereich="bon", hellocash_id=bid, ziel_id=0,
                                          hellocash_nummer=_t(b.get("invoice_number"))[:40] or None)
                stand_setzen(v, {"pos": [], "storno": True})
                self.db.add(v)
                verarbeitet[bid] = v
                continue
            stand = stand_lesen(v)
            if stand.get("storno"):
                continue
            self._bon_zurueck(v, stand)
        if not fehler:
            self.unt.hellocash_bon_stand = heute
        self.db.flush()

    def _bon_buchen(self, bon: dict, starts: dict) -> HelloCashVerknuepfung:
        nummer = _t(bon.get("invoice_number"))
        zeit = _zeit(bon.get("created_at"))
        pos = []
        for p in bon.get("items") or []:
            if p.get("article_id") is None:
                continue
            start = starts.get(str(p["article_id"]))
            if start is None or zeit is None or zeit < start[1]:
                continue
            v_art, _ = start
            a = self.db.get(Artikel, v_art.ziel_id)
            menge = (_zahl(p.get("quantity")) or Decimal("0")).quantize(Decimal("0.001"))
            if not menge or a is None:
                continue
            a.bestand_aktuell = Decimal(a.bestand_aktuell or 0) - menge
            self.db.add(Lagerbewegung(artikel_id=a.id, rechnung_id=None, menge=-menge, art="kasse",
                                      kommentar=f"helloCash-Bon {nummer}".strip()))
            s = stand_lesen(v_art)
            s["bestand"] = str(Decimal(s.get("bestand") or "0") - menge)
            stand_setzen(v_art, s)
            pos.append([a.id, str(menge)])
            self.bestand.append({"artikel_id": a.id, "name": _name(a), "text": f"Bon {nummer}: −{_menge(menge)}"})
        v = HelloCashVerknuepfung(bereich="bon", hellocash_id=str(bon.get("id")), ziel_id=0, hellocash_nummer=nummer[:40] or None)
        stand_setzen(v, {"pos": pos, "storno": False})
        self.db.add(v)
        self.db.flush()
        return v

    def _bon_zurueck(self, v: HelloCashVerknuepfung, stand: dict) -> None:
        for artikel_id, menge_text in stand.get("pos") or []:
            a = self.db.get(Artikel, artikel_id)
            if a is None:
                continue
            menge = Decimal(menge_text)
            a.bestand_aktuell = Decimal(a.bestand_aktuell or 0) + menge
            self.db.add(Lagerbewegung(artikel_id=a.id, rechnung_id=None, menge=menge, art="kasse_storno",
                                      kommentar=f"helloCash-Bon {v.hellocash_nummer or v.hellocash_id} storniert"))
            v_art = self.db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).first()
            if v_art is not None:
                s = stand_lesen(v_art)
                if "bestand" in s:
                    s["bestand"] = str(Decimal(s["bestand"]) + menge)
                    stand_setzen(v_art, s)
            self.bestand.append({"artikel_id": a.id, "name": _name(a),
                                 "text": f"Bon {v.hellocash_nummer or v.hellocash_id} storniert: +{_menge(menge)}"})
        stand["storno"] = True
        stand_setzen(v, stand)


def _anzeige(wert: str, feld: str) -> str:
    if feld in ("aktiv", "lager", "minusbestand"):
        return "ja" if wert == "1" else "nein"
    if feld in ("preis", "ek") and wert:
        return wert.replace(".", ",") + " €"
    if feld == "steuersatz" and wert:
        return wert.replace(".", ",") + " %"
    if feld == "mindestbestand":
        return wert.replace(".", ",")
    return wert or "–"


def _zeit_iso(wert: Any) -> str | None:
    """Zeitstempel als ISO mit Zeitzone. RechnungsFee speichert UTC ohne Zone (SQLite now())."""
    from datetime import datetime, timezone
    if not wert:
        return None
    if isinstance(wert, datetime):
        return (wert if wert.tzinfo else wert.replace(tzinfo=timezone.utc)).isoformat(timespec="seconds")
    return str(wert)


def details_vorholen(db: Session, token: str) -> dict:
    """Etappe des Hintergrund-Laufs ohne Sperre holen (nur lesen): zuerst noch nie geprüfte, dann die am
    längsten nicht geprüften, höchstens ETAPPE_HINTERGRUND. Ergebnis {(bereich, hc_id): (stand, detail)};
    der Lauf verwendet ein Detail nur, wenn der Stand der Verknüpfung noch derselbe ist."""
    from concurrent.futures import ThreadPoolExecutor
    from utils import hellocash

    pruef = _Abgleich(db, token, True)
    erstmals, rest = [], []
    for bereich in BEREICHE:
        for v in db.query(HelloCashVerknuepfung).filter_by(bereich=bereich).all():
            a = db.get(Artikel, v.ziel_id)
            if a is None:
                continue
            eintrag = (bereich, v.hellocash_id, v.abgleich_stand)
            if pruef._noch_nie_geprueft(bereich, v, a):
                erstmals.append(eintrag)
            else:
                rest.append((stand_lesen(v).get("geprueft") or "", eintrag))
    rest.sort(key=lambda x: x[0])
    auswahl = (erstmals + [e for _, e in rest])[:ETAPPE_HINTERGRUND]

    def holen(e):
        bereich, hc_id, stand = e
        try:
            return (bereich, hc_id), (stand, hellocash.stammdatum(token, bereich, hc_id, nachrangig=True))
        except hellocash.HelloCashFehler:
            return (bereich, hc_id), None

    with ThreadPoolExecutor(max_workers=GLEICHZEITIGE_ABFRAGEN) as pool:
        return {k: w for k, w in pool.map(holen, auswahl) if w is not None}


def artikel_abgleichen(db: Session, token: str, *, hintergrund: bool = False, vorab: dict | None = None) -> dict:
    """Stammdaten und Bestand abgleichen. hintergrund=True (Takt, App-Start): zusätzlich eine Etappe
    Einzelabfragen (ETAPPE_HINTERGRUND, am besten vorab per details_vorholen außerhalb der Sperre);
    von Hand nur das Nötigste, damit es schnell geht."""
    from utils import hellocash

    lauf = _Abgleich(db, token, hintergrund, vorab)
    listen = {b: hellocash.stammdaten_liste(token, b) for b in BEREICHE}
    hc = lauf.stammdaten(listen)
    lauf.bestand_abgleichen(hc["artikel"])
    if lauf.ausstehend:
        n = len(lauf.ausstehend)
        lauf.hinweise.append(
            f"Erster Abgleich: {n} verknüpfte {'Eintrag ist' if n == 1 else 'Einträge sind'} noch nicht vollständig "
            "geprüft (Bestand, Warengruppe, Lagereinstellungen). Sie folgen schrittweise mit den nächsten Abgleichen.")
    return {"angelegt": lauf.angelegt, "geaendert": lauf.geaendert, "abweichungen": lauf.abweichungen,
            "bestand": lauf.bestand, "hinweise": lauf.hinweise}


def abweichung_klaeren(db: Session, token: str, bereich: str, hellocash_id: str, auswahl: dict[str, str]) -> None:
    """Je Feld "rf" (RechnungsFee gilt → nach helloCash) oder "hc" (helloCash gilt → nach RechnungsFee)."""
    from utils import hellocash

    if bereich not in BEREICHE:
        raise ValueError("Unbekannter Bereich.")
    v = db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, hellocash_id=hellocash_id).first()
    a = db.get(Artikel, v.ziel_id) if v else None
    if a is None:
        raise ValueError("Dieser helloCash-Eintrag ist nicht verknüpft.")
    labels = dict(FELDER[bereich])
    if set(auswahl) - set(labels) or any(w not in ("rf", "hc") for w in auswahl.values()):
        raise ValueError("Ungültige Auswahl.")
    hc = hellocash.stammdatum(token, bereich, hellocash_id)
    for feld, seite in auswahl.items():
        if seite == "hc":
            _nach_rf(db, a, feld, hc, bereich)
    nach_hc = [f for f, seite in auswahl.items() if seite == "rf"]
    if nach_hc:
        hellocash.stammdatum_aendern(token, bereich, hellocash_id, _hc_daten(
            a, bereich, nach_hc, hc, lambda: _Kategorien(db, token, []).fuer_artikel(bereich, a)))
    stand = stand_lesen(v)
    felder = stand.get("felder") or {}
    rf = stand_rf(a, bereich)
    for feld in auswahl:
        felder[feld] = rf[feld]
    stand["felder"] = felder
    stand_setzen(v, stand)
    db.flush()
