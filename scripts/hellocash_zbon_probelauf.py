#!/usr/bin/env python3
"""
Probelauf für das Buchen von helloCash-Z-Bons (Issue #647, Migration 241) – ohne helloCash.

Statt der Kasse liefert das Skript sieben Beispiel-Tage und bucht sie über genau denselben Code
wie der echte Abruf (utils/hellocash_zbon.py). So lassen sich Journal, EÜR, UStVA und DATEV-Export
ansehen, solange die Kasse im Demo-Modus keine Tagesabschlüsse herausgibt.

NUR FÜR EIN TESTPROFIL: Die Buchungen sind festgeschrieben (GoBD) und lassen sich nicht löschen,
nur stornieren – oder das ganze Profil löschen. Profile mit hinterlegtem helloCash-Token lehnt das
Skript ab.

Aufruf (Backend vorher einmal mit dem Profil starten, damit die Datenbank auf Version 241 ist):

    cd src/backend
    .venv/bin/python ../../scripts/hellocash_zbon_probelauf.py --profil Test2
    .venv/bin/python ../../scripts/hellocash_zbon_probelauf.py --profil Test2 --ja
"""
import argparse
import copy
import json
import sys
from datetime import date
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "src" / "backend"
sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, event, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from database.connection import BASE_DIR  # noqa: E402
from database.models import Journaleintrag, Konto, Unternehmen  # noqa: E402
from utils import hellocash, hellocash_zbon  # noqa: E402

ID_START = 990001          # eigene ID-Reihe, kollidiert nicht mit echten helloCash-IDs
TAGE = ["2027-01-04", "2027-01-05", "2027-01-06", "2027-01-07", "2027-01-08", "2027-01-09", "2027-01-11"]


def beispiele() -> tuple[dict, dict]:
    """Z-Bons und Bons der Beispiel-Tage (Aufbau wie die helloCash-API v2)."""
    zbons, bons = {}, {}

    def zbon(nr, tag, zahlungen, saetze, tips=0, text=""):
        zid = ID_START + nr
        zbons[zid] = {
            "id": zid, "number": nr, "closed_at": f"{tag}T23:00:00+01:00", "from": f"{tag}T00:00:00+01:00",
            "to": f"{tag}T23:00:00+01:00", "tax_benefit_type": "none", "_text": text,
            "totals": {"gross": round(sum(zahlungen.values()), 2)},
            "payments": [{"name": n, "sales": v, "tips": tips if i == 0 else 0}
                         for i, (n, v) in enumerate(zahlungen.items())],
            "vat": [{"rate": r, "gross": v} for r, v in saetze.items()],
        }

    def bon(tag, uhr, zahlungen, saetze):
        bid = ID_START + 100 + len(bons)
        bons[bid] = {"id": bid, "status": "completed", "created_at": f"{tag}T{uhr}:00+01:00",
                     "gross_total": round(sum(saetze.values()), 2),
                     "payment_methods": [{"name": n, "total": v} for n, v in zahlungen.items()],
                     "taxes": [{"rate": r, "gross": v} for r, v in saetze.items()]}

    # 1 nur Bar, zwei Steuersätze → je Satz eine Buchung, keine Bons nötig
    zbon(1, TAGE[0], {"Bar": 184.50}, {19: 120.00, 7: 64.50}, text="nur Bar, 19 % und 7 %")
    # 2 Bar und Karte, Aufteilung aus den Bons
    zbon(2, TAGE[1], {"Bar": 45.00, "SumUp": 105.00}, {19: 90.00, 7: 60.00},
         text="Bar und SumUp, Aufteilung aus den Bons")
    bon(TAGE[1], "09:12", {"Bar": 45.00}, {19: 30.00, 7: 15.00})
    bon(TAGE[1], "14:40", {"SumUp": 105.00}, {19: 60.00, 7: 45.00})
    # 3 Kombizahlung: ein Bon teils bar, teils Karte
    zbon(3, TAGE[2], {"Bar": 10.00, "SumUp": 30.00}, {19: 20.00, 7: 20.00}, text="Kombizahlung 10 € bar + 30 € Karte")
    bon(TAGE[2], "11:05", {"Bar": 10.00, "SumUp": 30.00}, {19: 20.00, 7: 20.00})
    # 4 Storno: Umsatz schon abzüglich eines stornierten Bons (19 % 25 €)
    zbon(4, TAGE[3], {"Bar": 75.00}, {19: 75.00}, text="Storno von 25 € bereits abgezogen")
    # 5 Trinkgeld, Gutscheinverkauf zu 0 %, Zahlungsart Rechnung (nicht buchen)
    zbon(5, TAGE[4], {"Bar": 80.00, "Rechnung": 119.00}, {19: 169.00, 0: 30.00}, tips=4.50,
         text="Trinkgeld, Gutschein zu 0 %, Rechnung")
    bon(TAGE[4], "10:00", {"Bar": 80.00}, {19: 50.00, 0: 30.00})
    bon(TAGE[4], "15:30", {"Rechnung": 119.00}, {19: 119.00})
    # 6 Zahlungsart ohne Zuordnung → bleibt offen
    zbon(6, TAGE[5], {"Bar": 20.00, "Bankomat": 35.00}, {19: 55.00}, text="Bankomat ohne Konto → offen")
    # 7 widersprüchliche Summen → bleibt offen
    zbon(7, TAGE[6], {"Bar": 50.00}, {19: 49.00}, text="Summen passen nicht → offen")
    return zbons, bons


