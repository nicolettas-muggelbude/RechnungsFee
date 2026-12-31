"""
Issue #647: geänderte Kundendaten zwischen RechnungsFee und helloCash abgleichen (beide Richtungen).

helloCash meldet keine Änderungszeit und schickt keine Benachrichtigungen. Je Verknüpfung steht
deshalb der zuletzt abgeglichene Stand in `hellocash_verknuepfungen.abgleich_stand` (JSON). Beim
Abgleich vergleicht RechnungsFee beide Seiten Feld für Feld mit diesem Stand:

- nur helloCash geändert → nach RechnungsFee übernehmen
- nur RechnungsFee geändert → nach helloCash schreiben (vollständiger Datensatz per PUT)
- beide unterschiedlich geändert → Abweichung, du entscheidest (`abweichung_klaeren`)
- noch kein Stand (z. B. nach „Zuordnen“): gleiche Felder gelten als abgeglichen, unterschiedliche
  werden als Abweichung gemeldet – nie raten, welche Seite stimmt

Abgeglichen wird nur die erste (älteste) Verknüpfung je Kunde. Weitere helloCash-Einträge, die man
demselben Kunden zugeordnet hat (Dubletten, z. B. zweite Anschrift), sind eigene Datensätze und
bleiben unberührt. Zusatzfelder nur helloCash → RechnungsFee (die API kann sie nicht schreiben),
und nur, wenn die Einzelabfragen geladen wurden. Den Kommentar in helloCash fasst RechnungsFee nach
dem Anlegen nicht mehr an.
"""
from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from database.models import HelloCashVerknuepfung, Kunde

FELDER: list[tuple[str, str]] = [
    ("anrede", "Anrede"), ("vorname", "Vorname"), ("nachname", "Nachname"), ("firma", "Firma"),
    ("email", "E-Mail"), ("strasse", "Straße"), ("hausnummer", "Hausnummer"), ("plz", "PLZ"),
    ("ort", "Ort"), ("land", "Land"), ("mobil", "Mobil/Telefon"), ("steuer", "USt-IdNr./Steuernummer"),
]
LABEL = dict(FELDER)
FESTNETZ = {"festnetz", "telefon", "festnetznummer"}
ANREDEN = {"herr": "herr", "frau": "frau", "mr": "herr", "mr.": "herr", "mrs": "frau", "mrs.": "frau",
           "ms": "frau", "ms.": "frau"}


def _t(wert) -> str:
    return str(wert).strip() if wert is not None else ""


def _tel(wert: str, land: str) -> str:
    from api.hellocash import telefon_international
    return re.sub(r"\s", "", telefon_international(_t(wert), land))


def _land(wert: str) -> str:
    from api.hellocash import HELLOCASH_LAENDER
    land = _t(wert).lower()
    return land if land in HELLOCASH_LAENDER else "de"


def stand_rf(k: Kunde) -> dict:
    """Vergleichbare Werte des RechnungsFee-Kunden (normalisiert wie die helloCash-Seite)."""
    land = _land(k.land)
    return {
        "anrede": k.anrede if k.anrede in ("herr", "frau") else "",
        "vorname": _t(k.vorname), "nachname": _t(k.nachname), "firma": _t(k.firmenname),
        "email": _t(k.email).lower(), "strasse": _t(k.strasse), "hausnummer": _t(k.hausnummer),
        "plz": _t(k.plz), "ort": _t(k.ort), "land": land,
        "mobil": _tel(k.mobil or k.telefon, land), "steuer": _t(k.ust_idnr),
    }


def stand_hc(hc: dict) -> dict:
    land = _land(hc.get("country_code"))
    return {
        "anrede": ANREDEN.get(_t(hc.get("salutation")).lower(), ""),
        "vorname": _t(hc.get("first_name")), "nachname": _t(hc.get("last_name")),
        "firma": _t(hc.get("company_name")), "email": _t(hc.get("email")).lower(),
        "strasse": _t(hc.get("street")), "hausnummer": _t(hc.get("house_number")),
        "plz": _t(hc.get("postal_code")), "ort": _t(hc.get("city")), "land": land,
        "mobil": _tel(hc.get("phone_number"), land),
        "steuer": _t(hc.get("uid_number")) or _t(hc.get("tax_number")),
    }


def zusatz_hc(hc: dict) -> dict[str, str] | None:
    """Zusatzfelder des helloCash-Kunden (nur aus der Einzelabfrage, sonst None)."""
    if "custom_fields" not in hc:
        return None
    return {_t(b): _t(w) for b, w in (hc.get("custom_fields") or {}).items() if _t(b)}


def stand_lesen(v: HelloCashVerknuepfung) -> dict | None:
    try:
        return json.loads(v.abgleich_stand) if v.abgleich_stand else None
    except ValueError:
        return None


