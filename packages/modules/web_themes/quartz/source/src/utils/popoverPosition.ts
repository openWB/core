export interface Size {
  width: number
  height: number
}
export interface TriggerBox extends Size {
  top: number
  bottom: number
  left: number
  right: number
}
export interface PopoverPosition {
  /** open above the trigger instead of below */
  above: boolean
  /** offset of the panel's left edge from the trigger's left edge, in px */
  left: number
}

export const POPOVER_GAP = 8

/** Below and right-aligned with the trigger; flips above when it does not fit below and there is more room above, and is shifted to stay inside the viewport. */
export function popoverPosition(trigger: TriggerBox, panel: Size, viewport: Size): PopoverPosition {
  const spaceBelow = viewport.height - trigger.bottom - POPOVER_GAP
  const spaceAbove = trigger.top - POPOVER_GAP
  const above = panel.height > spaceBelow && spaceAbove > spaceBelow

  const maxLeft = viewport.width - panel.width - POPOVER_GAP
  const left = Math.max(POPOVER_GAP, Math.min(trigger.right - panel.width, maxLeft))
  return { above, left: left - trigger.left }
}