def kassenbuch_beispiele() -> list[dict]:
    """Einträge im helloCash-Kassenbuch (Aufbau wie GET /cashbook der API v2)."""
    eintraege = []

    def eintrag(nr, tag, typ, art, betrag, text, steuer=0.0, system=False, storniert=False):
        eintraege.append({"id": ID_START + 500 + nr, "number": nr, "type": typ, "business_type": art,
                          "gross": betrag, "net": round(betrag - steuer, 2), "tax": steuer, "description": text,
                          "system_entry": system, "cancelled": storniert, "mode": "default",
                          "created_at": f"{tag}T18:00:00+01:00", "_text": text})

    eintrag(1, TAGE[1], "take_out", "business", 100.00, "Bargeld in die Handkasse")
    eintrag(2, TAGE[3], "deposit", "business", 30.00, "Wechselgeld aus der Handkasse")
    eintrag(3, TAGE[4], "take_out", "private", 50.00, "Privatentnahme")
    eintrag(4, TAGE[5], "deposit", "private", 20.00, "Privateinlage")
    eintrag(5, TAGE[5], "take_out", "business", 11.90, "Briefmarken (mit Steuer) → Hinweis", steuer=1.90)
    eintrag(6, TAGE[6], "take_out", "tip_employee", 5.00, "Trinkgeld Mitarbeiter → Hinweis")
    eintrag(7, TAGE[6], "deposit", "business", 25.00, "Barverkauf (automatisch) → übersprungen", system=True)
    eintrag(8, TAGE[6], "take_out", "private", 99.00, "vorher storniert → nichts", storniert=True)
    return eintraege


def fake_kasse(zbons: dict, bons: dict, kassenbuch: list[dict]):
    def anfrage(token, pfad, parameter=None, **kw):
        seite = {"has_more": False}
        if pfad == "/cashbook":
            return {"data": [copy.deepcopy(e) for e in kassenbuch
                             if parameter["from"] <= e["created_at"][:10] <= parameter["to"]], "pagination": seite}
        if pfad == "/cashbook/saldo":
            return {"data": {"saldo": 0, "currency": "EUR"}}
        if pfad == "/reports/daily-reports":
            return {"data": [{"id": z["id"], "number": z["number"], "closed_at": z["closed_at"],
                              "gross_sales": z["totals"]["gross"]} for z in zbons.values()
                             if parameter["from"] <= z["closed_at"][:10] <= parameter["to"]], "pagination": seite}
        if pfad.startswith("/reports/daily-reports/"):
            nr = int(pfad.rsplit("/", 1)[1])
            return {"data": copy.deepcopy(next(z for z in zbons.values() if z["number"] == nr))}
        if pfad == "/invoices":
            return {"data": [{"id": b["id"], "created_at": b["created_at"]} for b in bons.values()
                             if b["status"] == parameter["status"]], "pagination": seite}
        if pfad.startswith("/invoices/"):
            return {"data": copy.deepcopy(bons[int(pfad.rsplit("/", 1)[1])])}
        raise hellocash.HelloCashFehler(f"Probelauf kennt {pfad} nicht")
    return anfrage