def stand_setzen(v: HelloCashVerknuepfung, stand: dict) -> None:
    v.abgleich_stand = json.dumps(stand, ensure_ascii=False, sort_keys=True)


def stand_nach_anlage(hc: dict) -> dict:
    """Stand direkt nach dem Anlegen/Übertragen: beide Seiten gleich."""
    stand = stand_hc(hc)
    zf = zusatz_hc(hc)
    if zf is not None:
        stand["zf"] = zf
    return stand


# ── in RechnungsFee übernehmen ───────────────────────────────────────────────────────────────

def _nach_rf(k: Kunde, feld: str, hc: dict) -> None:
    if feld == "anrede":
        k.anrede = ANREDEN.get(_t(hc.get("salutation")).lower()) or (k.anrede if k.anrede not in ("herr", "frau") else None)
    elif feld == "vorname":
        k.vorname = _t(hc.get("first_name"))[:100] or None
    elif feld == "nachname":
        k.nachname = _t(hc.get("last_name"))[:100] or None
    elif feld == "firma":
        k.firmenname = _t(hc.get("company_name"))[:200] or None
    elif feld == "email":
        k.email = _t(hc.get("email"))[:200] or None
    elif feld == "strasse":
        k.strasse = _t(hc.get("street"))[:200] or None
    elif feld == "hausnummer":
        k.hausnummer = _t(hc.get("house_number"))[:20] or None
    elif feld == "plz":
        k.plz = _t(hc.get("postal_code"))[:10] or None
    elif feld == "ort":
        k.ort = _t(hc.get("city"))[:100] or None
    elif feld == "land":
        k.land = _land(hc.get("country_code")).upper()
    elif feld == "mobil":
        wert = _t(hc.get("phone_number"))[:50] or None
        if k.mobil or not k.telefon:   # helloCash-Telefon = Handy; nur Festnetz bekannt → dort ändern
            k.mobil = wert
        else:
            k.telefon = wert
    elif feld == "steuer":
        k.ust_idnr = (_t(hc.get("uid_number")) or _t(hc.get("tax_number")))[:20] or None


# ── nach helloCash schreiben ─────────────────────────────────────────────────────────────────

SCHREIBBAR = ["country_code", "last_name", "company_name", "salutation", "first_name", "email", "phone_number",
              "street", "house_number", "postal_code", "city", "state", "birth_date", "uid_number", "tax_number",
              "passport_number", "other_identification_number", "comment", "accept_newsletter",
              "accept_sms_newsletter"]


def _hc_daten(hc: dict, k: Kunde, felder: list[str]) -> dict:
    """Vollständiger Datensatz für PUT: aktueller helloCash-Stand, darin die geänderten Felder."""
    from api.hellocash import ANREDE_HELLOCASH, ist_ust_idnr, telefon_international

    daten = {f: hc.get(f) for f in SCHREIBBAR if f in hc}
    daten["country_code"] = _land(daten.get("country_code"))
    land = _land(k.land)
    for feld in felder:
        if feld == "anrede":
            daten["salutation"] = ANREDE_HELLOCASH.get(k.anrede or "")
        elif feld == "vorname":
            daten["first_name"] = _t(k.vorname)[:100] or None
        elif feld == "nachname":
            daten["last_name"] = _t(k.nachname)[:100] or None
        elif feld == "firma":
            daten["company_name"] = _t(k.firmenname)[:100] or None
        elif feld == "email":
            daten["email"] = _t(k.email)[:100] or None
        elif feld == "strasse":
            daten["street"] = _t(k.strasse)[:100] or None
        elif feld == "hausnummer":
            daten["house_number"] = _t(k.hausnummer)[:20] or None
        elif feld == "plz":
            daten["postal_code"] = _t(k.plz)[:20] or None
        elif feld == "ort":
            daten["city"] = _t(k.ort)[:100] or None
        elif feld == "land":
            daten["country_code"] = land
        elif feld == "mobil":
            daten["phone_number"] = telefon_international(_t(k.mobil or k.telefon), land)[:50] or None
        elif feld == "steuer":
            wert = _t(k.ust_idnr)
            if not wert:
                daten["uid_number"] = daten["tax_number"] = None
            elif ist_ust_idnr(wert):
                daten["uid_number"] = wert[:50]
            else:
                daten["tax_number"] = wert[:50]
    return daten


# ── Abgleich ─────────────────────────────────────────────────────────────────────────────────

