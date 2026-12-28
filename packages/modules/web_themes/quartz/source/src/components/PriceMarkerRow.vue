<template>
  <div>
    <label class="mb-2 block text-[13px] text-muted">{{ label }}</label>
    <div class="flex items-center gap-3">
      <BaseToggle
        :label="label"
        :model-value="enabled"
        @update:model-value="emit('update:enabled', $event)"
      />
      <template v-if="enabled">
        <input
          type="range"
          class="range-slider min-w-0 flex-1"
          :min="-10"
          :max="60"
          :step="0.5"
          :value="value"
          :aria-label="`${label} in ct/kWh`"
          @input="emit('update:value', Number(($event.target as HTMLInputElement).value))"
        >
        <span class="w-20 flex-none text-right text-[13px]">{{ formatFixed(value, 1) }}&nbsp;ct</span>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { formatFixed } from '@/utils/format'
import BaseToggle from './BaseToggle.vue'

defineProps<{ label: string; enabled: boolean; value: number }>()
const emit = defineEmits<{ 'update:enabled': [value: boolean]; 'update:value': [value: number] }>()
</script>