def main() -> int:
    ap = argparse.ArgumentParser(description="Probelauf: Beispiel-Z-Bons in einem Testprofil buchen")
    ap.add_argument("--profil", required=True, help="Name des Testprofils (wie unter Profile angezeigt)")
    ap.add_argument("--ja", action="store_true", help="wirklich buchen (ohne: nur prüfen und anzeigen)")
    args = ap.parse_args()

    db_pfad = BASE_DIR / "profile" / args.profil / "rechnungsfee.db"
    if not db_pfad.exists():
        print(f"Profil „{args.profil}“ nicht gefunden ({db_pfad}).")
        return 1
    engine = create_engine(f"sqlite:///{db_pfad}")
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    with engine.connect() as conn:
        version = conn.execute(text("PRAGMA user_version")).scalar()
    if version < 244:
        print(f"Datenbank steht auf Version {version}. Starte das Backend einmal mit diesem Profil (Migration 244).")
        return 1
    db = sessionmaker(bind=engine)()
    unt = db.query(Unternehmen).first()
    if unt is None:
        print("Im Profil ist noch kein Unternehmen eingerichtet (Einrichtungsassistent).")
        return 1
    if unt.hellocash_token:
        print("In diesem Profil ist ein helloCash-Token hinterlegt. Der Probelauf läuft nur in einem Testprofil "
              "ohne echte Kassenanbindung.")
        return 1

    zbons, bons = beispiele()
    kassenbuch = kassenbuch_beispiele()
    print(f"Profil: {args.profil}  ({db_pfad})")
    print("Beispiel-Z-Bons:")
    for z in zbons.values():
        print(f"  Nr. {z['number']}  {z['closed_at'][:10]}  {z['totals']['gross']:>8.2f} €  {z['_text']}")
    print("Beispiel-Kassenbuch:")
    for e in kassenbuch:
        print(f"  Nr. {e['number']}  {e['created_at'][:10]}  {e['gross']:>8.2f} €  {e['_text']}")
    if not args.ja:
        print("\nNoch nichts gebucht. Mit --ja buchen (festgeschrieben, nur per Storno zu korrigieren).")
        return 0

    # Testkonten und Zuordnung (nur in diesem Profil)
    def konto(name, art):
        k = db.query(Konto).filter_by(name=name).first()
        if k is None:
            k = Konto(name=name, anbieter="Probelauf", kontoart=art, aktiv=True)
            db.add(k)
        if art == "zahlungsdienstleister" and not k.kennung:
            k.kennung = "probelauf@example.invalid"   # Pflicht für Zahlungsdienstleister (Kontenliste)
        db.flush()
        return k
    kasse = konto("Ladenkasse (Probelauf)", "kasse")
    sumup = konto("SumUp (Probelauf)", "zahlungsdienstleister")
    zuordnung = hellocash_zbon.zuordnung_lesen(unt)
    zuordnung.update({"Bar": kasse.id, "SumUp": sumup.id, "Rechnung": 0})
    zuordnung.pop("Bankomat", None)
    unt.hellocash_zuordnung = json.dumps(zuordnung, ensure_ascii=False)
    if unt.hellocash_zbon_ab is None:
        unt.hellocash_zbon_ab = date(2027, 1, 1)
    db.commit()

    hellocash._anfrage = fake_kasse(zbons, bons, kassenbuch)
    hellocash_zbon._heute = lambda: date(2027, 1, 12)
    vorher = db.query(Journaleintrag).count()
    erg = hellocash_zbon.zbons_buchen(db, "probelauf")
    db.commit()

    print("\nGebucht:")
    name = {"kassenbuch": "Kassenbuch"}
    for g in erg["gebucht"]:
        print(f"  {name.get(g.get('art'), 'Z-Bon')} {g['nummer']} vom {g['datum']}: {g['betrag']} €, "
              f"{g['buchungen']} Buchung(en)")
        for h in g["hinweise"]:
            print(f"      Hinweis: {h}")
    if not erg["gebucht"]:
        print("  nichts Neues (schon gebucht)")
    print("Offen:")
    for o in erg["offen"]:
        print(f"  {name.get(o.get('art'), 'Z-Bon')} {o['nummer']} vom {o['datum']}: {o['grund']}")
    print("Hinweise:")
    for h in erg["hinweise"]:
        print(f"  {h}")
    if not erg["hinweise"]:
        print("  keine")
    print("\nNeue Journalbuchungen:")
    for e in db.query(Journaleintrag).order_by(Journaleintrag.id).offset(vorher).all():
        print(f"  {e.belegnr}  {e.datum}  {e.zahlungsart:<7} {e.ust_satz:>5} %  {e.brutto_betrag:>8} €  {e.beschreibung}")
    print("\nAnsehen: App mit diesem Profil öffnen → Journal, Filter Januar 2027. Ein zweiter Lauf bucht nichts doppelt.\n"
          "Die Kontrolle des Kassenstands läuft nur, wenn kein Z-Bon offen ist – im Probelauf bleiben Nr. 6 und 7 "
          "absichtlich offen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
