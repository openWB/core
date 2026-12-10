import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createPinia, disposePinia } from 'pinia';
import * as piniaApi from 'pinia';
import {
  defineComponent,
  hasInjectionContext,
  nextTick,
  reactive,
  ref,
} from 'vue';
import { useSettingsDialog } from './useSettingsDialog';
import { useMqttStore } from '../stores/mqtt-store';
import { useLocalDataStore } from '../stores/localData-store';
import { mountTestApp } from '../test-utils/mount-test-app';

vi.mock('quasar', () => ({
  /** Supply reactive screen state and record notifications without Quasar's DOM UI. */
  useQuasar: () => {
    expect(hasInjectionContext()).toBe(true);
    return quasar;
  },
}));

vi.mock('pinia', async (importOriginal) => {
  const actual = await importOriginal<typeof import('pinia')>();
  return {
    ...actual,
    createPinia: vi.fn(actual.createPinia),
    disposePinia: vi.fn(actual.disposePinia),
  };
});

const quasar = reactive({
  screen: { gt: { sm: true } },
  platform: { is: { mobile: false } },
  cookies: { has: vi.fn(() => false) },
  notify: vi.fn(),
});
const topic = 'openWB/chargepoint/1/set/manual_lock';

/** Mount the real dialog composable with a live store and parent-controlled visibility. */
function fixture(initiallyOpen = false) {
  const pinia = createPinia();
  const isOpen = ref(initiallyOpen);
  let dialog!: ReturnType<typeof useSettingsDialog>;
  let source!: ReturnType<typeof useMqttStore>;
  let localData!: ReturnType<typeof useLocalDataStore>;
  const app = mountTestApp(
    defineComponent({
      /** Create the same store/injection context used by mounted settings dialogs. */
      setup() {
        source = useMqttStore();
        source.subscriptions[topic] = 1;
        source.topics[topic] = false;
        localData = useLocalDataStore();
        dialog = useSettingsDialog(
          () => isOpen.value,
          (value) => {
            isOpen.value = value;
          },
        );
        return () => null;
      },
    }),
    pinia,
  );
  return { pinia, app, isOpen, dialog, source, localData };
}

