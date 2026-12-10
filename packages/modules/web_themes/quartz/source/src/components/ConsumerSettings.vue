<template>
  <BaseModal
    :model-value="modelValue"
    :title="`Einstellungen · ${name}`"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <BaseSegmentedControl
      variant="pill"
      class="mb-3.5"
      :model-value="mqttStore.consumerMode(consumerId)"
      :options="chargeModes"
      @update="mqttStore.setConsumerMode(consumerId, $event)"
    />

    <div class="settings-box">
      <ToggleRow
        label="Betriebsmodus automatisch umstellen"
        :model-value="resetActive"
        @update:model-value="onResetActive"
      />

      <template v-if="resetActive">
        <label
          class="field-label mt-3"
          for="cu-reset-time"
        >Uhrzeit</label>
        <input
          id="cu-reset-time"
          type="time"
          class="field-input"
          :value="resetTime"
          @change="setResetField('time', ($event.target as HTMLInputElement).value)"
        >

        <div class="mt-4">
          <BaseSegmentedControl
            label="Wiederholung"
            :model-value="resetFrequencySelected"
            :options="frequencyOptions"
            @update="onFrequencySelected"
          />
        </div>
        <WeekdayToggle
          v-if="resetFrequencySelected === 'weekly'"
          :model-value="resetFrequencyWeekly"
          @update="setResetField('frequency.weekly', $event)"
        />
        <input
          v-if="resetFrequencySelected === 'once'"
          type="date"
          class="field-input"
          :value="resetFrequencyOnce"
          @change="setResetField('frequency.once', ($event.target as HTMLInputElement).value)"
        >

        <span class="field-label mt-3">Zielmodus</span>
        <BaseSegmentedControl
          variant="pill"
          :model-value="resetTargetMode"
          :options="chargeModes"
          @update="setResetField('chargemode', $event)"
        />
      </template>
    </div>
  </BaseModal>
</template>

<script setup lang="ts">
import { emptyWeek, localDateString, withDefaultWeekday } from '@/utils/planSchedule'
import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { chargeModes } from '@/utils/chargeModes'
import { frequencyOptions } from '@/composables/usePlanListEditor'
import BaseModal from './BaseModal.vue'
import BaseSegmentedControl from './BaseSegmentedControl.vue'
import WeekdayToggle from './WeekdayToggle.vue'
import ToggleRow from './ToggleRow.vue'

const props = defineProps<{ modelValue: boolean; consumerId: number; name: string }>()
defineEmits<{ 'update:modelValue': [value: boolean] }>()

const mqttStore = useMqttStore()

const resetChargemode = computed(() => mqttStore.consumerUsage(props.consumerId)?.reset_chargemode)
const resetActive = computed(() => resetChargemode.value?.active ?? false)
const resetTime = computed(() => resetChargemode.value?.time ?? '00:00')
const resetTargetMode = computed(() => resetChargemode.value?.chargemode ?? 'scheduled_charging')
const resetFrequencySelected = computed(() => resetChargemode.value?.frequency.selected ?? 'daily')
const resetFrequencyWeekly = computed(() => resetChargemode.value?.frequency.weekly ?? emptyWeek())
const resetFrequencyOnce = computed(() => resetChargemode.value?.frequency.once ?? localDateString(new Date()))

function setResetField(path: string, value: unknown): void {
  mqttStore.setConsumerResetChargemodeField(props.consumerId, path, value)
}

// a weekly reset without a weekday never fires
function selectDefaultWeekdayIfNeeded(): void {
  const weekly = resetFrequencyWeekly.value
  const withDay = withDefaultWeekday(weekly, new Date())
  if (withDay !== weekly) setResetField('frequency.weekly', withDay)
}

function onResetActive(active: boolean): void {
  setResetField('active', active)
  if (active && resetFrequencySelected.value === 'weekly') selectDefaultWeekdayIfNeeded()
}

function onFrequencySelected(selected: string): void {
  setResetField('frequency.selected', selected)
  if (selected === 'weekly') selectDefaultWeekdayIfNeeded()
}
</script>
