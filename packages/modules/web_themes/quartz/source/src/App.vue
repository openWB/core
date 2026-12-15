<template>
  <div class="mx-auto max-w-[1536px] px-3 pb-16 sm:px-6">
    <nav class="relative flex flex-wrap items-center justify-between gap-4 border-b border-border py-5">
      <a
        href="/openWB/web/"
        class="text-[18px] font-bold tracking-[-0.01em] text-text no-underline"
      >openWB</a>
      <span
        v-if="showClock"
        class="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 text-[15px] font-semibold text-muted"
      >{{ clockLabel }}</span>
      <div class="flex items-center gap-2">
        <ConnectionIndicator />
        <LoginWidget />
        <BasePopover
          v-model="showNavMenu"
          panel-class="top-[calc(100%_+_8px)] right-0 flex w-56 max-w-[calc(100vw-2rem)] flex-col gap-0.5 p-2"
        >
          <template #trigger="{ toggle }">
            <BaseIconButton
              aria-label="Menü öffnen"
              title="Menü öffnen"
              @click="toggle"
            >
              <IconMenu />
            </BaseIconButton>
          </template>
          <a
            v-for="link in navLinks"
            :key="link.href"
            :href="link.href"
            :class="['rounded-lg px-3 py-2 text-sm no-underline', link.highlighted ? 'font-semibold text-accent' : 'font-medium text-text']"
            @click="showNavMenu = false"
          >{{ link.label }}</a>
          <div class="my-1 border-t border-border" />
          <button
            type="button"
            class="rounded-lg border-0 bg-transparent px-3 py-2 text-left text-sm font-medium text-text"
            @click="showThemeSettings = true; showNavMenu = false"
          >
            Theme-Einstellungen
          </button>
        </BasePopover>
      </div>
    </nav>

    <StatusStrip />
    <HistoryChart :theme="theme" />

    <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
      <BaseTabGroup
        class="min-w-0"
        compact
        :model-value="activeTab"
        :options="visibleTabs"
        @update="activeTab = $event"
      />
    </div>

    <div
      v-if="ungrouped && flatCards.length > 0"
      class="card-grid mb-6 items-start"
    >
      <component
        :is="card.component"
        v-for="card in flatCards"
        :key="`${card.sectionKey}-${card.id}`"
        v-bind="{ [card.idProp]: card.id }"
      />
    </div>
    <template
      v-for="section in entitySections"
      :key="section.key"
    >
      <template v-if="!ungrouped && isSectionVisible(section)">
        <div
          v-if="activeTab === 'alle'"
          class="settings-group-label mb-2"
        >
          {{ section.label }}
        </div>
        <div class="card-grid mb-6">
          <component
            :is="section.component"
            v-for="id in section.ids"
            :key="id"
            v-bind="{ [section.idProp]: id }"
          />
        </div>
      </template>
    </template>

    <ToastHost />

    <ThemeSettingsModal
      v-model="showThemeSettings"
      :theme-mode="themeMode"
      :show-clock="showClock"
      :group-cards="groupCards"
      :configured-sections="configuredSections"
      :visible-sections="visibleSections"
      @update:theme-mode="setThemeMode"
      @update:show-clock="showClock = $event"
      @update:group-cards="groupCards = $event"
      @toggle-section="(key, checked) => toggleSection(key, checked)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, watchEffect, onMounted, onUnmounted, type Component } from 'vue'
import StatusStrip from './components/StatusStrip.vue'
import HistoryChart from './components/HistoryChart.vue'
import ChargePointCard from './components/ChargePointCard.vue'
import VehicleCard from './components/VehicleCard.vue'
import BatteryCard from './components/BatteryCard.vue'
import ConsumerCard from './components/ConsumerCard.vue'
import BaseTabGroup from './components/BaseTabGroup.vue'
import BaseIconButton from './components/BaseIconButton.vue'
import BasePopover from './components/BasePopover.vue'
import ThemeSettingsModal from './components/ThemeSettingsModal.vue'
import ConnectionIndicator from './components/ConnectionIndicator.vue'
import ToastHost from './components/ToastHost.vue'
import LoginWidget from './components/LoginWidget.vue'
import IconMenu from '@/assets/icons/menu.svg?component'
import { useChargePoints } from './composables/useChargePoints'
import { useVehicles } from './composables/useVehicles'
import { useBatteries } from './composables/useBatteries'
import { usePersistedBoolean } from './composables/usePersistedBoolean'
import { useConsumers } from './composables/useConsumers'
import { useMqttStore } from './stores/mqtt-store'
import type { SectionKey } from './types/sections'
import type { ThemeMode } from './types/theme'
import { readStorage, writeStorage } from './utils/storage'

const mqttStore = useMqttStore()

const showNavMenu = ref(false)
const activeTab = ref('alle')

const { chargePointIds } = useChargePoints()
const { vehicleIds } = useVehicles()
const { batteryIds } = useBatteries()
const { consumerIds } = useConsumers()

interface EntitySection {
  key: SectionKey
  label: string
  component: Component
  ids: number[]
  idProp: string
}

