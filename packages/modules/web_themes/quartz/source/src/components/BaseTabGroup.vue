<template>
  <div :class="['flex flex-wrap gap-2', compact && 'max-sm:flex-nowrap max-sm:gap-1 max-sm:overflow-x-auto max-sm:[scrollbar-width:none]']">
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      :class="[
        'rounded-lg border',
        compact && 'max-sm:shrink-0 max-sm:px-1.5 max-sm:text-[11px]',
        dense ? 'px-[9px] py-1 text-xs font-normal' : 'px-2.5 py-1.5 text-xs font-medium sm:px-[14px] sm:py-[7px] sm:text-[13px]',
        modelValue === option.value ? 'border-accent bg-accent text-white' : 'border-border bg-panel text-text',
      ]"
      :aria-pressed="modelValue === option.value"
      @click="modelValue !== option.value && $emit('update', option.value)"
    >
      {{ option.label }}
    </button>
  </div>
</template>

<script setup lang="ts" generic="T extends string | number">
defineProps<{
  modelValue: T | undefined
  options: readonly { value: T; label: string }[]
  dense?: boolean
  /** On a phone: one row with tighter buttons (it scrolls sideways when even that is too wide). */
  compact?: boolean
}>()
defineEmits<{ update: [value: T] }>()
</script>
