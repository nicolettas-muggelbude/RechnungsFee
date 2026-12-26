"""
Rechnungs-PDF Vorlage 0 – Standard (DIN 5008 Form B).

Layout:
  Spalten: Beschreibung | Menge | Einheit | Einzelpreis | USt % | Netto/Brutto
  Zahlungshinweis als Fließtext, optionaler EPC-QR-Code.
"""

from decimal import Decimal
from io import BytesIO

from utils.pdf_rechnung_base import (
    RechnungPDFBase,
    _fmt_abzug, _fmt_euro, _fmt_ust_satz, _fmt_zahl, _iso_zu_de, _ust_aufschluesselung,
    GRAU_HELL, GRAU_RAND, TEXT_GRAU, TEXT_DUNKEL,
    L_MARGIN, R_MARGIN, PAGE_W, NUTZ_W,
    ADRESS_Y, HEADER_LINE_Y, BLOCK_X, BLOCK_W, FOOTER_H,
    _find_dejavu_dir, _person_bezeichnung, _logo_abmessungen, _adresszeilen,
    art_nr_spalte, art_nr_anzeige, ohne_ust_spalte, ist_abschlag_abzug,
    pos_datum_spalten, positionsdatum,
    rabatt_spalte, rabatt_anzeige, hat_positionsrabatt,
)
from utils.pdf_shared import epc_qr_bytes
from utils.kontoinhaber import zahlungsempfaenger
from utils.zusatzfelder import positionstext


def _kunden_name(r) -> str:
    """Kundenname für den {kunde}-Platzhalter: erste Adresszeile, sonst Einmalkunden-Freitext."""
    zeilen = _adresszeilen(getattr(r, "kunde", None))
    if zeilen:
        return zeilen[0]
    return (getattr(r, "partner_freitext", None) or "").strip()


