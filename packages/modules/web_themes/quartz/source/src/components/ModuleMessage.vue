<template>
  <div
    class="status-box"
    :class="{ 'status-box-warning': faultState === 1, 'status-box-fault': faultState >= 2 }"
  >
    <strong>{{ title }}</strong>
    <p
      v-for="message in messages"
      :key="message"
    >
      {{ message }}
    </p>
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ faultState: number; messages: string[]; title?: string }>(), { title: 'Modulmeldung' })
</script>
