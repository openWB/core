import {
  ref,
  computed,
  watch,
  onBeforeUnmount,
  inject,
  toRaw,
  type InjectionKey,
  type Ref,
} from 'vue';

export const immediateModelUpdatesKey: InjectionKey<Readonly<Ref<boolean>>> =
  Symbol('immediate-model-updates');

/** Deep-copy a model value, unwrapping its Vue proxy before structured cloning. */
function clone<T>(value: T): T {
  return structuredClone(toRaw(value));
}

type Comparable = number | Record<string, unknown>;
function isEqual<T extends Comparable>(a: T, b: T): boolean {
  if (typeof a === 'object' && a !== null) {
    const objA = a as Record<string, unknown>;
    const objB = b as Record<string, unknown>;

    return Object.keys(objA).every((key) => objA[key] === objB[key]);
  }
  return a === b;
}

/**
 * Buffer model edits, emitting after a delay or immediately inside draft dialogs.
 * Pending normal-view edits are also emitted when the component unmounts.
 * @param props Current parent model value.
 * @param emit Model-update emitter.
 * @param delay Debounce interval in milliseconds, defaulting to two seconds.
 * @returns The editable value and a flag indicating an unconfirmed model change.
 */
export function useDelayModel<T>(
  props: { modelValue: T },
  emit: (event: 'update:model-value', value: T) => void,
  delay = 2000,
) {
  const immediateUpdates = inject(immediateModelUpdatesKey, undefined);
  const tempValue = ref<T>(clone(props.modelValue));

  const updateTimeout = ref<NodeJS.Timeout | null>(null);

  const updatePending = computed(() => {
    return !isEqual(tempValue.value, props.modelValue);
  });

  /** Expose buffered input while respecting the injected immediate-update mode. */
  const delayedValue = computed({
    get: () => tempValue.value,
    /** Replace buffered input, cancel an older timer and immediately update drafts. */
    set: (newValue: T) => {
      if (updateTimeout.value) {
        clearTimeout(updateTimeout.value);
        updateTimeout.value = null;
      }
      tempValue.value = clone(newValue);
      // Draft dialogs buffer writes themselves; closing/applying must see edits now.
      if (immediateUpdates?.value) emit('update:model-value', clone(newValue));
    },
  });

  watch(
    delayedValue,
    (newValue) => {
      if (immediateUpdates?.value) return;
      if (!updatePending.value) return;

      if (updateTimeout.value) {
        clearTimeout(updateTimeout.value);
      }

      updateTimeout.value = setTimeout(() => {
        emit('update:model-value', clone(newValue));
      }, delay);
    },
    { deep: true },
  );

  watch(
    () => props.modelValue,
    (newValue) => {
      tempValue.value = clone(newValue);
    },
  );

  onBeforeUnmount(() => {
    if (updateTimeout.value) {
      clearTimeout(updateTimeout.value);
      emit('update:model-value', clone(tempValue.value));
    }
  });

  return {
    delayedValue,
    updatePending,
  };
}
