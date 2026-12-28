<template>
  <button
    type="button"
    :disabled="disabled"
    :class="['rounded-lg border px-[11px] py-[5px] text-xs', variantClasses[variant], disabled && 'opacity-40']"
    @click="$emit('click')"
  >
    <slot />
  </button>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ variant?: 'primary' | 'secondary' | 'danger' | 'outline'; disabled?: boolean }>(), {
  variant: 'secondary',
})
defineEmits<{ click: [] }>()

const variantClasses: Record<'primary' | 'secondary' | 'danger' | 'outline', string> = {
  primary: 'bg-accent border-accent text-white',
  secondary: 'bg-transparent border-border text-text',
  danger: 'bg-transparent border-grid text-grid',
  outline: 'bg-transparent border-accent text-accent',
}
</script>
