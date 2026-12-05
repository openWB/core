/** The numeric part of an id such as 'counter3' or 'cp12'. */
export function instanceNumber(id: string): number {
  return Number(id.replace(/\D/g, ''))
}
