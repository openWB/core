<template>
  <div
    ref="wrapper"
    class="relative"
  >
    <slot
      name="trigger"
      :toggle="toggle"
    />
    <div
      v-if="modelValue"
      class="fixed inset-0 z-10"
      @click="emit('update:modelValue', false)"
    />
    <div
      v-if="modelValue"
      ref="panel"
      :class="['panel absolute z-[11] shadow-[0_8px_24px_rgba(0,0,0,0.12)]', panelClass]"
      :style="panelStyle"
    >
      <slot />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useEscapeKey } from '@/composables/useEscapeKey'
import { POPOVER_GAP, popoverPosition, type PopoverPosition } from '@/utils/popoverPosition'

const props = defineProps<{ modelValue: boolean; panelClass?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

useEscapeKey(() => props.modelValue, () => emit('update:modelValue', false))

function toggle(): void {
  emit('update:modelValue', !props.modelValue)
}

const wrapper = ref<HTMLElement | null>(null)
const panel = ref<HTMLElement | null>(null)
// stays hidden until measured, so the panel does not jump from its default spot
const position = ref<PopoverPosition | null>(null)

const panelStyle = computed(() => {
  if (!position.value) return { visibility: 'hidden' as const, top: '0', left: '0' }
  const edge = `calc(100% + ${POPOVER_GAP}px)`
  return {
    left: `${position.value.left}px`,
    ...(position.value.above ? { bottom: edge } : { top: edge }),
  }
})

function place(): void {
  if (!wrapper.value || !panel.value) return
  const trigger = wrapper.value.getBoundingClientRect()
  const size = panel.value.getBoundingClientRect()
  position.value = popoverPosition(trigger, size, {
    width: document.documentElement.clientWidth,
    height: window.innerHeight,
  })
}

watch(
  () => props.modelValue,
  async (open) => {
    if (open) {
      position.value = null
      await nextTick()
      place()
      window.addEventListener('resize', place)
    } else {
      window.removeEventListener('resize', place)
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => window.removeEventListener('resize', place))
</script>
