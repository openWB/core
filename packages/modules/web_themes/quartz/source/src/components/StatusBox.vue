<template>
  <div
    class="status-box mb-2.5 min-h-24 px-3 py-2 text-xs"
    :class="hasFault ? 'status-box-fault' : 'status-box-info'"
  >
    {{ hasFault ? faultMessage : stateMessage || 'Kein Status verfügbar.' }}
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ faultState: number; faultMessage?: string; stateMessage?: string }>()
const hasFault = computed(() => props.faultState > 0 && !!props.faultMessage)
</script>
