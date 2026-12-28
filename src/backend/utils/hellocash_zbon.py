"""
Issue #647 Stufe 2 (Migration 241): Z-Bons (Tagesabschlüsse) aus helloCash als Tagesumsatz buchen.

Je Z-Bon eine Einnahme je Zahlungsart und Steuersatz („helloCash Z-Bon 123: Bar 19 %“), Datum =
Tag des Abschlusses, Konto aus der Zuordnung Zahlungsart → Konto (`unternehmen.hellocash_zuordnung`,
Konto-ID 0 = bewusst nicht buchen, z. B. Rechnung oder Gutschein), Kategorie nach Steuersatz.

Die Summen je Zahlungsart und je Steuersatz kommen immer aus dem Z-Bon selbst (abzüglich Stornos),
deshalb stimmen Umsatzsteuer und Kontostände auf den Cent. Der Z-Bon kennt aber nur beide Summen
getrennt, nicht „Karte zu 7 %“. Gibt es mehrere Zahlungsarten und mehrere Steuersätze, liefern die
Bons des Zeitraums die Aufteilung (Anteile), die dann auf die Summen des Z-Bons eingepasst wird.

Ein Z-Bon wird höchstens einmal gebucht (hellocash_verknuepfungen bereich „zbon“, hellocash_id = id
des Abschlusses, eindeutig auch nach einem Zurücksetzen der Nummer). Passt etwas nicht (Zahlungsart
ohne Konto, Summen im Z-Bon widersprüchlich, Steuerstatus abweichend), bleibt er offen und wird beim
nächsten Lauf erneut versucht – es wird nie geraten.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from database.models import HelloCashVerknuepfung, Journaleintrag, Kategorie, Konto, Unternehmen

CENT = Decimal("0.01")
BEREICH = "zbon"
# Kontoart des zugeordneten Kontos → Zahlungsart der Journalbuchung (wie utils/kontostaende.py)
ZAHLUNGSART = {"kasse": "Kasse", "bank": "Bank", "zahlungsdienstleister": "PayPal"}
ERLOES = {Decimal("19"): "Betriebseinnahmen", Decimal("7"): "Betriebseinnahmen (7%)"}
ERLOES_KU = "Betriebseinnahmen (Kleinunternehmer)"


def _heute() -> date:
    return date.today()


class Offen(Exception):
    """Z-Bon kann (noch) nicht gebucht werden – Grund für die Anzeige."""


def _t(wert: Any) -> str:
    return str(wert).strip() if wert is not None else ""


def _geld(wert: Any) -> Decimal:
    try:
        return Decimal(str(wert if wert is not None else 0)).quantize(CENT, ROUND_HALF_UP)
    except ArithmeticError:
        return Decimal("0.00")


def _satz(wert: Any) -> Decimal:
    return Decimal(str(wert if wert is not None else 0)).normalize()


def _zeit(wert: Any) -> datetime | None:
    try:
        z = datetime.fromisoformat(_t(wert).replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return z if z.tzinfo else z.replace(tzinfo=timezone.utc).astimezone()


def _tag(wert: Any) -> date | None:
    z = _zeit(wert)
    return z.astimezone().date() if z else None


def _euro(b: Decimal) -> str:
    return f"{b:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def _satz_text(s: Decimal) -> str:
    return f"{s:f}".replace(".", ",")


def zuordnung_lesen(unt: Unternehmen) -> dict[str, int]:
    import json
    try:
        d = json.loads(unt.hellocash_zuordnung or "{}")
    except ValueError:
        return {}
    return {str(k): int(v) for k, v in d.items()} if isinstance(d, dict) else {}


# ── Aufteilung Zahlungsart × Steuersatz ─────────────────────────────────────────────────────────

def _verteilen(gesamt: Decimal, gewichte: dict, schluessel: list) -> dict:
    """`gesamt` (Cent genau) im Verhältnis der Gewichte auf die Schlüssel verteilen, Restcents nach
    größtem Rest – die Summe stimmt immer exakt."""
    summe = sum((gewichte.get(k, 0.0) for k in schluessel), 0.0)
    if not schluessel:
        return {}
    if summe <= 0:
        gewichte = {k: 1.0 for k in schluessel}
        summe = float(len(schluessel))
    cents = int((gesamt / CENT).to_integral_value())
    roh = {k: cents * gewichte.get(k, 0.0) / summe for k in schluessel}
    ganz = {k: int(roh[k] // 1) for k in schluessel}
    rest = cents - sum(ganz.values())
    for k in sorted(schluessel, key=lambda k: roh[k] - ganz[k], reverse=True)[:max(rest, 0)]:
        ganz[k] += 1
    return {k: Decimal(v) * CENT for k, v in ganz.items()}


def aufteilen(zahlungen: dict[str, Decimal], saetze: dict[Decimal, Decimal],
              gewichte: dict[tuple[str, Decimal], float] | None) -> dict[tuple[str, Decimal], Decimal]:
    """Tabelle Zahlungsart × Steuersatz, deren Zeilen- und Spaltensummen exakt den Summen des
    Z-Bons entsprechen. `gewichte` (aus den Bons) bestimmt nur die Anteile; ohne Bons gilt die
    Aufteilung nach Verhältnis. Alle Summen ≥ 0 (negative fängt der Aufrufer vorher ab)."""
    arten = [m for m, b in zahlungen.items() if b != 0]
    satzliste = [s for s, b in saetze.items() if b != 0]
    if not arten or not satzliste:
        return {}
    if len(arten) == 1:
        return {(arten[0], s): saetze[s] for s in satzliste}
    if len(satzliste) == 1:
        return {(m, satzliste[0]): zahlungen[m] for m in arten}
    gesamt = float(sum(zahlungen[m] for m in arten))
    # Ausgangstabelle: Anteile aus den Bons, dazu ein winziger Anteil nach Verhältnis, damit jede
    # Zelle > 0 ist und das Einpassen (iterative proportionale Anpassung) immer aufgeht
    w = {}
    for m in arten:
        for s in satzliste:
            unabh = float(zahlungen[m]) * float(saetze[s]) / gesamt
            w[(m, s)] = (gewichte or {}).get((m, s), 0.0) + unabh * (1e-6 if gewichte else 1.0)
    for _ in range(200):
        for m in arten:
            z = sum(w[(m, s)] for s in satzliste)
            for s in satzliste:
                w[(m, s)] *= float(zahlungen[m]) / z
        for s in satzliste:
            z = sum(w[(m, s)] for m in arten)
            for m in arten:
                w[(m, s)] *= float(saetze[s]) / z
    # Runden: alle Zahlungsarten bis auf die größte auf ihre Summe, die größte nimmt je Steuersatz
    # den Rest – so stimmen Zeilen und Spalten exakt
    letzte = max(arten, key=lambda m: zahlungen[m])
    tabelle: dict[tuple[str, Decimal], Decimal] = {}
    for m in arten:
        if m == letzte:
            continue
        for s, b in _verteilen(zahlungen[m], {s: w[(m, s)] for s in satzliste}, satzliste).items():
            tabelle[(m, s)] = b
    for s in satzliste:
        tabelle[(letzte, s)] = saetze[s] - sum(tabelle[(m, s)] for m in arten if m != letzte)
    return tabelle


def gewichte_aus_bons(bons: list[dict]) -> dict[tuple[str, Decimal], float]:
    """Anteile Zahlungsart × Steuersatz aus Bons: je Bon jeder Steuersatz anteilig nach den Beträgen
    der Zahlungsarten (Kombizahlung). Trinkgeld steckt nicht in den Steuersätzen und fällt so heraus."""
    w: dict[tuple[str, Decimal], float] = {}
    for b in bons:
        zahl = [(_t(p.get("name")), float(_geld(p.get("total")))) for p in b.get("payment_methods") or []]
        summe = sum(t for _, t in zahl)
        if summe <= 0:
            continue
        for st in b.get("taxes") or []:
            brutto = float(_geld(st.get("gross")))
            for name, t in zahl:
                if name:
                    w[(name, _satz(st.get("rate")))] = w.get((name, _satz(st.get("rate"))), 0.0) + brutto * t / summe
    return w


# ── Ein Z-Bon ───────────────────────────────────────────────────────────────────────────────────

class _Lauf:
    def __init__(self, db: Session, token: str):
        self.db = db
        self.token = token
        self.unt = db.query(Unternehmen).first()
        self.zuordnung = zuordnung_lesen(self.unt)
        self.ku = bool(self.unt.ist_kleinunternehmer)
        self.gutschein_satz = getattr(self.unt, "hellocash_gutschein_satz", None)

    def _kategorie(self, satz: Decimal) -> Kategorie:
        name = ERLOES_KU if self.ku else ERLOES.get(satz)
        kat = None
        if name:
            kat = self.db.query(Kategorie).filter(Kategorie.name == name, Kategorie.aktiv == True).first()  # noqa: E712
        if kat is None:
            raise Offen(f"Kategorie „{name}“ fehlt oder ist ausgeblendet." if name
                        else f"Steuersatz {_satz_text(satz)} % kennt RechnungsFee nicht. Bitte von Hand buchen.")
        return kat

    def _konto(self, art: str) -> Konto | None:
        """Konto zur Zahlungsart; None = bewusst nicht buchen."""
        if art not in self.zuordnung:
            raise Offen(f"Die Zahlungsart „{art}“ ist keinem Konto zugeordnet "
                        f"(Einstellungen → Unternehmen → POS → Kassensystem).")
        konto_id = self.zuordnung[art]
        if konto_id == 0:
            return None
        konto = self.db.get(Konto, konto_id)
        if konto is None or not konto.aktiv or konto.kontoart not in ZAHLUNGSART:
            raise Offen(f"Das Konto für die Zahlungsart „{art}“ gibt es nicht mehr oder es ist inaktiv.")
        return konto

    def _gewichte(self, z: dict) -> dict:
        from utils import hellocash
        von, bis = _zeit(z.get("from")), _zeit(z.get("to") or z.get("closed_at"))
        if von is None or bis is None:
            return {}
        liste = [b for b in hellocash.bons(self.token, von.astimezone().date().isoformat(),
                                           bis.astimezone().date().isoformat(), "completed")
                 if (zb := _zeit(b.get("created_at"))) is not None and von < zb <= bis]
        return gewichte_aus_bons(hellocash.bons_mit_details(self.token, liste))

    def buchungen(self, z: dict) -> tuple[list[tuple[str, Decimal, Decimal, Konto]], list[str]]:
        """Zellen (Zahlungsart, Steuersatz, Betrag, Konto) und Hinweise; Offen, wenn nicht buchbar."""
        steuer = _t(z.get("tax_benefit_type") or z.get("tax_benefit") or "none")
        if steuer in ("differential_taxation", "other"):
            raise Offen("Differenzbesteuerung bzw. Sonderregelung im Z-Bon – bitte von Hand buchen.")
        if (steuer == "small_business") != self.ku:
            raise Offen("helloCash und RechnungsFee haben einen unterschiedlichen Steuerstatus "
                        "(Kleinunternehmer). Bitte die Einstellungen angleichen.")
        zahlungen: dict[str, Decimal] = {}
        trinkgeld = Decimal("0.00")
        for p in z.get("payments") or []:
            name = _t(p.get("name"))
            zahlungen[name] = zahlungen.get(name, Decimal("0.00")) + _geld(p.get("sales"))
            trinkgeld += _geld(p.get("tips"))
        saetze: dict[Decimal, Decimal] = {}
        for v in z.get("vat") or []:
            s = _satz(v.get("rate"))
            saetze[s] = saetze.get(s, Decimal("0.00")) + _geld(v.get("gross"))
        gesamt = _geld((z.get("totals") or {}).get("gross"))
        if sum(zahlungen.values(), Decimal(0)) != gesamt or sum(saetze.values(), Decimal(0)) != gesamt:
            raise Offen(f"Die Summen im Z-Bon passen nicht zusammen (Umsatz {_euro(gesamt)}, Zahlungsarten "
                        f"{_euro(sum(zahlungen.values(), Decimal(0)))}, Steuersätze "
                        f"{_euro(sum(saetze.values(), Decimal(0)))}). Bitte von Hand buchen.")
        if any(b < 0 for b in zahlungen.values()) or any(b < 0 for b in saetze.values()):
            raise Offen("Die Stornos übersteigen bei einer Zahlungsart oder einem Steuersatz den Umsatz "
                        "des Tages. Bitte von Hand buchen.")
        konten = {m: self._konto(m) for m, b in zahlungen.items() if b != 0}
        if self.ku:
            # Kleinunternehmer: ohne Umsatzsteuer, nur je Zahlungsart
            zellen = {(m, Decimal("0")): b for m, b in zahlungen.items() if b != 0}
        else:
            mehrfach = sum(1 for b in zahlungen.values() if b) > 1 and sum(1 for b in saetze.values() if b) > 1
            zellen = aufteilen(zahlungen, saetze, self._gewichte(z) if mehrfach else None)
        hinweise: list[str] = []
        ergebnis = []
        ohne, null, gutschein = Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
        for (m, s), b in sorted(zellen.items(), key=lambda x: (x[0][0], -x[0][1])):
            if b == 0:
                continue
            if konten.get(m) is None:
                ohne += b
                continue
            if not self.ku and s == 0:
                # Migration 244: Gutscheinverkauf über die Gutscheinfunktion der Kasse steht im Z-Bon zu 0 %
                # (durchlaufend). Einzweckgutschein (§ 3 Abs. 14 UStG): Einnahme mit festem Satz beim Verkauf,
                # die Einlösung (Zahlungsart „Gutschein“) bucht dann nichts mehr
                if self.gutschein_satz:
                    gs = Decimal(self.gutschein_satz)
                    self._kategorie(gs)
                    ergebnis.append((m, gs, b, konten[m], "Gutscheinverkauf "))
                    gutschein += b
                else:
                    null += b
                continue
            self._kategorie(s)
            ergebnis.append((m, s, b, konten[m], ""))
        if ohne:
            hinweise.append(f"{_euro(ohne)} auf Zahlungsarten ohne Buchung (z. B. Rechnung, Gutschein) nicht gebucht.")
        if null:
            hinweise.append(f"{_euro(null)} zu 0 % (z. B. Gutscheinverkauf) nicht gebucht – bitte prüfen.")
        if gutschein:
            hinweise.append(f"{_euro(gutschein)} zu 0 % als Gutscheinverkauf mit {self.gutschein_satz} % gebucht.")
        if trinkgeld:
            hinweise.append(f"Trinkgeld {_euro(trinkgeld)} nicht gebucht.")
        return ergebnis, hinweise

    def buchen(self, z: dict, datum: date) -> tuple[list[Journaleintrag], list[str]]:
        from api.journal import _felder_aus_data, _naechste_belegnr
        from api.schemas import JournalEintragCreate
        from utils.signatur import signatur_journaleintrag

        zellen, hinweise = self.buchungen(z)
        nummer = _t(z.get("number"))
        eintraege = []
        for m, s, b, konto, zusatz in zellen:
            daten = JournalEintragCreate.model_construct(
                datum=datum,
                beschreibung=f"helloCash Z-Bon {nummer}: {zusatz}{m}" + ("" if self.ku else f" {_satz_text(s)} %"),
                kategorie_id=self._kategorie(s).id, kunde_id=None, lieferant_id=None,
                zahlungsart=ZAHLUNGSART[konto.kontoart], konto_id=konto.id, art="Einnahme", brutto_betrag=b,
                ust_satz=s, vorsteuerabzug=False, externe_belegnr=f"Z-Bon {nummer}"[:50], km_anzahl=None,
                ist_ig_erwerb=False, ust_sonderfall=None,
            )
            felder = _felder_aus_data(daten, self.db)
            e = Journaleintrag(belegnr=_naechste_belegnr(self.db, datum), immutable=True, **felder)
            e.signatur = signatur_journaleintrag(e)
            self.db.add(e)
            self.db.flush()
            eintraege.append(e)
        return eintraege, hinweise


def zbons_buchen(db: Session, token: str) -> dict:
    """Neue Z-Bons ab `unternehmen.hellocash_zbon_ab` buchen. Ergebnis für die Anzeige:
    {gebucht: [...], offen: [...], hinweise: [...]}. Schreibt nicht nach helloCash; commit beim Aufrufer."""
    import json

    from utils import hellocash

    lauf = _Lauf(db, token)
    ergebnis: dict = {"gebucht": [], "offen": [], "hinweise": []}
    ab = lauf.unt.hellocash_zbon_ab
    if ab is None:
        return ergebnis
    heute = _heute()
    if ab > heute:
        return ergebnis
    erledigt = {v.hellocash_id for v in db.query(HelloCashVerknuepfung).filter_by(bereich=BEREICH).all()}
    liste = hellocash.tagesabschluesse(token, ab.isoformat(), heute.isoformat())
    neue = [z for z in liste if _t(z.get("id")) and _t(z.get("id")) not in erledigt
            and (_tag(z.get("closed_at")) or heute) >= ab]
    neue.sort(key=lambda z: (_zeit(z.get("closed_at")) or datetime.max.replace(tzinfo=timezone.utc)))
    for kurz in neue:
        nummer = _t(kurz.get("number"))
        datum = _tag(kurz.get("closed_at")) or heute
        eintrag = {"nummer": nummer, "datum": datum.isoformat(), "betrag": str(_geld(kurz.get("gross_sales")))}
        try:
            z = hellocash.tagesabschluss(token, nummer)
            if _t(z.get("id")) != _t(kurz.get("id")):
                raise Offen("Die Z-Bon-Nummer ist in helloCash mehrfach vergeben (Nummernkreis zurückgesetzt). "
                            "Bitte von Hand buchen.")
            eintrag["betrag"] = str(_geld((z.get("totals") or {}).get("gross")))
            with db.begin_nested():
                buchungen, hinweise = lauf.buchen(z, datum)
                v = HelloCashVerknuepfung(bereich=BEREICH, hellocash_id=_t(z.get("id")),
                                          ziel_id=buchungen[0].id if buchungen else 0, hellocash_nummer=nummer[:40])
                v.abgleich_stand = json.dumps({"datum": datum.isoformat(), "buchungen": [e.id for e in buchungen],
                                               "hinweise": hinweise}, ensure_ascii=False)
                db.add(v)
                db.flush()
        except Offen as e:
            ergebnis["offen"].append({**eintrag, "grund": str(e)})
            continue
        except hellocash.HelloCashFehler as e:
            ergebnis["offen"].append({**eintrag, "grund": f"helloCash nicht lesbar ({e}). Neuer Versuch beim nächsten Abgleich."})
            continue
        ergebnis["gebucht"].append({**eintrag, "buchungen": len(buchungen), "hinweise": hinweise})

    # Kassenbuch-Einträge (Entnahmen/Einlagen) und Kontrolle des Kassenstands (utils/hellocash_kassenbuch.py)
    from utils.hellocash_kassenbuch import kassenbuch_buchen, saldo_kontrolle
    try:
        kb = kassenbuch_buchen(db, token, lauf.unt, ab, heute)
        for schluessel in ("gebucht", "offen", "hinweise"):
            ergebnis[schluessel] += kb[schluessel]
        db.flush()
        if not ergebnis["offen"]:
            hinweis = saldo_kontrolle(db, token, lauf.unt, ab)
            if hinweis:
                ergebnis["hinweise"].append(hinweis)
    except hellocash.HelloCashFehler as e:
        ergebnis["hinweise"].append(f"Kassenbuch aus helloCash nicht lesbar ({e}). Neuer Versuch beim nächsten Abruf.")
    return ergebnis