class RechnungPDF(RechnungPDFBase):
    """Vorlage 0: DIN 5008, graue Tabelle, Zahlungshinweis als Fließtext."""

    def _render_positionen(self):
        from decimal import Decimal
        r = self._r
        ist_lieferschein = getattr(r, "dokument_typ", "Rechnung") == "Lieferschein"

        hat_artikelcode = art_nr_spalte(self._unt, r.positionen)  # Issue #562
        CODE_W = 22  # Issue #626: 20 → 22 mm, dazu kleinere Schrift bei langen Nummern

        if ist_lieferschein:
            if hat_artikelcode:
                col_w   = [CODE_W, 103 - CODE_W, 16, 17, 44]
                headers = ["Art.-Nr.", "Beschreibung", "Menge", "Einheit", ""]
                aligns  = ["L",        "L",             "R",     "L",       "L"]
            else:
                col_w   = [103, 16, 17, 44]
                headers = ["Beschreibung", "Menge", "Einheit", ""]
                aligns  = ["L",            "R",     "L",       "L"]
        elif self._ist_netto:
            if hat_artikelcode:
                col_w   = [CODE_W, 82 - CODE_W, 16, 17, 27, 14, 24]
                headers = ["Art.-Nr.", "Beschreibung", "Menge", "Einheit", "Einzelpreis", "USt %", "Netto"]
                aligns  = ["L",        "L",             "R",     "L",       "R",           "R",     "R"]
            else:
                col_w   = [82, 16, 17, 27, 14, 24]
                headers = ["Beschreibung", "Menge", "Einheit", "Einzelpreis", "USt %", "Netto"]
                aligns  = ["L",            "R",     "L",       "R",           "R",     "R"]
        else:
            if hat_artikelcode:
                col_w   = [CODE_W, 72 - CODE_W, 16, 17, 27, 14, 34]
                headers = ["Art.-Nr.", "Beschreibung", "Menge", "Einheit", "Einzelpreis", "USt %", "Brutto"]
                aligns  = ["L",        "L",             "R",     "L",       "R",           "R",     "R"]
            else:
                col_w   = [72, 16, 17, 27, 14, 34]
                headers = ["Beschreibung", "Menge", "Einheit", "Einzelpreis", "USt %", "Brutto"]
                aligns  = ["L",            "R",     "L",       "R",           "R",     "R"]

        # Issue #586: Kleinunternehmer (§ 19 UStG) weisen keine Umsatzsteuer aus - keine Spalte
        # „USt %“ (0 % stünde für steuerfreie Umsätze), ihre Breite geht an die Beschreibung, und
        # der Betrag heißt weder Netto noch Brutto
        ohne_ust = ohne_ust_spalte(self._unt, r) and not ist_lieferschein
        if ohne_ust:
            i_ust = headers.index("USt %")
            col_w[int(hat_artikelcode)] += col_w[i_ust]
            for liste in (col_w, headers, aligns):
                del liste[i_ust]
            headers[-1] = "Betrag"

        # Issue #713: Spalte „Rabatt“ nach dem Einzelpreis, Breite von der Beschreibung;
        # die Betragsspalte zeigt dann den Betrag nach Rabatt
        mit_rabatt = rabatt_spalte(self._unt, r)
        RABATT_W = 18
        if mit_rabatt:
            i_ep = headers.index("Einzelpreis")
            # 5 mm vom Einzelpreis, beim Brutto-Layout 6 mm von der breiten Betragsspalte,
            # den Rest von der Beschreibung (bleibt auch mit Art.-Nr./Pos./Datum lesbar)
            col_w[i_ep] -= 5
            rest = RABATT_W - 5
            if col_w[-1] > 30:
                col_w[-1] -= 6
                rest -= 6
            col_w[int(hat_artikelcode)] -= rest
            i_rab = i_ep + 1
            col_w.insert(i_rab, RABATT_W)
            headers.insert(i_rab, "Rabatt")
            aligns.insert(i_rab, "R")

        # Issue #475: optionale Spalte "Pos." ganz links - die Breite geht von der Beschreibung ab,
        # damit die Tabelle und der Summenblock unverändert bündig bleiben
        # Issue #594: Spalte "Datum" danach, ebenfalls von der Beschreibung
        mit_pos, mit_datum = pos_datum_spalten(self._unt, vorlage1=False)
        POS_W, DATUM_W = 9, 20  # 20 mm: Datum plus Abstand zur Beschreibung
        if mit_datum:
            col_w[int(hat_artikelcode)] -= DATUM_W
            col_w   = [DATUM_W] + col_w
            headers = ["Datum"] + headers
            aligns  = ["L"] + aligns
        if mit_pos:
            col_w[int(mit_datum) + int(hat_artikelcode)] -= POS_W
            col_w   = [POS_W] + col_w
            headers = ["Pos."] + headers
            aligns  = ["R"] + aligns

        # code_idx/desc_idx: Index der Artikelcode-/Beschreibungs-Spalte; other_x: X-Start der Mengenspalte
        code_idx = int(mit_pos) + int(mit_datum)
        desc_idx = code_idx + int(hat_artikelcode)
        other_x  = L_MARGIN + sum(col_w[:desc_idx + 1])

        KOPF_H = 6.5

        def _tabellenkopf():
            self.set_font("DejaVu", "B", 8)
            self.set_fill_color(*GRAU_HELL)
            self.set_draw_color(*GRAU_RAND)
            self.set_text_color(*TEXT_GRAU)
            self.set_x(L_MARGIN)
            for i, h in enumerate(headers):
                self.cell(col_w[i], KOPF_H, h, border="B", fill=True, align=aligns[i])
            self.ln()
            self.set_font("DejaVu", "", 8.5)
            self.set_text_color(*TEXT_DUNKEL)

        _tabellenkopf()

        ist_storno = getattr(r, "storniert", False) and not ist_lieferschein
        _sign = Decimal("-1") if ist_storno else Decimal("1")

        def _pos_und_code(pos):
            # Zeilenanfang links: Positionsnummer und ggf. Artikelcode, danach folgt die Beschreibung
            if mit_pos:
                # dieselbe Nummer wie in der E-Rechnung (line_id) und in Vorlage 1
                self.cell(col_w[0], DESC_H, str(pos.position_nr), align="R")
            if mit_datum:
                self.cell(col_w[int(mit_pos)], DESC_H, positionsdatum(pos, r), align="L")
            if hat_artikelcode:
                self._art_nr_zelle(col_w[code_idx], DESC_H, art_nr_anzeige(pos, self._unt))

        DESC_H = 3.5  # Zeilenhöhe Beschreibung – bleibt kompakt für mehrzeilige Texte
        for pos in r.positionen:
            if ist_abschlag_abzug(pos):
                continue  # Issue #600: Abzug steht im Summenblock
            # Issue #462: Position vollständig auf die nächste Seite, wenn sie nicht mehr passt
            _beschr = [(col_w[desc_idx], positionstext(pos, r))]
            _art_nr = None
            if hat_artikelcode and getattr(pos, "artikel", None):
                _art_nr = (col_w[code_idx], art_nr_anzeige(pos, self._unt))
            _rabatt = not mit_rabatt and hat_positionsrabatt(pos) and not ist_lieferschein
            _hoehe = self._positionshoehe(_beschr, 3.5, 5, 0.75, 1.5 + (5 if _rabatt else 0), art_nr=_art_nr)
            if self._umbruch_vor_position(_hoehe, KOPF_H):
                _tabellenkopf()
            menge_str = _fmt_zahl(pos.menge)
            if ist_storno:
                menge_str = f"-{menge_str}"
            ist_diff  = getattr(pos, "differenzbesteuerung", False)
            ust_label = "§25a" if ist_diff else f"{_fmt_ust_satz(pos.ust_satz)} %"
            pos_rabatt = getattr(pos, "rabatt_prozent", Decimal("0")) or Decimal("0")
            ROW_H  = 5    # Zeilenhöhe Einzelzellen (Menge, Preis …)
            DESC_H = 3.5  # Zeilenhöhe Beschreibung – bleibt kompakt für mehrzeilige Texte
            DESC_OFFSET = (ROW_H - DESC_H) / 2  # Y-Versatz damit erste Zeile bündig mit ROW_H-Zellen
            row_y = self.get_y()
            self.set_x(other_x)
            self.cell(col_w[desc_idx + 1], ROW_H, menge_str, align="R")
            self.cell(col_w[desc_idx + 2], ROW_H, pos.einheit[:12])
            if ist_lieferschein:
                self.cell(col_w[desc_idx + 3], ROW_H, "", new_x="LMARGIN", new_y="NEXT")
                self.set_xy(L_MARGIN, row_y + DESC_OFFSET)
                _pos_und_code(pos)
                self.multi_cell(col_w[desc_idx], DESC_H, positionstext(pos, r),
                                new_x="LMARGIN", new_y="NEXT", align="L")
                self.ln(1.5)
                continue
            # Anzeige-Werte für den "vor Rabatt"-Referenzpreis (Einzelpreis-Spalte) und die
            # Rabatt-Unterzeile - rein informell, fließt nicht in rechnung.netto_gesamt/brutto_gesamt
            # ein (die kommen unverändert aus der einen Berechnung, siehe rechnungen.py
            # _berechne_rechnung(), Issue #332). Mit Decimal statt float für exakte Centbeträge.
            i_ust = desc_idx + 4 + int(mit_rabatt)
            if self._ist_netto:
                netto_ges_vor = pos.netto * pos.menge * _sign
                netto_ges_eff = (pos.brutto - pos.ust_betrag) * _sign
                self.cell(col_w[desc_idx + 3], ROW_H, _fmt_euro(pos.netto), align="R")
                if mit_rabatt:
                    self.cell(col_w[desc_idx + 4], ROW_H, rabatt_anzeige(pos), align="R")
                if not ohne_ust:
                    self.cell(col_w[i_ust], ROW_H, ust_label, align="R")
                self.cell(col_w[-1], ROW_H, _fmt_euro(netto_ges_eff if mit_rabatt else netto_ges_vor), align="R")
            else:
                # pos.netto ist bei eingabemodus="brutto" bereits der eingegebene Brutto-
                # Einzelpreis (Issue #332) - KEINE Umrechnung mit dem USt-Satz mehr nötig/zulässig,
                # sonst wird ein bereits brutto erfasster Preis nochmal hochgerechnet (Nutzer-
                # Feedback 2026-08-04: 3,50€ erschien als 4,17€).
                ep_brutto = pos.netto
                brutto_ges_vor = ep_brutto * pos.menge * _sign
                brutto_ges_eff = pos.brutto * _sign
                self.cell(col_w[desc_idx + 3], ROW_H, _fmt_euro(ep_brutto), align="R")
                if mit_rabatt:
                    self.cell(col_w[desc_idx + 4], ROW_H, rabatt_anzeige(pos), align="R")
                if not ohne_ust:
                    self.cell(col_w[i_ust], ROW_H, ust_label, align="R")
                self.cell(col_w[-1], ROW_H, _fmt_euro(brutto_ges_eff if mit_rabatt else brutto_ges_vor), align="R")
            self.set_xy(L_MARGIN, row_y + DESC_OFFSET)
            _pos_und_code(pos)
            self.multi_cell(col_w[desc_idx], DESC_H, positionstext(pos, r),
                            new_x="LMARGIN", new_y="NEXT", align="L")
            # Rabatt-Unterzeile (Dokumente vor #713)
            if pos_rabatt > 0 and not mit_rabatt:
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

        # Summenblock-Geometrie: rechtsbündig ab Ende von (code+)beschr+menge+einheit
        sum_offset = sum(col_w[:desc_idx + 3])
        self._sum_x     = L_MARGIN + sum_offset
        self._sum_val_w = col_w[-1]
        self._sum_lbl_w = sum(col_w) - sum_offset - self._sum_val_w

    def _render_zahlungsblock(self):
        r   = self._r
        unt = self._unt

        zahlungsstatus = str(getattr(r, "zahlungsstatus", "offen") or "offen")
        zahlungen = [
            z for z in (getattr(r, "journaleintraege", None) or [])
            if not getattr(z, "storniert", False)
        ]

        self.set_font("DejaVu", "", 8)
        self.set_text_color(*TEXT_GRAU)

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
            gruppen: dict[tuple[str, str], Decimal] = {}
            for z in zahlungen:
                key = (str(z.datum), str(getattr(z, "zahlungsart", "")))
                gruppen[key] = gruppen.get(key, Decimal("0")) + z.brutto_betrag
            for (datum, zahlungsart), summe in gruppen.items():
                art_label = art_labels.get(zahlungsart, zahlungsart)
                betrag_anzeige = abs(summe)
                if ist_gutschrift:
                    prefix = (
                        "Betrag wurde zurückerstattet"
                        if zahlungsstatus == "bezahlt" and len(gruppen) == 1
                        else "Teilbetrag zurückerstattet"
                    )
                else:
                    prefix = (
                        "Rechnungsbetrag bereits dankend erhalten"
                        if zahlungsstatus == "bezahlt" and len(gruppen) == 1
                        else "Teilbetrag dankend erhalten"
                    )
                zeile = (
                    f"{prefix} am {_iso_zu_de(datum)} "
                    f"per {art_label}: {_fmt_euro(betrag_anzeige)}"
                )
                self.cell(0, 5, zeile, new_x="LMARGIN", new_y="NEXT")
        else:
            ist_gutschrift_offen = getattr(r, "dokument_typ", "Rechnung") == "Gutschrift" or r.brutto_gesamt < 0

            # Gutschrift (offen/Entwurf) oder negative Schlussrechnung (Issue #419 Phase 2b):
            # Rückerstattungshinweis statt Zahlungsaufforderung
            if ist_gutschrift_offen:
                betrag_gs = abs(r.brutto_gesamt)
                self.set_font("DejaVu", "", 8)
                self.set_text_color(*TEXT_GRAU)
                self.cell(0, 5, f"Wir erstatten Ihnen den Betrag von {_fmt_euro(betrag_gs)}.", new_x="LMARGIN", new_y="NEXT")
                return

            # Skonto-Hinweis (nur bei offener Ausgangsrechnung mit Skonto-Bedingungen)
            if (r.typ == "ausgang"
                    and getattr(r, "skonto_prozent", None)
                    and getattr(r, "skonto_tage", None)):
                from datetime import timedelta
                skonto_frist = r.datum + timedelta(days=int(r.skonto_tage))
                skonto_betrag = (r.brutto_gesamt * Decimal(str(r.skonto_prozent)) / 100).quantize(Decimal("0.01"))
                skonto_text = (
                    f"{_fmt_zahl(r.skonto_prozent)}% Skonto bei Zahlung bis {_iso_zu_de(str(skonto_frist))}: "
                    f"{_fmt_euro(r.brutto_gesamt - skonto_betrag)}"
                )
                self.set_font("DejaVu", "", 8)
                self.set_text_color(*TEXT_GRAU)
                self.cell(0, 5, skonto_text, new_x="LMARGIN", new_y="NEXT")

            if unt.get("zahlungshinweis_aktiv", True):
                iban = unt.get("iban") or ""
                if iban and r.typ == "ausgang":
                    bic    = unt.get("bic") or ""
                    faellig = _iso_zu_de(str(r.faellig_am)) if r.faellig_am else "sofort"
                    eigener_text = (unt.get("zahlungshinweis_text") or "").strip()
                    if eigener_text:
                        # Issue #436: eigener Satz mit Platzhaltern. Bewusst str.replace statt
                        # str.format – unbekannte/fehlerhafte {…} bleiben einfach stehen statt
                        # die PDF-Erzeugung mit KeyError abzubrechen.
                        hinweis = eigener_text
                        for platzhalter, wert in {
                            "{rechnungsnummer}": r.rechnungsnummer or "",
                            "{betrag}":          _fmt_euro(r.brutto_gesamt),
                            "{faellig_am}":      faellig,
                            "{iban}":            iban,
                            "{bic}":             bic,
                            "{kunde}":           _kunden_name(r),
                            "{firmenname}":      unt.get("firmenname") or " ".join(
                                p for p in [unt.get("vorname"), unt.get("nachname")] if p
                            ),
                        }.items():
                            hinweis = hinweis.replace(platzhalter, wert)
                    else:
                        # Issue #696: ohne Fälligkeit (z. B. Ratenzahlung) kein „bis sofort“
                        bis = f"bis {faellig} " if r.faellig_am else ""
                        hinweis = (
                            f"Bitte überweisen Sie {_fmt_euro(r.brutto_gesamt)} {bis}"
                            f"unter Angabe der Rechnungsnummer {r.rechnungsnummer or ''} "
                            f"auf IBAN {iban}"
                        )
                        if bic:
                            hinweis += f"  ·  BIC {bic}"
                        hinweis += "."

                    qr_aktiv = unt.get("qr_zahlung_aktiv", False)
                    if qr_aktiv:
                        empf = zahlungsempfaenger(unt)  # Issue #604: Kontoinhaber aus Einstellungen → Konten
                        # Skonto-QR bestimmen
                        sk_proz = getattr(r, "skonto_prozent", None)
                        sk_tage = getattr(r, "skonto_tage",    None)
                        if sk_proz and sk_tage:
                            from datetime import timedelta as _td
                            sk_betrag = (r.brutto_gesamt * Decimal(str(sk_proz)) / 100).quantize(Decimal("0.01"))
                            sk_netto  = r.brutto_gesamt - sk_betrag
                            sk_frist  = r.datum + _td(days=int(sk_tage))
                            qr_sk = epc_qr_bytes(iban, bic, empf, float(sk_netto), r.rechnungsnummer or "")
                        else:
                            qr_sk = sk_netto = sk_frist = None

                        qr_voll = epc_qr_bytes(iban, bic, empf, float(r.brutto_gesamt), r.rechnungsnummer or "")

                        if qr_sk and qr_voll:
                            # Zwei QR-Codes: Text links, Skonto-QR + Voll-QR rechts
                            qr_sz   = 18
                            qr_gap  = 4   # 18 + 4 + 18 = 40 mm
                            lbl_h   = 3.0
                            col_w   = qr_sz + qr_gap + qr_sz  # 40 mm
                            text_w  = NUTZ_W - col_w - 4
                            y_start = self.get_y()
                            qr_x_sk = L_MARGIN + text_w + 4
                            qr_x_vo = qr_x_sk + qr_sz + qr_gap
                            self.multi_cell(text_w, 5, hinweis, align="L")
                            self.image(BytesIO(qr_sk),   x=qr_x_sk, y=y_start, w=qr_sz, h=qr_sz)
                            self.image(BytesIO(qr_voll), x=qr_x_vo, y=y_start, w=qr_sz, h=qr_sz)
                            lbl_y = y_start + qr_sz + 1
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
                            self.set_text_color(*TEXT_GRAU)
                            if self.get_y() < y_start + qr_sz + lbl_h + lbl_h + 2:
                                self.set_y(y_start + qr_sz + lbl_h + lbl_h + 2)
                        elif qr_voll:
                            # Einzelner QR-Code (kein Skonto)
                            qr_size = 25
                            gap     = 4
                            text_w  = NUTZ_W - qr_size - gap
                            y_start = self.get_y()
                            qr_x    = L_MARGIN + text_w + gap
                            self.multi_cell(text_w, 5, hinweis, align="L")
                            self.image(BytesIO(qr_voll), x=qr_x, y=y_start, w=qr_size, h=qr_size)
                            self.set_font("DejaVu", "", 6)
                            self.set_text_color(*TEXT_GRAU)
                            self.set_xy(qr_x, y_start + qr_size + 1)
                            self.cell(qr_size, 4, "Per Banking-App zahlen", align="C")
                            self.set_font("DejaVu", "", 8)
                            if self.get_y() < y_start + qr_size + 5:
                                self.set_y(y_start + qr_size + 5)
                    else:
                        self.multi_cell(0, 5, hinweis, align="L")

        self.ln(2)


