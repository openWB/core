<template>
  <div>
    <label class="mb-2 block text-[13px] text-muted">{{ label }}</label>
    <BaseToggle
      :label="label"
      :model-value="modelValue"
      @update:model-value="emit('update:modelValue', $event)"
    />
  </div>
</template>

<script setup lang="ts">
import BaseToggle from './BaseToggle.vue'

defineProps<{ label: string; modelValue: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
</script>
