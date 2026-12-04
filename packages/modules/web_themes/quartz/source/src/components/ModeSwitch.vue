<template>
  <div
    class="mode-switch"
    role="group"
  >
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      :class="[
        'min-h-7 flex-1 rounded-md px-1 text-[13px] leading-tight',
        modelValue === option.value ? 'bg-accent font-medium text-white' : 'bg-transparent text-text',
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
}>()
defineEmits<{ update: [value: T] }>()
</script>
