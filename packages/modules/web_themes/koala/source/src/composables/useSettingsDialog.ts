import {
  computed,
  getCurrentInstance,
  onBeforeUnmount,
  provide,
  ref,
  shallowRef,
  watch,
  type WritableComputedRef,
} from 'vue';
import {
  createPinia,
  defineStore,
  disposePinia,
  getActivePinia,
  setActivePinia,
} from 'pinia';
import { useQuasar } from 'quasar';
import {
  mqttStoreSetup,
  settingsMqttStoreKey,
  useMqttStore,
  type MqttStore,
} from 'src/stores/mqtt-store';
import { createMqttSettingsDraft } from 'src/stores/mqtt-settings-draft';
import { useLocalDataStore } from 'src/stores/localData-store';
import { immediateModelUpdatesKey } from './useDelayModel';

/**
 * Bind a dialog to live settings in normal view or an isolated dashboard draft.
 * @param isOpen Reader for the parent-controlled dialog visibility.
 * @param updateOpen Notify the parent when visibility changes.
 * @param beforeApply Optional callback to stage locally held input before applying.
 * @param hasLocalChanges Optional comparison for input not yet stored in the draft.
 * @returns Store selection, visibility, saving state and draft lifecycle actions.
 */
export function useSettingsDialog(
  isOpen: () => boolean,
  updateOpen: (value: boolean) => void,
  beforeApply?: () => void,
  hasLocalChanges?: (store: MqttStore) => boolean,
) {
  const source = useMqttStore();
  const localData = useLocalDataStore();
  const $q = useQuasar();
  const app = getCurrentInstance()!.appContext.app;
  const draft = shallowRef<ReturnType<typeof createMqttSettingsDraft>>();
  const draftStore = shallowRef<MqttStore>();
  let draftPinia: ReturnType<typeof createPinia> | undefined;
  onBeforeUnmount(() => {
    if (draftPinia) disposePinia(draftPinia);
  });

  const open = ref(isOpen());
  const openedInDashboard = ref(localData.showDesktopOverview);
  /** Keep the opening mode until dismissal, even when the responsive view changes. */
  const dashboard = computed(() =>
    open.value ? openedInDashboard.value : localData.showDesktopOverview,
  );
  /** Initialize draft resources only on a dashboard opening, then reuse/reset them. */
  function beginDialog() {
    openedInDashboard.value = localData.showDesktopOverview;
    if (!openedInDashboard.value) return;
    if (!draftStore.value) {
      const settingsDraft = createMqttSettingsDraft(source);
      const livePinia = getActivePinia();
      draftPinia = createPinia();
      try {
        // Lazy setup still needs the app's Quasar injection context.
        draftStore.value = app.runWithContext(() =>
          defineStore('mqtt', () => mqttStoreSetup(settingsDraft.transport))(
            draftPinia,
          ),
        );
        draft.value = settingsDraft;
      } finally {
        setActivePinia(livePinia);
      }
    }
    draft.value?.reset();
  }
  if (open.value) beginDialog();
  provide(immediateModelUpdatesKey, dashboard);
  /** Select the isolated draft or live store for this dialog and its descendants. */
  const mqttStore = computed(() =>
    dashboard.value && draftStore.value ? draftStore.value : source,
  );
  provide(settingsMqttStoreKey, mqttStore);
  const saving = ref(false);
  const confirmClose = ref(false);
  /** Include both effective topic edits and any locally held unsaved input. */
  const hasChanges = computed(
    () =>
      (draft.value?.hasChanges.value ?? false) ||
      (hasLocalChanges?.(source) ?? false),
  );
  watch(isOpen, (value) => {
    if (value && !open.value) {
      beginDialog();
    }
    if (!value) confirmClose.value = false;
    open.value = value;
  });
  /** Guard dashboard dismissal while saving or when unsaved changes need confirmation. */
  const visible = computed({
    /** Read the dialog's current local visibility. */
    get: () => open.value,
    /** Request a visibility change, prompting before discarding a dashboard draft. */
    set: (value) => {
      if (value && !open.value) {
        beginDialog();
      }
      if (!value && dashboard.value) {
        if (saving.value) return;
        if (hasChanges.value) {
          confirmClose.value = true;
          return;
        }
        draft.value?.reset();
      }
      open.value = value;
      updateOpen(value);
    },
  });

  /** Keep a writable field bound to whichever live/draft store is currently selected. */
  function field<T>(read: (store: MqttStore) => WritableComputedRef<T>) {
    return computed({
      /** Read the field from the currently selected settings store. */
      get: () => read(mqttStore.value).value,
      /** Write the field through the currently selected settings store. */
      set: (value: T) => {
        read(mqttStore.value).value = value;
      },
    });
  }

  /** Close the dialog and its confirmation after an explicit lifecycle action. */
  function closeDialog() {
    confirmClose.value = false;
    open.value = false;
    updateOpen(false);
  }
  /** Reset the isolated draft and close without publishing its staged edits. */
  function discardChanges() {
    draft.value?.reset();
    closeDialog();
  }
  /** Apply effective draft changes and close on success, reporting failures for retry. */
  async function applyChanges() {
    if (saving.value) return;
    if (dashboard.value && !hasChanges.value) {
      discardChanges();
      return;
    }
    saving.value = true;
    try {
      beforeApply?.();
      await draft.value?.apply();
      closeDialog();
      $q.notify({ type: 'positive', message: 'Änderungen wurden übernommen.' });
    } catch (error) {
      $q.notify({
        type: 'negative',
        message:
          error instanceof Error
            ? error.message
            : 'Die Änderungen konnten nicht übernommen werden.',
      });
    } finally {
      saving.value = false;
    }
  }

  return {
    dashboard,
    mqttStore,
    field,
    visible,
    saving,
    confirmClose,
    discardChanges,
    applyChanges,
  };
}
