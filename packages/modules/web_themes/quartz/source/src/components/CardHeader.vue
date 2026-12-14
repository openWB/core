<template>
  <div class="mb-2.5 flex items-center justify-between gap-2">
    <div class="flex min-w-0 items-center gap-2">
      <slot name="icon" />
      <span
        class="truncate text-[13px] font-bold"
        :title="name"
      >{{ name }}</span>
    </div>
    <slot />
  </div>
</template>

<script setup lang="ts">
defineProps<{ name: string }>()
</script>
