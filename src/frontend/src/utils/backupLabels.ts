const BACKUP_TYPEN: Record<string, string> = {
  manual: 'Manuell',
  exit: 'Beim Beenden',
  pre_migration: 'Vor einem Update',
  pre_restore: 'Vor einer Wiederherstellung',
}

export const backupTypLabel = (typ: string | null) => (typ ? BACKUP_TYPEN[typ] ?? typ : null)
