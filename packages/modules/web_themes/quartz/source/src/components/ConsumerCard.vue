<template>
  <div class="panel px-4 py-3">
    <CardHeader :name="name">
      <template #icon>
        <IconConsumer class="flex-none text-consumer" />
      </template>
      <div class="flex flex-none items-center gap-1">
        <BaseIconButton
          v-if="showControls"
          aria-label="Verbraucher-Einstellungen öffnen"
          title="Verbraucher-Einstellungen öffnen"
          @click="showSettings = true"
        >
          <IconGear />
        </BaseIconButton>
        <span
          v-if="priority !== undefined"
          class="badge badge-muted"
        >Prio {{ priority }}</span>
        <span :class="['badge', stateBadgeClass]">{{ stateBadgeText }}</span>
      </div>
    </CardHeader>

    <ConsumerSettings
      v-if="showControls"
      v-model="showSettings"
      :consumer-id="props.consumerId"
      :name="name"
    />

    <StatusBox
      :fault-state="faultState"
      :fault-message="faultMessage"
      :state-message="stateMessage"
    />

    <BaseSegmentedControl
      v-if="showControls"
      variant="pill"
      :model-value="mode"
      :options="chargeModes"
      @update="mqttStore.setConsumerMode(props.consumerId, $event)"
    />

    <div class="mt-3 flex flex-wrap items-end gap-x-4 gap-y-2 text-[13px]">
      <StatBlock
        label="Leistung"
        :value="formatKw(power)"
      />
      <StatBlock
        label="Laufzeit"
        :value="formatRuntime(onTime)"
      />
      <StatBlock
        label="Verbrauch heute"
        :value="formatKwh(dailyImported, 1)"
      />
      <span
        v-if="resetActive"
        class="text-accent"
        title="Automatische Umstellung aktiv"
      >
        <IconClock />
      </span>
    </div>

    <div
      v-if="temperatures.length > 0"
      class="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-[13px]"
    >
      <StatBlock
        v-for="sensor in temperatures"
        :key="sensor.index"
        :label="temperatures.length > 1 ? `Temperatur ${sensor.index + 1}` : 'Temperatur'"
        :value="`${formatMaxDecimals(sensor.value, 1)} °C`"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { formatKw, formatKwh, formatRuntime, formatMaxDecimals } from '@/utils/format'
import { chargeModes } from '@/utils/chargeModes'
import { badgeClassFor } from '@/utils/badge'
import IconConsumer from '@/assets/icons/consumer.svg?component'
import IconGear from '@/assets/icons/gear.svg?component'
import IconClock from '@/assets/icons/clock.svg?component'
import BaseIconButton from './BaseIconButton.vue'
import BaseSegmentedControl from './BaseSegmentedControl.vue'
import ConsumerSettings from './ConsumerSettings.vue'
import StatBlock from './StatBlock.vue'
import CardHeader from './CardHeader.vue'
import StatusBox from './StatusBox.vue'

const props = defineProps<{ consumerId: number }>()
const mqttStore = useMqttStore()

const showSettings = ref(false)

const name = computed(() => mqttStore.consumerName(props.consumerId))
const power = computed(() => mqttStore.consumerInstancePower(props.consumerId))
const dailyImported = computed(() => mqttStore.consumerInstanceDailyImported(props.consumerId))
const onTime = computed(() => mqttStore.consumerOnTime(props.consumerId))
const temperatures = computed(() => mqttStore.consumerTemperatures(props.consumerId))
const faultState = computed(() => mqttStore.consumerInstanceFaultState(props.consumerId))
const faultMessage = computed(() => mqttStore.consumerInstanceFaultMessage(props.consumerId))
const stateMessage = computed(() => mqttStore.consumerInstanceStateMessage(props.consumerId))
const plugState = computed(() => mqttStore.consumerPlugState(props.consumerId))
const chargeState = computed(() => mqttStore.consumerChargeState(props.consumerId))
const priority = computed(() => mqttStore.consumerPriority(props.consumerId))
const mode = computed(() => mqttStore.consumerMode(props.consumerId))
const resetActive = computed(() => mqttStore.consumerUsage(props.consumerId)?.reset_chargemode?.active ?? false)

// meter-only and self-controlled consumers cannot be switched; nothing before the usage has arrived
const showControls = computed(() => {
  const usageType = mqttStore.consumerUsageType(props.consumerId)
  return usageType !== undefined && usageType !== 'meter_only' && usageType !== 'self_controlled'
})

const stateBadgeText = computed(() => {
  if (chargeState.value) return 'An'
  if (plugState.value) return 'Bereit'
  return 'Aus'
})
const stateBadgeClass = computed(() => badgeClassFor(chargeState.value, plugState.value))
</script>
