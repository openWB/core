/** Badge class for the charging, plugged or idle state. */
export function badgeClassFor(charging: boolean, plugged: boolean): string {
  if (charging) return 'badge-ok'
  if (plugged) return 'badge-wait'
  return 'badge-muted'
}