# ---------------------------------------------------------------------------
# Öffentliche Funktion
# ---------------------------------------------------------------------------

def generate_rechnung_pdf(
    rechnung, unternehmen: dict,
    ist_kopie: bool = False,
    ist_entwurf: bool = False,
    mit_output_intent: bool = False,
    ist_netto: bool = True,
) -> bytes:
    pdf = RechnungPDF(unternehmen, rechnung,
                      ist_kopie=ist_kopie, ist_entwurf=ist_entwurf, ist_netto=ist_netto)
    if mit_output_intent:
        setze_srgb_output_intent(pdf)
    return pdf.render()


def setze_srgb_output_intent(pdf) -> None:
    """sRGB-OutputIntent für PDF/A-3 (ZUGFeRD) – von allen Vorlagen genutzt."""
    from fpdf.enums import OutputIntentSubType
    from fpdf.output import PDFICCProfile
    from fpdf.util import builtin_srgb2014_bytes
    pdf.add_output_intent(
        OutputIntentSubType.PDFA,
        output_condition_identifier="sRGB",
        output_condition="IEC 61966-2-1:1999",
        registry_name="http://www.color.org",
        dest_output_profile=PDFICCProfile(
            contents=builtin_srgb2014_bytes(),
            n=3,
            alternate="DeviceRGB",
        ),
        info="sRGB2014 (v2)",
    )
