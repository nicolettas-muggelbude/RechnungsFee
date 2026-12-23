"""
Rechnungs-PDF Vorlage 1 – Grün / Kleinunternehmer mit Zahlungsziel.

Community-Vorlage (Issue #33, Einreicher: trinity2701).

Layout:
  Spalten: [Pos.] | [Datum] | Beschreibung | Einzelpreis | USt % | Netto/Saldo
  (Pos./Datum über die Schalter pdf_positionsnummern/pdf_positionsdatum, Issue #594)
  Anrede + Einleitung vor der Tabelle.
  Bezahldaten-Block im Tabellenstil unterhalb der Summen.
"""

from io import BytesIO

from utils.pdf_rechnung_base import (
    RechnungPDFBase,
    _fmt_abzug, _fmt_euro, _fmt_ust_satz, _fmt_zahl, _iso_zu_de, _adresszeilen, _md, anrede_zeile, dokument_text,
    art_nr_spalte, art_nr_anzeige, ohne_ust_spalte, ist_abschlag_abzug,
    pos_datum_spalten, positionsdatum,
    rabatt_spalte, rabatt_anzeige, hat_positionsrabatt,
    TEXT_GRAU, TEXT_DUNKEL,
    L_MARGIN, R_MARGIN, PAGE_W, NUTZ_W, FOOTER_H,
)
from utils.pdf_shared import epc_qr_bytes
from utils.kontoinhaber import zahlungsempfaenger
from utils.zusatzfelder import positionstext

# Vorlage-Farben: Grüntöne passend zu #eff4ef
GRUEN_HELL = (239, 244, 239)
GRUEN_RAND = (180, 210, 180)
GRAU_RAND  = (210, 213, 220)


