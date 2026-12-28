<template>
  <BaseModal
    :model-value="modelValue"
    title="Theme-Einstellungen"
    :width="880"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="settings-box">
      <div class="settings-heading">
        Darstellung
      </div>

      <div class="settings-group-label mb-2">
        Farbschema
      </div>
      <BaseTabGroup
        dense
        class="mb-4"
        :model-value="themeMode"
        :options="themeModeOptions"
        @update="$emit('update:themeMode', $event as ThemeMode)"
      />

      <div class="flex flex-col gap-3">
        <ToggleField
          v-model="showFlow"
          label="Fluss anzeigen"
        />
        <ToggleField
          v-model="showChart"
          label="Verlauf anzeigen"
        />
        <ToggleField
          label="Uhrzeit anzeigen"
          :model-value="showClock"
          @update:model-value="$emit('update:showClock', $event)"
        />
        <ToggleField
          label="Standard-Fahrzeug anzeigen"
          :model-value="!hideStandardVehicle"
          @update:model-value="hideStandardVehicle = !$event"
        />
      </div>
    </div>

    <div
      v-if="configuredSections.length > 0"
      class="settings-box"
    >
      <div class="settings-heading">
        Kartenanzeige
      </div>
      <div class="settings-group-label mb-2">
        Ansicht
      </div>
      <BaseTabGroup
        dense
        :model-value="groupCards ? 'grouped' : 'grid'"
        :options="cardViewOptions"
        @update="$emit('update:groupCards', $event === 'grouped')"
      />
      <div class="mode-note mt-3 mb-2">
        Karten unter "Auswahl" anzeigen
      </div>
      <div class="flex flex-col">
        <label
          v-for="section in configuredSections"
          :key="section.key"
          class="flex cursor-pointer items-center gap-2 rounded-lg px-1 py-2 text-sm text-text"
        >
          <input
            type="checkbox"
            :checked="visibleSections.has(section.key)"
            @change="$emit('toggle-section', section.key, ($event.target as HTMLInputElement).checked)"
          >
          {{ section.label }}
        </label>
      </div>
    </div>

    <div class="settings-box">
      <div class="settings-heading">
        Strompreis
      </div>
      <div class="mode-note mb-2">
        Zwei Markierungen in den Preisdiagrammen, nur zur Orientierung.
      </div>
      <div class="flex flex-col gap-3">
        <PriceMarkerRow
          v-model:enabled="lowerEnabled"
          v-model:value="lowerPrice"
          label="Untere Markierung (günstig)"
        />
        <PriceMarkerRow
          v-model:enabled="upperEnabled"
          v-model:value="upperPrice"
          label="Obere Markierung (teuer)"
        />
      </div>
    </div>

    <div class="settings-box">
      <div class="settings-heading">
        Diagramm
      </div>

      <div class="settings-group-label mt-2 mb-2 first:mt-0">
        Ansicht
      </div>
      <BaseTabGroup
        dense
        :model-value="mode"
        :options="viewOptions"
        @update="mode = $event"
      />

      <template v-if="mode === 'live'">
        <div class="settings-group-label mt-2">
          Zeitfenster &middot; {{ liveRangeMinutes }} Min
        </div>
        <input
          v-model.number="liveRangeMinutes"
          class="range-slider"
          type="range"
          min="15"
          max="120"
          step="15"
        >
      </template>

      <div class="mt-3">
        <ToggleField
          v-model="consumptionBelowZero"
          label="Quellen oben, Verbrauch unten"
        />
      </div>

      <template
        v-if="
          powerColumnCategories.length > 0 ||
            usageColumnCategories.length > 0 ||
            batterySoc.individual.length > 0 ||
            selectedVehicleSoc.length > 1
        "
      >
        <div class="settings-group-label mt-2">
          Linien
        </div>
        <div class="sm:grid sm:grid-cols-3 sm:gap-x-6">
          <CategoryLinesColumn :category-defs="powerColumnCategories" />
          <CategoryLinesColumn :category-defs="usageColumnCategories" />

          <div>
            <LineGroup
              v-if="batterySoc.individual.length > 0"
              label="Speicher-SoC"
              :color="getCssColor('--battery')"
              :mode="socCategoryMode.batterySoc"
              :items="batterySoc.individual"
              :is-visible="(id) => isInstanceVisible('batterySoc', id)"
              :set-visible="(id, visible) => setInstanceVisible('batterySoc', id, visible)"
              @update:mode="socCategoryMode.batterySoc = $event"
            />

            <LineGroup
              v-if="selectedVehicleSoc.length > 1"
              label="Fahrzeug-SoC"
              :color="getCssColor('--car')"
              :items="selectedVehicleSoc"
              :is-visible="(id) => isInstanceVisible('vehicleSoc', id)"
              :set-visible="(id, visible) => setInstanceVisible('vehicleSoc', id, visible)"
            />
          </div>
        </div>
      </template>
    </div>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { useChartSettings, categoryDefs, viewOptions } from '@/composables/useChartSettings'
