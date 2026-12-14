<template>
  <BasePopover
    v-if="isManualSoc && mqttStore.vehicleSocEditable(vehicleId)"
    v-model="showSocEditor"
    panel-class="flex w-55 flex-col gap-2.5 p-3"
  >
    <template #trigger>
      <BaseIconButton
        size="sm"
        aria-label="SoC manuell eingeben"
        title="SoC manuell eingeben"
        @click="openSocEditor"
      >
        <IconPencil />
      </BaseIconButton>
    </template>
    <div class="settings-group-label text-center">
      SoC {{ vehicleName }}
    </div>
    <div class="flex items-center justify-center gap-2 text-[13px]">
      <BaseIconButton
        aria-label="SoC verringern"
        title="SoC verringern"
        @click="socInputValue = Math.max(0, Number(socInputValue) - 1)"
      >
        &minus;
      </BaseIconButton>
      <input
        v-model.number="socInputValue"
        type="number"
        min="0"
        max="100"
        class="field-input h-[26px] w-14 appearance-none py-0 text-center [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none [-moz-appearance:textfield]"
      >
      <span>%</span>
      <BaseIconButton
        aria-label="SoC erhöhen"
        title="SoC erhöhen"
        @click="socInputValue = Math.min(100, Number(socInputValue) + 1)"
      >
        +
      </BaseIconButton>
    </div>
    <input
      v-model.number="socInputValue"
      type="range"
      min="0"
      max="100"
      class="range-slider"
    >
    <div class="flex justify-end gap-2">
      <BaseButton @click="showSocEditor = false">
        Abbrechen
      </BaseButton>
      <BaseButton
        variant="primary"
        :disabled="!socValid"
        @click="confirmSoc"
      >
        Übernehmen
      </BaseButton>
    </div>
  </BasePopover>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import IconPencil from '@/assets/icons/pencil.svg?component'
import BaseIconButton from './BaseIconButton.vue'
import BaseButton from './BaseButton.vue'
import BasePopover from './BasePopover.vue'

const props = defineProps<{ vehicleId: number; vehicleName: string; chargePointId?: number }>()
const mqttStore = useMqttStore()

const isManualSoc = computed(() => mqttStore.vehicleSocType(props.vehicleId) === 'manual')
const showSocEditor = ref(false)
const socInputValue = ref<number | ''>(0)
// an emptied or out-of-range input must not reach the store
const socValid = computed(() => Number.isInteger(socInputValue.value) && Number(socInputValue.value) >= 0 && Number(socInputValue.value) <= 100)

function openSocEditor(): void {
  socInputValue.value = Math.round(mqttStore.vehicleManualSoc(props.vehicleId))
  showSocEditor.value = true
}

function confirmSoc(): void {
  if (!socValid.value) return
  mqttStore.setVehicleManualSoc(props.vehicleId, Number(socInputValue.value), props.chargePointId)
  showSocEditor.value = false
}
</script>
