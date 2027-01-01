"""
Issue #647 Stufe 1: einmalige Übernahme der Stammdaten aus helloCash.

Artikel, Dienstleistungen und Kunden aus helloCash werden mit RechnungsFee abgeglichen und
verknüpft (Tabelle `hellocash_verknuepfungen`, Grundlage für Stufe 2). Reihenfolge je Datensatz:

1. schon verknüpft → nichts tun (RechnungsFee ist ab der Übernahme führend, auch für den Bestand)
2. vorhandenen Datensatz eindeutig erkennen → nur verknüpfen, Stammdaten bleiben unverändert
   - Artikel: Artikelcode oder EAN = Artikelcode/Artikelnummer, sonst gleiche Bezeichnung
   - Dienstleistung: EAN = Artikelcode, sonst gleiche Bezeichnung
   - Kunde: gleiche E-Mail, sonst gleicher Firmenname bzw. Vor- und Nachname
3. sonst neu anlegen

Mehrdeutige Treffer werden übersprungen statt geraten. Lagerbestände (nur mit Lagerführung im
Unternehmen und bei Artikeln, deren Bestand helloCash führt) gelten als Anfangsbestand: bei neuen
Artikeln direkt, bei neu verknüpften als Bestandskorrektur im Artikel-Verlauf.

Die Funktion committet nicht. Der Endpunkt nutzt das für die Vorschau (gleicher Lauf, danach
rollback).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models import (
    Artikel, ArtikelGruppe, HelloCashVerknuepfung, Kunde, Lagerbewegung, Unternehmen, UstSatz,
)

ANREDEN = {"herr": "herr", "mr": "herr", "mr.": "herr", "frau": "frau", "mrs": "frau", "mrs.": "frau",
           "ms": "frau", "ms.": "frau"}
EINHEITEN = {"piece": "Stück", "pieces": "Stück", "stk": "Stück", "stk.": "Stück", "stück": "Stück",
             "hour": "Stunden", "hours": "Stunden", "std": "Stunden", "std.": "Stunden", "h": "Stunden"}


def _text(wert: Any) -> str:
    return str(wert).strip() if wert is not None else ""


def _zahl(wert: Any) -> Decimal | None:
    s = _text(wert).replace(",", ".")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _bestand_gefuehrt(hc: dict) -> bool:
    """helloCash stock_status: 0/1 = Bestand wird geführt, 2 = nicht geführt."""
    return str(hc.get("stock_status", "1")) != "2"


def _minus_erlaubt(hc: dict) -> bool:
    return str(hc.get("negative_stock")).lower() in ("true", "1")


def _kategorie_name(hc: dict) -> str:
    kat = hc.get("category")
    return _text(kat.get("name")) if isinstance(kat, dict) else ""


def _einheit(wert: Any) -> str:
    s = _text(wert)
    return EINHEITEN.get(s.lower(), s[:50]) if s else "Stück"


class _Lauf:
    def __init__(self, db: Session, bestaende: bool):
        self.db = db
        self.unt = db.query(Unternehmen).first()
        self.kleinunternehmer = bool(self.unt and self.unt.ist_kleinunternehmer)
        self.lager = bool(self.unt and self.unt.lagerführung_aktiv)
        self.bestaende = bestaende and self.lager
        self.saetze = {Decimal(s.satz) for s in db.query(UstSatz).filter(UstSatz.ist_aktiv == True).all()}  # noqa: E712
        self.hinweise: list[str] = []
        self.neue_kundenfelder: list[str] = []
        if bestaende and not self.lager:
            self.hinweise.append(
                "Lagerbestände wurden nicht übernommen, weil die Lagerführung unter Funktionen ausgeschaltet ist.")

    # -- Verknüpfungen ----------------------------------------------------------------------
    def verknuepfung(self, bereich: str, hc_id: str) -> int | None:
        v = self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, hellocash_id=hc_id).first()
        if not v:
            return None
        modell = Kunde if bereich == "kunde" else Artikel
        if self.db.get(modell, v.ziel_id) is None:   # Ziel gelöscht → Verknüpfung verwerfen
            self.db.delete(v)
            self.db.flush()
            return None
        return v.ziel_id

    def ziel_vergeben(self, bereich: str, ziel_id: int) -> bool:
        return self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, ziel_id=ziel_id).first() is not None

    def verknuepfen(self, bereich: str, hc_id: str, ziel_id: int) -> None:
        self.db.add(HelloCashVerknuepfung(bereich=bereich, hellocash_id=hc_id, ziel_id=ziel_id))
        self.db.flush()

    def nummer_merken(self, bereich: str, hc_id: str, nummer: str) -> None:
        """Sichtbare helloCash-Nummer an der Verknüpfung aktuell halten (Anzeige/Suche am Kunden)."""
        v = self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, hellocash_id=hc_id).first()
        if v and (v.hellocash_nummer or "") != nummer:
            v.hellocash_nummer = nummer[:40] or None
            self.db.flush()

    def eindeutig(self, bereich: str, kandidaten: list, grund: str):
        """(ziel, grund) bei genau einem freien Treffer, ('mehrdeutig', grund) bei mehreren, sonst None."""
        if not kandidaten:
            return None
        if len(kandidaten) > 1:
            return "mehrdeutig", grund
        ziel = kandidaten[0]
        if self.ziel_vergeben(bereich, ziel.id):
            return "vergeben", grund
        return ziel, grund

    # -- Hilfen Artikel ---------------------------------------------------------------------
    def gruppe(self, typ: str, name: str) -> int | None:
        name = name.strip()[:100]
        if not name:
            return None
        g = self.db.query(ArtikelGruppe).filter_by(typ=typ, name=name).first()
        if not g:
            g = ArtikelGruppe(typ=typ, name=name, aktiv=True)
            self.db.add(g)
            self.db.flush()
        return g.id

    def anfangsbestand(self, artikel: Artikel, hc: dict, zeile: dict) -> None:
        """Bestand aus helloCash bei einem gerade verknüpften Artikel als Korrektur buchen."""
        if not self.bestaende or not _bestand_gefuehrt(hc):
            return
        neu = _zahl(hc.get("stocks"))
        if neu is None:
            return
        alt = Decimal(artikel.bestand_aktuell or 0)
        artikel.lager_aktiv = True
        artikel.minusbestand_erlaubt = _minus_erlaubt(hc)
        if not artikel.mindestbestand:
            artikel.mindestbestand = _zahl(hc.get("min_stocks")) or Decimal("0")
        if neu != alt:
            artikel.bestand_aktuell = neu
            self.db.add(Lagerbewegung(artikel_id=artikel.id, rechnung_id=None, menge=neu - alt,
                                      art="korrektur", kommentar="Anfangsbestand aus helloCash"))
            zeile["bestand_alt"] = str(alt)
            zeile["bestand_neu"] = str(neu)


def _zeile(hc_id: str, name: str, aktion: str, grund: str = "", ziel=None) -> dict:
    z = {"hellocash_id": hc_id, "name": name, "aktion": aktion, "grund": grund,
         "ziel_id": None, "ziel_nummer": None}
    if ziel is not None:
        z["ziel_id"] = ziel.id
        z["ziel_nummer"] = getattr(ziel, "artikelnummer", None) or getattr(ziel, "kundennummer", None)
    return z


def _treffer_auswerten(lauf: _Lauf, bereich: str, hc_id: str, name: str, treffer) -> dict | None:
    """Gemeinsame Auswertung von eindeutig(): verknüpfen oder überspringen. None = kein Treffer."""
    if treffer is None:
        return None
    ziel, grund = treffer
    if ziel == "mehrdeutig":
        return _zeile(hc_id, name, "uebersprungen", f"mehrere Einträge mit {grund} gefunden")
    if ziel == "vergeben":
        return _zeile(hc_id, name, "uebersprungen", f"Eintrag mit {grund} ist schon mit einem anderen helloCash-Eintrag verknüpft")
    lauf.verknuepfen(bereich, hc_id, ziel.id)
    return _zeile(hc_id, name, "verknuepfen", grund, ziel)


def _ean(wert: Any) -> str:
    """EAN aus helloCash für das EAN-Feld (Migration 239); helloCash entfernt führende Nullen nicht
    immer gleich, verglichen wird deshalb ohne sie."""
    from api.schemas_artikel import ean_normalisieren
    try:
        return ean_normalisieren(_text(wert)) or ""
    except ValueError:
        return ""


def _artikel_treffer(lauf: _Lauf, typ: str, codes: list[str], name: str, ean: str = ""):
    q = lauf.db.query(Artikel).filter(Artikel.aktiv == True, Artikel.typ == typ)  # noqa: E712
    if ean:
        kandidaten = q.filter(func.ltrim(Artikel.ean, "0") == ean.lstrip("0")).all()
        if kandidaten:
            return lauf.eindeutig(typ, kandidaten, f"EAN {ean}")
    for code in codes:
        if not code:
            continue
        c = code.lower()
        kandidaten = q.filter((func.lower(Artikel.artikelcode) == c) | (func.lower(Artikel.artikelnummer) == c)).all()
        if kandidaten:
            return lauf.eindeutig(typ, kandidaten, f"Code {code}")
    if name:
        kandidaten = q.filter(func.lower(Artikel.bezeichnung) == name.lower()).all()
        if kandidaten:
            return lauf.eindeutig(typ, kandidaten, "gleicher Bezeichnung")
    return None


def _neuer_artikel(lauf: _Lauf, typ: str, *, name: str, satz: Decimal, brutto: Decimal, ek_netto,
                   code: str, beschreibung: str, einheit: str, gruppe_id, ean: str = "") -> Artikel:
    from api.artikel import _berechne_preise, _naechste_artikelnummer
    vk_brutto, vk_netto, ek_brutto = _berechne_preise(brutto, None, "brutto", ek_netto, satz, False,
                                                      lauf.kleinunternehmer)
    a = Artikel(artikelnummer=_naechste_artikelnummer(lauf.db), typ=typ, bezeichnung=name[:200],
                einheit=einheit, steuersatz=satz, vk_brutto=vk_brutto, vk_netto=vk_netto, vk_eingabe="brutto",
                ek_netto=ek_netto, ek_brutto=ek_brutto, artikelcode=code[:100] or None,
                ean=(ean if ean and not lauf.db.query(Artikel).filter(Artikel.ean == ean).first() else None),
                beschreibung=beschreibung or None, gruppe_id=gruppe_id, aktiv=True)
    lauf.db.add(a)
    lauf.db.flush()
    return a


def _satz_pruefen(lauf: _Lauf, wert: Any) -> tuple[Decimal | None, str]:
    satz = _zahl(wert)
    if satz is None:
        satz = Decimal("19")
    satz = satz.quantize(Decimal("0.01"))
    if satz not in lauf.saetze:
        return None, f"Steuersatz {format(satz.normalize(), 'f').replace('.', ',')} % ist unter MwSt.-Sätze nicht eingerichtet"
    return satz, ""


def minus_erlaubnis_fehlt(a: Artikel, felder: dict | None) -> bool:
    """Artikel im Minus ohne „Minusbestand erlaubt“, dessen Einstellung noch nie mit helloCash
    abgeglichen wurde. Beim Verknüpfen kam bis v0.7.22 nur der Bestand mit, nicht die Erlaubnis."""
    return (a.typ == "artikel" and bool(a.lager_aktiv) and (a.bestand_aktuell or 0) < 0
            and not a.minusbestand_erlaubt and "minusbestand" not in (felder or {}))


def _artikel_uebernehmen(lauf: _Lauf, liste: list[dict]) -> list[dict]:
    zeilen = []
    for hc in liste:
        hc_id = _text(hc.get("id"))
        name = _text(hc.get("name"))
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        ziel_id = lauf.verknuepfung("artikel", hc_id)
        if ziel_id:
            from utils.hellocash_artikelsync import stand_lesen
            a = lauf.db.get(Artikel, ziel_id)
            v = lauf.db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", hellocash_id=hc_id).one()
            z = _zeile(hc_id, name, "verknuepft", "", a)
            if _minus_erlaubt(hc) and minus_erlaubnis_fehlt(a, stand_lesen(v).get("felder")):
                a.minusbestand_erlaubt = True
                z["grund"] = "ergänzt: Minusbestand erlaubt"
            zeilen.append(z)
            continue
        code, ean = _text(hc.get("code")), _ean(hc.get("ean_code"))
        z = _treffer_auswerten(lauf, "artikel", hc_id, name,
                               _artikel_treffer(lauf, "artikel", [code, _text(hc.get("ean_code"))], name, ean))
        if z:
            if z["aktion"] == "verknuepfen":
                lauf.anfangsbestand(lauf.db.get(Artikel, z["ziel_id"]), hc, z)
            zeilen.append(z)
            continue
        satz, fehler = _satz_pruefen(lauf, hc.get("tax_rate"))
        if fehler:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", fehler))
            continue
        ek = _zahl(hc.get("purchase_price"))  # 0 = kein Einkaufspreis hinterlegt
        a = _neuer_artikel(
            lauf, "artikel", name=name, satz=satz, brutto=_zahl(hc.get("gross_selling_price")) or Decimal("0"),
            ek_netto=ek.quantize(Decimal("0.01")) if ek else None, code=code, ean=ean,
            beschreibung=_text(hc.get("comment")), einheit=_einheit(hc.get("unit")),
            gruppe_id=lauf.gruppe("artikel", _kategorie_name(hc)),
        )
        z = _zeile(hc_id, name, "neu", "", a)
        if lauf.bestaende and _bestand_gefuehrt(hc):
            bestand = _zahl(hc.get("stocks"))
            a.lager_aktiv = True
            a.bestand_aktuell = bestand or Decimal("0")
            a.mindestbestand = _zahl(hc.get("min_stocks")) or Decimal("0")
            a.minusbestand_erlaubt = _minus_erlaubt(hc)
            z["bestand_neu"] = str(a.bestand_aktuell)
        lauf.verknuepfen("artikel", hc_id, a.id)
        zeilen.append(z)
    return zeilen


def servicegruppe_fehlt(a: Artikel, felder: dict | None) -> bool:
    """Dienstleistung ohne Gruppe, deren Gruppe noch nie mit helloCash abgeglichen wurde (felder =
    abgeglichener Stand der Verknüpfung). Die Übernahme ließ die Servicegruppe bis v0.7.22 weg."""
    return a.typ == "dienstleistung" and a.gruppe_id is None and "gruppe" not in (felder or {})


def _servicegruppe_ergaenzen(lauf: _Lauf, hc_id: str, zeile: dict, hc: dict) -> None:
    from utils.hellocash_artikelsync import stand_lesen
    name = _kategorie_name(hc)
    a = lauf.db.get(Artikel, zeile["ziel_id"])
    v = lauf.db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung", hellocash_id=hc_id).one()
    if name and servicegruppe_fehlt(a, stand_lesen(v).get("felder")):
        a.gruppe_id = lauf.gruppe("dienstleistung", name)
        zeile["grund"] = "; ".join(t for t in (zeile["grund"], f"ergänzt: Servicegruppe {name}") if t)


def _dienstleistungen_uebernehmen(lauf: _Lauf, liste: list[dict]) -> list[dict]:
    zeilen = []
    for hc in liste:
        hc_id = _text(hc.get("id"))
        name = _text(hc.get("name"))
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        ziel_id = lauf.verknuepfung("dienstleistung", hc_id)
        if ziel_id:
            z = _zeile(hc_id, name, "verknuepft", "", lauf.db.get(Artikel, ziel_id))
            _servicegruppe_ergaenzen(lauf, hc_id, z, hc)
            zeilen.append(z)
            continue
        ean = _ean(hc.get("ean_code"))
        z = _treffer_auswerten(lauf, "dienstleistung", hc_id, name,
                               _artikel_treffer(lauf, "dienstleistung", [_text(hc.get("ean_code"))], name, ean))
        if z:
            if z["aktion"] == "verknuepfen":
                _servicegruppe_ergaenzen(lauf, hc_id, z, hc)
            zeilen.append(z)
            continue
        satz, fehler = _satz_pruefen(lauf, hc.get("tax_rate"))
        if fehler:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", fehler))
            continue
        a = _neuer_artikel(
            lauf, "dienstleistung", name=name, satz=satz,
            brutto=_zahl(hc.get("gross_selling_price")) or Decimal("0"), ek_netto=None, code="", ean=ean,
            beschreibung=_text(hc.get("comment")), einheit="Stück",
            gruppe_id=lauf.gruppe("dienstleistung", _kategorie_name(hc)),
        )
        lauf.verknuepfen("dienstleistung", hc_id, a.id)
        zeilen.append(_zeile(hc_id, name, "neu", "", a))
    return zeilen


def _kunde_treffer(lauf: _Lauf, email: str, firma: str, vorname: str, nachname: str):
    q = lauf.db.query(Kunde).filter(Kunde.aktiv == True)  # noqa: E712
    if email:
        kandidaten = q.filter(func.lower(Kunde.email) == email.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, f"E-Mail {email}")
    if firma:
        kandidaten = q.filter(func.lower(Kunde.firmenname) == firma.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, "gleichem Firmennamen")
    elif vorname and nachname:
        kandidaten = q.filter(func.lower(Kunde.vorname) == vorname.lower(),
                              func.lower(Kunde.nachname) == nachname.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, "gleichem Namen")
    return None


# Kundenfelder aus helloCash, die RechnungsFee schon als eigenes Feld hat (Bezeichnung klein)
FESTNETZ_FELDER = {"festnetz", "telefon", "festnetznummer"}


def _zusatzfeld(lauf: _Lauf, bezeichnung: str):
    """Kundenfeld mit dieser Bezeichnung (ohne Groß-/Kleinschreibung), sonst neu als Textfeld."""
    from api.formularfelder import _schluessel_aus
    from database.models import Formularfeld
    from utils.zusatzfelder import felder

    vorhandene = felder(lauf.db, "kunde")
    for f in vorhandene:
        if f.bezeichnung.strip().lower() == bezeichnung.lower():
            return f
    f = Formularfeld(
        bereich="kunde", schluessel=_schluessel_aus(bezeichnung, {x.schluessel for x in vorhandene}),
        bezeichnung=bezeichnung[:100], typ="text", herkunft="eigen",
        sortierung=max((x.sortierung for x in vorhandene), default=0) + 10,
    )
    lauf.db.add(f)
    lauf.db.flush()
    lauf.neue_kundenfelder.append(f.bezeichnung)
    return f


def _kunde_ergaenzen(lauf: _Lauf, k: Kunde, hc: dict) -> list[str]:
    """Telefonnummern und Zusatzfelder aus helloCash eintragen, nur wo in RechnungsFee noch nichts
    steht. helloCash-Telefon = Handy → Mobil, Kundenfeld „Festnetz“ → Telefon. Gibt die ergänzten
    Angaben zurück."""
    from utils.zusatzfelder import _normalisiere

    ergaenzt: list[str] = []
    handy = _text(hc.get("phone_number"))[:50]
    zusatz = {(_text(b)): _text(w) for b, w in (hc.get("custom_fields") or {}).items() if _text(b) and _text(w)}
    festnetz = next((w for b, w in zusatz.items() if b.lower() in FESTNETZ_FELDER), "")[:50]
    if handy and not k.mobil:
        if k.telefon == handy:   # frühere Übernahme hatte das Handy unter Telefon abgelegt
            k.telefon = None
        k.mobil = handy
        ergaenzt.append("Mobil")
    if festnetz and not k.telefon:
        k.telefon = festnetz
        ergaenzt.append("Telefon")
    werte = dict(k.zusatzfelder or {})
    for bezeichnung, wert in zusatz.items():
        if bezeichnung.lower() in FESTNETZ_FELDER:
            continue
        feld = _zusatzfeld(lauf, bezeichnung)
        if werte.get(feld.schluessel) not in (None, ""):
            continue
        try:
            normal = _normalisiere(feld, wert)
        except ValueError:
            lauf.hinweise.append(f"„{wert}“ passt nicht zum Kundenfeld „{feld.bezeichnung}“ und wurde nicht übernommen.")
            continue
        if normal is not None:
            werte[feld.schluessel] = normal
            ergaenzt.append(feld.bezeichnung)
    if werte != (k.zusatzfelder or {}):
        k.zusatzfelder = werte or None
    return ergaenzt


def _ergaenzt_text(ergaenzt: list[str]) -> str:
    return "ergänzt: " + ", ".join(ergaenzt) if ergaenzt else ""


def _kunden_uebernehmen(lauf: _Lauf, liste: list[dict]) -> list[dict]:
    zeilen = []
    ignoriert = {v.hellocash_id for v in lauf.db.query(HelloCashVerknuepfung).filter_by(bereich="kunde_ignoriert")}
    for hc in liste:
        hc_id = _text(hc.get("id"))
        hc_nr = _text(hc.get("customer_number"))
        firma, vorname, nachname = (_text(hc.get(k)) for k in ("company_name", "first_name", "last_name"))
        name = firma or " ".join(t for t in (vorname, nachname) if t)
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        if hc_id in ignoriert:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", "beim Abgleich ignoriert"))
            continue
        ziel_id = lauf.verknuepfung("kunde", hc_id)
        if ziel_id:
            lauf.nummer_merken("kunde", hc_id, hc_nr)
            kunde = lauf.db.get(Kunde, ziel_id)
            ergaenzt = _kunde_ergaenzen(lauf, kunde, hc)
            zeilen.append(_zeile(hc_id, name, "verknuepft", _ergaenzt_text(ergaenzt), kunde))
            continue
        email = _text(hc.get("email"))
        z = _treffer_auswerten(lauf, "kunde", hc_id, name, _kunde_treffer(lauf, email, firma, vorname, nachname))
        if z:
            if z["aktion"] == "verknuepfen":
                lauf.nummer_merken("kunde", hc_id, hc_nr)
                ergaenzt = _kunde_ergaenzen(lauf, lauf.db.get(Kunde, z["ziel_id"]), hc)
                if ergaenzt:
                    z["grund"] = "; ".join(t for t in (z["grund"], _ergaenzt_text(ergaenzt)) if t)
            zeilen.append(z)
            continue
        k = _kunde_anlegen(lauf, hc)
        zeilen.append(_zeile(hc_id, name, "neu", "", k))
    return zeilen


def _kunde_anlegen(lauf: _Lauf, hc: dict) -> Kunde:
    """Neuen Kunden aus einem helloCash-Kunden anlegen und verknüpfen. Kundennummer immer aus dem
    eigenen Nummernkreis: helloCash kann keine fremden Nummern setzen (Vorschlag 2 vom 2026-12-13),
    die helloCash-Nummer steht an der Verknüpfung."""
    from api.kunden import zugferd_automatisch
    from api.nummernkreise import naechste_nummer

    hc_id = _text(hc.get("id"))
    firma, vorname, nachname = (_text(hc.get(x)) for x in ("company_name", "first_name", "last_name"))
    # RechnungsFee hat ein Feld für USt-IdNr. oder Steuernummer (#335): USt-IdNr. bevorzugt
    ust_idnr = (_text(hc.get("uid_number")) or _text(hc.get("tax_number")))[:20] or None
    k = Kunde(
        firmenname=firma[:200] or None, vorname=vorname[:100] or None, nachname=nachname[:100] or None,
        anrede=ANREDEN.get(_text(hc.get("salutation")).lower()),
        strasse=_text(hc.get("street")) or None, hausnummer=_text(hc.get("house_number")) or None,
        plz=_text(hc.get("postal_code")) or None, ort=_text(hc.get("city")) or None,
        land=(_text(hc.get("country_code")) or "DE").upper()[:2],
        email=_text(hc.get("email")) or None, ust_idnr=ust_idnr,
        notizen=_text(hc.get("comment")) or None,
        zugferd_aktiv=bool(zugferd_automatisch(firma or None, ust_idnr)),
        kundennummer=naechste_nummer("kunde", lauf.db),
    )
    for _ in range(10):
        kandidat = naechste_nummer("debitor", lauf.db)
        if not kandidat or not lauf.db.query(Kunde).filter(Kunde.debitor_nr == kandidat).first():
            k.debitor_nr = kandidat
            break
    _kunde_ergaenzen(lauf, k, hc)   # Mobil, Festnetz → Telefon, Zusatzfelder
    lauf.db.add(k)
    lauf.db.flush()
    lauf.verknuepfen("kunde", hc_id, k.id)
    lauf.nummer_merken("kunde", hc_id, _text(hc.get("customer_number")))
    # Stand für den laufenden Abgleich geänderter Daten: beide Seiten sind gerade gleich
    from utils.hellocash_kundensync import stand_nach_anlage, stand_setzen
    v = lauf.db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", hellocash_id=hc_id).first()
    if v is not None:
        stand_setzen(v, stand_nach_anlage(hc))
        lauf.db.flush()
    return k


# ── Laufender Abgleich neuer Kunden (Hintergrund + „Aus helloCash“ in der Kundenliste) ─────────
# Anders als die einmalige Übernahme wird hier nie automatisch verknüpft: Gibt es einen möglichen
# Treffer (gleiche E-Mail, Firma oder Name), entscheidet man selbst (Dubletten in helloCash, z. B.
# dieselbe Person mit und ohne Firma oder mit zwei Anschriften). Ohne Treffer → neu anlegen.

IGNORIERT = "kunde_ignoriert"


def _kunden_name(firma: str, vorname: str, nachname: str) -> str:
    return firma or " ".join(t for t in (vorname, nachname) if t)


def _anschrift(strasse, hausnummer, plz, ort) -> str:
    teile = [" ".join(t for t in (_text(strasse), _text(hausnummer)) if t),
             " ".join(t for t in (_text(plz), _text(ort)) if t)]
    return ", ".join(t for t in teile if t)


def verknuepfungen_entfernen(db: Session, bereiche: list[str], ziel_id: int, *, ignorieren: bool = False) -> None:
    """Beim Löschen eines Kunden/Artikels dessen helloCash-Zuordnungen mitlöschen. Sonst zeigen sie
    ins Leere – und SQLite vergibt die frei gewordene ID an den nächsten neuen Datensatz, die alte
    Zuordnung hinge dann am falschen Kunden. ignorieren=True (Anonymisieren): der helloCash-Kunde
    wird beim Abgleich übergangen, statt seine Daten neu anzulegen. Committet nicht."""
    for v in db.query(HelloCashVerknuepfung).filter(
            HelloCashVerknuepfung.bereich.in_(bereiche), HelloCashVerknuepfung.ziel_id == ziel_id).all():
        if ignorieren and v.bereich == "kunde":
            v.bereich, v.ziel_id, v.hellocash_nummer = IGNORIERT, 0, None
        else:
            db.delete(v)
    db.flush()


def bekannte_kunden_ids(db: Session) -> set[str]:
    """helloCash-Kunden, die schon verknüpft oder bewusst ignoriert sind. Zuordnungen auf gelöschte
    Kunden (Altbestand vor dem Mitlöschen) werden dabei entfernt."""
    vorhanden = {k for (k,) in db.query(Kunde.id)}
    bekannt = set()
    for v in db.query(HelloCashVerknuepfung).filter(HelloCashVerknuepfung.bereich.in_(["kunde", IGNORIERT])).all():
        if v.bereich == "kunde" and v.ziel_id not in vorhanden:
            db.delete(v)
            continue
        bekannt.add(v.hellocash_id)
    db.flush()
    return bekannt


def _kandidaten(db: Session, hc: dict) -> list[Kunde]:
    """Mögliche vorhandene Kunden: gleiche E-Mail, gleicher Firmenname oder gleicher Vor- und
    Nachname (auch über Kreuz: Person mit Firma ↔ dieselbe Person privat)."""
    email = _text(hc.get("email")).lower()
    firma, vorname, nachname = (_text(hc.get(x)).lower() for x in ("company_name", "first_name", "last_name"))
    q = db.query(Kunde).filter(Kunde.aktiv == True)  # noqa: E712
    gefunden: dict[int, Kunde] = {}
    if email:
        for k in q.filter(func.lower(Kunde.email) == email):
            gefunden[k.id] = k
    if firma:
        for k in q.filter(func.lower(Kunde.firmenname) == firma):
            gefunden[k.id] = k
    if vorname and nachname:
        for k in q.filter(func.lower(Kunde.vorname) == vorname, func.lower(Kunde.nachname) == nachname):
            gefunden[k.id] = k
    return sorted(gefunden.values(), key=lambda k: k.id)


def _fall(hc: dict, kandidaten: list[Kunde]) -> dict:
    firma, vorname, nachname = (_text(hc.get(x)) for x in ("company_name", "first_name", "last_name"))
    return {
        "hellocash_id": _text(hc.get("id")),
        "hellocash_nummer": _text(hc.get("customer_number")) or None,
        "name": _kunden_name(firma, vorname, nachname) or "(ohne Namen)",
        "person": " ".join(t for t in (vorname, nachname) if t) if firma else "",
        "anschrift": _anschrift(hc.get("street"), hc.get("house_number"), hc.get("postal_code"), hc.get("city")),
        "email": _text(hc.get("email")) or None,
        "vorschlaege": [{
            "kunde_id": k.id, "kundennummer": k.kundennummer,
            "name": _kunden_name(k.firmenname or "", k.vorname or "", k.nachname or ""),
            "anschrift": _anschrift(k.strasse, k.hausnummer, k.plz, k.ort),
        } for k in kandidaten],
    }


def kunden_abgleichen(db: Session, neue: list[dict]) -> dict:
    """Noch unbekannte helloCash-Kunden: ohne möglichen Treffer neu anlegen, sonst als offenen Fall
    melden. Committet nicht."""
    lauf = _Lauf(db, bestaende=False)
    angelegt, offen = [], []
    for hc in neue:
        firma, vorname, nachname = (_text(hc.get(x)) for x in ("company_name", "first_name", "last_name"))
        if not _text(hc.get("id")) or not _kunden_name(firma, vorname, nachname):
            continue
        kandidaten = _kandidaten(db, hc)
        if kandidaten:
            offen.append(_fall(hc, kandidaten))
            continue
        k = _kunde_anlegen(lauf, hc)
        angelegt.append({"kunde_id": k.id, "kundennummer": k.kundennummer,
                         "name": _kunden_name(firma, vorname, nachname)})
    return {"angelegt": angelegt, "offen": offen, "hinweise": lauf.hinweise}


def _adresse_ergaenzen(db: Session, kunde: Kunde, hc: dict) -> bool:
    """Abweichende Anschrift des helloCash-Kunden als zusätzliche Adresse beim Kunden (wählbar als
    Rechnungs- oder Lieferadresse), wenn es sie dort noch nicht gibt."""
    from database.models import KundeLieferadresse

    strasse, hausnummer = _text(hc.get("street")), _text(hc.get("house_number"))
    plz, ort = _text(hc.get("postal_code")), _text(hc.get("city"))
    if not (strasse and (plz or ort)):
        return False

    def gleich(s, h, p) -> bool:
        return (_text(s).lower(), _text(h).lower(), _text(p)) == (strasse.lower(), hausnummer.lower(), plz)

    if gleich(kunde.strasse, kunde.hausnummer, kunde.plz):
        return False
    if any(gleich(a.strasse, a.hausnummer, a.plz) for a in kunde.lieferadressen):
        return False
    firma, vorname, nachname = (_text(hc.get(x)) for x in ("company_name", "first_name", "last_name"))
    name = _kunden_name(firma, vorname, nachname)
    kunden_name = _kunden_name(kunde.firmenname or "", kunde.vorname or "", kunde.nachname or "")
    email = _text(hc.get("email"))
    db.add(KundeLieferadresse(
        kunde_id=kunde.id, bezeichnung="aus helloCash",
        name=name[:200] if name and name != kunden_name else None,
        strasse=strasse[:200], hausnummer=hausnummer[:20] or None, plz=plz[:10] or None, ort=ort[:100] or None,
        land=(_text(hc.get("country_code")) or "DE").upper()[:2],
        email=email[:200] if email and email.lower() != (kunde.email or "").lower() else None,
    ))
    db.flush()
    db.expire(kunde, ["lieferadressen"])
    return True


def kunde_klaeren(db: Session, hc: dict, aktion: str, kunde_id: int | None = None) -> dict:
    """Offenen Fall entscheiden: zuordnen (zu vorhandenem Kunden, abweichende Anschrift als
    zusätzliche Adresse), anlegen (eigener Kunde) oder ignorieren. Committet nicht."""
    lauf = _Lauf(db, bestaende=False)
    hc_id = _text(hc.get("id"))
    if hc_id in bekannte_kunden_ids(db):
        raise ValueError("Dieser helloCash-Kunde ist schon zugeordnet oder ignoriert.")
    if aktion == "ignorieren":
        db.add(HelloCashVerknuepfung(bereich=IGNORIERT, hellocash_id=hc_id, ziel_id=0))
        db.flush()
        return {"aktion": aktion, "kunde_id": None, "adresse_ergaenzt": False, "ergaenzt": []}
    if aktion == "anlegen":
        k = _kunde_anlegen(lauf, hc)
        return {"aktion": aktion, "kunde_id": k.id, "adresse_ergaenzt": False, "ergaenzt": []}
    if aktion == "zuordnen":
        kunde = db.get(Kunde, kunde_id) if kunde_id else None
        if kunde is None:
            raise ValueError("Kunde nicht gefunden.")
        # mehrere helloCash-Kunden dürfen auf denselben Kunden zeigen (Dubletten in helloCash)
        lauf.verknuepfen("kunde", hc_id, kunde.id)
        lauf.nummer_merken("kunde", hc_id, _text(hc.get("customer_number")))
        ergaenzt = _kunde_ergaenzen(lauf, kunde, hc)
        adresse = _adresse_ergaenzen(db, kunde, hc)
        return {"aktion": aktion, "kunde_id": kunde.id, "adresse_ergaenzt": adresse, "ergaenzt": ergaenzt}
    raise ValueError("Unbekannte Aktion.")


def uebernehmen(db: Session, *, artikel: list[dict] | None, dienstleistungen: list[dict] | None,
                kunden: list[dict] | None, bestaende: bool = True) -> dict:
    """Führt den Abgleich aus (ohne commit). None = Bereich nicht gewählt.
    Erwartet die Datensätze in der Form der helloCash-API v2 (Artikel/Dienstleistungen aus der
    Einzelabfrage, also mit Bestand und Kategorie)."""
    lauf = _Lauf(db, bestaende)
    ergebnis: dict[str, Any] = {"artikel": [], "dienstleistungen": [], "kunden": []}
    if artikel is not None:
        ergebnis["artikel"] = _artikel_uebernehmen(lauf, artikel)
    if dienstleistungen is not None:
        ergebnis["dienstleistungen"] = _dienstleistungen_uebernehmen(lauf, dienstleistungen)
    if kunden is not None:
        ergebnis["kunden"] = _kunden_uebernehmen(lauf, kunden)
    if lauf.neue_kundenfelder:
        lauf.hinweise.append("Neue Kundenfelder für die Zusatzfelder aus helloCash: "
                             + ", ".join(lauf.neue_kundenfelder)
                             + ". Du findest sie unter Einstellungen → Unternehmen → Branche & Felder.")
    ergebnis["hinweise"] = lauf.hinweise
    return ergebnis
