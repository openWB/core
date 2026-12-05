<template>
  <div>
    <span
      v-if="label"
      class="field-label"
    >{{ label }}</span>
    <div
      :class="isPill ? 'mode-switch' : 'my-2.5 flex gap-1.5'"
      role="group"
    >
      <button
        v-for="option in options"
        :key="option.value"
        type="button"
        :disabled="option.disabled"
        :class="[buttonClass, optionClass(option)]"
        :aria-pressed="modelValue === option.value"
        @click="!option.disabled && modelValue !== option.value && $emit('update', option.value)"
      >
        {{ option.label }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts" generic="T extends string | number">
import { computed } from 'vue'

type Option = { value: T; label: string; disabled?: boolean }

const props = defineProps<{
  label?: string
  modelValue: T | undefined
  options: readonly Option[]
  /** "pill": joined buttons on a track (chargemode), default: separate bordered buttons. */
  variant?: 'pill'
}>()
defineEmits<{ update: [value: T] }>()

const isPill = computed(() => props.variant === 'pill')
const buttonClass = computed(() =>
  isPill.value
    ? 'min-h-7 flex-1 rounded-md px-1 text-[13px] leading-tight'
    : 'flex min-h-8 flex-1 items-center justify-center rounded-lg border px-2 py-1 text-center text-xs leading-tight font-medium',
)

function optionClass(option: Option): string {
  const selected = props.modelValue === option.value
  if (isPill.value) return selected ? 'bg-accent font-medium text-white' : 'bg-transparent text-text'
  if (option.disabled) return 'cursor-not-allowed border-border bg-transparent text-muted opacity-50'
  return selected ? 'border-accent bg-accent text-white' : 'border-border bg-transparent text-text'
}
</script>