def _zusatzfelder_uebernehmen(db: Session, k: Kunde, zf_hc: dict[str, str], zf_alt: dict | None) -> list[str]:
    """helloCash → RechnungsFee: geänderte Zusatzfelder übernehmen. Ohne bisherigen Stand nur leere
    Felder füllen (vorhandene Werte in RechnungsFee gewinnen)."""
    from utils.hellocash_uebernahme import _Lauf, _zusatzfeld
    from utils.zusatzfelder import _normalisiere

    lauf = _Lauf(db, bestaende=False)
    geaendert: list[str] = []
    werte = dict(k.zusatzfelder or {})
    for bezeichnung, wert in zf_hc.items():
        if zf_alt is not None and zf_alt.get(bezeichnung, "") == wert:
            continue   # in helloCash unverändert
        if bezeichnung.lower() in FESTNETZ:
            if zf_alt is not None or not k.telefon:
                if (k.telefon or "") != wert:
                    k.telefon = wert[:50] or None
                    geaendert.append("Telefon")
            continue
        if not wert:
            continue
        feld = _zusatzfeld(lauf, bezeichnung)
        if zf_alt is None and werte.get(feld.schluessel) not in (None, ""):
            continue
        try:
            normal = _normalisiere(feld, wert)
        except ValueError:
            continue
        if normal is not None and werte.get(feld.schluessel) != normal:
            werte[feld.schluessel] = normal
            geaendert.append(feld.bezeichnung)
    if werte != (k.zusatzfelder or {}):
        k.zusatzfelder = werte or None
    return geaendert


def _name(k: Kunde) -> str:
    return k.firmenname or " ".join(t for t in (k.vorname, k.nachname) if t) or f"Kunde {k.id}"


ZF_ETAPPE = 80   # Zusatzfelder (nur per Einzelabfrage) je Hintergrund-Lauf, älteste Prüfung zuerst


def zusatzfelder_vorholen(db: Session, token: str) -> dict[str, tuple[str | None, dict]]:
    """Zusatzfelder einer Etappe verknüpfter Kunden ohne Sperre holen (nur lesen). Bei rund tausend
    Kunden wären alle auf einmal Minuten. {hc_id: (stand, custom_fields)}; verwendet wird ein Wert nur,
    wenn der Stand der Verknüpfung beim Abgleich noch derselbe ist. Nur custom_fields, nie die übrigen
    Felder – die kommen frisch aus der Liste (sonst könnte ein veralteter Wert RechnungsFee überschreiben)."""
    from concurrent.futures import ThreadPoolExecutor
    from utils import hellocash

    if not hellocash.hat_kundenfelder(token):
        return {}
    primaer: dict[int, HelloCashVerknuepfung] = {}
    for v in db.query(HelloCashVerknuepfung).filter_by(bereich="kunde").order_by(HelloCashVerknuepfung.id).all():
        primaer.setdefault(v.ziel_id, v)
    reihe = sorted(primaer.values(), key=lambda v: ((stand_lesen(v) or {}).get("zf_geprueft") or ""))[:ZF_ETAPPE]

    def holen(v: HelloCashVerknuepfung):
        try:
            detail = hellocash.kunde(token, v.hellocash_id, nachrangig=True)
            return v.hellocash_id, (v.abgleich_stand, detail.get("custom_fields") or {})
        except hellocash.HelloCashFehler:
            return v.hellocash_id, None

    with ThreadPoolExecutor(max_workers=5) as pool:
        return {i: w for i, w in pool.map(holen, reihe) if w is not None}


