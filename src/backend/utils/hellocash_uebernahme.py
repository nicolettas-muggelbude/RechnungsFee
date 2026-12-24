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


def _artikel_treffer(lauf: _Lauf, typ: str, codes: list[str], name: str):
    q = lauf.db.query(Artikel).filter(Artikel.aktiv == True, Artikel.typ == typ)  # noqa: E712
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
                   code: str, beschreibung: str, einheit: str, gruppe_id) -> Artikel:
    from api.artikel import _berechne_preise, _naechste_artikelnummer
    vk_brutto, vk_netto, ek_brutto = _berechne_preise(brutto, None, "brutto", ek_netto, satz, False,
                                                      lauf.kleinunternehmer)
    a = Artikel(artikelnummer=_naechste_artikelnummer(lauf.db), typ=typ, bezeichnung=name[:200],
                einheit=einheit, steuersatz=satz, vk_brutto=vk_brutto, vk_netto=vk_netto, vk_eingabe="brutto",
                ek_netto=ek_netto, ek_brutto=ek_brutto, artikelcode=code[:100] or None,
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
            zeilen.append(_zeile(hc_id, name, "verknuepft", "", lauf.db.get(Artikel, ziel_id)))
            continue
        code, ean = _text(hc.get("code")), _text(hc.get("ean_code"))
        z = _treffer_auswerten(lauf, "artikel", hc_id, name, _artikel_treffer(lauf, "artikel", [code, ean], name))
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
            ek_netto=ek.quantize(Decimal("0.01")) if ek else None, code=code or ean,
            beschreibung=_text(hc.get("comment")), einheit=_einheit(hc.get("unit")),
            gruppe_id=lauf.gruppe("artikel", _kategorie_name(hc)),
        )
        z = _zeile(hc_id, name, "neu", "", a)
        if lauf.bestaende and _bestand_gefuehrt(hc):
            bestand = _zahl(hc.get("stocks"))
            a.lager_aktiv = True
            a.bestand_aktuell = bestand or Decimal("0")
            a.mindestbestand = _zahl(hc.get("min_stocks")) or Decimal("0")
            a.minusbestand_erlaubt = str(hc.get("negative_stock")).lower() in ("true", "1")
            z["bestand_neu"] = str(a.bestand_aktuell)
        lauf.verknuepfen("artikel", hc_id, a.id)
        zeilen.append(z)
    return zeilen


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
            zeilen.append(_zeile(hc_id, name, "verknuepft", "", lauf.db.get(Artikel, ziel_id)))
            continue
        ean = _text(hc.get("ean_code"))
        z = _treffer_auswerten(lauf, "dienstleistung", hc_id, name,
                               _artikel_treffer(lauf, "dienstleistung", [ean], name))
        if z:
            zeilen.append(z)
            continue
        satz, fehler = _satz_pruefen(lauf, hc.get("tax_rate"))
        if fehler:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", fehler))
            continue
        a = _neuer_artikel(
            lauf, "dienstleistung", name=name, satz=satz,
            brutto=_zahl(hc.get("gross_selling_price")) or Decimal("0"), ek_netto=None, code=ean,
            beschreibung=_text(hc.get("comment")), einheit="Stück", gruppe_id=None,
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
    from api.kunden import zugferd_automatisch
    from api.nummernkreise import naechste_nummer

    zeilen = []
    for hc in liste:
        hc_id = _text(hc.get("id"))
        hc_nr = _text(hc.get("customer_number"))
        firma, vorname, nachname = (_text(hc.get(k)) for k in ("company_name", "first_name", "last_name"))
        name = firma or " ".join(t for t in (vorname, nachname) if t)
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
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
        # Kundennummer immer aus dem eigenen Nummernkreis: helloCash kann keine fremden Nummern
        # setzen (Vorschlag 2 vom 2026-12-13), die helloCash-Nummer steht an der Verknüpfung.
        ust_idnr = _text(hc.get("uid_number")) or None
        k = Kunde(
            firmenname=firma[:200] or None, vorname=vorname[:100] or None, nachname=nachname[:100] or None,
            anrede=ANREDEN.get(_text(hc.get("salutation")).lower()),
            strasse=_text(hc.get("street")) or None, hausnummer=_text(hc.get("house_number")) or None,
            plz=_text(hc.get("postal_code")) or None, ort=_text(hc.get("city")) or None,
            land=(_text(hc.get("country_code")) or "DE").upper()[:2],
            email=email or None, ust_idnr=ust_idnr,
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
        lauf.nummer_merken("kunde", hc_id, hc_nr)
        zeilen.append(_zeile(hc_id, name, "neu", "", k))
    return zeilen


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
