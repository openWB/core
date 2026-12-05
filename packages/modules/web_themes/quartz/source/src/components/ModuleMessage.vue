<template>
  <div
    class="status-box"
    :class="{ 'status-box-warning': faultState === 1, 'status-box-fault': faultState >= 2 }"
  >
    <strong>Modulmeldung</strong>
    <p
      v-for="message in messages"
      :key="message"
    >
      {{ message }}
    </p>
  </div>
</template>

<script setup lang="ts">
defineProps<{ faultState: number; messages: string[] }>()
</script>