def kunden_aenderungen_abgleichen(db: Session, token: str, kunden_hc: list[dict],
                                  geloescht: set[str] | None = None, zf_vorab: dict | None = None) -> dict:
    """Alle verknüpften Kunden abgleichen. kunden_hc = aktuelle helloCash-Kunden (Liste, bei
    Einzelabfrage mit custom_fields). zf_vorab = zusatzfelder_vorholen(). Committet nicht;
    Schreibzugriffe auf helloCash passieren sofort."""
    from datetime import datetime, timezone
    from utils import hellocash

    hc_nach_id = {str(h.get("id")): h for h in kunden_hc}
    jetzt = datetime.now(timezone.utc).isoformat(timespec="seconds")
    geaendert, abweichungen, hinweise = [], [], []
    primaer: dict[int, HelloCashVerknuepfung] = {}
    for v in db.query(HelloCashVerknuepfung).filter_by(bereich="kunde").order_by(HelloCashVerknuepfung.id).all():
        if geloescht and v.hellocash_id in geloescht:
            k = db.get(Kunde, v.ziel_id)
            hinweise.append(f"{_name(k) if k else 'Ein Kunde'} wurde in helloCash gelöscht. Die Zuordnung ist gelöst, "
                            "der Kunde bleibt in RechnungsFee.")
            db.delete(v)
            continue
        primaer.setdefault(v.ziel_id, v)

    for kunde_id, v in primaer.items():
        hc = hc_nach_id.get(v.hellocash_id)
        k = db.get(Kunde, kunde_id)
        if hc is None or k is None:
            continue
        geholt = (zf_vorab or {}).get(v.hellocash_id)
        if geholt and geholt[0] == v.abgleich_stand and "custom_fields" not in hc:
            hc = {**hc, "custom_fields": geholt[1]}
        alt = stand_lesen(v)
        rf, hcv = stand_rf(k), stand_hc(hc)
        neu = dict(alt or {})
        nach_rf, nach_hc, konflikt = [], [], []
        for feld, _ in FELDER:
            if alt is None:
                if rf[feld] == hcv[feld]:
                    neu[feld] = rf[feld]
                else:
                    konflikt.append(feld)
                continue
            r_neu, h_neu = rf[feld] != alt.get(feld), hcv[feld] != alt.get(feld)
            if r_neu and h_neu and rf[feld] != hcv[feld]:
                konflikt.append(feld)
            elif h_neu:
                nach_rf.append(feld)
            elif r_neu:
                nach_hc.append(feld)
            else:
                continue
        for feld in nach_rf:
            _nach_rf(k, feld, hc)
        zf = zusatz_hc(hc)
        zf_geaendert = _zusatzfelder_uebernehmen(db, k, zf, (alt or {}).get("zf") if alt else None) if zf is not None else []
        if nach_hc:
            try:
                hellocash.kunde_aendern(token, v.hellocash_id, _hc_daten(hc, k, nach_hc))
            except hellocash.HelloCashFehler as e:
                hinweise.append(f"{_name(k)}: Änderung an helloCash fehlgeschlagen ({e}). Neuer Versuch beim nächsten Abgleich.")
                nach_hc = []
        rf_nach = stand_rf(k)
        for feld in nach_rf + nach_hc:
            neu[feld] = rf_nach[feld]
        if zf is not None:
            neu["zf"] = zf
            neu["zf_geprueft"] = jetzt
        if alt is None and konflikt:
            neu = {f: w for f, w in neu.items() if f not in konflikt}
        stand_setzen(v, neu)
        if nach_rf or nach_hc or zf_geaendert:
            geaendert.append({
                "kunde_id": k.id, "name": _name(k),
                "aus_hellocash": [LABEL[f] for f in nach_rf] + zf_geaendert,
                "nach_hellocash": [LABEL[f] for f in nach_hc],
            })
        if konflikt:
            abweichungen.append({
                "hellocash_id": v.hellocash_id, "kunde_id": k.id, "kundennummer": k.kundennummer, "name": _name(k),
                "felder": [{"feld": f, "label": LABEL[f], "rechnungsfee": _anzeige(k, f, rf),
                            "hellocash": _anzeige_hc(hc, f, hcv)} for f in konflikt],
            })
    db.flush()
    return {"geaendert": geaendert, "abweichungen": abweichungen, "hinweise": hinweise}


def _anzeige(k: Kunde, feld: str, stand: dict) -> str:
    return {"anrede": {"herr": "Herr", "frau": "Frau"}.get(stand["anrede"], "–"),
            "mobil": _t(k.mobil or k.telefon), "land": _t(k.land).upper(), "email": _t(k.email)}.get(feld, stand[feld]) or "–"


def _anzeige_hc(hc: dict, feld: str, stand: dict) -> str:
    return {"anrede": _t(hc.get("salutation")) or "–", "mobil": _t(hc.get("phone_number")),
            "land": _t(hc.get("country_code")).upper(), "email": _t(hc.get("email"))}.get(feld, stand[feld]) or "–"


def abweichung_klaeren(db: Session, token: str, hc: dict, auswahl: dict[str, str]) -> None:
    """Abweichungen entscheiden: je Feld "rf" (RechnungsFee gilt → nach helloCash) oder "hc"
    (helloCash gilt → nach RechnungsFee). Committet nicht."""
    from utils import hellocash

    hc_id = _t(hc.get("id"))
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", hellocash_id=hc_id).first()
    k = db.get(Kunde, v.ziel_id) if v else None
    if k is None:
        raise ValueError("Dieser helloCash-Kunde ist nicht zugeordnet.")
    unbekannt = set(auswahl) - set(LABEL)
    if unbekannt or any(w not in ("rf", "hc") for w in auswahl.values()):
        raise ValueError("Ungültige Auswahl.")
    for feld, seite in auswahl.items():
        if seite == "hc":
            _nach_rf(k, feld, hc)
    nach_hc = [f for f, seite in auswahl.items() if seite == "rf"]
    if nach_hc:
        hellocash.kunde_aendern(token, hc_id, _hc_daten(hc, k, nach_hc))
    stand = stand_lesen(v) or {}
    rf = stand_rf(k)
    for feld in auswahl:
        stand[feld] = rf[feld]
    stand_setzen(v, stand)
    db.flush()