describe('settings dialog mode lifecycle', () => {
  let f: ReturnType<typeof fixture>;
  beforeEach(() => {
    vi.stubGlobal('location', {
      protocol: 'http:',
      hostname: 'localhost',
      port: '',
    });
    quasar.screen.gt.sm = true;
    quasar.notify.mockClear();
    quasar.cookies.has.mockClear();
    vi.mocked(createPinia).mockClear();
    vi.mocked(disposePinia).mockClear();
  });
  afterEach(() => {
    f.app.unmount();
    disposePinia(f.pinia);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('creates no draft resources for closed dialogs or normal-mode openings', async () => {
    quasar.screen.gt.sm = false;
    const create = vi.mocked(createPinia);
    const setup = quasar.cookies.has;
    f = fixture();
    expect(create).toHaveBeenCalledTimes(1);
    expect(setup).toHaveBeenCalledTimes(1);
    expect(f.dialog.mqttStore.value).toBe(f.source);
    f.isOpen.value = true;
    await nextTick();
    quasar.screen.gt.sm = true;
    await nextTick();
    expect(f.dialog.mqttStore.value).toBe(f.source);
    expect(create).toHaveBeenCalledTimes(1);
    f.dialog.visible.value = false;
    await nextTick();
    expect(f.dialog.dashboard.value).toBe(true);
    expect(f.dialog.mqttStore.value).toBe(f.source);
    expect(create).toHaveBeenCalledTimes(1);

    f.isOpen.value = true;
    await nextTick();
    expect(create).toHaveBeenCalledTimes(2);
    expect(setup).toHaveBeenCalledTimes(2);
    expect(f.dialog.mqttStore.value).not.toBe(f.source);
    expect(piniaApi.getActivePinia()).toBe(f.pinia);
  });

  it('reuses and resets a lazy draft and disposes its Pinia only on unmount', async () => {
    const create = vi.mocked(createPinia);
    const dispose = vi.mocked(disposePinia);
    f = fixture();
    expect(create).toHaveBeenCalledTimes(1);
    f.dialog.visible.value = true;
    await nextTick();
    const draftStore = f.dialog.mqttStore.value;
    draftStore.chargePointManualLock(1).value = true;
    f.dialog.discardChanges();
    await nextTick();
    f.isOpen.value = true;
    await nextTick();

    expect(create).toHaveBeenCalledTimes(2);
    expect(f.dialog.mqttStore.value).toBe(draftStore);
    expect(draftStore.chargePointManualLock(1).value).toBe(false);
    expect(dispose).not.toHaveBeenCalled();
    f.app.unmount();
    expect(dispose).toHaveBeenCalledWith(create.mock.results[1].value);
    expect(f.source.topics[topic]).toBe(false);
  });

  it('unmounts a normal dialog without creating or disposing a draft Pinia', () => {
    quasar.screen.gt.sm = false;
    f = fixture(true);
    f.app.unmount();
    expect(createPinia).toHaveBeenCalledTimes(1);
    expect(disposePinia).not.toHaveBeenCalled();
    expect(f.source.topics[topic]).toBe(false);
  });

  it('keeps an edited dashboard draft when rotating below the desktop breakpoint', async () => {
    f = fixture();
    f.isOpen.value = true;
    await nextTick();
    const draftStore = f.dialog.mqttStore.value;
    draftStore.chargePointManualLock(1).value = true;

    quasar.screen.gt.sm = false;
    await nextTick();

    expect(f.localData.showDesktopOverview).toBe(false);
    expect(f.dialog.dashboard.value).toBe(true);
    expect(f.dialog.mqttStore.value).toBe(draftStore);
    expect(draftStore.chargePointManualLock(1).value).toBe(true);
    expect(f.source.topics[topic]).toBe(false);
    f.dialog.visible.value = false;
    expect(f.dialog.visible.value).toBe(true);
    expect(f.dialog.confirmClose.value).toBe(true);

    f.dialog.discardChanges();
    await nextTick();
    expect(f.dialog.visible.value).toBe(false);
    expect(f.dialog.dashboard.value).toBe(false);
    expect(f.dialog.mqttStore.value).toBe(f.source);
    f.isOpen.value = true;
    await nextTick();
    expect(f.dialog.dashboard.value).toBe(false);
    expect(f.dialog.mqttStore.value).toBe(f.source);
  });

  it('keeps an initially open normal dialog live until it closes and reopens', async () => {
    quasar.screen.gt.sm = false;
    f = fixture(true);
    quasar.screen.gt.sm = true;
    await nextTick();

    expect(f.dialog.dashboard.value).toBe(false);
    expect(f.dialog.mqttStore.value).toBe(f.source);
    f.dialog.visible.value = false;
    await nextTick();
    expect(f.dialog.confirmClose.value).toBe(false);
    f.isOpen.value = true;
    await nextTick();
    expect(f.dialog.dashboard.value).toBe(true);
    expect(f.dialog.mqttStore.value).not.toBe(f.source);
  });

  it('retains the dashboard draft while saving across a width change', async () => {
    f = fixture(true);
    let complete!: (success: boolean) => void;
    const publish = vi.spyOn(f.source, 'sendTopicToBroker').mockImplementation(
      () =>
        new Promise<boolean>((resolve) => {
          complete = resolve;
        }),
    );
    const draftStore = f.dialog.mqttStore.value;
    draftStore.chargePointManualLock(1).value = true;
    const applying = f.dialog.applyChanges();
    quasar.screen.gt.sm = false;
    await nextTick();

    expect(f.dialog.saving.value).toBe(true);
    expect(f.dialog.dashboard.value).toBe(true);
    expect(f.dialog.mqttStore.value).toBe(draftStore);
    f.dialog.visible.value = false;
    expect(f.dialog.visible.value).toBe(true);
    complete(true);
    await applying;
    expect(publish).toHaveBeenCalledTimes(1);
    expect(f.source.topics[topic]).toBe(true);
    expect(f.dialog.visible.value).toBe(false);
    expect(f.dialog.dashboard.value).toBe(false);
  });
});
