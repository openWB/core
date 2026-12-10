/** One colored segment of a FlowBar - a share of a Fluss-Leiste's source or sink total. */
export interface FlowSegment {
  label: string
  value: number
  colorVar: string
  /** Diagonal stripe overlay for a segment sharing its color with another. */
  hatched?: boolean
}
