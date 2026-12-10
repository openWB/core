<template>
  <FieldSlider
    :label="label"
    unit="kW"
    :min="min"
    :max="max"
    :model-value="dcAmpsToKw(modelValue)"
    @update="emit('update', kwToDcAmps($event))"
  />
</template>

<script setup lang="ts">
import { dcAmpsToKw, kwToDcAmps } from '@/utils/format'
import FieldSlider from './FieldSlider.vue'

/** DC is stored as a current; shown and edited as a power. */
defineProps<{ label: string; min: number; max: number; modelValue: number }>()
const emit = defineEmits<{ update: [amps: number] }>()
</script>
