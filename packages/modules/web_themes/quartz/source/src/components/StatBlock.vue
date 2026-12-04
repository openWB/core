<template>
  <div>
    <div class="text-[11px] text-muted">
      {{ label }}
    </div>
    <div class="text-[13px] font-bold">
      <slot>{{ value }}</slot>
    </div>
  </div>
</template>

<script setup lang="ts">
defineProps<{ label: string; value?: string }>()
</script>
