/** The modes the UI offers (the enum also has time_charging and bidi_charging). */
export const chargeModes = [
  { value: 'instant_charging', label: 'Sofort' },
  { value: 'pv_charging', label: 'PV' },
  { value: 'scheduled_charging', label: 'Ziel' },
  { value: 'eco_charging', label: 'Eco' },
  { value: 'stop', label: 'Stop' },
]

export const phaseOptions = [
  { value: 1, label: '1' },
  { value: 3, label: 'Maximum' },
]
export const phaseOptionsWithAuto = [...phaseOptions, { value: 0, label: 'Automatik' }]
