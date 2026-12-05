import { Fragment, useState, useId } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getKategorien, toggleKategorieAktiv,
  updateKategorieKonten, resetKategorieKonten, createKategorie, updateKategorie, deleteKategorie,
  updateKategorieBeschreibung, updateKategorieAufteilung, downloadKategorienPdf, getUnternehmen,
  type Kategorie, type KategorieCreate, type SteuerfreiParagraf,
} from '../../api/client'
import { InfoTooltip } from '../../components/InfoTooltip'
import { AufteilungFeld } from '../../components/AufteilungFeld'
import { EuerZeileSelect } from '../../components/EuerZeileSelect'
import { Textarea } from '@/components/ui/textarea'
import { Input } from '@/components/ui/input'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { LeerZustand } from '@/components/leer-zustand'
import { HugeiconsIcon } from '@hugeicons/react'
import { BubbleChatEditIcon, Cancel01Icon } from '@hugeicons/core-free-icons'

const KONTENART_META: Record<string, { label: string; cls: string; beschreibung: string }> = {
  Erlös:   { label: 'Erlöse',   cls: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900 dark:text-emerald-300', beschreibung: 'Betriebseinnahmen' },
  Aufwand: { label: 'Aufwand',  cls: 'bg-red-100 text-red-700 dark:bg-red-900 dark:text-red-300',                 beschreibung: 'Betriebsausgaben' },
  Anlage:  { label: 'Anlage',   cls: 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300',             beschreibung: 'Anlagevermögen' },
  Privat:  { label: 'Privat',   cls: 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300',         beschreibung: 'Private Entnahmen/Einlagen' },
  // Issue #564: bei Einnahme und Ausgabe wählbar, weder EÜR noch UStVA
  Neutral: { label: 'Neutral',  cls: 'bg-amber-100 text-amber-700 dark:bg-amber-900 dark:text-amber-300',         beschreibung: 'Durchlaufende Posten (nicht in EÜR/UStVA)' },
}

const REIHENFOLGE = ['Erlös', 'Aufwand', 'Anlage', 'Privat', 'Neutral']

function UstBadge({ satz }: { satz: number }) {
  if (satz === 0)  return <span className="text-xs text-slate-400 dark:text-slate-500">§19 / 0 %</span>
  if (satz === 7)  return <span className="text-xs text-amber-600 dark:text-amber-400">7 %</span>
  if (satz === 19) return <span className="text-xs text-blue-600 dark:text-blue-400">19 %</span>
  return <span className="text-xs text-slate-400">{satz} %</span>
}

// ---------------------------------------------------------------------------
// Beschreibungs-Inline-Editor
// ---------------------------------------------------------------------------

function BeschreibungEditor({
  kategorie,
  alleKategorien,
  onSave,
  onSaveAufteilung,
  onClose,
}: {
  kategorie: Kategorie
  alleKategorien: Kategorie[]
  onSave: (text: string | null) => void
  onSaveAufteilung: (prozent: number, zielId: number | null) => void
  onClose: () => void
}) {
  const [text, setText] = useState(kategorie.beschreibung ?? '')
  // Issue #617: Voreinstellung der Aufteilung - nur bei Ausgaben- und Anlagekategorien
  const mitAufteilung = kategorie.kontenart === 'Aufwand' || kategorie.kontenart === 'Anlage'
  const [prozent, setProzent] = useState(kategorie.aufteilung_prozent ? String(parseFloat(kategorie.aufteilung_prozent)) : '')
  const [ziel, setZiel] = useState(kategorie.aufteilung_kategorie_id ? String(kategorie.aufteilung_kategorie_id) : '')

  function handleBlurOrSave() {
    const val = text.trim() || null
    if (val !== (kategorie.beschreibung ?? null)) {
      onSave(val)
    }
    if (mitAufteilung) {
      const p = parseFloat(prozent.replace(',', '.')) || 0
      const altP = kategorie.aufteilung_prozent ? parseFloat(kategorie.aufteilung_prozent) : 0
      const zielId = p && ziel ? Number(ziel) : null
      if (p !== altP || zielId !== (kategorie.aufteilung_kategorie_id ?? null)) {
        onSaveAufteilung(p, zielId)
      }
    }
  }

  return (
    <TableRow className="hover:[&>td]:bg-muted/40!">
      <TableCell colSpan={8} className="bg-muted/40! h-auto py-3">
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 text-xs font-medium text-sky-700 dark:text-sky-300">
            <HugeiconsIcon icon={BubbleChatEditIcon} size={14} aria-hidden="true" /> Verwendungsbeispiele / Notizen zu „{kategorie.name}"
          </p>
          <Textarea
            rows={3}
            autoFocus
            value={text}
            onChange={e => setText(e.target.value)}
            onFocus={e => { const l = e.currentTarget.value.length; e.currentTarget.setSelectionRange(l, l) }}
            placeholder="z. B. Büromaterial – Stifte, Papier, Druckerpatronen, Ordner …"
            className="resize-y"
          />
          {mitAufteilung && (
            <div className="max-w-xl">
              <AufteilungFeld
                id={`aufteilung-${kategorie.id}`}
                prozent={prozent}
                setProzent={setProzent}
                ziel={ziel}
                setZiel={setZiel}
                kategorien={alleKategorien}
                quelleId={String(kategorie.id)}
                ist13b={false}
                klein
              />
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Voreinstellung für Eingangsrechnungen und Journalbuchungen mit dieser Kategorie, dort änderbar.
              </p>
            </div>
          )}
          <div className="flex gap-2">
            <Button size="sm"
              type="button"
              onClick={() => { handleBlurOrSave(); onClose() }}
            >
              Speichern
            </Button>
            <Button variant="outline" size="sm"
              type="button"
              onClick={onClose}
            >
              Schließen
            </Button>
            {kategorie.beschreibung && (
              <Button variant="ghost" size="sm"
                type="button"
                onClick={() => { onSave(null); onClose() }}
                className="ml-auto"
              >
                Löschen
              </Button>
            )}
          </div>
        </div>
      </TableCell>
    </TableRow>
  )
}

// ---------------------------------------------------------------------------
// Neues-Kategorie-Dialog
// ---------------------------------------------------------------------------

const LEER: KategorieCreate = {
  name: '', kontenart: 'Aufwand', konto_skr03: '', konto_skr04: '',
  euer_zeile: undefined, eks_kategorie: '', vorsteuer_prozent: 100, ust_satz_standard: 19,
  beschreibung: '',
}

function NeuDialog({ onClose, bearbeiten, hatEks }: { onClose: () => void; bearbeiten?: Kategorie; hatEks: boolean }) {
  const feldId = useId()
  const [form, setForm] = useState<KategorieCreate>(bearbeiten ? {
    name: bearbeiten.name,
    kontenart: bearbeiten.kontenart,
    konto_skr03: bearbeiten.konto_skr03 ?? '',
    konto_skr04: bearbeiten.konto_skr04 ?? '',
    euer_zeile: bearbeiten.euer_zeile ?? undefined,
    eks_kategorie: bearbeiten.eks_kategorie ?? '',
    vorsteuer_prozent: Number(bearbeiten.vorsteuer_prozent),
    ust_satz_standard: bearbeiten.ust_satz_standard,
    beschreibung: bearbeiten.beschreibung ?? '',
    steuerfrei_paragraf: bearbeiten.steuerfrei_paragraf ?? null,
  } : LEER)
  const [err, setErr] = useState('')
  const qc = useQueryClient()
  const mut = useMutation({
    mutationFn: bearbeiten
      ? (data: KategorieCreate) => updateKategorie(bearbeiten.id, data)
      : createKategorie,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kategorien'] }); onClose() },
    onError: (e: Error) => setErr(e.message),
  })

  const set = (k: keyof KategorieCreate, v: string | number | undefined) =>
    setForm(f => ({ ...f, [k]: v }))

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={onClose}>
      <div
        className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg p-6 space-y-4"
        onClick={e => e.stopPropagation()}
      >
        <h3 className="text-lg font-bold text-slate-800 dark:text-slate-100">{bearbeiten ? 'Kategorie bearbeiten' : 'Neue Kategorie'}</h3>

        <div className="grid grid-cols-2 gap-3">
          <Field className="col-span-2">
            <FieldLabel htmlFor={`${feldId}-bezeichnung`}>Bezeichnung *</FieldLabel>
            <Input id={`${feldId}-bezeichnung`}
              className="mt-1"
              value={form.name}
              onChange={e => set('name', e.target.value)}
              placeholder="z.B. Fachzeitschriften"
            />
          </Field>

          <Field>
            <FieldLabel htmlFor={`${feldId}-kontenart`}>Kontenart *</FieldLabel>
            <SelectFeld id={`${feldId}-kontenart`}
              className="mt-1 w-full"
              value={form.kontenart}
              onChange={e => set('kontenart', e.target.value)}
            >
              <option>Aufwand</option>
              <option>Erlös</option>
              <option>Anlage</option>
              <option>Privat</option>
              <option value="Neutral">Neutral (durchlaufend)</option>
            </SelectFeld>
          </Field>

          <Field>
            <FieldLabel htmlFor={`${feldId}-ust-satz-standard`}>USt-Satz Standard</FieldLabel>
            <SelectFeld id={`${feldId}-ust-satz-standard`}
              className="mt-1 w-full"
              value={form.ust_satz_standard}
              onChange={e => set('ust_satz_standard', Number(e.target.value))}
            >
              <option value={0}>0 % (§19 / steuerfrei)</option>
              <option value={7}>7 %</option>
              <option value={19}>19 %</option>
            </SelectFeld>
          </Field>

          <Field>
            <FieldLabel htmlFor={`${feldId}-skr03-konto`}>SKR03-Konto</FieldLabel>
            <Input id={`${feldId}-skr03-konto`}
              className="mt-1 font-mono"
              value={form.konto_skr03 ?? ''}
              onChange={e => set('konto_skr03', e.target.value)}
              placeholder="z.B. 4945"
              maxLength={10}
            />
          </Field>

          <Field>
            <FieldLabel htmlFor={`${feldId}-skr04-konto`}>SKR04-Konto</FieldLabel>
            <Input id={`${feldId}-skr04-konto`}
              className="mt-1 font-mono"
              value={form.konto_skr04 ?? ''}
              onChange={e => set('konto_skr04', e.target.value)}
              placeholder="z.B. 6821"
              maxLength={10}
            />
          </Field>

          <Field>
            <FieldLabel htmlFor={`${feldId}-euer-zeile`}>EÜR-Zeile</FieldLabel>
            <EuerZeileSelect id={`${feldId}-euer-zeile`}
              className="mt-1 w-full"
              value={form.euer_zeile}
              onChange={v => set('euer_zeile', v ?? undefined)}
            />
            {/* Issue #470: Basis ist der Vordruck 2025, die EÜR rechnet für spätere Jahre selbst um */}
            <FieldDescription>
              Zeile laut Anlage EÜR 2025 – für spätere Jahre rechnet die EÜR-Auswertung automatisch auf den jeweiligen Vordruck um.
            </FieldDescription>
          </Field>

          {form.kontenart === 'Erlös' && (
            <Field className="col-span-2">
              <FieldLabel htmlFor="kat-steuerfrei">
                Steuerfrei nach § 3 EStG
              </FieldLabel>
              <SelectFeld
                id="kat-steuerfrei"
                className="mt-1 w-full"
                value={form.steuerfrei_paragraf ?? ''}
                onChange={e => setForm(f => ({ ...f, steuerfrei_paragraf: (e.target.value || null) as SteuerfreiParagraf | null }))}
              >
                <option value="">nein</option>
                <option value="3_26">§ 3 Nr. 26 – Übungsleiter, Ausbilder, Betreuer (Übungsleiterfreibetrag)</option>
                <option value="3_26a">§ 3 Nr. 26a – andere ehrenamtliche Tätigkeit (Ehrenamtspauschale)</option>
              </SelectFeld>
              {/* Issue #567: Einnahmen bleiben Betriebseinnahmen, der steuerfreie Teil mindert den Gewinn */}
              <FieldDescription>
                Die Einnahmen zählen weiter zu den Betriebseinnahmen. Bis zum Freibetrag (2025: 3.000 € bzw. 840 €, ab 2026: 3.300 € bzw. 960 €) zieht die EÜR sie in der Gewinnermittlung wieder ab, und die Anlage S zeigt sie in Zeile 57.
              </FieldDescription>
            </Field>
          )}

          {hatEks && (
            <Field>
              <FieldLabel htmlFor={`${feldId}-eks-feld`}>EKS-Feld</FieldLabel>
              <Input id={`${feldId}-eks-feld`}
                className="mt-1 font-mono"
                value={form.eks_kategorie ?? ''}
                onChange={e => set('eks_kategorie', e.target.value)}
                placeholder="z.B. B13 (optional)"
              />
            </Field>
          )}

          <Field>
            <FieldLabel htmlFor={`${feldId}-vorsteuer`}>Vorsteuer %</FieldLabel>
            <Input id={`${feldId}-vorsteuer`}
              type="number"
              min={0} max={100}
              className="mt-1"
              value={form.vorsteuer_prozent ?? 100}
              onChange={e => set('vorsteuer_prozent', Number(e.target.value))}
            />
          </Field>

          <Field className="col-span-2">
            <FieldLabel htmlFor={`${feldId}-verwendungsbeispiele-optional`}>Verwendungsbeispiele (optional)</FieldLabel>
            <Textarea id={`${feldId}-verwendungsbeispiele-optional`}
              rows={2}
              className="mt-1 resize-none"
              value={form.beschreibung ?? ''}
              onChange={e => set('beschreibung', e.target.value)}
              placeholder="z. B. was gehört in diese Kategorie, was nicht …"
            />
          </Field>
        </div>

        {err && <p className="text-xs text-red-500">{err}</p>}

        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" size="lg"
            type="button"
            onClick={onClose}
          >
            Abbrechen
          </Button>
          <Button size="lg"
            type="button"
            disabled={!form.name || mut.isPending}
            onClick={() => mut.mutate({
              ...form,
              // Issue #567: Steuerbefreiung nur bei Erlös-Kategorien
              steuerfrei_paragraf: form.kontenart === 'Erlös' ? (form.steuerfrei_paragraf ?? null) : null,
            })}
          >
            {bearbeiten ? 'Speichern' : 'Anlegen'}
          </Button>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// KontoCellEdit – Inline-Eingabefeld für SKR-Konto
// ---------------------------------------------------------------------------

function KontoCellEdit({
  value, defaultValue, isModified, onSave, onReset,
}: {
  value: string | undefined
  defaultValue: string | undefined
  isModified: boolean
  onSave: (v: string) => void
  onReset: () => void
}) {
  const [local, setLocal] = useState(value ?? '')

  return (
    <div className="flex items-center gap-1">
      <Input
        className={["w-16 font-mono text-xs", (isModified ? "border-amber-400 dark:border-amber-500" : "")].filter(Boolean).join(' ')}
        value={local}
        maxLength={10}
        onChange={e => setLocal(e.target.value)}
        onBlur={() => { if (local !== (value ?? '')) onSave(local) }}
        onKeyDown={e => { if (e.key === 'Enter') { e.currentTarget.blur() } }}
      />
      {isModified && (
        <button
          type="button"
          title={`Zurück auf Standard (${defaultValue ?? '—'})`}
          onClick={onReset}
          className="text-amber-500 hover:text-amber-700 dark:hover:text-amber-300 text-xs"
        >
          ↩
        </button>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// EuerZeileEdit – Inline-Eingabe für EÜR-Zeile
// ---------------------------------------------------------------------------

function EuerZeileEdit({
  value,
  onSave,
}: {
  value: number | undefined
  onSave: (v: number | null) => void
}) {
  return (
    <EuerZeileSelect
      kompakt
      className="w-28 text-xs"
      value={value}
      onChange={v => { if (v !== (value ?? null)) onSave(v) }}
    />
  )
}

// ---------------------------------------------------------------------------
// KategorienPage
// ---------------------------------------------------------------------------

export function KategorienPage() {
  const [filter, setFilter] = useState('')
  const [nurAktive, setNurAktive] = useState(false)
  const [editModus, setEditModus] = useState(false)
  const [neuDialog, setNeuDialog] = useState(false)
  const [bearbeitenKat, setBearbeitenKat] = useState<Kategorie | null>(null)
  const [loeschenId, setLoeschenId] = useState<number | null>(null)
  const [loeschFehler, setLoeschFehler] = useState<{ id: number; msg: string } | null>(null)
  const [expandedId, setExpandedId] = useState<number | null>(null)
  const qc = useQueryClient()

  const { data: kategorien = [], isLoading } = useQuery({
    queryKey: ['kategorien'],
    queryFn: () => getKategorien(false),
  })

  const { data: unternehmen } = useQuery({
    queryKey: ['unternehmen'],
    queryFn: getUnternehmen,
    staleTime: 1000 * 60 * 10,
  })
  const hatEks = unternehmen?.bezieht_transferleistungen ?? false

  const toggleMutation = useMutation({
    mutationFn: (id: number) => toggleKategorieAktiv(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kategorien'] }),
  })

  const kontenMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: { konto_skr03?: string; konto_skr04?: string; euer_zeile?: number | null; euer_zeile_loeschen?: boolean } }) =>
      updateKategorieKonten(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kategorien'] }),
  })

  const resetMutation = useMutation({
    mutationFn: (id: number) => resetKategorieKonten(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kategorien'] }),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteKategorie(id),
    onSuccess: () => { setLoeschFehler(null); qc.invalidateQueries({ queryKey: ['kategorien'] }) },
    onError: (e: Error, id: number) => setLoeschFehler({ id, msg: e.message }),
  })

  const beschreibungMutation = useMutation({
    mutationFn: ({ id, text }: { id: number; text: string | null }) =>
      updateKategorieBeschreibung(id, text),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kategorien'] }),
  })

  // Issue #617: Voreinstellung der Aufteilung
  const aufteilungMutation = useMutation({
    mutationFn: ({ id, p, zielId }: { id: number; p: number; zielId: number | null }) =>
      updateKategorieAufteilung(id, p, zielId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kategorien'] }),
    onError: (e: Error) => alert(e.message),
  })

  const suchtext = filter.toLowerCase()
  const gefiltert = kategorien.filter(k =>
    (nurAktive ? k.aktiv : true) &&
    (k.name.toLowerCase().includes(suchtext) ||
    (k.konto_skr03 ?? '').includes(suchtext) ||
    (k.konto_skr04 ?? '').includes(suchtext) ||
    (k.eks_kategorie ?? '').toLowerCase().includes(suchtext) ||
    (k.beschreibung ?? '').toLowerCase().includes(suchtext))
  )

  const gruppen = REIHENFOLGE
    .map(art => ({ art, liste: gefiltert.filter(k => k.kontenart === art) }))
    .filter(g => g.liste.length > 0)

  return (
    <PageContainer>
      {neuDialog && <NeuDialog onClose={() => setNeuDialog(false)} hatEks={hatEks} />}
      {bearbeitenKat && <NeuDialog onClose={() => setBearbeitenKat(null)} bearbeiten={bearbeitenKat} hatEks={hatEks} />}

      <PageHeader
        title="Kategorien"
        description={`${kategorien.length} Buchungskategorien mit SKR03/04-Konten und EÜR-Zuordnung`}
      />

      {/* Toolbar */}
      <div className="flex items-center gap-3 flex-wrap">
        <Input
          type="search"
          data-search-input
          value={filter}
          onChange={e => setFilter(e.target.value)}
          placeholder={`Name, SKR-Konto${hatEks ? ', EKS' : ''} oder Beschreibung suchen …`}
          className="max-w-sm"
        />
        <ToggleGroup
          type="single"
          variant="outline"
          spacing={0}
          value={nurAktive ? 'aktive' : 'alle'}
          onValueChange={(v) => { if (v) setNurAktive(v === 'aktive') }}
          aria-label="Kategorien filtern"
          className="shrink-0"
        >
          <ToggleGroupItem value="alle">Alle</ToggleGroupItem>
          <ToggleGroupItem value="aktive">Nur aktive</ToggleGroupItem>
        </ToggleGroup>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="lg"
            type="button"
            onClick={() => downloadKategorienPdf()}
            title="Alle Kategorien als PDF exportieren (ohne Kontonummern)"
          >
            📄 PDF
          </Button>
          <button
            type="button"
            onClick={() => { setEditModus(v => !v); setExpandedId(null) }}
            className={`text-sm px-3 py-2 rounded-lg border transition-colors ${
              editModus
                ? 'bg-amber-50 border-amber-400 text-amber-700 dark:bg-amber-900/30 dark:border-amber-500 dark:text-amber-300'
                : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
            }`}
          >
            {editModus ? '✏️ Bearbeiten – aktiv' : 'Bearbeiten'}
          </button>
          <Button size="lg"
            type="button"
            onClick={() => setNeuDialog(true)}
          >
            + Neue Kategorie
          </Button>
        </div>
      </div>

      {editModus && (
        <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-700 rounded-xl px-4 py-3 text-xs text-amber-700 dark:text-amber-300">
          Bearbeitungsmodus aktiv – SKR03/SKR04-Kontonummern, EÜR-Zeile und Verwendungsbeispiele können bearbeitet werden.
          Geänderte Konten sind <span className="font-semibold">orange</span> markiert. Mit ↩ zurück auf den Standardwert.
        </div>
      )}

      {isLoading && <LeerZustand laedt text="Lade…" />}

      {/* Gruppen */}
      <div className="space-y-8">
        {gruppen.map(({ art, liste }) => {
          const meta = KONTENART_META[art] ?? { label: art, cls: 'bg-slate-100 text-slate-600', beschreibung: '' }
          return (
            // Pro Kontenart eine Karte; Farbpunkt im Kopf ersetzt das frühere Label-Pill
            <TitleCard
              key={art}
              heading={meta.label}
              headingAs="h2"
              icon={<span className={`size-2.5 rounded-full ${meta.cls}`} />}
              action={<span className="text-muted-foreground text-xs">{liste.length} Kategorien</span>}
              contentClassName="p-0"
            >
              {meta.beschreibung && (
                <p className="text-muted-foreground text-sm px-4 py-2.5 border-b border-slate-200 dark:border-slate-700">{meta.beschreibung}</p>
              )}
              <div className="p-3">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="text-left sticky left-0 bg-table-shell z-10">Bezeichnung</TableHead>
                      <TableHead className="text-left w-28">SKR03</TableHead>
                      <TableHead className="text-left w-28">SKR04</TableHead>
                      <TableHead className="text-left w-24">EÜR-Zeile</TableHead>
                      {hatEks && <TableHead className="text-left w-20">EKS</TableHead>}
                      <TableHead className="text-left w-24">USt-Satz</TableHead>
                      <TableHead className="text-left w-16">VSt %</TableHead>
                      <TableHead className="w-28 text-right"><span className="sr-only">Aktionen</span></TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {liste.map((k) => (
                      <Fragment key={k.id}>
                        <TableRow
                          className={`transition-opacity ${!k.aktiv ? 'opacity-40' : ''}`}
                        >
                          <TableCell className="sticky left-0 z-10">
                            <div className="flex items-center gap-2">
                              {editModus && (
                                <button
                                  type="button"
                                  title={k.beschreibung ? 'Verwendungsbeispiel bearbeiten' : 'Verwendungsbeispiel hinzufügen'}
                                  aria-label={k.beschreibung ? 'Verwendungsbeispiel bearbeiten' : 'Verwendungsbeispiel hinzufügen'}
                                  aria-expanded={expandedId === k.id}
                                  onClick={() => setExpandedId(expandedId === k.id ? null : k.id)}
                                  className={`shrink-0 text-sm leading-none transition-colors ${
                                    expandedId === k.id
                                      ? 'text-sky-500 dark:text-sky-400'
                                      : k.beschreibung
                                        ? 'text-sky-400 dark:text-sky-500 hover:text-sky-600'
                                        : 'text-slate-300 dark:text-slate-600 hover:text-slate-400 dark:hover:text-slate-400'
                                  }`}
                                >
                                  <HugeiconsIcon icon={BubbleChatEditIcon} size={16} aria-hidden="true" />
                                </button>
                              )}
                              <span>{k.name}</span>
                              {k.beschreibung && expandedId !== k.id && (
                                <InfoTooltip text={k.beschreibung} side="top" align="left" />
                              )}
                              {!k.ist_system && (
                                <span className="text-xs bg-violet-100 text-violet-600 dark:bg-violet-900 dark:text-violet-300 px-1.5 py-0.5 rounded font-medium">
                                  Eigene
                                </span>
                              )}
                              {!k.aktiv && (
                                <span className="text-xs bg-slate-100 text-slate-400 dark:bg-slate-700 dark:text-slate-500 px-1.5 py-0.5 rounded font-medium">
                                  Inaktiv
                                </span>
                              )}
                            </div>
                          </TableCell>

                          {/* SKR03 */}
                          <TableCell>
                            {editModus ? (
                              <KontoCellEdit
                                key={`${k.id}-skr03-${k.konto_skr03 ?? ''}`}
                                value={k.konto_skr03}
                                defaultValue={k.konto_skr03_default}
                                isModified={k.user_modified_skr03}
                                onSave={v => kontenMutation.mutate({ id: k.id, data: { konto_skr03: v } })}
                                onReset={() => resetMutation.mutate(k.id)}
                              />
                            ) : (
                              <span className={`font-mono text-xs ${k.user_modified_skr03 ? 'text-amber-600 dark:text-amber-400' : ''}`}>
                                {k.konto_skr03 ?? <span className="text-muted-foreground">—</span>}
                              </span>
                            )}
                          </TableCell>

                          {/* SKR04 */}
                          <TableCell>
                            {editModus ? (
                              <KontoCellEdit
                                key={`${k.id}-skr04-${k.konto_skr04 ?? ''}`}
                                value={k.konto_skr04}
                                defaultValue={k.konto_skr04_default}
                                isModified={k.user_modified_skr04}
                                onSave={v => kontenMutation.mutate({ id: k.id, data: { konto_skr04: v } })}
                                onReset={() => resetMutation.mutate(k.id)}
                              />
                            ) : (
                              <span className={`font-mono text-xs ${k.user_modified_skr04 ? 'text-amber-600 dark:text-amber-400' : ''}`}>
                                {k.konto_skr04 ?? <span className="text-muted-foreground">—</span>}
                              </span>
                            )}
                          </TableCell>

                          <TableCell className="text-muted-foreground text-xs">
                            {editModus ? (
                              <EuerZeileEdit
                                key={`${k.id}-euer-${k.euer_zeile ?? 'null'}`}
                                value={k.euer_zeile}
                                onSave={v => kontenMutation.mutate({
                                  id: k.id,
                                  data: v != null ? { euer_zeile: v } : { euer_zeile_loeschen: true },
                                })}
                              />
                            ) : (
                              k.euer_zeile
                                ? <span>Zeile {k.euer_zeile}</span>
                                : <span className="text-muted-foreground">—</span>
                            )}
                          </TableCell>
                          {hatEks && (
                            <TableCell className="font-mono text-xs">
                              {k.eks_kategorie
                                ? <span>{k.eks_kategorie}</span>
                                : <span className="text-muted-foreground">—</span>
                              }
                            </TableCell>
                          )}
                          <TableCell>
                            <UstBadge satz={k.ust_satz_standard} />
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {Number(k.vorsteuer_prozent) === 100
                              ? '100 %'
                              : <span className="text-amber-600 dark:text-amber-400">{k.vorsteuer_prozent} %</span>
                            }
                            {k.aufteilung_prozent && (
                              <span className="block" title="Voreinstellung: Anteil wird auf eine andere Kategorie gebucht">
                                {parseFloat(k.aufteilung_prozent)} % aufgeteilt
                              </span>
                            )}
                          </TableCell>
                          <TableCell className="text-right">
                            <div className="flex items-center justify-end gap-1.5">
                              {editModus && (k.user_modified_skr03 || k.user_modified_skr04) && (
                                <Button variant="outline" size="sm"
                                  type="button"
                                  title="Kontonummern auf Standardwerte zurücksetzen"
                                  onClick={() => resetMutation.mutate(k.id)}
                                >
                                  Reset
                                </Button>
                              )}
                              {editModus && !k.ist_system && loeschenId !== k.id && (
                                <Button variant="outline" size="sm"
                                  type="button"
                                  onClick={() => setBearbeitenKat(k)}
                                >
                                  Bearbeiten
                                </Button>
                              )}
                              {editModus && !k.ist_system && (
                                loeschenId === k.id ? (
                                  <div className="flex items-center gap-1">
                                    <span className="text-xs text-red-500 dark:text-red-400">Löschen?</span>
                                    <Button variant="outline" size="sm"
                                      type="button"
                                      onClick={() => { deleteMutation.mutate(k.id); setLoeschenId(null) }}
                                    >
                                      Ja
                                    </Button>
                                    <Button variant="outline" size="sm"
                                      type="button"
                                      onClick={() => { setLoeschenId(null); setLoeschFehler(null) }}
                                    >
                                      Nein
                                    </Button>
                                  </div>
                                ) : loeschFehler?.id === k.id ? (
                                  <div className="flex items-center gap-1.5">
                                    <span className="text-xs text-red-600 dark:text-red-400 max-w-xs">{loeschFehler.msg}</span>
                                    <Button variant="ghost" size="icon-xs"
                                      type="button"
                                      onClick={() => setLoeschFehler(null)}
                                      title="Schließen"
                                    ><HugeiconsIcon icon={Cancel01Icon} size={12} aria-hidden="true" /></Button>
                                  </div>
                                ) : (
                                  <Button variant="outline" size="sm"
                                    type="button"
                                    onClick={() => { setLoeschenId(k.id); setLoeschFehler(null) }}
                                  >
                                    Löschen
                                  </Button>
                                )
                              )}
                              {!editModus && (
                                <button
                                  type="button"
                                  title={k.aktiv ? 'Deaktivieren' : 'Aktivieren'}
                                  onClick={() => toggleMutation.mutate(k.id)}
                                  className={`text-xs px-2 py-1 rounded border transition-colors ${
                                    k.aktiv
                                      ? 'border-slate-200 dark:border-slate-600 text-slate-400 hover:border-red-300 hover:text-red-500 dark:hover:text-red-400'
                                      : 'border-green-300 text-green-600 hover:bg-green-50 dark:border-green-700 dark:text-green-400 dark:hover:bg-green-950'
                                  }`}
                                >
                                  {k.aktiv ? 'Aus' : 'Ein'}
                                </button>
                              )}
                            </div>
                          </TableCell>
                        </TableRow>

                        {/* Beschreibungs-Editor (aufgeklappt) */}
                        {expandedId === k.id && (
                          <BeschreibungEditor
                            key={`desc-${k.id}`}
                            kategorie={k}
                            alleKategorien={kategorien}
                            onSave={text => beschreibungMutation.mutate({ id: k.id, text })}
                            onSaveAufteilung={(p, zielId) => aufteilungMutation.mutate({ id: k.id, p, zielId })}
                            onClose={() => setExpandedId(null)}
                          />
                        )}
                      </Fragment>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </TitleCard>
          )
        })}
      </div>

      {/* Legende */}
      {!isLoading && kategorien.length > 0 && (
        <div className="bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl px-5 py-4 text-xs text-slate-500 dark:text-slate-400 space-y-1">
          <p className="font-semibold text-slate-600 dark:text-slate-300 mb-2">Legende</p>
          <p><span className="font-mono">ℹ</span> – Mouseover auf das Info-Icon zeigt Verwendungsbeispiele. Im Bearbeitungsmodus: Sprechblasen-Button zum Anpassen.</p>
          <p><span className="font-mono">📄 PDF</span> – Alle Kategorien mit Beschreibungen als Nachschlageblatt exportieren (ohne Kontonummern).</p>
          <p><span className="font-mono">SKR03/04</span> – DATEV-Kontonummern (Standardkontenrahmen). Geänderte Werte erscheinen orange.</p>
          <p><span className="font-mono">EÜR-Zeile</span> – Zeile in der Einnahmen-Überschuss-Rechnung (Anlage EÜR)</p>
          <p><span className="font-mono">EKS</span> – Tabellenfeld in der Anlage EKS (Jobcenter-Einkommenserklärung)</p>
          <p><span className="font-mono">VSt %</span> – Anteil der Vorsteuer der abgezogen wird (100 % = voller Abzug)</p>
        </div>
      )}
    </PageContainer>
  )
}