// one entry per card grid; the grids differ only in these fields
const entitySections = computed<EntitySection[]>(() => [
  { key: 'chargepoints', label: 'Ladepunkte', component: ChargePointCard, ids: chargePointIds.value, idProp: 'chargePointId' },
  { key: 'vehicles', label: 'Fahrzeuge', component: VehicleCard, ids: vehicleIds.value, idProp: 'vehicleId' },
  { key: 'batteries', label: 'Speicher', component: BatteryCard, ids: batteryIds.value, idProp: 'batteryId' },
  { key: 'consumers', label: 'Verbraucher', component: ConsumerCard, ids: consumerIds.value, idProp: 'consumerId' },
])

// a tab for a kind of card the user has none of (or may not see) would only lead to an empty page
const visibleTabs = computed(() => [
  { value: 'alle', label: 'Auswahl' },
  ...entitySections.value.filter((s) => s.ids.length > 0).map((s) => ({ value: s.key, label: s.label })),
])
watch(visibleTabs, (list) => {
  if (!list.some((tab) => tab.value === activeTab.value)) activeTab.value = 'alle'
})

// a dedicated tab always shows its grid; "Auswahl" only sections that have cards and are not hidden
function isSectionVisible(section: EntitySection): boolean {
  if (activeTab.value === section.key) return true
  return activeTab.value === 'alle' && section.ids.length > 0 && visibleSections.value.has(section.key)
}

// which card sections "Auswahl" shows
const SECTIONS_STORAGE_KEY = 'quartz-visible-sections'
const ALL_SECTION_KEYS: SectionKey[] = ['chargepoints', 'vehicles', 'batteries', 'consumers']
const DEFAULT_VISIBLE_SECTIONS: SectionKey[] = [...ALL_SECTION_KEYS]

function loadPersistedSections(): SectionKey[] {
  try {
    const raw = readStorage(SECTIONS_STORAGE_KEY)
    if (!raw) return DEFAULT_VISIBLE_SECTIONS
    const stored = JSON.parse(raw) as SectionKey[]
    // drop sections that no longer exist; a list of only unknown keys (older version) is not a deliberate empty choice
    const known = stored.filter((key) => ALL_SECTION_KEYS.includes(key))
    return known.length === 0 && stored.length > 0 ? DEFAULT_VISIBLE_SECTIONS : known
  } catch {
    return DEFAULT_VISIBLE_SECTIONS
  }
}

const visibleSections = ref(new Set<SectionKey>(loadPersistedSections()))
const showThemeSettings = ref(false)

const navLinks = computed(() =>
  [
    { label: 'Status', href: '/openWB/web/settings/#/Status', allowed: mqttStore.accessStatusAllowed(), highlighted: true },
    { label: 'Auswertungen', href: '/openWB/web/settings/#/Logging/Chart', allowed: mqttStore.accessChartAllowed() },
    { label: 'Ladeprotokoll', href: '/openWB/web/settings/#/Logging/ChargeLog', allowed: mqttStore.accessChargeLogAllowed() },
    { label: 'Einstellungen', href: '/openWB/web/settings/', allowed: mqttStore.accessSettingsAllowed() },
  ].filter((link) => link.allowed),
)

watchEffect(() => writeStorage(SECTIONS_STORAGE_KEY, JSON.stringify([...visibleSections.value])))

function toggleSection(key: SectionKey, checked: boolean): void {
  if (checked) visibleSections.value.add(key)
  else visibleSections.value.delete(key)
  visibleSections.value = new Set(visibleSections.value)
}

const configuredSections = computed(() =>
  entitySections.value
    .filter((s) => s.ids.length > 0)
    .map((s) => ({ key: s.key, label: s.label })),
)

const THEME_MODE_STORAGE_KEY = 'quartz-theme-mode'
function loadThemeMode(): ThemeMode {
  const stored = readStorage(THEME_MODE_STORAGE_KEY)
  return stored === 'light' || stored === 'dark' ? stored : 'system'
}
const themeMode = ref<ThemeMode>(loadThemeMode())
function setThemeMode(value: ThemeMode): void {
  themeMode.value = value
  writeStorage(THEME_MODE_STORAGE_KEY, value)
}

// "system" follows the OS setting, also while the page is open
const systemDarkQuery = typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-color-scheme: dark)') : undefined
const systemDark = ref(systemDarkQuery?.matches ?? false)
function onSystemThemeChange(event: MediaQueryListEvent): void {
  systemDark.value = event.matches
}
systemDarkQuery?.addEventListener('change', onSystemThemeChange)
onUnmounted(() => systemDarkQuery?.removeEventListener('change', onSystemThemeChange))

const theme = computed(() => (themeMode.value === 'system' ? (systemDark.value ? 'dark' : 'light') : themeMode.value))

// on <html>, so :root[data-theme] rules match
watchEffect(() => {
  document.documentElement.setAttribute('data-theme', theme.value)
})

const showClock = usePersistedBoolean('quartz-show-clock', false)
// grouped by type is the default; false switches to one common grid
const groupCards = usePersistedBoolean('quartz-group-cards', true)
const ungrouped = computed(() => activeTab.value === 'alle' && !groupCards.value)
const flatCards = computed(() =>
  entitySections.value
    .filter(isSectionVisible)
    .flatMap((section) =>
      section.ids.map((id) => ({ sectionKey: section.key, component: section.component, idProp: section.idProp, id })),
    ),
)

const now = ref(new Date())
let clockTimer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  clockTimer = setInterval(() => {
    now.value = new Date()
  }, 20_000)
})
onUnmounted(() => clearInterval(clockTimer))
const clockLabel = computed(() => now.value.toLocaleTimeString(undefined, { timeStyle: 'short' }))
</script>