import { useVehicles } from '@/composables/useVehicles'
import { usePriceMarkers } from '@/composables/usePriceMarkers'
import { getCssColor } from '@/utils/color'
import { categoryHasComponent } from '@/utils/categoryComponents'
import type { CategoryKey } from '@/types/chart'
import type { SectionKey } from '@/types/sections'
import type { ThemeMode } from '@/types/theme'
import BaseModal from './BaseModal.vue'
import BaseTabGroup from './BaseTabGroup.vue'
import ToggleField from './ToggleField.vue'
import PriceMarkerRow from './PriceMarkerRow.vue'
import CategoryLinesColumn from './CategoryLinesColumn.vue'
import LineGroup from './LineGroup.vue'

defineProps<{
  modelValue: boolean
  themeMode: ThemeMode
  showClock: boolean
  groupCards: boolean
  configuredSections: { key: SectionKey; label: string }[]
  visibleSections: Set<SectionKey>
}>()
defineEmits<{
  'update:modelValue': [value: boolean]
  'update:themeMode': [value: ThemeMode]
  'update:showClock': [value: boolean]
  'update:groupCards': [value: boolean]
  'toggle-section': [key: SectionKey, checked: boolean]
}>()

const themeModeOptions = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Hell' },
  { value: 'dark', label: 'Dunkel' },
]
const cardViewOptions = [
  { value: 'grouped', label: 'Gruppiert' },
  { value: 'grid', label: 'Rasteransicht' },
]

const mqttStore = useMqttStore()
const {
  mode,
  showFlow,
  showChart,
  consumptionBelowZero,
  liveRangeMinutes,
  socCategoryMode,
  isInstanceVisible,
  setInstanceVisible,
  categories,
  batterySoc,
  selectedVehicleSoc,
} = useChartSettings()
const { hideStandardVehicle } = useVehicles()
const { lowerEnabled, lower: lowerPrice, upperEnabled, upper: upperPrice } = usePriceMarkers()

const visibleCategoryDefs = computed(() =>
  categoryDefs.filter((c) => categoryHasComponent(c.key, mqttStore, categories.value.counter.individual.length)),
)

// only categories with a Gesamt/Einzeln choice: the live feed has no per-instance pv and battery data
const categoriesWithIndividualBreakdown = computed(() =>
  visibleCategoryDefs.value.filter((c) => categories.value[c.key].individual.length > 0),
)

// three lanes: generation and storage, usage, SoC lines
const POWER_COLUMN_KEYS: CategoryKey[] = ['pv', 'counter', 'battery']
const USAGE_COLUMN_KEYS: CategoryKey[] = ['house', 'consumer', 'chargepoint']
const powerColumnCategories = computed(() =>
  categoriesWithIndividualBreakdown.value.filter((c) => POWER_COLUMN_KEYS.includes(c.key)),
)
const usageColumnCategories = computed(() =>
  categoriesWithIndividualBreakdown.value.filter((c) => USAGE_COLUMN_KEYS.includes(c.key)),
)
</script>
