<template>
  <span
    v-if="mqttStore.temporaryChargeTemplatesActive"
    class="ml-1 inline-flex align-middle text-warning"
    :title="message"
    role="img"
    :aria-label="message"
  >
    <IconAlert />
  </span>
</template>

<script setup lang="ts">
import { useMqttStore } from '@/stores/mqtt-store'
import IconAlert from '@/assets/icons/alert.svg?component'

const message = 'Temporärer Modus aktiv. Alle Planänderungen werden nach dem Abstecken verworfen.'
const mqttStore = useMqttStore()
</script>