class RechnungPDFVorlage1(RechnungPDFBase):
    """Vorlage 1: Grünes Design, Pos./Datum-Spalten, Bezahldaten-Block."""

    _faellig_label      = "Zahlungsziel"
    _ln_nach_positionen = 6
    _ln_nach_summen     = 4
    _ln_nach_19         = 3

    def __init__(self, unternehmen: dict, rechnung,
                 ist_kopie: bool = False, ist_entwurf: bool = False, ist_netto: bool = False):
        super().__init__(unternehmen, rechnung,
                         ist_kopie=ist_kopie, ist_entwurf=ist_entwurf, ist_netto=ist_netto)

    # -------------------------------------------------------------------------
    # Anrede zwischen Titel und Tabelle
    # -------------------------------------------------------------------------

    def _render_nach_titel(self):
        r = self._r
        anrede = anrede_zeile(r, self._unt)

        dokument_typ = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
        einleitungstext = dokument_text(r, self._unt, "einleitungstext")

        self.ln(5)
        self.set_font("DejaVu", "", 9.5)
        self.set_text_color(*TEXT_DUNKEL)
        if anrede:
            self.cell(0, 6, anrede, new_x="LMARGIN", new_y="NEXT")
            self.ln(1)
        self.set_font("DejaVu", "", 9)
        if einleitungstext:
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(L_MARGIN)
            self.multi_cell(NUTZ_W, 5, _md(einleitungstext), markdown=True, align="L")
        elif dokument_typ == "Rechnung" and r.typ != "eingang":
            # Eingebauter Vorlage-1-Standardtext gilt bewusst nur für Rechnung (Issue #368) -
            # für die anderen Dokumenttypen ohne konfigurierten Text lieber gar nichts zeigen
            # als fälschlich "...in Rechnung" auf einem Angebot/Auftrag/einer Proforma.
            self.set_text_color(*TEXT_GRAU)
            self.cell(0, 5.5,
                      "Vielen Dank für Dein Vertrauen. Wir stellen hiermit folgende Leistungen in Rechnung:",
                      new_x="LMARGIN", new_y="NEXT")
        if getattr(r, "bemerkung_erechnung", None):
            self.ln(2)
            self._render_bemerkung_erechnung()
        else:
            self.ln(4)

    # -------------------------------------------------------------------------
    # Positionstabelle mit Pos./Datum-Spalten und grünem Design
    # -------------------------------------------------------------------------

    def _render_positionen(self):
        from decimal import Decimal
        r = self._r
        ist_lieferschein = getattr(r, "dokument_typ", "Rechnung") == "Lieferschein"

        hat_artikelcode = art_nr_spalte(self._unt, r.positionen)  # Issue #562
        CODE_W = 22  # Issue #626: 20 → 22 mm, dazu kleinere Schrift bei langen Nummern

        if ist_lieferschein:
            if hat_artikelcode:
                col_w   = [12, 30, CODE_W, 103 - CODE_W, 20, 10]
                headers = ["Pos.", "Datum", "Art.-Nr.", "Beschreibung", "Menge", "Einheit"]
                aligns  = ["R",   "L",     "L",         "L",            "R",     "L"]
            else:
                col_w   = [12, 30, 103, 20, 10]
                headers = ["Pos.", "Datum", "Beschreibung", "Menge", "Einheit"]
                aligns  = ["R",   "L",     "L",             "R",     "L"]
        elif self._ist_netto:
            if hat_artikelcode:
                col_w   = [12, 30, CODE_W, 77 - CODE_W, 22, 14, 20]
                headers = ["Pos.", "Datum", "Art.-Nr.", "Beschreibung", "Einzelpreis", "USt %", "Netto"]
                aligns  = ["R",   "L",     "L",         "L",            "R",           "R",     "R"]
            else:
                col_w   = [12, 30, 77, 22, 14, 20]
                headers = ["Pos.", "Datum", "Beschreibung", "Einzelpreis", "USt %", "Netto"]
                aligns  = ["R",   "L",     "L",             "R",           "R",     "R"]
        else:
            if hat_artikelcode:
                col_w   = [12, 30, CODE_W, 71 - CODE_W, 20, 14, 28]
                headers = ["Pos.", "Datum", "Art.-Nr.", "Beschreibung", "Einzelpreis", "USt %", "Brutto"]
                aligns  = ["R",   "L",     "L",         "L",            "R",           "R",     "R"]
            else:
                col_w   = [12, 30, 71, 20, 14, 28]
                headers = ["Pos.", "Datum", "Beschreibung", "Einzelpreis", "USt %", "Brutto"]
                aligns  = ["R",   "L",     "L",             "R",           "R",     "R"]

        # desc_col: Index der Beschreibungs-Spalte (nach Pos., Datum, ggf. Art.-Nr.)
        desc_col = 3 if hat_artikelcode else 2

        # Issue #586: Kleinunternehmer (§ 19 UStG) - keine Spalte „USt %“, Breite an die Beschreibung
        ohne_ust = ohne_ust_spalte(self._unt, r) and "USt %" in headers
        if ohne_ust:
            i_ust = headers.index("USt %")
            col_w[desc_col] += col_w[i_ust]
            for liste in (col_w, headers, aligns):
                del liste[i_ust]
            headers[-1] = "Betrag"

        # Issue #713: Spalte „Rabatt“ nach dem Einzelpreis (Breite von der Beschreibung, beim
        # Brutto-Layout teils von der breiten Betragsspalte); Betragsspalte dann nach Rabatt
        mit_rabatt = rabatt_spalte(self._unt, r)
        RABATT_W = 18
        if mit_rabatt:
            i_rab = headers.index("Einzelpreis") + 1
            rest = RABATT_W
            if col_w[-1] > 24:
                col_w[-1] -= 6
                rest -= 6
            col_w[desc_col] -= rest
            col_w.insert(i_rab, RABATT_W)
            headers.insert(i_rab, "Rabatt")
            aligns.insert(i_rab, "R")

        # Issue #594: „Pos.“ und „Datum“ über die Schalter wie in der Standardvorlage - eine
        # ausgeblendete Spalte gibt ihre Breite an die Beschreibung
        mit_pos, mit_datum = pos_datum_spalten(self._unt, vorlage1=True)
        for name, an in (("Datum", mit_datum), ("Pos.", mit_pos)):
            if not an:
                i = headers.index(name)
                col_w[desc_col] += col_w[i]
                for liste in (col_w, headers, aligns):
                    del liste[i]
                desc_col -= 1
        code_idx = desc_col - 1  # Art.-Nr. steht direkt vor der Beschreibung
        other_x  = L_MARGIN + sum(col_w[:desc_col + 1])  # X-Start der Spalten nach der Beschreibung

        tbl_x   = L_MARGIN
        tbl_total_w = sum(col_w)
        KOPF_H = 6.5

        def _tabellenkopf():
            self.set_font("DejaVu", "B", 8)
            self.set_fill_color(*GRUEN_HELL)
            self.set_draw_color(*GRUEN_RAND)
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(L_MARGIN)
            for i, h in enumerate(headers):
                self.cell(col_w[i], KOPF_H, h, border="B", fill=True, align=aligns[i])
            self.ln()
            self.set_font("DejaVu", "", 8.5)
            self.set_text_color(*TEXT_DUNKEL)

        def _rahmen(oben: float, unten: float):
            # Tabellenrahmen je Seite (Issue #462: vorher einmal am Ende mit den Koordinaten von
            # Seite 1 gezeichnet - bei mehrseitigen Tabellen landete er verrutscht auf der letzten)
            self.set_draw_color(*GRUEN_RAND)
            self.rect(tbl_x, oben, tbl_total_w, unten - oben)
            x = tbl_x
            for w in col_w[:-1]:
                x += w
                self.line(x, oben, x, unten)

        tbl_top = self.get_y()
        _tabellenkopf()

        ist_storno = getattr(r, "storniert", False) and not ist_lieferschein
        _sign = Decimal("-1") if ist_storno else Decimal("1")

        for pos in r.positionen:
            if ist_abschlag_abzug(pos):
                continue  # Issue #600: Abzug steht im Summenblock
            # Issue #462: Position vollständig auf die nächste Seite, wenn sie nicht mehr passt
            _beschr = [(col_w[desc_col], positionstext(pos, r))]
            _art_nr = None
            if hat_artikelcode and getattr(pos, "artikel", None):
                _art_nr = (col_w[code_idx], art_nr_anzeige(pos, self._unt))
            _rabatt = not mit_rabatt and hat_positionsrabatt(pos) and not ist_lieferschein
            _hoehe = self._positionshoehe(_beschr, 3.5, 5, 0.75, 1.5 + (5 if _rabatt else 0), art_nr=_art_nr)
            if self._umbruch_vor_position(_hoehe, KOPF_H, vor_umbruch=lambda: _rahmen(tbl_top, self.get_y())):
                tbl_top = self.get_y()
                _tabellenkopf()
            ist_diff = getattr(pos, "differenzbesteuerung", False)
            ust_label = "§25a" if ist_diff else f"{_fmt_ust_satz(pos.ust_satz)} %"
            pos_rabatt = getattr(pos, "rabatt_prozent", Decimal("0")) or Decimal("0")
            ROW_H  = 5    # Zeilenhöhe Einzelzellen (Preis, USt …)
            DESC_H = 3.5  # Zeilenhöhe Beschreibung – bleibt kompakt für mehrzeilige Texte
            DESC_OFFSET = (ROW_H - DESC_H) / 2  # Y-Versatz damit erste Zeile bündig mit ROW_H-Zellen
            row_y = self.get_y()

            # Spalten rechts der Beschreibung zuerst rendern (kein Y-Vorschub)
            self.set_x(other_x)
            if ist_lieferschein:
                einheit = (pos.einheit or "").strip()
                self.cell(col_w[desc_col + 1], ROW_H, _fmt_zahl(pos.menge), align="R")
                self.cell(col_w[desc_col + 2], ROW_H, einheit)
            elif self._ist_netto:
                # Anzeige-Werte für den "vor Rabatt"-Referenzpreis und die Rabatt-Unterzeile - rein
                # informell, fließt nicht in rechnung.netto_gesamt/brutto_gesamt ein (die kommen
                # unverändert aus der einen Berechnung, siehe rechnungen.py _berechne_rechnung(),
                # Issue #332). Mit Decimal statt float für exakte Centbeträge.
                netto_ges_vor = pos.netto * pos.menge * _sign
                netto_ges_eff = (pos.brutto - pos.ust_betrag) * _sign
                self.cell(col_w[desc_col + 1], ROW_H, _fmt_euro(pos.netto), align="R")
                if mit_rabatt:
                    self.cell(col_w[desc_col + 2], ROW_H, rabatt_anzeige(pos), align="R")
                if not ohne_ust:
                    self.cell(col_w[desc_col + 2 + int(mit_rabatt)], ROW_H, ust_label, align="R")
                self.cell(col_w[-1], ROW_H, _fmt_euro(netto_ges_eff if mit_rabatt else netto_ges_vor), align="R")
            else:
                # pos.netto ist bei eingabemodus="brutto" bereits der eingegebene Brutto-
                # Einzelpreis (Issue #332) - keine Umrechnung mit dem USt-Satz mehr nötig.
                ep_brutto = pos.netto
                brutto_ges_vor = ep_brutto * pos.menge * _sign
                brutto_ges_eff = pos.brutto * _sign
                self.cell(col_w[desc_col + 1], ROW_H, _fmt_euro(ep_brutto), align="R")
                if mit_rabatt:
                    self.cell(col_w[desc_col + 2], ROW_H, rabatt_anzeige(pos), align="R")
                if not ohne_ust:
                    self.cell(col_w[desc_col + 2 + int(mit_rabatt)], ROW_H, ust_label, align="R")
                self.cell(col_w[-1], ROW_H, _fmt_euro(brutto_ges_eff if mit_rabatt else brutto_ges_vor), align="R")

            # Zurück zum Zeilenanfang: Pos., Datum, Art.-Nr., dann Beschreibung mit multi_cell
            self.set_xy(L_MARGIN, row_y)
            if mit_pos:
                self.cell(col_w[0], ROW_H, str(pos.position_nr), align="R")
            if mit_datum:
                self.cell(col_w[int(mit_pos)], ROW_H, positionsdatum(pos, r), align="L")
            self.set_xy(self.get_x(), row_y + DESC_OFFSET)
            if hat_artikelcode:
                self._art_nr_zelle(col_w[code_idx], DESC_H, art_nr_anzeige(pos, self._unt))
            self.multi_cell(col_w[desc_col], DESC_H, positionstext(pos, r),
                            new_x="LMARGIN", new_y="NEXT", align="L")

            # Rabatt-Unterzeile (Dokumente vor #713)
            if pos_rabatt > 0 and not ist_lieferschein and not mit_rabatt:
                self.set_font("DejaVu", "", 7.5)
                self.set_text_color(*TEXT_GRAU)
                pre_total_w = sum(col_w[:-1])
                if self._ist_netto:
                    rabatt_abs = netto_ges_vor - netto_ges_eff
                else:
                    rabatt_abs = brutto_ges_vor - brutto_ges_eff
                self.set_x(L_MARGIN)
                self.cell(pre_total_w, 5, f"  {_fmt_zahl(pos_rabatt)} % Rabatt", align="L")
                self.cell(col_w[-1], 5, _fmt_abzug(rabatt_abs, "−"), align="R",
                          new_x="LMARGIN", new_y="NEXT")
                self.set_font("DejaVu", "", 8.5)
                self.set_text_color(*TEXT_DUNKEL)
            self.ln(1.5)

        _rahmen(tbl_top, self.get_y())

        # Summenblock-Geometrie: mittig rechts
        self._sum_x     = L_MARGIN + NUTZ_W * 0.5
        self._sum_lbl_w = NUTZ_W * 0.3
        self._sum_val_w = NUTZ_W * 0.2

    # -------------------------------------------------------------------------
    # Bezahldaten-Block im Tabellenstil
    # -------------------------------------------------------------------------

    def _render_zahlungsblock(self):
        self._bezahldaten_block(self._r, self._unt)

    def _schlusstext_layout(self) -> tuple[float, float, float]:
        # Issue #441: Schlusstext bündig unter der Bezahldaten-Box (ohne QR ist sie schmaler
        # und zentriert) und mit einer Leerzeile Abstand statt direkt an ihrer Unterkante.
        box = getattr(self, "_bezahl_box", None)
        if box is None:
            return super()._schlusstext_layout()
        x, breite = box
        return 5, x, breite

    def _render_notizen(self):
        r = self._r
        if r.notizen:
            self.ln(4)
            super()._render_notizen()

    def _bezahldaten_block(self, r, unt: dict):
        iban    = unt.get("iban") or ""
        bic     = unt.get("bic") or ""
        bank    = unt.get("bank_name") or ""
        faellig = _iso_zu_de(str(r.faellig_am)) if r.faellig_am else "nach Erhalt"

        empfaenger = zahlungsempfaenger(unt)  # Issue #604: Kontoinhaber aus Einstellungen → Konten

        zahlungsstatus = str(getattr(r, "zahlungsstatus", "offen") or "offen")
        zahlungen = [
            z for z in (getattr(r, "journaleintraege", None) or [])
            if not getattr(z, "storniert", False)
        ]

        lbl_w = 55.0
        val_w = 80.0
        lh    = 6.5
        box_w = lbl_w + val_w

        qr_aktiv = (
            unt.get("qr_zahlung_aktiv", False)
            and iban
            and r.typ == "ausgang"
            and zahlungsstatus not in ("bezahlt", "teilweise")
        )
        qr_col_w = NUTZ_W - box_w  # 40 mm

        x_start   = float(L_MARGIN) if qr_aktiv else L_MARGIN + (NUTZ_W - box_w) / 2
        # Issue #462: Block (Rahmen + QR-Codes relativ zu block_top) nicht über den Seitenumbruch
        # zerreißen - obere Schranke: Kopf + alle möglichen Zeilen bzw. Mindesthöhe der QR-Spalte
        _max_hoehe = max(6.5 + (8 + len(zahlungen)) * lh, 45.0)
        if self.get_y() + _max_hoehe > self.page_break_trigger:
            self.add_page()
        block_top = self.get_y()

        # Skonto-Werte vorab berechnen (für Tabellenzeile + QR-Code)
        from datetime import timedelta as _td
        from decimal import Decimal as _D
        _sk_proz = getattr(r, "skonto_prozent", None)
        _sk_tage = getattr(r, "skonto_tage",    None)
        if _sk_proz and _sk_tage and zahlungsstatus not in ("bezahlt", "teilweise"):
            sk_betrag = (r.brutto_gesamt * _D(str(_sk_proz)) / 100).quantize(_D("0.01"))
            sk_frist  = r.datum + _td(days=int(_sk_tage))
            sk_netto  = r.brutto_gesamt - sk_betrag
        else:
            sk_betrag = sk_frist = sk_netto = None

        kopf_titel = "Zahlung erhalten" if zahlungsstatus in ("bezahlt", "teilweise") and zahlungen else "Bank"
        kopf_w = box_w + qr_col_w if qr_aktiv else box_w
        self.set_font("DejaVu", "B", 8)
        self.set_fill_color(*GRUEN_HELL)
        self.set_draw_color(*GRUEN_RAND)
        self.set_text_color(*TEXT_DUNKEL)
        self.set_xy(x_start, block_top)
        self.cell(kopf_w, 6.5, kopf_titel, border="B", fill=True, align="L",
                  new_x="LMARGIN", new_y="NEXT")

        def _row(lbl: str, val: str, bold_val: bool = False):
            y = self.get_y()
            self.set_draw_color(*GRUEN_RAND)
            self.line(x_start, y, x_start + box_w, y)
            self.set_xy(x_start, y)
            self.set_font("DejaVu", "", 8)
            self.set_text_color(*TEXT_GRAU)
            self.cell(lbl_w, lh, lbl, align="L")
            self.set_font("DejaVu", "B" if bold_val else "", 8)
            self.set_text_color(*TEXT_DUNKEL)
            self.cell(val_w, lh, val, align="L", new_x="LMARGIN", new_y="NEXT")

        if zahlungsstatus in ("bezahlt", "teilweise") and zahlungen:
            art_labels = {
                "Bar": "Barzahlung", "Karte": "Kartenzahlung",
                "PayPal": "PayPal", "Bank": "Bank",
            }
            # Issue #419 Phase 2b: eine durch Abschlags-Verrechnung negative Schlussrechnung
            # ist fachlich eine Rückerstattung, auch wenn dokument_typ="Rechnung" bleibt.
            ist_gutschrift = getattr(r, "dokument_typ", "Rechnung") == "Gutschrift" or r.brutto_gesamt < 0
            # Eine einzelne Zahlung über mehrere USt-Sätze erzeugt mehrere Journaleinträge
            # (einen je Satz-Gruppe, siehe zahlung_bar_erstellen()) - ohne Gruppierung nach
            # Datum+Zahlungsart würde das PDF dieselbe Zahlung fälschlich als mehrere
            # Teilzahlungen ausweisen, selbst wenn die Rechnung bereits vollständig bezahlt ist.
            gruppen: dict[tuple[str, str], "_D"] = {}
            for z in zahlungen:
                key = (str(z.datum), str(getattr(z, "zahlungsart", "")))
                gruppen[key] = gruppen.get(key, _D("0")) + z.brutto_betrag
            for (datum, zahlungsart), summe in gruppen.items():
                art_label = art_labels.get(zahlungsart, zahlungsart)
                betrag_anzeige = abs(summe)
                if ist_gutschrift:
                    prefix = (
                        "Betrag zurückerstattet am"
                        if zahlungsstatus == "bezahlt" and len(gruppen) == 1
                        else "Teilbetrag zurückerstattet am"
                    )
                    _row(f"{prefix} {_iso_zu_de(datum)} per {art_label}", _fmt_euro(betrag_anzeige), bold_val=True)
                else:
                    prefix = (
                        "Dankend erhalten am"
                        if zahlungsstatus == "bezahlt" and len(gruppen) == 1
                        else "Teilbetrag erhalten am"
                    )
                    _row(f"{prefix} {_iso_zu_de(datum)}", _fmt_euro(betrag_anzeige), bold_val=True)
        elif getattr(r, "dokument_typ", "Rechnung") == "Gutschrift" or r.brutto_gesamt < 0:
            # Gutschrift (offen/Entwurf) oder negative Schlussrechnung (Issue #419 Phase 2b):
            # nur Betrag, kein Zahlungsweg (noch unbekannt)
            label = "Gutschriftsbetrag" if getattr(r, "dokument_typ", "Rechnung") == "Gutschrift" else "Erstattungsbetrag"
            _row(label, _fmt_euro(abs(r.brutto_gesamt)), bold_val=True)
        else:
            if empfaenger:
                _row("Empfänger", empfaenger, bold_val=True)
            _row("Rechnungsbetrag", _fmt_euro(r.brutto_gesamt), bold_val=True)
            _row("Zahlungsziel", faellig)
            if sk_betrag is not None:
                _row("Skonto", f"{_fmt_zahl(_sk_proz)}% bis {_iso_zu_de(str(sk_frist))}: {_fmt_euro(sk_netto)}")
            if r.rechnungsnummer:
                _row("Verwendungszweck", r.rechnungsnummer or "")
            if bank:
                _row("Bank", bank)
            if iban:
                _row("IBAN", iban)
            if bic:
                _row("BIC", bic)

        block_bottom = self.get_y()

        if qr_aktiv:
            empf = empfaenger
            qr_voll = epc_qr_bytes(iban, bic, empf, float(r.brutto_gesamt), r.rechnungsnummer or "")
            qr_sk   = (
                epc_qr_bytes(iban, bic, empf, float(sk_netto), r.rechnungsnummer or "")
                if sk_netto is not None else None
            )


            qr_y_top = block_top + 6.5 + 3

            if qr_sk and qr_voll:
                # Zwei QR-Codes (18 mm) nebeneinander im 40-mm-Streifen
                qr_sz  = 18
                qr_gap = 4   # 18 + 4 + 18 = 40 = qr_col_w exakt
                lbl_h  = 3.0
                min_bottom = qr_y_top + qr_sz + 1 + lbl_h + lbl_h + 3
                if block_bottom < min_bottom:
                    block_bottom = min_bottom
                    self.set_y(block_bottom)

                qr_x_sk = x_start + box_w
                qr_x_vo = x_start + box_w + qr_sz + qr_gap
                self.image(BytesIO(qr_sk),   x=qr_x_sk, y=qr_y_top, w=qr_sz, h=qr_sz)
                self.image(BytesIO(qr_voll), x=qr_x_vo, y=qr_y_top, w=qr_sz, h=qr_sz)

                lbl_y = qr_y_top + qr_sz + 1
                self.set_font("DejaVu", "B", 5)
                self.set_text_color(*TEXT_GRAU)
                self.set_xy(qr_x_sk, lbl_y)
                self.cell(qr_sz, lbl_h, "Skonto", align="C", new_x="LMARGIN", new_y="NEXT")
                self.set_font("DejaVu", "", 5)
                self.set_xy(qr_x_sk, lbl_y + lbl_h)
                self.cell(qr_sz, lbl_h, f"bis {_iso_zu_de(str(sk_frist))}: {_fmt_euro(sk_netto)}", align="C")

                self.set_font("DejaVu", "B", 5)
                self.set_xy(qr_x_vo, lbl_y)
                self.cell(qr_sz, lbl_h, "Ohne Skonto", align="C", new_x="LMARGIN", new_y="NEXT")
                self.set_font("DejaVu", "", 5)
                self.set_xy(qr_x_vo, lbl_y + lbl_h)
                self.cell(qr_sz, lbl_h, _fmt_euro(r.brutto_gesamt), align="C")

                self.set_font("DejaVu", "", 8)
                self.set_text_color(*TEXT_DUNKEL)

            elif qr_voll:
                # Einzelner QR-Code (kein Skonto)
                qr_size    = 25
                min_bottom = qr_y_top + qr_size + 5 + 3
                if block_bottom < min_bottom:
                    block_bottom = min_bottom
                    self.set_y(block_bottom)

                qr_x = x_start + box_w + (qr_col_w - qr_size) / 2
                self.image(BytesIO(qr_voll), x=qr_x, y=qr_y_top, w=qr_size, h=qr_size)
                self.set_font("DejaVu", "", 6)
                self.set_text_color(*TEXT_GRAU)
                self.set_xy(x_start + box_w, qr_y_top + qr_size + 1)
                self.cell(qr_col_w, 4, "Per Banking-App zahlen", align="C")
                self.set_font("DejaVu", "", 8)
                self.set_text_color(*TEXT_DUNKEL)

            total_w = box_w + qr_col_w
        else:
            total_w = box_w

        self.set_draw_color(*GRUEN_RAND)
        self.rect(x_start, block_top, total_w, block_bottom - block_top)
        self.line(x_start + lbl_w, block_top, x_start + lbl_w, block_bottom)
        if qr_aktiv:
            self.line(x_start + box_w, block_top, x_start + box_w, block_bottom)

        self._bezahl_box = (x_start, total_w)
        self.set_y(block_bottom)


# ---------------------------------------------------------------------------
# Öffentliche Funktion
# ---------------------------------------------------------------------------

def generate_rechnung_pdf_vorlage1(
    rechnung, unternehmen: dict,
    ist_kopie: bool = False,
    ist_entwurf: bool = False,
    ist_netto: bool = False,
    mit_output_intent: bool = False,
) -> bytes:
    pdf = RechnungPDFVorlage1(unternehmen, rechnung,
                               ist_kopie=ist_kopie, ist_entwurf=ist_entwurf, ist_netto=ist_netto)
    if mit_output_intent:  # Issue #556: ZUGFeRD auch mit dieser Vorlage
        from utils.pdf_rechnung import setze_srgb_output_intent
        setze_srgb_output_intent(pdf)
    return pdf.render()
